"""What the Copilot needs to reach the context layer through the AgentCore Gateway: its
target's name, and the handler's sign-in on each request, which the Gateway checks."""

import httpx

CONTEXT = "undercover-context"


class Bearer(httpx.Auth):
    """Put the handler's sign-in on each request."""

    def __init__(self, sign_in: str) -> None:
        self.sign_in = sign_in

    def auth_flow(self, request: httpx.Request):
        request.headers["Authorization"] = f"Bearer {self.sign_in}"
        yield request
