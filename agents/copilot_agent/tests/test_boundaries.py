import ast
import inspect
from types import ModuleType

import pytest

from agents.copilot_agent import api as copilot_api
from agents.copilot_agent import copilot as copilot_main
from agents.copilot_agent import criteria as copilot_criteria
from agents.copilot_agent import entrypoint as copilot_entrypoint
from agents.copilot_agent import gateway as copilot_gateway
from agents.copilot_agent import graph as copilot_graph
from agents.copilot_agent import harness as copilot_harness
from agents.copilot_agent import mcp_client as copilot_mcp_client
from agents.copilot_agent import memory as copilot_memory
from agents.copilot_agent import model as copilot_model
from agents.copilot_agent import operations as copilot_operations
from agents.copilot_agent import ready as copilot_ready
from agents.copilot_agent import tools as copilot_tools
from agents.copilot_agent import turns as copilot_turns
from agents.copilot_agent import waiting as copilot_waiting

PACKAGES = {"agents", "agents.claims_agent"}
OURS = {"agents", "api", "cognito", "context", "dynamodb", "runtime"}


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


COPILOT = [
    copilot_api,
    copilot_criteria,
    copilot_entrypoint,
    copilot_gateway,
    copilot_graph,
    copilot_harness,
    copilot_main,
    copilot_mcp_client,
    copilot_memory,
    copilot_model,
    copilot_operations,
    copilot_ready,
    copilot_tools,
    copilot_turns,
    copilot_waiting,
]


def copilots_imports(module: ModuleType) -> set[str]:
    """What a module of the Copilot imports, with each Copilot module by its path."""
    found = imports(module)
    tree = ast.parse(inspect.getsource(module))
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "agents.copilot_agent":
            found |= {f"agents.copilot_agent.{alias.name}" for alias in node.names}
    return found


def test_the_harness_imports_nothing_from_the_rest_of_the_agent():
    assert [
        name for name in imports(copilot_harness) if name.startswith("agents")
    ] == []


@pytest.mark.parametrize("module", COPILOT, ids=lambda module: module.__name__)
def test_the_copilot_relies_on_no_code_of_ours_outside_its_folder(module):
    """The claim agent's included, so it can't reach the agent's own sign-in."""
    assert module.__name__.startswith("agents.copilot_agent.")
    ours = [name for name in copilots_imports(module) if name.split(".")[0] in OURS]
    assert [n for n in ours if not f"{n}.".startswith("agents.copilot_agent.")] == []


@pytest.mark.parametrize("module", COPILOT, ids=lambda module: module.__name__)
def test_the_copilot_reaches_our_app_only_through_its_own_client(module):
    found = copilots_imports(module)
    assert not {"boto3", "botocore"} & {name.split(".")[0] for name in found}
    assert not [name for name in found if name.startswith("langchain.agents")]
    if module is not copilot_api:
        assert [path for path in paths(module) if path.startswith("/api")] == []


def test_each_of_the_copilots_connections_is_one_module():
    """The app, the Gateway's sign-in and the MCP client alone send requests."""
    sending = [copilot_api, copilot_gateway, copilot_mcp_client]
    assert copilot_reaching("httpx") == sending
    assert copilot_reaching("mcp", "langchain_mcp_adapters") == [copilot_mcp_client]


@pytest.mark.parametrize("module", COPILOT, ids=lambda module: module.__name__)
def test_the_copilot_never_signs_in_as_the_agent(module):
    """It has the handler's sign-in alone, and nothing that asks for the agent's."""
    source = inspect.getsource(module)
    assert "UNDERCOVER_AGENT_CLIENT_ID" not in source
    assert "cognito" not in source.casefold()


def test_the_copilots_client_uses_nothing_of_the_copilots_but_its_harness():
    assert {name for name in imports(copilot_api) if name.startswith("agents")} == {
        "agents.copilot_agent.harness"
    }


def test_the_copilots_client_has_no_way_to_the_handlers_decisions():
    found = paths(copilot_api)
    assert "/api/evaluations/{}" not in found
    assert [p for p in found if any(w in p for w in ("improver", "rounds"))] == []
    functions = [
        name for name, _ in inspect.getmembers(copilot_api, inspect.isfunction)
    ]
    assert "get_evaluation" not in functions
    assert "read_results" not in functions


def copilot_reaching(*packages: str) -> list[ModuleType]:
    """The Copilot's modules that import from any of these packages."""
    return [
        module
        for module in COPILOT
        if any(name.split(".")[0] in packages for name in copilots_imports(module))
    ]


def test_only_the_copilots_entrypoint_and_getting_ready_know_agentcore_runtime():
    assert set(copilot_reaching("bedrock_agentcore")) <= {
        copilot_entrypoint,
        copilot_ready,
    }
    assert copilot_entrypoint in copilot_reaching("bedrock_agentcore")


def test_the_copilot_reaches_agentcore_memory_only_through_the_harness():
    assert copilot_reaching("langgraph_checkpoint_aws") == [copilot_harness]
    assert used(copilot_memory, "harness") >= {"memory_store"}


def test_the_copilots_entrypoint_reaches_the_turn_only_through_its_operations():
    found = {n for n in copilots_imports(copilot_entrypoint) if n.startswith("agents")}
    assert found == {
        "agents.copilot_agent",
        "agents.copilot_agent.operations",
        "agents.copilot_agent.ready",
    }
