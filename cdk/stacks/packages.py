import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

INFRASTRUCTURE = Path(__file__).resolve().parent.parent
REPO = INFRASTRUCTURE.parent
BUILD = INFRASTRUCTURE / "build"
HANDLERS = INFRASTRUCTURE / "handlers"
LEFT_OUT = shutil.ignore_patterns(
    "tests",
    "conftest.py",
    "*.test.*",
    "__pycache__",
    "node_modules",
    "coverage",
    "dist",
    "Dockerfile",
    ".*",
)
AGENT_API = (
    "import json; from api.main import get_agent_api;"
    " print(json.dumps(get_agent_api()))"
)


@dataclass(frozen=True)
class Packages:
    """The folder each part's image is built from, and the API document the Gateway
    makes the app's tools from."""

    app: Path  # The seed's and the accounts' too.
    context: Path
    frontend: Path
    claims_agent: Path
    copilot: Path
    agent_api: dict[str, Any]


def make() -> Packages:
    """Make every folder again from the repo as it is now."""
    shutil.rmtree(BUILD, ignore_errors=True)
    return Packages(
        app=app(),
        context=python_image("context", "context", "context"),
        frontend=frontend(),
        claims_agent=agent_image("claims_agent"),
        copilot=agent_image("copilot_agent"),
        agent_api=agent_api(),
    )


def run(*command: str) -> str:
    """Run a tool at the repo's root, outside this project's own virtual environment,
    and return what it printed."""
    program = shutil.which(command[0]) or command[0]
    settings = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    done = subprocess.run(  # noqa: S603 - our own commands
        [program, *command[1:]],
        cwd=REPO,
        env=settings,
        check=True,
        stdout=subprocess.PIPE,
        encoding="utf-8",
    )
    return done.stdout


def image(name: str, code: str, *others: str) -> Path:
    """The folder an image is built from: the Dockerfile beside its code, the code, and
    any other folders of the repo it needs. Docker gets this folder and not the repo, so
    nothing else, such as .env, can end up in the image, and only a change to these
    makes a new one."""
    folder = BUILD / name
    for source in [code, *others]:
        copy(REPO / source, folder / source)
    shutil.copy(REPO / code / "Dockerfile", folder)
    return folder


def python_image(name: str, group: str, code: str, *others: str) -> Path:
    """An image's folder with the list of a dependency group's packages."""
    folder = image(name, code, *others)
    list_packages(group, folder / "requirements.txt")
    return folder


def list_packages(group: str, file: Path) -> None:
    """Write a dependency group's packages to a file, at uv.lock's versions."""
    export = "uv export --frozen --no-hashes --no-emit-project --quiet --only-group"
    run(*export.split(), group, "--output-file", str(file))


def app() -> Path:
    """The folder the API's image is built from. The image also seeds the records, which
    reads context/ too, and adds the handlers' accounts with cognito/. The handlers of
    both are beside the code."""
    folder = python_image("app", "server", "api", "data", "context", "cognito")
    for handler in ["accounts.py", "seed.py"]:
        shutil.copy(HANDLERS / handler, folder)
    return folder


def agent_image(name: str) -> Path:
    return python_image(name, "runtime", f"agents/{name}")


def copy(source: Path, target: Path) -> None:
    """Copy a folder of code, without its tests, its Dockerfile or what tools made."""
    shutil.copytree(source, target, ignore=LEFT_OUT, dirs_exist_ok=True)


def frontend() -> Path:
    """The folder the frontend's image is built from. The image builds the page itself,
    so it has the lists of the page's packages, and the handler that serves it."""
    folder = image("frontend", "frontend")
    for file in ["package.json", "package-lock.json", "tsconfig.json"]:
        shutil.copy(REPO / file, folder)
    shutil.copy(HANDLERS / "page.py", folder)
    return folder


def agent_api() -> dict[str, Any]:
    """The API document of the claim agent's operations, as the backend gives it."""
    python = "uv run --frozen --isolated --only-group server python -c"
    return json.loads(run(*python.split(), AGENT_API))
