"""The server that `uv run -m context` starts, real but for its listening socket."""

import runpy
from concurrent.futures import ThreadPoolExecutor

import pytest
import uvicorn
from starlette.testclient import TestClient

LISTING = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}


@pytest.fixture
def started(monkeypatch):
    """The settings of the server the command starts, caught before it listens."""
    configs = []

    async def serve(self, sockets=None):
        configs.append(self.config)

    monkeypatch.setattr(uvicorn.Server, "serve", serve)
    # In a thread, since running it here would leave the main thread with no loop.
    with ThreadPoolExecutor(1) as pool:
        pool.submit(runpy.run_module, "context", run_name="__main__").result()
    [config] = configs
    return config


def list_tools(config, host):
    with TestClient(config.app, base_url=f"http://{host}") as client:
        return client.post(
            "/mcp",
            json=LISTING,
            headers={"accept": "application/json, text/event-stream"},
        )


def test_the_command_serves_the_tools_on_this_machine_alone(started):
    assert (started.host, started.port) == ("127.0.0.1", 8006)
    reply = list_tools(started, "127.0.0.1:8006")
    assert reply.status_code == 200
    assert "lookup_term" in {tool["name"] for tool in reply.json()["result"]["tools"]}


def test_the_command_refuses_another_host(started):
    assert list_tools(started, "evil.example").status_code == 421
