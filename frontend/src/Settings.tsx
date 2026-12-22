import type { SubmitEvent } from "react";
import { useCallback, useState } from "react";
import type {
  AllowedModel,
  Handler,
  Margins,
  SettingName,
  Settings as SettingsData,
  SettingValues,
} from "./api";
import {
  changeSettings,
  getCurrentVersion,
  getSettings,
  listHandlers,
  listModels,
} from "./api";
import type { Appearance } from "./appearance";
import { appearanceLabels, useAppearance } from "./appearance";
import { ClaimAgentModel } from "./ClaimAgentModel";
import { changedBy, effortLabels, inWords, money, percent } from "./format";
import { JudgeModel } from "./JudgeModel";
import { useMe } from "./me";
import { ConfirmDialog, Failed, Loading, PageHeader } from "./ui";
import { usePolling } from "./usePolling";

type Unit = "dollars" | "percent" | "points" | "grade" | "count";

/** One value of a setting, in the units a handler reads and types it in. Its
 * least and greatest are in those units too. */
interface Field {
  key: string;
  label: string;
  unit: Unit;
  min: number;
  max?: number;
  get: (values: SettingValues) => number;
  set: (values: SettingValues, value: number) => SettingValues;
}

interface Group {
  setting: SettingName;
  title: string;
  about: string;
  fields: Field[];
}

const MEASURES: { key: keyof Margins; label: string; unit: Unit }[] = [
  { key: "accuracy", label: "Accuracy", unit: "points" },
  { key: "grade", label: "Grade", unit: "grade" },
  { key: "cost_per_claim", label: "Cost per claim", unit: "percent" },
  { key: "seconds_per_claim", label: "Time per claim", unit: "percent" },
];

const margins = (setting: "noise" | "tolerance", title: string): Field[] =>
  MEASURES.map(({ key, label, unit }) => ({
    key: `${setting}.${key}`,
    label: `${title}: ${label.toLowerCase()}`,
    unit,
    min: 0,
    get: (values) => values[setting][key],
    set: (values, value) => ({
      ...values,
      [setting]: { ...values[setting], [key]: value },
    }),
  }));

const GROUPS: Group[] = [
  {
    setting: "approval_limit",
    title: "Approval limit",
    about:
      "An approval that pays more than this waits for a handler's sign-off.",
    fields: [
      {
        key: "approval_limit",
        label: "Approval limit",
        unit: "dollars",
        min: 0.01,
        get: (values) => values.approval_limit,
        set: (values, value) => ({ ...values, approval_limit: value }),
      },
    ],
  },
  {
    setting: "objectives",
    title: "Objectives",
    about:
      "The floor a version must reach on the held-out claims to be kept. The grade runs from 0 for an F to 3 for an A.",
    fields: [
      {
        key: "objectives.accuracy",
        label: "Objective: accuracy",
        unit: "percent",
        min: 0,
        max: 100,
        get: (values) => values.objectives.accuracy,
        set: (values, value) => ({
          ...values,
          objectives: { ...values.objectives, accuracy: value },
        }),
      },
      {
        key: "objectives.grade",
        label: "Objective: grade",
        unit: "grade",
        min: 0,
        max: 3,
        get: (values) => values.objectives.grade,
        set: (values, value) => ({
          ...values,
          objectives: { ...values.objectives, grade: value },
        }),
      },
    ],
  },
  {
    setting: "noise",
    title: "Noise",
    about:
      "How far a measure moves between two runs of the same version. A change must beat it to count as better.",
    fields: margins("noise", "Noise"),
  },
  {
    setting: "tolerance",
    title: "Tolerance",
    about:
      "How far a measure may get worse in a version that's kept. Cost and time are a share of what they were.",
    fields: margins("tolerance", "Tolerance"),
  },
  {
    setting: "round_spending_limit",
    title: "Spending limit for a round",
    about:
      "What one round of improvement may spend on the improver and its evaluations.",
    fields: [
      {
        key: "round_spending_limit",
        label: "Spending limit for a round",
        unit: "dollars",
        min: 0,
        get: (values) => values.round_spending_limit,
        set: (values, value) => ({ ...values, round_spending_limit: value }),
      },
    ],
  },
  {
    setting: "round_concurrency",
    title: "Claim agents at once in a round",
    about: "How many claims a round's evaluations work at the same time.",
    fields: [
      {
        key: "round_concurrency",
        label: "Claim agents at once in a round",
        unit: "count",
        min: 1,
        max: 25,
        get: (values) => values.round_concurrency,
        set: (values, value) => ({ ...values, round_concurrency: value }),
      },
    ],
  },
];

const FIELDS = GROUPS.flatMap((group) => group.fields);

const SUFFIX: Record<Unit, string> = {
  dollars: "",
  percent: "%",
  points: "points",
  grade: "of 3",
  count: "",
};

const SPOKEN_UNIT: Record<Unit, string> = {
  dollars: "dollars",
  percent: "percent",
  points: "points",
  grade: "from 0 to 3",
  count: "",
};

/** A value as a handler reads it, such as $0.50, 60%, 10 points or 1.00. */
function shown(unit: Unit, value: number) {
  switch (unit) {
    case "dollars":
      return money(value);
    case "percent":
      return percent(value);
    case "points":
      return `${String(Math.round(value * 1000) / 10)} points`;
    case "grade":
      return value.toFixed(2);
    case "count":
      return String(value);
  }
}

const scaled = (unit: Unit) => unit === "percent" || unit === "points";

/** A value as it goes in a form field: shares as percentages or points. */
const typed = (field: Field, values: SettingValues) => {
  const value = field.get(values);
  return String(scaled(field.unit) ? Math.round(value * 1e6) / 1e4 : value);
};

const read = (field: Field, text: string) =>
  scaled(field.unit) ? Number(text) / 100 : Number(text);

const valuesOf = (settings: SettingsData): SettingValues => ({
  approval_limit: settings.approval_limit,
  objectives: settings.objectives,
  noise: settings.noise,
  tolerance: settings.tolerance,
  round_spending_limit: settings.round_spending_limit,
  round_concurrency: settings.round_concurrency,
});

interface Edit {
  field: Field;
  before: number;
  after: number;
}

interface FormProps {
  settings: SettingsData;
  onSaved: () => void;
}

/** The settings as a form, with the changes listed in our dialog before they're
 * saved. */
function SettingsForm({ settings, onSaved }: Readonly<FormProps>) {
  const saved = valuesOf(settings);
  const [texts, setTexts] = useState(() =>
    Object.fromEntries(FIELDS.map((field) => [field.key, typed(field, saved)])),
  );
  const [edits, setEdits] = useState<Edit[]>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string>();
  const [note, setNote] = useState<string>();
  const cancel = useCallback(() => {
    setEdits(undefined);
    setError(undefined);
  }, []);

  function review(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setNote(undefined);
    const found = FIELDS.map((field) => ({
      field,
      before: field.get(saved),
      after: read(field, texts[field.key] ?? ""),
    })).filter(({ before, after }) => before !== after);
    if (found.length === 0) setNote("Nothing has changed yet.");
    else setEdits(found);
  }

  async function save(chosen: Edit[]) {
    setBusy(true);
    setError(undefined);
    try {
      await changeSettings(
        chosen.reduce(
          (values, { field, after }) => field.set(values, after),
          saved,
        ),
      );
      setEdits(undefined);
      setNote("Saved.");
      onSaved();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      className="panel settings"
      aria-label="The settings"
      onSubmit={review}
    >
      {GROUPS.map((group) => (
        <fieldset key={group.setting} className="setting">
          <legend>{group.title}</legend>
          <p className="muted">{group.about}</p>
          <div className="setting-fields">
            {group.fields.map((field) => (
              <div key={field.key} className="setting-field">
                <label
                  htmlFor={`setting-${field.key}`}
                  // A setting with one value is named by its legend already.
                  className={
                    group.fields.length === 1 ? "visually-hidden" : undefined
                  }
                >
                  {field.label}
                  {SPOKEN_UNIT[field.unit] && (
                    <span className="visually-hidden">
                      {" "}
                      ({SPOKEN_UNIT[field.unit]})
                    </span>
                  )}
                </label>
                <span className="with-unit">
                  {field.unit === "dollars" && (
                    <span aria-hidden="true">$</span>
                  )}
                  <input
                    id={`setting-${field.key}`}
                    type="number"
                    required
                    min={field.min}
                    max={field.max}
                    step={field.unit === "count" ? 1 : "any"}
                    value={texts[field.key]}
                    onChange={(event) => {
                      setTexts({ ...texts, [field.key]: event.target.value });
                    }}
                  />
                  {SUFFIX[field.unit] && (
                    <span aria-hidden="true">{SUFFIX[field.unit]}</span>
                  )}
                </span>
              </div>
            ))}
          </div>
          <p className="changed">
            {changedBy(settings.changes[group.setting])}
          </p>
        </fieldset>
      ))}
      <div className="actions">
        <button type="submit">Save changes</button>
        {note && <p role="status">{note}</p>}
      </div>
      {edits && (
        <ConfirmDialog
          title="Save these changes?"
          confirmLabel="Save changes"
          busy={busy}
          error={error}
          onConfirm={() => void save(edits)}
          onCancel={cancel}
        >
          <ul className="changes">
            {edits.map(({ field, before, after }) => (
              <li key={field.key}>
                <strong>{field.label}</strong>: {shown(field.unit, before)} to{" "}
                {shown(field.unit, after)}
              </li>
            ))}
          </ul>
        </ConfirmDialog>
      )}
    </form>
  );
}

/** The settings as values only, for a handler who can't change them. */
function SettingsValues({ settings }: Readonly<{ settings: SettingsData }>) {
  return (
    <section className="panel settings" aria-label="The settings">
      {GROUPS.map((group) => (
        <section
          key={group.setting}
          className="setting"
          aria-labelledby={`${group.setting}-heading`}
        >
          <h2 id={`${group.setting}-heading`}>{group.title}</h2>
          <p className="muted">{group.about}</p>
          <dl className="setting-fields">
            {group.fields.map((field) => (
              <div key={field.key} className="setting-field">
                <dt>{field.label}</dt>
                <dd>{shown(field.unit, field.get(settings))}</dd>
              </div>
            ))}
          </dl>
          <p className="changed">
            {changedBy(settings.changes[group.setting])}
          </p>
        </section>
      ))}
    </section>
  );
}

function Models({ models }: Readonly<{ models: AllowedModel[] }>) {
  return (
    <section className="panel" aria-labelledby="models-heading">
      <h2 id="models-heading">The models the claim agent may use</h2>
      <p className="muted">
        A round may propose any of these, at one of its reasoning efforts, and
        the judge may be any of them too.
      </p>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">Model</th>
              <th scope="col">Reasoning efforts</th>
              <th scope="col" className="amount">
                Input price{" "}
                <span className="per-tokens">per million tokens</span>
              </th>
              <th scope="col" className="amount">
                Output price{" "}
                <span className="per-tokens">per million tokens</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {models.map((model) => (
              <tr key={model.model}>
                <td>
                  {model.name}
                  <span className="model muted">{model.model}</span>
                </td>
                <td>
                  {model.reasoning_efforts
                    .map((effort) => effortLabels[effort])
                    .join(", ")}
                </td>
                <td className="amount">{money(model.input_price)}</td>
                <td className="amount">{money(model.output_price)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function AppearanceChoice() {
  const [appearance, choose] = useAppearance();
  return (
    <section className="panel" aria-labelledby="appearance-heading">
      <h2 id="appearance-heading">Appearance</h2>
      <p className="muted">Kept in this browser only.</p>
      <fieldset className="choices">
        <legend className="visually-hidden">Appearance</legend>
        {(Object.keys(appearanceLabels) as Appearance[]).map((choice) => (
          <label key={choice} className="choice">
            <input
              type="radio"
              name="appearance"
              checked={appearance === choice}
              onChange={() => {
                choose(choice);
              }}
            />
            {appearanceLabels[choice]}
          </label>
        ))}
      </fieldset>
    </section>
  );
}

async function loadSettings() {
  const [settings, models, handlers, current] = await Promise.all([
    getSettings(),
    listModels(),
    listHandlers(),
    getCurrentVersion(),
  ]);
  return { settings, models, handlers, current };
}

/** Who can change the settings, for a handler who can't. */
function CantChange({ handlers }: Readonly<{ handlers: Handler[] }>) {
  const able = handlers
    .filter((handler) => handler.can_approve_over_limit)
    .map((handler) => handler.name);
  return (
    <p className="note">
      Only a handler who can sign off payouts over the limit can change the
      settings. {inWords(able)} can.
    </p>
  );
}

export function Settings() {
  const me = useMe();
  const { data, failed, refresh } = usePolling(loadSettings);
  // The form starts again from what's saved whenever anyone saves a change to it.
  const saves = data
    ? GROUPS.map(
        (group) => data.settings.changes[group.setting].changed_at,
      ).join()
    : "";

  return (
    <section className="page">
      <PageHeader
        title="Settings"
        lede="What the claim agent may pay without a sign-off, the model it decides claims with, the model that grades its evaluations, and what each round of improvement works to and may spend."
      />
      {failed && <Failed what="The settings" />}
      {!data && !failed && <Loading what="the settings" />}
      {data && (
        <>
          {me?.can_approve_over_limit ? (
            <SettingsForm
              key={saves}
              settings={data.settings}
              onSaved={refresh}
            />
          ) : (
            <>
              <CantChange handlers={data.handlers} />
              <SettingsValues settings={data.settings} />
            </>
          )}
          <ClaimAgentModel
            current={data.current}
            models={data.models}
            able={me?.can_approve_over_limit ?? false}
            onChanged={refresh}
          />
          <JudgeModel
            settings={data.settings}
            models={data.models}
            able={me?.can_approve_over_limit ?? false}
            onChanged={refresh}
          />
          <Models models={data.models} />
        </>
      )}
      <AppearanceChoice />
    </section>
  );
}
