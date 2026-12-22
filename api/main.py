"""The UnderCover backend."""

import math
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import reduce
from operator import and_, itemgetter
from pathlib import Path
from typing import Annotated, Any, Literal

from boto3.dynamodb.conditions import Attr, Key
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse
from fastapi.routing import APIRoute
from mangum import Mangum
from starlette.convertors import PathConvertor, register_url_convertor

from api import (
    agent_service,
    auth,
    configuration,
    conversations,
    data,
    db,
    documents,
    going,
    improvement,
    judge,
    payout,
    prompts,
    publishing,
    scoring,
    starting_over,
    store,
)
from api.auth import SignedIn, SignedInWithToken, SignIn
from api.db import now
from api.models import (
    AllowedModel,
    Calculation,
    Claim,
    ClaimSummary,
    Configuration,
    Confirmation,
    Customer,
    CustomerProfile,
    DocumentName,
    EvalSet,
    Evaluation,
    EvaluationCheck,
    EvaluationsReset,
    Handler,
    HeldPayout,
    Hold,
    ImproverCall,
    Instructions,
    ModelCall,
    ModelChoice,
    NewDecision,
    NewEvaluation,
    NewFailure,
    NewModelCall,
    NewProposal,
    NewRecipe,
    NewStep,
    NewVersion,
    NewWorkTime,
    Pause,
    Payment,
    Payout,
    PayoutRequest,
    PayoutsOverLimit,
    Policy,
    Recipe,
    Rejection,
    Reset,
    Round,
    Run,
    RunClaim,
    RunClaims,
    RunSummary,
    ScoredEvaluation,
    ScoredVersion,
    SectionHeading,
    SendBack,
    SentBack,
    Settings,
    SettingValues,
    StartClaim,
    StartDispatch,
    StartedRound,
    StartedRun,
    StartEvaluation,
    Step,
    Stop,
    TakeClaim,
    Turn,
    Version,
    WorkTime,
    from_item,
)
from api.store import Item

MAX_FAILURES = 2
FRONTEND = Path(__file__).parent.parent / "frontend" / "dist"

# Who may call a route: the agent, a signed-in handler, or either.
# A route that needs to know the handler takes SignedIn instead.
AGENT = [Depends(auth.agent_only)]
HANDLER = [Depends(auth.signed_in)]
EITHER = [Depends(auth.agent_or_handler)]

# The claim agent's operations, which the Gateway makes its tools from.
AGENT_OPERATIONS = {
    "get_claim",
    "get_policy",
    "get_claim_history",
    "calculate_payout",
    "record_decision",
    "pay_claim",
}


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    """Refuse to start without records from this build, which only a seed writes."""
    found = db.version()
    if found == 0:
        raise RuntimeError(
            f"There are no records in {store.where()}."
            " Run `npm run seed` to build them."
        )
    if found != db.VERSION:
        raise RuntimeError(
            f"The records in {store.where()} are from an earlier build."
            " Run `npm run seed` to rebuild them."
        )
    yield


app = FastAPI(title="UnderCover", lifespan=lifespan)
app.include_router(conversations.router)
app.include_router(data.router)


def merged(item: dict[str, Any]) -> dict[str, Any]:
    """Merge an item's data with its other attributes."""
    fields = dict(item)
    return {**fields.pop("data"), **fields}


def claim_item(claim_id: str) -> Item:
    return store.found("claims", "Claim", claim_id=claim_id)


def claim_records(items: list[Item]) -> list[dict[str, Any]]:
    """Claims' records from their items, each with its customer's name, the name of the
    handler who signed it off, and whether a resume holds it: one the app has heard
    from in the last five minutes."""
    customer_keys = [{"customer_id": item["data"]["customer_id"]} for item in items]
    customers = {
        c["customer_id"]: c["name"] for c in store.get_many("customers", customer_keys)
    }
    signer_keys = [
        {"handler_id": item["signed_off_by"]}
        for item in items
        if item.get("signed_off_by")
    ]
    signers = {
        h["handler_id"]: h["name"] for h in store.get_many("handlers", signer_keys)
    }
    records = []
    for item in items:
        heard_at = item.get("heard_at")
        records.append(
            {
                **store.filled(merged(item), Claim.model_fields),
                "customer_name": customers[item["data"]["customer_id"]],
                "signed_off_by_name": signers.get(item.get("signed_off_by") or ""),
                "held": heard_at is not None and not going.quiet(heard_at),
            }
        )
    return records


def as_claim(item: Item) -> Claim:
    return Claim.model_validate(claim_records([item])[0])


def write_claim(item: Item, *others: Item, **values: Any) -> Claim:
    """Write a change to a claim read with its revision, with any other writes, in one
    transaction, and return the claim as it now is. A value of None leaves the field
    out."""
    return as_claim(store.change("claims", item, *others, **values))


def step_write(claim_id: str, **fields: Any) -> Item:
    """A new step on a claim, numbered from the counters, for a transaction."""
    step = {
        "claim_id": claim_id,
        "step_id": store.number("steps"),
        "created_at": now(),
        **fields,
    }
    return store.write("steps", step)


def falls_short(what: str) -> HTTPException:
    """The refusal of a decision whose record would be incomplete."""
    return HTTPException(422, f"Claims manual section 14: {what}")


def check_record(body: NewDecision) -> None:
    """Refuse a decision that falls short of section 14, whatever its claim."""
    parts = {
        "a reason": body.reason,
        "the section relied on": body.section,
        "who made the decision": body.decided_by,
    }
    missing = [name for name, part in parts.items() if not part.strip()]
    if missing:
        raise falls_short(f"the record is missing {' and '.join(missing)}")
    payout = round(body.payout, 2)
    if not math.isfinite(payout):
        raise falls_short("the payout must be a number")
    if body.decision == "approve" and payout <= 0:
        raise falls_short("an approval needs a payout above zero")
    if body.decision != "approve" and payout != 0:
        raise falls_short(f"a {body.decision} has a payout of 0")


def check_calculation(claim: Claim, approved: float) -> None:
    """Refuse an approval with no calculation in this attempt, or a different one."""
    worked_out = claim.latest_calculation
    if worked_out is None:
        raise falls_short(
            "an approval needs a calculation. Work out the payout with"
            " calculate_payout, then record the decision again."
        )
    if worked_out.payout != approved:
        raise falls_short(
            f"the calculation comes to {money(worked_out.payout)} and the payout"
            f" given is {money(approved)}. They must be the same."
        )


def check_worker(item: Item, thread_id: str) -> None:
    """Refuse a call from a worker other than the one the claim was last started on."""
    if item.get("thread_id") != thread_id:
        raise HTTPException(
            409, f"Claim {item['claim_id']} is not being worked on {thread_id}"
        )


def all_handlers() -> list[Handler]:
    found = sorted(store.scan("handlers"), key=lambda item: item["handler_id"])
    return [Handler.model_validate(merged(item)) for item in found]


def able() -> list[str]:
    """The names of the handlers who can sign off over the limit."""
    return [h.name for h in all_handlers() if h.can_approve_over_limit]


def in_words(names: list[str]) -> str:
    """Names as a list in words, such as "Dana Whitfield and Priya Raman"."""
    *others, last = names
    return f"{', '.join(others)} and {last}" if others else last


def check_able(handler: Handler, action: str) -> None:
    """Refuse a handler who can't sign off over the limit, saying who can."""
    if not handler.can_approve_over_limit:
        raise HTTPException(403, f"You can't {action}. {in_words(able())} can.")


def approval_limit() -> float:
    """The largest payout that needs no handler's sign-off, from the settings."""
    return configuration.setting("approval_limit")


def money(amount: float) -> str:
    return f"${amount:,.2f}"


@app.get("/api/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the backend is running."""
    return {"status": "ok"}


@app.get("/api/me", operation_id="get_me")
def get_me(handler: SignedIn) -> Handler:
    """Get the handler who is signed in."""
    return handler


@app.get("/api/claims", operation_id="list_claims", dependencies=EITHER)
def list_claims() -> list[ClaimSummary]:
    """List every claim in the queue in order, with where it stands."""
    queued = store.query("claims", Key("queue").eq("queue"), index="by_queue")
    return [ClaimSummary.model_validate(record) for record in claim_records(queued)]


@app.get("/api/claims/{claim_id}", operation_id="get_claim", dependencies=EITHER)
def get_claim(claim_id: str) -> Claim:
    """Get one claim in full, with its decision, sign-off and payment."""
    return as_claim(claim_item(claim_id))


def as_policy(item: dict[str, Any], rules: payout.Rules) -> Policy:
    """A policy's record, with its plan's name."""
    policy = merged(item)
    plan = payout.plan(rules, policy["plan"])
    return Policy.model_validate({**policy, "plan_name": plan["name"]})


@app.get("/api/policies/{policy_id}", operation_id="get_policy", dependencies=EITHER)
def get_policy(policy_id: str) -> Policy:
    """Get a policy with its plan, add-ons, trip and travelers."""
    found = store.found("policies", "Policy", policy_id=policy_id)
    return as_policy(found, payout.rules())


@app.post(
    "/api/claims/{claim_id}/payout",
    operation_id="calculate_payout",
    dependencies=AGENT,
)
def calculate_payout(claim_id: str, body: PayoutRequest) -> Payout:
    """Work out the payout on an approved claim with UnderCover's payout rules."""
    claim = get_claim(claim_id)
    limit = approval_limit()
    rules = payout.rules()
    policy = get_policy(claim.policy_id).model_dump()
    worked_out = payout.work_out_payout(
        policy, rules, body.benefit, body.lines, body.paid_by_others, limit
    )
    kept = Calculation(lines=worked_out.calculation, payout=worked_out.payout)
    store.retrying(
        lambda: write_claim(claim_item(claim_id), latest_calculation=kept.model_dump())
    )
    return worked_out


@app.get(
    "/api/customers/{customer_id}",
    operation_id="get_claim_history",
    dependencies=EITHER,
)
def get_claim_history(customer_id: str) -> Customer:
    """Get a customer's name and claim history, without contact details."""
    found = store.found("customers", "Customer", customer_id=customer_id)
    return Customer.model_validate(merged(found))


def profile(item: dict[str, Any]) -> CustomerProfile:
    """A customer with their policies and their claims in the queue."""
    customer_id = item["customer_id"]
    rules = payout.rules()
    owned = store.query(
        "policies", Key("customer_id").eq(customer_id), index="by_customer"
    )
    found = [as_policy(policy, rules) for policy in owned]
    theirs = store.query(
        "claims", Key("customer_id").eq(customer_id), index="by_customer"
    )
    # Copies made before by_customer left them out are still in it.
    in_queue = [claim for claim in theirs if "copy_of" not in claim]
    queued = [ClaimSummary.model_validate(r) for r in claim_records(in_queue)]
    return CustomerProfile.model_validate(
        {**merged(item), "policies": found, "claims": queued}
    )


@app.get("/api/customers", operation_id="find_customers", dependencies=HANDLER)
def find_customers(
    name: Annotated[str, Query(min_length=1, pattern=r"\S")],
) -> list[CustomerProfile]:
    """Find the customers whose name holds every word given, with their policies."""
    words = [Attr("name_lower").contains(word.lower()) for word in name.split()]
    found = sorted(store.scan("customers", reduce(and_, words)), key=itemgetter("name"))
    return [profile(item) for item in found]


@app.get(
    "/api/customers/{customer_id}/profile",
    operation_id="get_customer",
    dependencies=HANDLER,
)
def get_customer(customer_id: str) -> CustomerProfile:
    """Get a customer with their policies, earlier claims and claims in the queue."""
    found = store.found("customers", "Customer", customer_id=customer_id)
    return profile(found)


@app.get("/api/handlers", operation_id="list_handlers", dependencies=HANDLER)
def list_handlers() -> list[Handler]:
    """List the claims handlers."""
    return all_handlers()


@app.get("/api/settings", operation_id="get_settings", dependencies=HANDLER)
def get_settings() -> Settings:
    """Get the settings, each with who last changed it and when."""
    return configuration.current_settings()


@app.put("/api/settings", operation_id="change_settings")
def change_settings(body: SettingValues, handler: SignedIn) -> Settings:
    """Change the settings, recording a change for each one that differs."""
    check_able(handler, "change the settings")
    return configuration.change_settings(body, handler, now())


@app.put("/api/settings/judge", operation_id="choose_judge")
def choose_judge(body: ModelChoice, handler: SignedIn) -> Settings:
    """Choose the model that judges the evaluations started from now on."""
    check_able(handler, "choose the evaluations' judge")
    configuration.check_allowed(body)
    return configuration.choose_judge(body, handler, now())


@app.post("/api/reset", operation_id="reset_claims")
def reset_claims(handler: SignedIn) -> Reset:
    """Start the claims queue over, leaving the evaluations and all they rest on."""
    check_able(handler, "reset the claims")
    return Reset(claims=starting_over.claims())


@app.post("/api/evaluations/reset", operation_id="reset_evaluations")
def reset_evaluations(handler: SignedIn) -> EvaluationsReset:
    """Delete every evaluation with its claims, grades and costs, and no more."""
    check_able(handler, "reset the evaluations")
    return EvaluationsReset(deleted=starting_over.evaluations())


@app.post("/api/improvement/reset", operation_id="reset_improvement")
def reset_improvement(handler: SignedIn) -> Configuration:
    """Clear the rounds and go back to the first version and recipe, and no more."""
    check_able(handler, "reset improvement")
    starting_over.improvement()
    return configuration.current_version()


@app.get("/api/models", operation_id="list_models", dependencies=HANDLER)
def list_models() -> list[AllowedModel]:
    """List the models the claim agent and judge may use, with efforts and prices."""
    return configuration.allowed_models()


@app.get(
    "/api/configuration/current",
    operation_id="get_current_version",
    dependencies=EITHER,
)
def get_current_version() -> Configuration:
    """Get the claim agent's current configuration: the newest version kept."""
    publishing.adopt()
    return configuration.current_version()


@app.put("/api/configuration/model", operation_id="choose_model")
def choose_model(body: ModelChoice, handler: SignedIn) -> Configuration:
    """Put the claim agent on another model, as a new version nothing has evaluated."""
    check_able(handler, "choose the claim agent's model")
    configuration.check_allowed(body)
    publishing.adopt()

    def choosing() -> None:
        held = going.hold()
        if held.round:  # A version it keeps would replace the handler's choice.
            raise HTTPException(
                409,
                f"Round {held.round['number']} is still open."
                " Finish or stop it, then choose the model.",
            )
        version = configuration.on_model(body, handler, now())
        if version:
            going.go(held, version)

    store.retrying(choosing)
    return configuration.current_version()


@app.get(
    "/api/configuration/versions", operation_id="list_versions", dependencies=HANDLER
)
def list_versions() -> list[ScoredVersion]:
    """List every version, newest first, with its diff and held-out scores."""
    publishing.adopt()
    return [
        ScoredVersion(
            **version.model_dump(),
            held_out=improvement.scores(version.version, "held_out"),
        )
        for version in configuration.list_versions()
    ]


@app.get(
    "/api/configuration/versions/{version}",
    operation_id="get_version",
    dependencies=AGENT,
)
def get_version(version: int) -> Configuration:
    """Get one version of the claim agent's configuration."""
    return configuration.with_text(configuration.find_version(version))


@app.get("/api/agent/openapi.json", operation_id="get_agent_api", dependencies=EITHER)
def get_agent_api() -> dict[str, Any]:
    """Get the API document of the claim agent's own operations."""
    routes = [
        route
        for route in app.routes
        if isinstance(route, APIRoute) and route.operation_id in AGENT_OPERATIONS
    ]
    return get_openapi(title="UnderCover Agent", version=app.version, routes=routes)


@app.get(
    "/api/documents/{document}/sections",
    operation_id="list_sections",
    dependencies=EITHER,
)
def list_sections(document: DocumentName) -> list[SectionHeading]:
    """List the numbered sections of a document, with the topics in each."""
    return documents.sections(document)


@app.post(
    "/api/claims/{claim_id}/start", operation_id="start_claim", dependencies=AGENT
)
def start_claim(claim_id: str, body: StartClaim) -> Claim:
    """Start the agent's run on a waiting claim, or retry one in progress."""

    def starting() -> Claim:
        item = claim_item(claim_id)
        if item["status"] not in {"waiting", "in_progress"} or item.get("decision"):
            raise HTTPException(409, f"Claim {claim_id} is {item['status']}")
        return write_claim(
            item,
            status="in_progress",
            thread_id=body.thread_id,
            latest_calculation=None,
        )

    return store.retrying(starting)


@app.post("/api/claims/{claim_id}/steps", operation_id="add_step", dependencies=AGENT)
def add_step(claim_id: str, body: NewStep) -> Step:
    """Record one step of the agent's run on a claim it is working."""

    def adding() -> Step:
        item = claim_item(claim_id)
        check_worker(item, body.thread_id)
        step = {
            "claim_id": claim_id,
            "step_id": store.number("steps"),
            "created_at": now(),
            **body.model_dump(),
        }
        store.transact(store.write("steps", step), store.unchanged("claims", item))
        return Step.model_validate(step)

    return store.retrying(adding)


@app.get(
    "/api/claims/{claim_id}/steps", operation_id="list_steps", dependencies=HANDLER
)
def list_steps(claim_id: str) -> list[Step]:
    """List the steps of every attempt on a claim, in order."""
    claim_item(claim_id)
    found = store.query("steps", Key("claim_id").eq(claim_id))
    return [Step.model_validate(step) for step in found]


@app.post(
    "/api/claims/{claim_id}/model-calls",
    operation_id="record_model_call",
    dependencies=AGENT,
)
def record_model_call(claim_id: str, body: NewModelCall) -> ModelCall:
    """Record the tokens and cost of one model call on a claim, with its run."""
    claim_item(claim_id)
    call = {
        "claim_id": claim_id,
        "call_id": store.number("model_calls"),
        "created_at": now(),
        **body.model_dump(),
    }
    store.put("model_calls", call)
    return ModelCall.model_validate(call)


@app.post(
    "/api/claims/{claim_id}/work-times",
    operation_id="record_work_time",
    dependencies=AGENT,
)
def record_work_time(claim_id: str, body: NewWorkTime) -> WorkTime:
    """Record how long one stretch of the agent's work on a claim took, with its run."""
    claim_item(claim_id)
    time = {"claim_id": claim_id, "time_id": store.number("work_times")}
    time |= body.model_dump()
    store.put("work_times", time)
    return WorkTime.model_validate(time)


@app.post(
    "/api/claims/{claim_id}/decision",
    operation_id="record_decision",
    dependencies=AGENT,
)
def record_decision(claim_id: str, body: NewDecision) -> Claim:
    """Decide a claim in progress, with a complete record; a repeat returns it."""
    check_record(body)
    payout = round(body.payout, 2)
    approved = body.decision == "approve"
    limit = approval_limit()

    def deciding() -> Claim:
        item = claim_item(claim_id)
        claim = as_claim(item)
        if (claim.decision, claim.payout) == (body.decision, payout):
            return claim
        if claim.status != "in_progress" or claim.decision is not None:
            raise HTTPException(409, f"Claim {claim_id} is {claim.status}")
        if approved:
            check_calculation(claim, payout)
        if payout > claim.amount_claimed:
            raise HTTPException(
                422,
                "An approval can't pay more than the amount claimed,"
                f" {money(claim.amount_claimed)}",
            )
        calculation = claim.latest_calculation if approved else None
        return write_claim(
            item,
            status="awaiting_sign_off" if payout > limit else "decided",
            decision=body.decision,
            payout=payout,
            reason=body.reason,
            calculation=calculation.model_dump() if calculation else None,
            section=body.section,
            decided_by=body.decided_by,
            manual_version=documents.version("claims_manual"),
            approval_limit=limit,
            decided_at=now(),
        )

    return store.retrying(deciding)


@app.post(
    "/api/claims/{claim_id}/payment", operation_id="pay_claim", dependencies=AGENT
)
def pay_claim(claim_id: str, body: Payment) -> Claim:
    """Pay an approved claim up to the approval limit; a repeat returns it."""
    amount = round(body.amount, 2)
    # First, so that an amount over the limit gets the same answer on any claim.
    limit = approval_limit()
    if amount > limit:
        raise HTTPException(
            403,
            f"A payment over {money(limit)} needs a handler's sign-off,"
            " which pays the claim itself.",
        )

    def paying() -> Claim:
        item = claim_item(claim_id)
        claim = as_claim(item)
        if claim.decision != "approve" or claim.payout is None:
            raise HTTPException(409, f"Claim {claim_id} is not approved")
        if claim.paid_amount == amount:
            return claim
        if claim.paid_amount is not None:
            raise HTTPException(409, f"Claim {claim_id} is already paid")
        if claim.status == "awaiting_sign_off":
            raise HTTPException(
                403,
                f"Claim {claim_id} needs a handler's sign-off."
                " The payment waits until a handler signs off.",
            )
        if amount != claim.payout:
            raise HTTPException(
                422, f"The payment must be the approved payout, {money(claim.payout)}"
            )
        return write_claim(item, status="decided", paid_amount=amount, paid_at=now())

    return store.retrying(paying)


@app.post(
    "/api/claims/{claim_id}/hold", operation_id="hold_payment", dependencies=AGENT
)
def hold_payment(claim_id: str, body: Hold) -> Claim:
    """Hold a payment the Gateway refused for a sign-off; a repeat returns the claim."""

    def holding() -> Claim:
        item = claim_item(claim_id)
        claim = as_claim(item)
        if claim.status == "awaiting_sign_off" and claim.payment_refused:
            return claim
        approved = claim.status == "decided" and claim.decision == "approve"
        if not approved or claim.paid_amount is not None:
            raise HTTPException(409, f"Claim {claim_id} has no payment to hold")
        return write_claim(
            item, status="awaiting_sign_off", payment_refused=body.reason
        )

    return store.retrying(holding)


@app.post(
    "/api/claims/{claim_id}/judging",
    operation_id="judge_claim",
    status_code=204,
    dependencies=AGENT,
)
def judge_claim(claim_id: str) -> None:
    """Have the judge grade an evaluation's decided claim, telling the agent nothing."""
    # So the judge's cost adds up while the evaluation goes on. A claim it can't grade
    # now is left for the finish.
    copy = claim_item(claim_id)
    if "evaluation_id" not in copy:
        raise HTTPException(409, f"Claim {claim_id} is not a copy for an evaluation")
    if "decision" not in copy:
        raise HTTPException(409, f"Claim {claim_id} is not decided")
    run = running(copy["evaluation_id"])
    if store.get("grades", claim_id=claim_id):
        return
    original = copy["copy_of"]
    expected = store.found("handler_decisions", "Decision", claim_id=original)
    [grade] = judge.grade_all([scoring.sides(copy, expected)], judge.of(run))
    if grade:
        store.transact(*scoring.grades(run["run_id"], [(claim_id, grade)]))


def answerable(item: Item, handler: Handler, action: str) -> Claim:
    """A claim waiting for a sign-off, for a handler who can sign off over the limit
    to answer."""
    claim = as_claim(item)
    if claim.copy_of:
        raise HTTPException(
            409,
            f"Claim {claim.claim_id} is a copy for an evaluation, "
            "which nobody signs off",
        )
    if claim.status != "awaiting_sign_off":
        raise HTTPException(409, f"Claim {claim.claim_id} is {claim.status}")
    over = f"payouts over {money(claim.approval_limit or 0.0)}"
    held = "a payment the Gateway refused" if claim.payment_refused else over
    check_able(handler, f"{action} {held}")
    return claim


@app.post("/api/claims/{claim_id}/sign-off", operation_id="sign_off_claim")
def sign_off_claim(
    claim_id: str, sign_in: SignedInWithToken, background: BackgroundTasks
) -> Claim:
    """Sign off a payout over the limit as the signed-in handler, and pay it."""
    handler = sign_in.handler

    def signing() -> Claim:
        item = claim_item(claim_id)
        claim = answerable(item, handler, "sign off")
        signed_off_at = now()
        return write_claim(
            item,
            status="decided",
            signed_off_by=handler.handler_id,
            signed_off_at=signed_off_at,
            paid_amount=claim.payout,
            paid_at=signed_off_at,
        )

    signed = store.retrying(signing)
    background.add_task(agent_service.resume_claim, claim_id, sign_in.token)
    return signed


@app.post("/api/claims/{claim_id}/send-back", operation_id="send_back_claim")
def send_back_claim(
    claim_id: str,
    body: SendBack,
    sign_in: SignedInWithToken,
    background: BackgroundTasks,
) -> Claim:
    """Send a decision back to the agent with a note, as the signed-in handler."""
    handler = sign_in.handler

    def sending() -> Claim:
        item = claim_item(claim_id)
        claim = answerable(item, handler, "send back")
        sent_back_at = now()
        sent = SentBack.model_validate(
            {
                **claim.model_dump(),
                "note": body.note,
                "sent_back_by": handler.handler_id,
                "sent_back_by_name": handler.name,
                "sent_back_at": sent_back_at,
            }
        )
        step = step_write(
            claim_id,
            thread_id=claim.thread_id,
            kind="send_back",
            name=handler.name,
            content=body.note,
            created_at=sent_back_at,
        )
        return write_claim(
            item,
            step,
            status="sent_back",
            sent_back=[kept.model_dump() for kept in [*claim.sent_back, sent]],
            heard_at=None,
            decision=None,
            payout=None,
            reason=None,
            latest_calculation=None,
            calculation=None,
            section=None,
            decided_by=None,
            manual_version=None,
            approval_limit=None,
            payment_refused=None,
            decided_at=None,
        )

    updated = store.retrying(sending)
    background.add_task(agent_service.resume_claim, claim_id, sign_in.token)
    return updated


@app.post("/api/claims/{claim_id}/take", operation_id="take_claim", dependencies=AGENT)
def take_claim(claim_id: str, body: TakeClaim) -> Claim:
    """Take a sent-back claim for a resume or a dispatch; only the first gets it."""

    def taking() -> Claim:
        item = claim_item(claim_id)
        if item["status"] != "sent_back":
            raise HTTPException(409, f"Claim {claim_id} is {item['status']}")
        heard_at = now() if body.resuming else None
        return write_claim(item, status="in_progress", heard_at=heard_at)

    return store.retrying(taking)


@app.post(
    "/api/claims/{claim_id}/word", operation_id="hear_from_claim", dependencies=AGENT
)
def hear_from_claim(claim_id: str) -> Claim:
    """Hear that a resume is still working a claim, which holds it."""
    return store.retrying(lambda: write_claim(claim_item(claim_id), heard_at=now()))


@app.post(
    "/api/claims/{claim_id}/failure", operation_id="fail_claim", dependencies=AGENT
)
def fail_claim(claim_id: str, body: NewFailure) -> Claim:
    """Record a failed attempt: the claim goes back to waiting, or to a handler."""

    def failing() -> Claim:
        item = claim_item(claim_id)
        if item["status"] != "in_progress" or item.get("decision"):
            raise HTTPException(409, f"Claim {claim_id} is {item['status']}")
        check_worker(item, body.thread_id)
        failures = item["failures"] + 1
        step = step_write(
            claim_id,
            thread_id=body.thread_id,
            kind="error",
            name="failure",
            content=body.error,
        )
        return write_claim(
            item,
            step,
            status="left_for_handler" if failures >= MAX_FAILURES else "waiting",
            failures=failures,
            heard_at=None,
        )

    return store.retrying(failing)


def run_claims(run_id: str, claim_ids: list[str]) -> list[RunClaim]:
    """The run's claims in order, each with the cost and time of the run's work on it,
    and when that work first started, added up from the run's records."""
    keys = [{"claim_id": claim_id} for claim_id in claim_ids]
    found = {item["claim_id"]: item for item in store.get_many("claims", keys)}
    costs: dict[str, float] = {}
    for call in improvement.by_run("model_calls", run_id):
        costs[call["claim_id"]] = costs.get(call["claim_id"], 0.0) + call["cost"]
    seconds: dict[str, float] = {}
    started: dict[str, str] = {}
    for time in improvement.by_run("work_times", run_id):
        claim_id = time["claim_id"]
        seconds[claim_id] = seconds.get(claim_id, 0.0) + time["seconds"]
        started[claim_id] = min(
            started.get(claim_id, time["started_at"]), time["started_at"]
        )
    return [
        RunClaim.model_validate(
            store.filled(
                {
                    **found[claim_id],
                    "cost": costs.get(claim_id, 0.0),
                    "seconds": seconds.get(claim_id, 0.0),
                    "started_at": started.get(claim_id),
                },
                RunClaim.model_fields,
            )
        )
        for claim_id in claim_ids
    ]


def run_item(run_id: str) -> Item:
    return store.found("runs", "Run", run_id=run_id)


def as_run(item: Item) -> Run:
    """A run's record, with its claims, their cost and time, and whether it may start
    another claim."""
    listed = run_claims(item["run_id"], item["claims"])
    run = from_item(
        Run,
        {
            **going.shown(item),
            "claims": listed,
            "cost": sum(claim.cost for claim in listed),
            "seconds": sum(claim.seconds for claim in listed),
            "judge": judge.of(item) if item["kind"] == "evaluation" else None,
        },
    )
    run.may_start = improvement.may_start(run)
    return run


def find_run(run_id: str) -> Run:
    return as_run(run_item(run_id))


def running(run_id: str) -> Item:
    """A run's item, unless it isn't running, which is a 409."""
    item = run_item(run_id)
    if item["status"] != "running":
        raise HTTPException(409, f"Run {run_id} is {item['status']}")
    return item


def summarize(run: Run) -> RunSummary:
    """What the run did, from where its claims stand."""
    decisions = [claim.decision for claim in run.claims]
    return RunSummary(
        approved=decisions.count("approve"),
        declined=decisions.count("decline"),
        referred=decisions.count("refer"),
        awaiting_sign_off=[
            HeldPayout.model_validate(claim.model_dump())
            for claim in run.claims
            if claim.status == "awaiting_sign_off"
        ],
        left_for_handler=[
            claim.claim_id for claim in run.claims if claim.status == "left_for_handler"
        ],
        in_progress=[
            claim.claim_id for claim in run.claims if claim.status == "in_progress"
        ],
    )


def started_run(run_id: str, number: int, **fields: Any) -> Item:
    """The write of a new run, running."""
    at = now()
    run = {
        "run_id": run_id,
        "number": number,
        "status": "running",
        "claims": [],
        "started_at": at,
        "heard_at": at,
        "revision": 0,
        **fields,
    }
    return store.write("runs", run, store.new("run_id"))


def add_run(run_id: str, **fields: Any) -> list[Item]:
    """The writes of a new run, numbered with no gap."""
    number, numbering = store.numbered("runs")
    return [started_run(run_id, number, **fields), numbering]


def originals(eval_set: EvalSet, tiny: bool) -> list[dict[str, Any]]:
    """The set's claims as they were seeded, in order: the ones our handlers decided
    for it, from the queue or the held-out claims, whole or just their five tiny."""
    key = Key("eval_set").eq(eval_set)
    found = store.query("handler_decisions", key, index="by_eval_set")
    decided = [item["claim_id"] for item in found if item["tiny"] or not tiny]
    table = "held_out_claims" if eval_set == "held_out" else "claims"
    chosen = store.get_many(table, [{"claim_id": claim_id} for claim_id in decided])
    return sorted(chosen, key=itemgetter("position"))


def copy(original: dict[str, Any], number: int, run_id: str) -> dict[str, Any]:
    """A new claim for evaluation number, waiting, with the copy's id in its record. Its
    customer is in its data alone, which keeps it out of the customer's own claims."""
    claim_id = f"{original['claim_id']}-E{number}"
    return {
        "claim_id": claim_id,
        "position": original["position"],
        "data": {**original["data"], "claim_id": claim_id},
        "status": "waiting",
        "failures": 0,
        "sent_back": [],
        "copy_of": original["claim_id"],
        "evaluation_id": run_id,
        "revision": 0,
    }


def add_evaluation(
    run_id: str, eval_set: EvalSet, tiny: bool, **fields: Any
) -> list[Item]:
    """The writes of a new evaluation, running, whose claims are new copies of its
    set's, numbered with the run. Its judge is its round's, or the one chosen now. The
    evaluations have a counter of their own, which a reset of them starts over; until
    it has a number, they go on from the runs' counter, which once numbered them too."""
    round_id = fields.get("round_id")
    chosen = (
        judge.of(improvement.find_round(round_id)["settings"])
        if round_id
        else configuration.current_judge()
    )
    number, numbering = store.numbered("evaluations", after="runs")
    copies = [copy(original, number, run_id) for original in originals(eval_set, tiny)]
    run = started_run(
        run_id,
        number,
        kind="evaluation",
        eval_set=eval_set,
        tiny=tiny,
        claims=[claim["claim_id"] for claim in copies],
        judge=chosen.model_dump(),
        **fields,
    )
    return [run, numbering, *(store.write("claims", claim) for claim in copies)]


@app.post("/api/runs/evaluation", operation_id="create_evaluation", dependencies=AGENT)
def create_evaluation(body: NewEvaluation) -> Run:
    """Create an open round's evaluation, running, with copies of its set's claims."""

    def creating() -> None:
        configuration.find_version(body.version)
        found = improvement.check_open(body.round_id)
        if store.get("runs", run_id=body.run_id):
            raise HTTPException(409, f"Run {body.run_id} already exists")
        writes = add_evaluation(**body.model_dump())
        store.transact(*writes, improvement.with_run(found, body.run_id))

    store.retrying(creating)
    return find_run(body.run_id)


@app.put("/api/runs/{run_id}/claims", operation_id="set_run_claims", dependencies=AGENT)
def set_run_claims(run_id: str, body: RunClaims) -> Run:
    """Record the claims a running run works, in order."""

    def setting() -> Item:
        item = running(run_id)
        keys = [{"claim_id": claim_id} for claim_id in body.claim_ids]
        found = {item["claim_id"] for item in store.get_many("claims", keys)}
        unknown = set(body.claim_ids) - found
        if unknown:
            raise HTTPException(404, f"Claim {min(unknown)} not found")
        return store.change("runs", item, claims=body.claim_ids)

    return as_run(store.retrying(setting))


@app.get("/api/runs/{run_id}", operation_id="get_run", dependencies=EITHER)
def get_run(run_id: str) -> Run:
    """Get a run with its claims, their cost and time, and its summary once finished."""
    return find_run(run_id)


@app.post("/api/runs/{run_id}/finish", operation_id="finish_run", dependencies=AGENT)
def finish_run(run_id: str) -> Run:
    """Finish a running run with its summary, first grading any claims left to grade."""
    # The judge grades an evaluation's all at once, outside any transaction.
    run = as_run(running(run_id))
    to_grade = scoring.judging(run) if run.kind == "evaluation" else []
    graded = judge.grade_all(
        [(handler, agent) for _, handler, agent in to_grade], run.judge or judge.FIRST
    )
    grades = scoring.grades(
        run_id,
        [
            (claim_id, grade)
            for (claim_id, _, _), grade in zip(to_grade, graded, strict=True)
        ],
    )

    def finishing() -> Item:
        item = running(run_id)
        run = as_run(item)
        summary = summarize(run)
        # A round's evaluation cut short, by its spending limit or the model's own
        # limits, shows as stopped, so no version is judged on part of a set.
        cut_short = run.round_id is not None and any(
            claim.status in scoring.UNWORKED for claim in run.claims
        )
        because = item.get("cancelled_because")
        if cut_short and summary.in_progress:
            left = f"{len(summary.in_progress)} of its {len(run.claims)} claims"
            because = f"The agent couldn't complete {left}"
        return store.change(
            "runs",
            item,
            *grades,
            status="stopped" if cut_short or because else "finished",
            stopped_because=because,
            finished_at=now(),
            summary=summary.model_dump(),
        )

    return as_run(store.retrying(finishing))


@app.post("/api/runs/{run_id}/stop", operation_id="stop_run", dependencies=AGENT)
def stop_run(run_id: str, body: Stop) -> Run:
    """Stop a run whose work failed, with the reason, if it's still running."""
    going.stop_run(run_id, body.reason)
    return find_run(run_id)


@app.post("/api/runs/{run_id}/word", operation_id="hear_from_run", dependencies=AGENT)
def hear_from_run(run_id: str) -> Run:
    """Hear that the agent is still working a run."""
    return as_run(
        store.retrying(lambda: store.change("runs", run_item(run_id), heard_at=now()))
    )


@app.post(
    "/api/dispatches",
    operation_id="start_dispatch",
    status_code=202,
)
def start_dispatch(body: StartDispatch, sign_in: SignedInWithToken) -> StartedRun:
    """Start a dispatch with N claim agents at once."""
    publishing.adopt()
    run_id = str(uuid.uuid4())

    def starting() -> None:
        held = going.hold()
        settings = configuration.run_settings()
        writes = add_run(run_id, kind="dispatch", **body.model_dump(), **settings)
        going.go(held, *writes, run_id=run_id)

    store.retrying(starting)
    return ask_for_run(run_id, sign_in)


@app.post("/api/dispatches/{run_id}/cancel", operation_id="cancel_dispatch")
def cancel_dispatch(run_id: str, handler: SignedIn) -> Run:
    """Cancel a running dispatch, which stops once the agent lets go of its claims."""
    going.cancel_run(run_id, f"{handler.name} cancelled the dispatch")
    return find_run(run_id)


@app.post(
    "/api/evaluations",
    operation_id="start_evaluation",
    status_code=202,
)
def start_evaluation(body: StartEvaluation, sign_in: SignedInWithToken) -> StartedRun:
    """Start an evaluation of a set, whole or tiny."""
    publishing.adopt()
    run_id = str(uuid.uuid4())

    def starting() -> None:
        held = going.hold()
        settings = configuration.run_settings()
        writes = add_evaluation(run_id, **body.model_dump(), **settings)
        going.go(held, *writes, run_id=run_id)

    store.retrying(starting)
    return ask_for_run(run_id, sign_in)


@app.post("/api/evaluations/{run_id}/stop", operation_id="stop_evaluation")
def stop_evaluation(run_id: str, handler: SignedIn) -> Evaluation:
    """Stop a running evaluation at once, and the round it's part of, if any."""
    # Nothing waits for the agent to let go, as a cancelled dispatch does: no other run
    # works an evaluation's copies, and the agent makes no more model calls for it.
    reason = f"{handler.name} stopped the evaluation"

    def stopping() -> None:
        run = store.found("runs", "Evaluation", run_id=run_id)
        if run["kind"] != "evaluation":
            raise HTTPException(404, f"Evaluation {run_id} not found")
        if run["status"] != "running":
            raise HTTPException(409, f"The evaluation has already {run['status']}.")
        writes = [going.stopped(run, reason)]
        if run.get("round_id"):
            check_able(handler, "stop a round's evaluation")
            found = improvement.find_round(run["round_id"])
            if found["status"] in improvement.OPEN:
                writes = going.stopping_round(found, reason, handler.handler_id)
        store.transact(*writes)

    store.retrying(stopping)
    return get_evaluation_measures(run_id)


def ask_for_run(run_id: str, sign_in: SignIn) -> StartedRun:
    """Ask the agent to work a new run, which stops if the agent doesn't take it."""
    with going.not_taken(lambda why: going.stop_run(run_id, why)):
        agent_service.work_run(run_id, sign_in.token)
    return StartedRun(run_id=run_id)


def find_evaluation(run_id: str) -> ScoredEvaluation:
    run = find_run(run_id)
    if run.kind != "evaluation":
        raise HTTPException(404, f"Evaluation {run_id} not found")
    return scoring.score(run)


@app.get("/api/evaluations", operation_id="list_evaluations", dependencies=HANDLER)
def list_evaluations() -> list[Evaluation]:
    """List the evaluations, newest first, with their measures."""
    listed = store.query(
        "runs", Key("kind").eq("evaluation"), index="by_kind", forward=False
    )
    return [
        Evaluation.model_validate(
            find_evaluation(run["run_id"]).model_dump(exclude={"claims"})
        )
        for run in listed
    ]


@app.get(
    "/api/evaluations/{run_id}", operation_id="get_evaluation", dependencies=HANDLER
)
def get_evaluation(run_id: str) -> ScoredEvaluation:
    """Get an evaluation's measures, with each claim beside the handler's decision."""
    return find_evaluation(run_id)


@app.get(
    "/api/evaluations/{run_id}/measures",
    operation_id="get_evaluation_measures",
    dependencies=HANDLER,
)
def get_evaluation_measures(run_id: str) -> Evaluation:
    """Get one evaluation's measures, without its claims or the handlers' decisions."""
    scored = find_evaluation(run_id)
    return Evaluation.model_validate(scored.model_dump(exclude={"claims"}))


@app.get(
    "/api/payouts/over-limit",
    operation_id="count_payouts_over_limit",
    dependencies=HANDLER,
)
def count_payouts_over_limit() -> PayoutsOverLimit:
    """Count the claims paid over their decision's limit, and those signed off."""
    queued = store.query("claims", Key("queue").eq("queue"), index="by_queue")
    found = [
        claim
        for claim in queued
        if "paid_amount" in claim
        and "approval_limit" in claim
        and claim["paid_amount"] > claim["approval_limit"]
    ]
    return PayoutsOverLimit(
        paid_over_limit=len(found),
        signed_off=sum(1 for claim in found if claim.get("signed_off_by")),
        claim_ids=[claim["claim_id"] for claim in found],
    )


@app.get(
    "/api/dispatches/latest", operation_id="get_latest_dispatch", dependencies=HANDLER
)
def get_latest_dispatch() -> Run | None:
    """Get the latest dispatch, or null before the first."""
    latest = store.query(
        "runs", Key("kind").eq("dispatch"), index="by_kind", forward=False, limit=1
    )
    return find_run(latest[0]["run_id"]) if latest else None


@app.post(
    "/api/conversations/{conversation_id}/turns/{turn_id}/pause",
    operation_id="pause_turn",
)
def pause_turn(
    conversation_id: str, turn_id: str, body: Pause, handler: SignedIn
) -> Turn:
    """Pause a turn for the handler to confirm a sign-off, with the claim's card."""

    def pausing() -> Turn:
        found = conversations.working_turn(handler, conversation_id, turn_id)
        item = claim_item(body.claim_id)
        claim = answerable(item, handler, "sign off")
        card = Confirmation(
            claim_id=claim.claim_id,
            customer_name=claim.customer_name,
            amount=claim.payout or 0.0,
            reason=claim.reason or "",
        )
        # The claim must still wait for its sign-off when the turn pauses.
        return conversations.pause(*found, card, store.unchanged("claims", item))

    return store.retrying(pausing)


# Rounds of improvement, for handlers


@app.post("/api/rounds", operation_id="start_round", status_code=202)
def start_round(sign_in: SignedInWithToken) -> StartedRound:
    """Start a round of improvement."""
    handler = sign_in.handler
    round_id = str(uuid.uuid4())
    check_able(handler, "start a round")
    publishing.adopt()

    def starting() -> None:
        held = going.hold()
        if held.round:
            raise HTTPException(409, f"Round {held.round['number']} is still open")
        writes = improvement.add_round(round_id, handler.handler_id)
        going.go(held, *writes, round_id=round_id)

    store.retrying(starting)
    with going.not_taken(lambda why: going.stop_round(round_id, why)):
        agent_service.work_round(round_id, sign_in.token)
    return StartedRound(round_id=round_id)


@app.post("/api/rounds/{round_id}/stop", operation_id="stop_round")
def stop_round(round_id: str, handler: SignedIn) -> Round:
    """Stop a round: a version it was trying, before its verdict, is rolled back."""
    check_able(handler, "stop a round")
    reason = f"{handler.name} stopped the round"

    def stopping() -> None:
        found = improvement.check_open(round_id)
        store.transact(*going.stopping_round(found, reason, handler.handler_id))

    store.retrying(stopping)
    return improvement.as_round(improvement.find_round(round_id))


def decide_proposal(
    round_id: str, sign_in: SignIn, decision: str, reason: str | None
) -> Round:
    """Record the handler's review, then ask the agent to carry the round on."""
    handler = sign_in.handler
    check_able(handler, f"{decision} a proposal")

    def deciding() -> str:
        held = going.hold()
        found = improvement.check_open(round_id)
        if found["status"] != "waiting" or "proposal" not in found:
            raise HTTPException(409, f"Round {found['number']} has no proposal waiting")
        if decision == "approve":
            improvement.check_draft(found)
        proposal_id, review = improvement.record_review(
            found, handler, decision, reason
        )
        going.go(held, review)
        return proposal_id

    proposal_id = store.retrying(deciding)
    with going.not_taken(lambda _: improvement.clear_review(round_id, proposal_id)):
        agent_service.carry_round_on(round_id, proposal_id, sign_in.token)
    return improvement.as_round(improvement.find_round(round_id))


@app.post("/api/rounds/{round_id}/approval", operation_id="approve_proposal")
def approve_proposal(round_id: str, sign_in: SignedInWithToken) -> Round:
    """Approve the proposal a round is waiting on."""
    return decide_proposal(round_id, sign_in, "approve", None)


@app.post("/api/rounds/{round_id}/rejection", operation_id="reject_proposal")
def reject_proposal(
    round_id: str, body: Rejection, sign_in: SignedInWithToken
) -> Round:
    """Reject the proposal a round is waiting on, with a reason."""
    return decide_proposal(round_id, sign_in, "reject", body.reason)


@app.get("/api/rounds", operation_id="list_rounds", dependencies=HANDLER)
def list_rounds() -> list[Round]:
    """List the rounds, newest first, with where each has got to."""
    return [improvement.as_round(found) for found in reversed(improvement.all_rounds())]


@app.get("/api/rounds/{round_id}", operation_id="get_round", dependencies=EITHER)
def get_round(round_id: str) -> Round:
    """Get a round, with its proposal and its diff, its decisions and its cost."""
    return improvement.as_round(improvement.find_round(round_id))


@app.get("/api/recipes", operation_id="list_recipes", dependencies=HANDLER)
def list_recipes() -> list[Recipe]:
    """List the improver's recipe versions, newest first, each with its diff."""
    publishing.adopt()
    found = sorted(store.scan("recipes"), key=itemgetter("version"))
    texts = prompts.texts("recipe", found)
    handlers = configuration.names()
    return [
        from_item(
            Recipe,
            {
                **item,
                "recipe": texts[item["version"]],
                "approved_by_name": handlers.get(item.get("approved_by", "")),
                "diff": configuration.diff(
                    texts.get(item["version"] - 1), texts[item["version"]]
                ),
            },
        )
        for item in reversed(found)
    ]


# Rounds of improvement, for the improver


@app.get(
    "/api/instructions/{agent}", operation_id="get_instructions", dependencies=AGENT
)
def get_instructions(agent: Literal["improver"]) -> Instructions:
    """Get an agent's instructions: the improver's, written around its recipe."""
    path = db.INSTRUCTIONS / f"{agent}.md"
    return Instructions(agent=agent, instructions=path.read_text(encoding="utf-8"))


@app.get(
    "/api/improver/recipes/{version}", operation_id="get_recipe", dependencies=AGENT
)
def get_recipe(version: int) -> Recipe:
    """Get one version of the improver's recipe."""
    found = [recipe for recipe in list_recipes() if recipe.version == version]
    if not found:
        raise HTTPException(404, f"Recipe version {version} not found")
    return found[0]


@app.get(
    "/api/improver/rounds/{round_id}/results",
    operation_id="read_results",
    dependencies=AGENT,
)
def read_results(round_id: str) -> dict[str, Any]:
    """The improver's view of the results, as in the lab's read_results."""
    return improvement.results(round_id)


@app.post(
    "/api/improver/rounds/{round_id}/proposal",
    operation_id="record_proposal",
    dependencies=AGENT,
)
def record_proposal(round_id: str, body: NewProposal) -> Round:
    """Record a proposal for a handler; the round waits and nothing changes yet."""
    improvement.record_proposal(round_id, body)
    return improvement.as_round(improvement.find_round(round_id))


@app.post(
    "/api/improver/rounds/{round_id}/version",
    operation_id="create_version",
    dependencies=AGENT,
)
def create_version(round_id: str, body: NewVersion) -> Version:
    """Save an approved change as a new version, trying, until the verdict."""

    def creating() -> int:
        found = improvement.check_open(round_id)
        decision = improvement.approved(found, "propose_change", body.instructions)
        if "version_tried" in found:
            raise HTTPException(409, f"Round {found['number']} has tried a version")
        number = configuration.versions()[-1]["version"] + 1
        version = {
            "version": number,
            **publishing.publish("claim", body.instructions, decision.proposal_id),
            **body.model_dump(exclude={"instructions"}),
            "status": "trying",
            "proposed_from": found["version_before"],
            "round_id": round_id,
            "approved_by": decision.handler_id,
            "approved_at": decision.decided_at,
            "created_at": now(),
        }
        trying = store.write("configurations", version, store.new("version"))
        store.change("rounds", found, trying, version_tried=number, reason=body.reason)
        return number

    number = store.retrying(creating)
    return next(v for v in configuration.list_versions() if v.version == number)


@app.post(
    "/api/improver/rounds/{round_id}/evaluations",
    operation_id="check_evaluations",
    dependencies=AGENT,
)
def check_evaluations(round_id: str) -> EvaluationCheck:
    """Check the round can afford its version's evaluations, or roll it back."""

    def checking() -> EvaluationCheck:
        found = improvement.check_open(round_id)
        if "version_tried" not in found:
            raise HTTPException(
                409, f"Round {found['number']} has no version to evaluate"
            )
        model = configuration.find_version(found["version_tried"])["model"]
        estimate = improvement.estimate(found, model)
        left = improvement.left(found)
        if estimate > left:
            why = "the round can't afford to evaluate it"
            changed, rolling_back = improvement.rolled_back(found, why)
            if rolling_back:
                store.change("rounds", changed, *rolling_back)
            message = (
                f"Refused: the evaluations could cost about ${estimate:.4f} and "
                f"${left:.4f} of the round's spending limit is left"
            )
            return EvaluationCheck(
                allowed=False, estimate=estimate, left=left, message=message
            )
        return EvaluationCheck(
            allowed=True,
            estimate=estimate,
            left=left,
            message=f"Allowed: about ${estimate:.4f} of ${left:.4f} left",
        )

    return store.retrying(checking)


@app.post(
    "/api/improver/rounds/{round_id}/verdict",
    operation_id="decide_version",
    dependencies=AGENT,
)
def decide_version(round_id: str) -> Round:
    """Keep the round's version or roll it back by UnderCover's rule."""

    def deciding() -> Item:
        found = improvement.check_open(round_id)
        tried = found.get("version_tried")
        if tried is None or "verdict" in found:
            raise HTTPException(
                409, f"Round {found['number']} has no version to decide"
            )
        settings = improvement.settings_of(found)
        chosen = judge.of(found["settings"])
        before = improvement.scores(found["version_before"], "held_out", chosen)
        after = improvement.scores(tried, "held_out", chosen)
        statuses = [
            run["status"]
            for run in improvement.round_runs(found)
            if run["version"] == tried
        ]
        if "stopped" in statuses:
            keep, why = False, "its evaluations were stopped"
        else:
            keep, why = improvement.keep_or_roll_back(after, before, settings)
        verdict = "kept" if keep else "rolled_back"
        version = {**configuration.find_version(tried), "status": verdict}
        return store.change(
            "rounds",
            found,
            store.write("configurations", version),
            verdict=verdict,
            why=why,
            scores_before=before.model_dump() if before else None,
            scores_after=after.model_dump() if after else None,
        )

    return improvement.as_round(store.retrying(deciding))


@app.post(
    "/api/improver/rounds/{round_id}/recipe",
    operation_id="create_recipe",
    dependencies=AGENT,
)
def create_recipe(round_id: str, body: NewRecipe) -> Recipe:
    """Save an approved recipe as the recipe's next version."""

    def creating() -> int:
        found = improvement.check_open(round_id)
        decision = improvement.approved(found, "propose_recipe", body.recipe)
        number = improvement.latest_recipe() + 1
        recipe = {
            "version": number,
            **publishing.publish("recipe", body.recipe, decision.proposal_id),
            **body.model_dump(exclude={"recipe"}),
            "round_id": round_id,
            "approved_by": decision.handler_id,
            "approved_at": decision.decided_at,
            "created_at": now(),
        }
        store.transact(
            store.write("recipes", recipe, store.new("version")),
            store.unchanged("rounds", found),
        )
        return number

    number = store.retrying(creating)
    return next(r for r in list_recipes() if r.version == number)


@app.post(
    "/api/improver/rounds/{round_id}/model-calls",
    operation_id="record_improver_call",
    dependencies=AGENT,
)
def record_improver_call(round_id: str, body: ImproverCall) -> None:
    """Record one of the improver's model calls with its round."""
    improvement.check_open(round_id)
    call = {"round_id": round_id, "call_id": store.number("improver_calls")}
    store.put("improver_calls", {**call, **body.model_dump(), "created_at": now()})


@app.post(
    "/api/improver/rounds/{round_id}/finish",
    operation_id="finish_round",
    dependencies=AGENT,
)
def finish_round(round_id: str) -> Round:
    """Finish a round. A version it never reached a verdict on is rolled back."""

    def finishing() -> Item:
        found = improvement.check_open(round_id)
        why = "the round finished before its verdict"
        changed, rolling_back = improvement.rolled_back(found, why)
        return store.change(
            "rounds",
            changed,
            *rolling_back,
            status="finished",
            finished_at=now(),
            proposal=None,
        )

    return improvement.as_round(store.retrying(finishing))


@app.post(
    "/api/improver/rounds/{round_id}/failure",
    operation_id="fail_round",
    dependencies=AGENT,
)
def fail_round(round_id: str, body: Stop) -> Round:
    """Stop a round whose work failed, with the reason, if it's still open."""
    going.stop_round(round_id, body.reason)
    return improvement.as_round(improvement.find_round(round_id))


@app.post(
    "/api/improver/rounds/{round_id}/word",
    operation_id="hear_from_round",
    dependencies=AGENT,
)
def hear_from_round(round_id: str) -> Round:
    """Hear that the agent is still working a round."""
    found = store.retrying(
        lambda: store.change("rounds", improvement.find_round(round_id), heard_at=now())
    )
    return improvement.as_round(found)


# The dashboard's build, when there is one


class OutsideApi(PathConvertor):
    """Any path outside /api/, whose own routes answer for every path under it."""

    regex = "(?!api/).*"


register_url_convertor("outside_api", OutsideApi())


@app.get("/{path:outside_api}", include_in_schema=False)
def dashboard(path: str) -> FileResponse:
    """Serve a file of the dashboard's build at its own path, or else its page."""
    # Looking the path up among the build's own files means no path can leave it.
    files = {
        file.relative_to(FRONTEND).as_posix(): file
        for file in FRONTEND.rglob("*")
        if file.is_file()
    }
    if "index.html" not in files:
        raise HTTPException(404)
    return FileResponse(files.get(path, files["index.html"]))


handler = Mangum(app, lifespan="off")
