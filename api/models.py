"""The shapes of the backend's requests and replies."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints


def from_item[M: BaseModel](model: type[M], item: dict[str, Any]) -> M:
    """A record from a DynamoDB item, which leaves out each field that's None."""
    missing = {
        name: None
        for name, field in model.model_fields.items()
        if field.is_required() and name not in item
    }
    return model.model_validate({**missing, **item})


Status = Literal[
    "waiting",
    "in_progress",
    "awaiting_sign_off",
    "sent_back",
    "decided",
    "left_for_handler",
]
Decision = Literal["approve", "decline", "refer"]
StepKind = Literal[
    "tool_call",
    "tool_result",
    "lookup",
    "memory_search",
    "memory_save",
    "message",
    "refusal",
    "send_back",
    "error",
]
DocumentName = Literal["policy_wording", "claims_manual"]
AgentName = Literal["improver"]
RunKind = Literal["dispatch", "evaluation"]
RunStatus = Literal["running", "finished", "stopped"]
ReasoningEffort = Literal["none", "minimal", "low", "medium", "default"]
VersionStatus = Literal["kept", "trying", "rolled_back"]
SettingName = Literal[
    "approval_limit",
    "objectives",
    "noise",
    "tolerance",
    "round_spending_limit",
    "round_concurrency",
    "judge",
]
EvalSet = Literal["evaluation", "held_out"]
Benefit = Literal[
    "trip_cancellation",
    "trip_interruption",
    "trip_delay",
    "baggage_delay",
    "baggage",
    "passport",
    "emergency_medical",
]
LineKind = Literal[
    "item", "electronics", "cash", "expense", "hotel", "meals_without_receipts"
]


class Item(BaseModel):
    description: str
    category: str
    amount: float


class Document(BaseModel):
    name: str
    type: str
    content: str


class ClaimSummary(BaseModel):
    claim_id: str
    customer_name: str
    claim_type: str
    submitted_on: str
    amount_claimed: float
    status: Status
    decision: Decision | None
    payout: float | None
    paid_amount: float | None
    failures: int
    held: bool


class CalculationStep(BaseModel):
    step: str
    amount: float


class Calculation(BaseModel):
    """How a payout was worked out, line by line."""

    lines: list[CalculationStep]
    payout: float


class SentBack(BaseModel):
    """A decision a handler sent back to the agent, with the note saying why."""

    decision: Decision
    payout: float
    reason: str
    section: str
    calculation: Calculation | None
    decided_by: str
    decided_at: str
    note: str
    sent_back_by: str
    sent_back_by_name: str
    sent_back_at: str


class Claim(BaseModel):
    claim_id: str
    policy_id: str
    customer_id: str
    customer_name: str
    claim_type: str
    submitted_on: str
    incident_date: str
    incident_location: str
    summary: str
    story: str
    items: list[Item]
    amount_claimed: float
    documents: list[Document]
    status: Status
    thread_id: str | None
    decision: Decision | None
    payout: float | None
    latest_calculation: Calculation | None = Field(exclude=True)
    calculation: Calculation | None
    section: str | None
    reason: str | None
    decided_by: str | None
    manual_version: str | None
    approval_limit: float | None
    payment_refused: str | None
    decided_at: str | None
    signed_off_by: str | None
    signed_off_by_name: str | None
    signed_off_at: str | None
    paid_amount: float | None
    paid_at: str | None
    failures: int
    sent_back: list[SentBack]
    held: bool
    copy_of: str | None
    evaluation_id: str | None


class Trip(BaseModel):
    destination: str
    departs_on: str
    returns_on: str
    trip_cost: float


class Policy(BaseModel):
    policy_id: str
    customer_id: str
    plan: str
    plan_name: str
    add_ons: list[str]
    purchased_on: str
    sold_through: str
    trip: Trip
    travelers: list[str]
    status: str


class PreviousClaim(BaseModel):
    claim_id: str
    filed_on: str
    incident_date: str
    claim_type: str
    summary: str
    outcome: str
    amount_paid: float


class Customer(BaseModel):
    customer_id: str
    name: str
    customer_since: str
    previous_claims: list[PreviousClaim]


class Handler(BaseModel):
    handler_id: str
    name: str
    role: str
    can_approve_over_limit: bool


class Text(BaseModel):
    text: str


class StartClaim(BaseModel):
    thread_id: str = Field(min_length=1)


class NewStep(BaseModel):
    thread_id: str = Field(min_length=1)
    kind: StepKind
    name: str
    content: str


class Step(NewStep):
    step_id: int
    claim_id: str
    created_at: str


class NewDecision(BaseModel):
    decision: Decision
    payout: float
    reason: str
    section: str
    decided_by: str


class Payment(BaseModel):
    amount: float


class Hold(BaseModel):
    reason: str = Field(min_length=1)


class SendBack(BaseModel):
    note: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)
    ]


class TakeClaim(BaseModel):
    resuming: bool


class NewFailure(BaseModel):
    thread_id: str = Field(min_length=1)
    error: str = Field(min_length=1)


class RunClaims(BaseModel):
    claim_ids: list[str]


class StartDispatch(BaseModel):
    concurrency: int = Field(ge=1, le=25)


class NewEvaluation(BaseModel):
    """A round's evaluation, the only run the agent creates."""

    run_id: str = Field(min_length=1)
    concurrency: int = Field(ge=1, le=25)
    version: int
    model: str = Field(min_length=1)
    reasoning_effort: ReasoningEffort
    eval_set: EvalSet
    tiny: bool
    round_id: str = Field(min_length=1)


class StartEvaluation(StartDispatch):
    eval_set: EvalSet
    tiny: bool


class StartedRun(BaseModel):
    run_id: str


class StartedRound(BaseModel):
    round_id: str


class Stop(BaseModel):
    reason: str = Field(min_length=1)


class NewModelCall(BaseModel):
    thread_id: str = Field(min_length=1)
    run_id: str | None
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost: float = Field(ge=0)


class ModelCall(NewModelCall):
    call_id: int
    claim_id: str
    created_at: str


class NewWorkTime(BaseModel):
    thread_id: str = Field(min_length=1)
    run_id: str | None
    started_at: str = Field(min_length=1)
    seconds: float = Field(ge=0)


class WorkTime(NewWorkTime):
    time_id: int
    claim_id: str


class SectionHeading(BaseModel):
    number: int
    title: str
    topics: list[str]


class Line(BaseModel):
    """One covered item or expense on a claim."""

    description: str
    amount: float
    quantity: int = Field(ge=1)
    kind: LineKind
    nights: int
    hours: float


class PayoutRequest(BaseModel):
    benefit: Benefit
    lines: list[Line]
    paid_by_others: float


class Payout(BaseModel):
    calculation: list[CalculationStep]
    payout: float
    needs_sign_off: bool


class HeldPayout(BaseModel):
    claim_id: str
    payout: float


class RunSummary(BaseModel):
    """What a run did, built from the records when it finished."""

    approved: int
    declined: int
    referred: int
    awaiting_sign_off: list[HeldPayout]
    left_for_handler: list[str]
    in_progress: list[str]


class RunClaim(BaseModel):
    """One of a run's claims: where it stands, and the cost and time of the run's
    work on it, with when that work first started."""

    claim_id: str
    status: Status
    decision: Decision | None
    payout: float | None
    paid_amount: float | None
    cost: float
    seconds: float
    started_at: str | None


class ModelChoice(BaseModel):
    """A model for the claim agent or the judge, at one of its reasoning efforts."""

    model: str
    reasoning_effort: ReasoningEffort


class Run(BaseModel):
    number: int
    run_id: str
    kind: RunKind
    status: RunStatus
    concurrency: int
    version: int
    round_id: str | None = None
    may_start: bool = True
    model: str
    reasoning_effort: ReasoningEffort
    eval_set: EvalSet | None
    tiny: bool | None
    started_at: str
    finished_at: str | None
    claims: list[RunClaim]
    cost: float
    seconds: float
    summary: RunSummary | None
    stopped_because: str | None = None
    # Cancelled by a handler, and still running until the agent lets go of its claims.
    cancelling: bool = False
    # What grades an evaluation. A dispatch has none.
    judge: ModelChoice | None = None


type Letter = Literal["F", "C", "B", "A"]


class Grade(BaseModel):
    """The judge's grade of the agent's reason against the handler's: the letter, its
    score from 0 for an F to 3 for an A, the two checks as 1 for yes or 0 for no, and
    the call's cost in dollars."""

    score: float
    letter: Letter
    same_grounds: float
    same_section: float
    cost: float


class Measures(BaseModel):
    """The lab's measures of an evaluation, against the handlers' decisions, and
    the average grade of the claims the judge graded, if any."""

    decision_accuracy: float
    accuracy: float
    cost_of_mistakes: float
    straight_through: float
    cost_per_claim: float
    seconds_per_claim: float
    run_seconds: float | None
    grade: float | None


class Evaluation(BaseModel):
    number: int
    run_id: str
    status: RunStatus
    eval_set: EvalSet
    tiny: bool
    concurrency: int
    version: int
    round_id: str | None
    model: str
    reasoning_effort: ReasoningEffort
    started_at: str
    finished_at: str | None
    claim_count: int
    # The claims it finished without deciding, which aren't scored.
    not_completed: int
    cost: float
    judge: ModelChoice
    judge_cost: float
    seconds: float
    measures: Measures
    stopped_because: str | None


class ScoredClaim(BaseModel):
    """One of an evaluation's copies beside the handler's decision on its claim."""

    claim_id: str
    copy_of: str
    status: Status
    handler_decision: Decision
    handler_payout: float
    decision: Decision | None
    payout: float | None
    reason: str | None
    right: bool
    mistake_cost: float
    cost: float
    seconds: float
    grade: Grade | None


class ScoredEvaluation(Evaluation):
    claims: list[ScoredClaim]


class Objectives(BaseModel):
    """The floors a version must reach on the held-out set."""

    accuracy: float = Field(ge=0, le=1)
    grade: float = Field(ge=0, le=3)


class Margins(BaseModel):
    """How far each score may move: accuracy and the grade as a difference, cost and
    time per claim as a fraction of the old value."""

    accuracy: float = Field(ge=0)
    grade: float = Field(ge=0)
    cost_per_claim: float = Field(ge=0)
    seconds_per_claim: float = Field(ge=0)


class SettingValues(BaseModel):
    approval_limit: float = Field(gt=0)
    objectives: Objectives
    noise: Margins
    tolerance: Margins
    round_spending_limit: float = Field(ge=0)
    round_concurrency: int = Field(ge=1, le=25)


class Change(BaseModel):
    changed_by: str | None
    changed_by_name: str | None
    changed_at: str


class Settings(SettingValues):
    """The settings, each with who last changed it and when. The judge is chosen on its
    own, and has no change until a handler chooses one."""

    judge: ModelChoice
    changes: dict[SettingName, Change]


class AllowedModel(BaseModel):
    """A model the claim agent or the judge may use, with its prices in dollars per
    million input and output tokens."""

    model: str
    name: str
    reasoning_efforts: list[ReasoningEffort]
    input_price: float
    output_price: float


class Configuration(BaseModel):
    """What the claim agent works from: its instructions, model and effort."""

    version: int
    instructions: str
    model: str
    reasoning_effort: ReasoningEffort


type DiffKind = Literal["hunk", "context", "added", "removed"]


class DiffLine(BaseModel):
    kind: DiffKind
    text: str


class Version(ModelChoice):
    """A version with its record. Its instructions are None once Bedrock no longer has
    them, and its diff is empty once it has either text no longer."""

    version: int
    instructions: str | None
    status: VersionStatus
    current: bool
    proposed_from: int | None
    reason: str | None
    round_id: str | None
    approved_by: str | None
    approved_by_name: str | None
    approved_at: str | None
    created_at: str
    diff: list[DiffLine]


RoundStatus = Literal["working", "waiting", "finished", "stopped"]
ProposalTool = Literal["propose_change", "propose_recipe"]


class Scores(BaseModel):
    """A version's averages over the finished whole-set evaluations rounds ran on
    it, on one set."""

    runs: int
    accuracy: float
    grade: float | None
    cost_per_claim: float
    seconds_per_claim: float
    decision_accuracy: float
    cost_of_mistakes: float
    straight_through: float


class ScoredVersion(Version):
    """A version with its held-out scores, for the dashboard; the claim agent's
    operations never give these."""

    held_out: Scores | None


class NewProposal(BaseModel):
    tool: ProposalTool
    args: dict[str, Any]


class Proposal(NewProposal):
    """A proposal without its text, which is the draft of its prompt in Bedrock."""

    proposal_id: str
    prompt_digest: str | None = None


class RoundDecision(Proposal):
    """A handler's review of a proposal."""

    decision: Literal["approve", "reject"]
    reason: str | None
    handler_id: str
    handler_name: str
    decided_at: str


class Rejection(BaseModel):
    reason: str = Field(min_length=1)


class NewVersion(BaseModel):
    instructions: str = Field(min_length=1)
    model: str
    reasoning_effort: ReasoningEffort
    reason: str = Field(min_length=1)


class NewRecipe(BaseModel):
    recipe: str = Field(min_length=1)
    reason: str = Field(min_length=1)


class ImproverCall(BaseModel):
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    cost: float = Field(ge=0)


class EvaluationCheck(BaseModel):
    allowed: bool
    estimate: float
    left: float
    message: str


class Round(BaseModel):
    """A round of improvement, with where it has got to, worked out from its
    records and its runs."""

    number: int
    round_id: str
    status: RoundStatus
    stage: str
    recipe_version: int
    settings: SettingValues
    models: list[AllowedModel]
    version_before: int
    version_tried: int | None
    reason: str | None
    scores_before: Scores | None
    scores_after: Scores | None
    verdict: Literal["kept", "rolled_back"] | None
    why: str | None
    proposal: Proposal | None
    proposal_diff: list[DiffLine]
    draft_changed: bool
    decisions: list[RoundDecision]
    started_by: str | None
    started_by_name: str | None
    started_at: str
    stopped_by: str | None
    stopped_because: str | None
    finished_at: str | None
    cost: float
    left: float


class Recipe(BaseModel):
    version: int
    recipe: str | None
    reason: str | None
    round_id: str | None
    approved_by: str | None
    approved_by_name: str | None
    approved_at: str | None
    created_at: str
    diff: list[DiffLine]


class Instructions(BaseModel):
    agent: Literal["improver"]
    instructions: str


# The Copilot's conversations

CardKind = Literal["claims", "customers", "context", "work", "memory", "action"]
StepState = Literal["working", "done", "refused", "failed"]
TurnStatus = Literal["working", "waiting", "done", "failed"]
Answer = Literal["sign_off", "cancel"]
type Message = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)
]


class NewMessage(BaseModel):
    message: Message


class ConfirmationAnswer(BaseModel):
    answer: Answer


class StartedTurn(BaseModel):
    conversation_id: str
    turn_id: str


class Confirmation(BaseModel):
    """What the confirmation card shows, read from the claim's records."""

    claim_id: str
    customer_name: str
    amount: float
    reason: str


class NewCopilotStep(BaseModel):
    turn_id: str = Field(min_length=1)
    kind: CardKind
    name: str = Field(min_length=1)
    main_input: str
    inputs: dict[str, Any]


class FinishedCopilotStep(BaseModel):
    state: Literal["done", "refused", "failed"]
    output: str
    sources: list[dict[str, Any]]
    reason: str | None


class CopilotStep(BaseModel):
    """A step of a turn as the sidebar shows it. A step still working when its turn no
    longer is shows as stopped."""

    step_id: int
    turn_id: str
    kind: CardKind
    name: str
    main_input: str
    inputs: dict[str, Any]
    state: Literal[StepState, "stopped"]
    output: str | None
    sources: list[dict[str, Any]]
    reason: str | None
    started_at: str
    seconds: float | None


class Pause(BaseModel):
    claim_id: str = Field(min_length=1)


class TurnEnd(BaseModel):
    answer: str = Field(min_length=1)
    model_calls: int = Field(ge=0)
    cost: float = Field(ge=0)


class TurnFailure(BaseModel):
    error: str = Field(min_length=1)


class Turn(BaseModel):
    """A turn as the sidebar shows it: a turn working for too long shows as stopped."""

    turn_id: str
    number: int
    message: str
    status: Literal[TurnStatus, "stopped"]
    card: Confirmation | None
    answer_given: Answer | None
    answer: str | None
    model_calls: int | None
    cost: float | None
    seconds: float
    error: str | None
    started_at: str
    paused_at: str | None
    answered_at: str | None
    ended_at: str | None
    steps: list[CopilotStep]


class ConversationSummary(BaseModel):
    conversation_id: str
    title: str
    created_at: str
    updated_at: str


class Conversation(ConversationSummary):
    handler_id: str
    turns: list[Turn]


class CustomerProfile(Customer):
    """A customer with their policies and their claims in the queue, without contact
    details."""

    policies: list[Policy]
    claims: list[ClaimSummary]


class EvaluationsReset(BaseModel):
    """What a reset of the evaluations did: how many it deleted."""

    deleted: int


class Reset(BaseModel):
    """The records as a reset left them: how many claims wait in the queue."""

    claims: int


class PayoutsOverLimit(BaseModel):
    """The claims in the queue paid more than the approval limit their decision was
    made under, and how many of those a handler signed off."""

    paid_over_limit: int
    signed_off: int
    claim_ids: list[str]


class DataTable(BaseModel):
    """One of our tables in DynamoDB, by its name here and there, with its key
    fields."""

    name: str
    table_name: str
    keys: list[str]


class DataPage(BaseModel):
    """A page of a table's items as they're stored, with the marker for the next page,
    or None after the last."""

    table: DataTable
    items: list[dict[str, Any]]
    next: str | None
