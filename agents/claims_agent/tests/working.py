"""Working runs the app has recorded, as the agent does when it's asked to."""

from agents.claims_agent import dispatcher
from agents.claims_agent.api import EvalSet
from api.tests import records


def dispatch(run_id: str, concurrency: int) -> list[str]:
    records.dispatch(run_id, concurrency)
    return dispatcher.work(run_id)


def evaluate(run_id: str, eval_set: EvalSet, tiny: bool, concurrency: int) -> list[str]:
    records.evaluation(run_id, eval_set, tiny, concurrency)
    return dispatcher.work(run_id)
