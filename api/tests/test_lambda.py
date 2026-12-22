"""The app on Lambda: its handler, the dashboard's build and its one client."""

import ast
import base64
import json
from pathlib import Path
from typing import Any, cast

import pytest

from api import db, main, store
from api.tests.tokens import AGENT, DANA

PAGE = "<!doctype html><title>UnderCover</title>"
SCRIPT = "console.log('the dashboard')"


def call(path, method="GET", headers=None):
    """Call the Lambda handler as a Function URL does, and return what it replies."""
    event = {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": path,
        "rawQueryString": "",
        "headers": {"host": "abc.lambda-url.eu-west-2.on.aws", **(headers or {})},
        "requestContext": {
            "domainName": "abc.lambda-url.eu-west-2.on.aws",
            "http": {
                "method": method,
                "path": path,
                "protocol": "HTTP/1.1",
                "sourceIp": "203.0.113.7",
                "userAgent": "test",
            },
            "stage": "$default",
        },
        "isBase64Encoded": False,
    }
    reply = main.handler(event, cast(Any, None))
    body = reply["body"]
    if reply["isBase64Encoded"]:
        body = base64.b64decode(body).decode()
    return reply["statusCode"], body


@pytest.fixture(autouse=True)
def build(tmp_path, monkeypatch):
    """A stand-in for the dashboard's build, with a secret beside its folder."""
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text(PAGE, encoding="utf-8")
    (folder / "assets" / "index.js").write_text(SCRIPT, encoding="utf-8")
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    monkeypatch.setattr(main, "FRONTEND", folder)
    return folder


def test_the_health_check_on_lambda_without_the_startup_hook(monkeypatch):
    def never(*_):
        raise AssertionError("Nothing seeds or checks the database on Lambda")

    monkeypatch.setattr(db, "version", never)
    monkeypatch.setattr(db, "seed", never)
    status, body = call("/api/health")
    assert (status, json.loads(body)) == (200, {"status": "ok"})


def test_a_handler_and_the_agent_read_the_claims_on_lambda(client):
    for headers in [DANA, AGENT]:
        status, body = call("/api/claims", headers=headers)
        assert (status, len(json.loads(body))) == (200, 26)
    assert call("/api/claims")[0] == 401


@pytest.mark.parametrize("path", ["/", "/claims/CLM-1001", "/apiary", "/assets/no.js"])
def test_the_dashboards_page_is_at_every_path_that_isnt_a_file(path):
    assert call(path) == (200, PAGE)


def test_a_file_in_the_build_is_at_its_own_path():
    assert call("/assets/index.js") == (200, SCRIPT)


@pytest.mark.parametrize(
    "path",
    [
        "/../secret.txt",
        "/assets/../../secret.txt",
        "//secret.txt",
        "/\0",
        "/" + "a" * 5000,
    ],
)
def test_no_path_reaches_a_file_outside_the_build(path):
    assert call(path) == (200, PAGE)


def test_an_absolute_path_reaches_no_file_outside_the_build(build):
    assert call(f"/{build.parent / 'secret.txt'}") == (200, PAGE)


def test_an_unknown_api_path_is_a_404_in_json_whatever_the_method():
    for method in ["GET", "POST"]:
        status, body = call("/api/nothing", method)
        assert (status, json.loads(body)) == (404, {"detail": "Not Found"})
    assert call("/api/claims/CLM-1001/start")[0] == 405


def test_with_no_build_the_backend_runs_as_before(client, monkeypatch, tmp_path):
    monkeypatch.setattr(main, "FRONTEND", tmp_path / "nothing")
    response = client.get("/")
    assert (response.status_code, response.json()) == (404, {"detail": "Not Found"})
    assert client.get("/api/claims").status_code == 200


def test_the_dashboards_route_stays_out_of_the_api_document():
    assert all(path.startswith("/api/") for path in main.app.openapi()["paths"])


def test_on_lambda_the_requests_share_one_client(client, monkeypatch):
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "undercover-app")
    made, session = [], store.Session

    def counted():
        made.append(session())
        return made[-1]

    monkeypatch.setattr(store, "Session", counted)
    store.client.cache_clear()
    for headers in [DANA, AGENT]:
        assert call("/api/claims", headers=headers)[0] == 200
    assert len(made) == 1


def test_the_backend_imports_nothing_from_the_agent():
    backend = Path(main.__file__).parent
    for module in backend.glob("*.py"):
        for node in ast.walk(ast.parse(module.read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                names = [node.module or ""]
            assert not [n for n in names if n.split(".")[0] == "agents"], module
