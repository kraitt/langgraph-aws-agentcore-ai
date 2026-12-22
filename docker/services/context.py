"""The context layer for the other containers, which call it by a name that FastMCP's
guard against DNS rebinding would refuse."""

from mcp.server.transport_security import TransportSecuritySettings

from context.server import build_server

app = build_server(
    TransportSecuritySettings(enable_dns_rebinding_protection=False)
).streamable_http_app()
