import { useState } from "react";
import type {
  AllowedModel,
  DocumentName,
  Scores,
  SectionHeading,
  Version,
  VersionStatus,
} from "./api";
import { listModels, listSections, listVersions } from "./api";
import {
  cost,
  documentLabels,
  duration,
  effortLabels,
  gradeOf,
  percent,
  when,
} from "./format";
import type { Tone } from "./ui";
import {
  DiffView,
  Empty,
  Failed,
  Loading,
  PageHeader,
  StatusBadge,
} from "./ui";
import { usePolling } from "./usePolling";

const DOCUMENTS: DocumentName[] = ["policy_wording", "claims_manual"];

const STATUS: Record<VersionStatus, { tone: Tone; label: string }> = {
  kept: { tone: "green", label: "Kept" },
  trying: { tone: "cerulean", label: "Being tried" },
  rolled_back: { tone: "raspberry", label: "Rolled back" },
};

async function loadConfiguration() {
  const [versions, models, ...contents] = await Promise.all([
    listVersions(),
    listModels(),
    ...DOCUMENTS.map(listSections),
  ]);
  return { versions, models, contents };
}

/** A model by its name where it's allowed, with its id, and its effort. */
function ModelAndEffort({
  version,
  models,
}: Readonly<{ version: Version; models: AllowedModel[] }>) {
  const name = models.find((model) => model.model === version.model)?.name;
  return (
    <>
      {name ?? version.model}, {effortLabels[version.reasoning_effort]}
      {name && <span className="model muted">{version.model}</span>}
    </>
  );
}

/** A version's held-out score, or a dash before a round has evaluated it. */
function heldOut(version: Version, show: (scores: Scores) => string) {
  return version.held_out ? show(version.held_out) : "—";
}

const MEASURES: [string, (scores: Scores) => string][] = [
  ["Held-out accuracy", (scores) => percent(scores.accuracy)],
  ["Held-out grade", (scores) => gradeOf(scores.grade)],
  ["Cost per claim", (scores) => cost(scores.cost_per_claim)],
  ["Time per claim", (scores) => duration(scores.seconds_per_claim)],
];

function approval(version: Version) {
  if (version.approved_by_name && version.approved_at) {
    return `${version.approved_by_name}, ${when(version.approved_at)}`;
  }
  return version.proposed_from === null ? "From the seed data" : "Not approved";
}

function Contents({
  document,
  sections,
}: Readonly<{ document: DocumentName; sections: SectionHeading[] }>) {
  return (
    <>
      <h3>{documentLabels[document]}</h3>
      <ol className="contents" aria-label={documentLabels[document]}>
        {sections.map((section) => (
          <li key={section.number} value={section.number}>
            {section.title}
            {section.topics.length > 0 && (
              <span className="muted">: {section.topics.join(", ")}</span>
            )}
          </li>
        ))}
      </ol>
    </>
  );
}

interface CurrentProps {
  version: Version;
  models: AllowedModel[];
  contents: SectionHeading[][];
}

function Current({ version, models, contents }: Readonly<CurrentProps>) {
  return (
    <section className="panel" aria-labelledby="current-heading">
      <h2 id="current-heading">
        The current version: version {version.version}
      </h2>
      <dl className="facts">
        <dt>Model</dt>
        <dd>
          <ModelAndEffort version={version} models={models} />
        </dd>
        <dt>Approved</dt>
        <dd>{approval(version)}</dd>
        {version.reason && (
          <>
            <dt>Why</dt>
            <dd>{version.reason}</dd>
          </>
        )}
      </dl>
      <h3>Its instructions</h3>
      <div className="document instructions">{version.instructions}</div>
      <details className="sections">
        <summary>The sections the claim agent can look up</summary>
        {DOCUMENTS.map((document, index) => (
          <Contents
            key={document}
            document={document}
            sections={contents[index] ?? []}
          />
        ))}
      </details>
    </section>
  );
}

interface VersionsProps {
  versions: Version[];
  models: AllowedModel[];
  shown: number;
  onShow: (version: number) => void;
}

function Versions({
  versions,
  models,
  shown,
  onShow,
}: Readonly<VersionsProps>) {
  return (
    <section className="panel" aria-labelledby="versions-heading">
      <h2 id="versions-heading">Every version</h2>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">Version</th>
              <th scope="col">Status</th>
              <th scope="col">Model</th>
              {MEASURES.map(([label]) => (
                <th key={label} scope="col" className="amount">
                  {label}
                </th>
              ))}
              <th scope="col">Why</th>
              <th scope="col">Approved</th>
              <th scope="col">
                <span className="visually-hidden">Changes</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {versions.map((version) => (
              <tr key={version.version}>
                <td className="nowrap">
                  {version.version}
                  {version.current && (
                    <StatusBadge tone="cerulean" label="Current" />
                  )}
                </td>
                <td>
                  <StatusBadge {...STATUS[version.status]} />
                </td>
                <td>
                  <ModelAndEffort version={version} models={models} />
                </td>
                {MEASURES.map(([label, show]) => (
                  <td key={label} className="amount">
                    {heldOut(version, show)}
                  </td>
                ))}
                <td className="reason">
                  {version.reason ?? "The first version"}
                </td>
                <td>{approval(version)}</td>
                <td>
                  <button
                    type="button"
                    className="quiet"
                    aria-pressed={version.version === shown}
                    onClick={() => {
                      onShow(version.version);
                    }}
                  >
                    Changes in version {version.version}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

function Changes({
  version,
  versions,
  models,
}: Readonly<{
  version: Version;
  versions: Version[];
  models: AllowedModel[];
}>) {
  const before = versions.find(
    (other) => other.version === version.proposed_from,
  );
  const heading = before
    ? `Version ${String(version.version)}'s changes from version ${String(before.version)}`
    : `Version ${String(version.version)}`;
  const gone = [before, version].find((each) => each?.instructions === null);
  const modelChanged =
    before &&
    (before.model !== version.model ||
      before.reasoning_effort !== version.reasoning_effort);
  return (
    <section className="panel" aria-labelledby="changes-heading">
      <h2 id="changes-heading">{heading}</h2>
      {!before && (
        <Empty>
          Version {version.version} is the first version, so there&apos;s
          nothing before it to compare with.
        </Empty>
      )}
      {modelChanged && (
        <p className="model-change">
          The model changes from{" "}
          <ModelAndEffort version={before} models={models} /> to{" "}
          <ModelAndEffort version={version} models={models} />.
        </p>
      )}
      {gone && (
        <Empty>
          Amazon Bedrock no longer has version {gone.version}&apos;s
          instructions, so there&apos;s nothing to compare.
        </Empty>
      )}
      {before && !gone && version.diff.length === 0 && (
        <Empty>
          The instructions are the same as version {before.version}&apos;s.
        </Empty>
      )}
      {version.diff.length > 0 && (
        <DiffView
          lines={version.diff}
          label={`The instructions' changes in version ${String(version.version)}`}
        />
      )}
    </section>
  );
}

export function Configuration() {
  const { data, failed } = usePolling(loadConfiguration);
  const [chosen, setChosen] = useState<number>();
  const current = data?.versions.find((version) => version.current);
  const shown =
    data?.versions.find((version) => version.version === chosen) ??
    data?.versions[0];

  return (
    <section className="page">
      <PageHeader
        title="Configuration"
        lede="What the claim agent works from: its instructions, model and reasoning effort, in versions. A round of improvement tries a new version, a handler can choose another model in Settings, and the current version is the newest one kept."
      />
      {failed && <Failed what="The configuration" />}
      {!data && !failed && <Loading what="the configuration" />}
      {data && current && (
        <Current
          version={current}
          models={data.models}
          contents={data.contents}
        />
      )}
      {data && shown && (
        <>
          <Versions
            versions={data.versions}
            models={data.models}
            shown={shown.version}
            onShow={setChosen}
          />
          <Changes
            version={shown}
            versions={data.versions}
            models={data.models}
          />
        </>
      )}
    </section>
  );
}
