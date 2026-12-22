"""The end-to-end tests' stand-in for Bedrock Prompt Management, open to the other
containers and kept in a file, since the records name the versions it holds."""

import json
from dataclasses import asdict
from http.server import HTTPServer
from pathlib import Path
from typing import Any

from api.tests import prompt_library

PORT = 8010
FILE = Path("/data/prompts.json")


class KeptLibrary(prompt_library.Library):
    def __init__(self) -> None:
        super().__init__()
        if FILE.exists():
            for name, kept in json.loads(FILE.read_text("utf-8")).items():
                kept["versions"] = {int(n): v for n, v in kept["versions"].items()}
                self.prompts[name] = prompt_library.Prompt(**kept)
        self.save()

    def answer(self, method: str, url: str, body: bytes) -> dict[str, Any]:
        reply = super().answer(method, url, body)
        if method != "GET":
            self.save()
        return reply

    def save(self) -> None:
        kept = {name: asdict(prompt) for name, prompt in self.prompts.items()}
        new = FILE.with_suffix(".new")
        new.write_text(json.dumps(kept), "utf-8")
        new.replace(FILE)


prompt_library.Library = KeptLibrary
prompt_library.HTTPServer = lambda address, handler: HTTPServer(
    ("0.0.0.0", address[1]), handler
)
prompt_library.serve(PORT)
