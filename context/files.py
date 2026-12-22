"""Data governance's seven files, read once, when the process starts."""

import re
from pathlib import Path
from typing import Any

import yaml

FOLDER = Path(__file__).parent
DOCUMENTS = ["policy_wording", "claims_manual"]
HEADING = re.compile(r"^## (\d+)\. (.+)$", re.MULTILINE)
TOPIC = re.compile(r"^\*\*(.+?)\.\*\*", re.MULTILINE)

SOURCES: dict[str, dict[str, str]] = {}  # Each file's source, by the file's name.
SECTIONS: list[dict[str, Any]] = []  # Both documents' sections, in order.


def read(file: str) -> str:
    return (FOLDER / file).read_text(encoding="utf-8")


def load(file: str) -> dict[str, Any]:
    """A YAML file's contents, with its source noted."""
    contents = yaml.safe_load(read(file))
    SOURCES[file] = {"file": file, **contents.pop("source")}
    return contents


def split(document: str) -> None:
    """Split a document at its numbered headings into sections, each with its document,
    number, title and topics. The text before section 1 is section 0, and the front
    matter is the document's source."""
    file = f"{document}.md"
    _, front, text = read(file).split("---\n", 2)
    SOURCES[file] = {"file": file, **yaml.safe_load(front)["source"]}
    preamble, *parts = HEADING.split(text)
    found = [(0, "About this document", preamble)]
    for number, title, body in zip(parts[::3], parts[1::3], parts[2::3], strict=True):
        found.append((int(number), title, f"## {number}. {title}{body}"))
    for number, title, body in found:
        SECTIONS.append(
            {
                "document": document,
                "number": number,
                "title": title,
                "topics": TOPIC.findall(body),
                "text": body.strip(),
            }
        )


RECORDS = load("data_dictionary.yaml")["records"]
TERMS = load("glossary.yaml")["terms"]
PLANS = load("plans.yaml")
RULES = load("claim_rules.yaml")["rules"]
TOPICS = load("reference_data.yaml")["topics"]
for each in DOCUMENTS:
    split(each)
