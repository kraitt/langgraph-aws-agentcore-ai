"""The dashboard on Lambda: its build's files, at the paths a browser asks for."""

import base64

import pytest

from frontend import server

PAGE = "<!doctype html><title>UnderCover</title>"
SCRIPT = "console.log('the dashboard')"
ICON = b"\x89PNG\r\n\x1a\n\x00\xff"


@pytest.fixture(autouse=True)
def build(tmp_path, monkeypatch):
    """A stand-in for the dashboard's build, with a secret beside its folder."""
    folder = tmp_path / "dist"
    (folder / "assets").mkdir(parents=True)
    (folder / "index.html").write_text(PAGE, encoding="utf-8")
    (folder / "assets" / "index.js").write_text(SCRIPT, encoding="utf-8")
    (folder / "assets" / "icon.png").write_bytes(ICON)
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    monkeypatch.setattr(server, "BUILD", folder)
    return folder


def get(path):
    """Ask the Lambda handler for a path as a Function URL does, and return the status,
    the content type and the bytes the browser gets."""
    reply = server.handler({"version": "2.0", "rawPath": path}, None)
    body = base64.b64decode(reply["body"])
    return reply["statusCode"], reply["headers"]["content-type"], body


def test_a_script_is_at_its_own_path():
    assert get("/assets/index.js") == (200, "text/javascript", SCRIPT.encode())


def test_a_file_that_isnt_text_arrives_unchanged():
    assert get("/assets/icon.png") == (200, "image/png", ICON)


@pytest.mark.parametrize("path", ["/", "/claims/CLM-1001", "/assets/no.js"])
def test_the_page_is_at_every_path_that_isnt_a_file(path):
    assert get(path) == (200, "text/html", PAGE.encode())


@pytest.mark.parametrize("path", ["/../secret.txt", "/assets/../../secret.txt"])
def test_no_path_reaches_a_file_outside_the_build(path):
    assert get(path) == (200, "text/html", PAGE.encode())


def test_an_absolute_path_reaches_no_file_outside_the_build(build):
    assert get(f"/{build.parent / 'secret.txt'}")[2] == PAGE.encode()
