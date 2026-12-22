"""The agent's MCP client, over streamable HTTP, for the synchronous agent: one tool
call in a session of its own."""

import asyncio
from collections.abc import Coroutine
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError
from mcp.types import CallToolResult, TextContent

TIMEOUT = 60


class ToolFailed(Exception):
    """The tool answered with an error, whose text this holds."""


class ServerRefused(Exception):
    """The server itself refused the call, before the tool saw it."""


def client(auth: httpx.Auth | None) -> httpx.AsyncClient:
    return httpx.AsyncClient(auth=auth, timeout=TIMEOUT)


def call(
    url: str, tool: str, inputs: dict[str, Any], auth: httpx.Auth | None = None
) -> str:
    """Call one tool in a session of its own and return its answer, raising ToolFailed
    for an error it gives and ServerRefused for one the server raises itself."""
    try:
        result = run(call_tool(url, tool, inputs, auth))
    except McpError as exc:
        raise ServerRefused(str(exc)) from exc
    text = "\n".join(c.text for c in result.content if isinstance(c, TextContent))
    if result.isError:
        raise ToolFailed(text)
    return text


async def call_tool(
    url: str, tool: str, inputs: dict[str, Any], auth: httpx.Auth | None
) -> CallToolResult:
    async with (
        client(auth) as http,
        streamable_http_client(url, http_client=http) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        return await session.call_tool(tool, inputs)


def run[Result](work: Coroutine[Any, Any, Result]) -> Result:
    """Run async work on an event loop of its own. asyncio.run would leave the main
    thread without the loop it had. The session's task groups wrap an error in
    groups, so the error itself is raised in their place."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(work)
    except ExceptionGroup as group:
        error: Exception = group
        while isinstance(error, ExceptionGroup):
            error = error.exceptions[0]
        raise error from None
    finally:
        loop.close()
