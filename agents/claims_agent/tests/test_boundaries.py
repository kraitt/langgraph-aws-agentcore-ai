import ast
import inspect
from types import ModuleType

import pytest

import agents.claims_agent.__main__ as cli
from agents.claims_agent import (
    api,
    claim_agent,
    direct,
    dispatcher,
    entrypoint,
    gateway,
    harness,
    heartbeat,
    identity,
    improver,
    improver_api,
    main,
    mcp_client,
    memory,
    operations,
    ready,
    screening,
    tools,
)

UNDERCOVER = [
    api,
    direct,
    gateway,
    heartbeat,
    identity,
    mcp_client,
    memory,
    tools,
    claim_agent,
    screening,
    entrypoint,
    main,
    operations,
    ready,
    cli,
    improver,
    improver_api,
]
HIDDEN = ("evaluations", "score", "grade", "round", "improve", "decisions")
MACHINERY = {"langchain", "langchain_openai", "langgraph"}
PACKAGES = {"agents", "agents.claims_agent"}


def imports(module: ModuleType) -> set[str]:
    """The packages and modules a module imports from."""
    names = set()
    for node in ast.walk(ast.parse(inspect.getsource(module))):
        if isinstance(node, ast.Import):
            names |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            if node.module in PACKAGES:
                names |= {f"{node.module}.{alias.name}" for alias in node.names}
    return names


def used(module: ModuleType, name: str) -> set[str]:
    """What a module uses from a module it imported by name, such as claim_agent."""
    return {
        node.attr
        for node in ast.walk(ast.parse(inspect.getsource(module)))
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == name
    }


def test_the_harness_imports_nothing_from_the_rest_of_the_agent():
    assert [name for name in imports(harness) if name.startswith("agents")] == []


@pytest.mark.parametrize("module", UNDERCOVER, ids=lambda module: module.__name__)
def test_undercover_code_reaches_the_agent_machinery_only_through_the_harness(
    module,
):
    found = [name for name in imports(module) if name.split(".")[0] in MACHINERY]
    assert found == []


def test_the_dispatcher_reaches_the_claim_agent_only_through_work_claim():
    found = {name for name in imports(dispatcher) if name.startswith("agents")}
    assert found == {
        "agents.claims_agent.api",
        "agents.claims_agent.harness",
        "agents.claims_agent",
        "agents.claims_agent.claim_agent",
    }
    assert used(dispatcher, "claim_agent") == {"work_claim"}
    assert used(dispatcher, "harness") == {"model_settings"}


def test_the_check_reaches_the_model_only_through_the_harness():
    """And it has no way to the backend, so nothing in the claim agent's versions
    reaches it: it is given the claim to read."""
    assert {name for name in imports(screening) if name.startswith("agents")} == {
        "agents.claims_agent",
        "agents.claims_agent.harness",
    }


def paths(module: ModuleType) -> set[str]:
    """Every string in a module that looks like a path on the backend."""
    return {
        node.value
        for node in ast.walk(ast.parse(inspect.getsource(module)))
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and node.value.startswith("/")
    } | {
        "".join(
            str(part.value) if isinstance(part, ast.Constant) else "{}"
            for part in node.values
        )
        for node in ast.walk(ast.parse(inspect.getsource(module)))
        if isinstance(node, ast.JoinedStr)
    }


def test_the_agent_cant_read_the_scoreboard():
    """The claim agent's client has no way to the evaluations' scores, the rounds,
    the improver's calls or the handlers' decisions. It may create an evaluation's
    run, which holds only copies of the claims."""
    hidden = HIDDEN
    functions = [name for name, _ in inspect.getmembers(api, inspect.isfunction)]
    assert [name for name in functions if any(word in name for word in hidden)] == []
    found = [path for path in paths(api) if any(word in path for word in hidden)]
    assert found == []
    assert "/api/runs/evaluation" in paths(api)


def test_the_improver_reaches_the_backend_only_through_its_own_client():
    """The improver reaches the backend only through improver_api and the claim
    agents only through dispatcher.evaluate; its client reaches the backend only
    through the agent's HTTP plumbing."""
    found = {name for name in imports(improver) if name.startswith("agents")}
    assert found == {
        "agents.claims_agent.harness",
        "agents.claims_agent",
        "agents.claims_agent.dispatcher",
        "agents.claims_agent.improver_api",
    }
    assert used(improver, "dispatcher") == {"evaluate"}
    assert {name for name in imports(improver_api) if name.startswith("agents")} == {
        "agents.claims_agent",
        "agents.claims_agent.api",
    }
    assert used(improver_api, "api") == {"request"}


@pytest.mark.parametrize(
    "module",
    [
        api,
        tools,
        claim_agent,
        dispatcher,
        harness,
        screening,
        entrypoint,
        operations,
        ready,
        cli,
    ],
    ids=lambda module: module.__name__,
)
def test_nothing_else_imports_the_improvers_client(module):
    assert "agents.claims_agent.improver_api" not in imports(module)


@pytest.mark.parametrize(
    "module",
    [tools, claim_agent, dispatcher, screening, entrypoint, operations, ready],
    ids=lambda module: module.__name__,
)
def test_the_claim_agent_the_dispatcher_and_the_app_reach_no_scores(module):
    backend = [path for path in paths(module) if path.startswith("/api")]
    assert [path for path in backend if any(word in path for word in HIDDEN)] == []
    reached = {name for name in imports(module) if name.startswith("agents")}
    assert reached <= {
        "agents.claims_agent.api",
        "agents.claims_agent.direct",
        "agents.claims_agent.gateway",
        "agents.claims_agent.harness",
        "agents.claims_agent.ready",
        "agents.claims_agent",
        "agents.claims_agent.claim_agent",
        "agents.claims_agent.dispatcher",
        "agents.claims_agent.heartbeat",
        "agents.claims_agent.improver",
        "agents.claims_agent.memory",
        "agents.claims_agent.operations",
        "agents.claims_agent.screening",
        "agents.claims_agent.tools",
    }


EVERY = [*UNDERCOVER, dispatcher, harness]
OURS = {"agents", "api", "cognito", "context", "dynamodb", "runtime"}


@pytest.mark.parametrize("module", EVERY, ids=lambda module: module.__name__)
def test_the_claims_agent_relies_on_no_code_of_ours_outside_its_folder(module):
    assert module.__name__.startswith("agents.claims_agent.")
    ours = [name for name in imports(module) if name.split(".")[0] in OURS]
    assert [n for n in ours if not f"{n}.".startswith("agents.claims_agent.")] == []


def reaching(*packages: str) -> list[ModuleType]:
    """The agent's modules that import from any of these packages."""
    return [
        module
        for module in EVERY
        if any(name.split(".")[0] in packages for name in imports(module))
    ]


def test_each_route_is_one_module():
    """Only the agent's sign-in knows AWS, and only the MCP client knows MCP."""
    assert reaching("boto3", "botocore") == [identity]
    assert reaching("mcp") == [mcp_client]


def test_only_the_harness_knows_agentcore_memory():
    assert reaching("langgraph_checkpoint_aws") == [harness]


def test_only_the_entrypoint_knows_agentcore_runtime():
    """Getting ready fetches nothing from AgentCore Identity, so needs none of it."""
    assert reaching("bedrock_agentcore") == [entrypoint]


def test_the_entrypoint_reaches_the_work_only_through_the_operations():
    found = {name for name in imports(entrypoint) if name.startswith("agents")}
    assert found == {
        "agents.claims_agent.api",
        "agents.claims_agent.ready",
        "agents.claims_agent",
        "agents.claims_agent.operations",
    }
    assert used(entrypoint, "api") == {"is_handler"}  # Who's asking, and no more.


@pytest.mark.parametrize("module", EVERY, ids=lambda module: module.__name__)
def test_nothing_else_in_the_agent_imports_the_copilot(module):
    assert not [
        name for name in imports(module) if name.startswith("agents.copilot_agent")
    ]
    assert "copilot_agent" not in {
        alias.name
        for node in ast.walk(ast.parse(inspect.getsource(module)))
        if isinstance(node, ast.ImportFrom) and node.module == "agents"
        for alias in node.names
    }
