"""The policy wording and the claims manual, from the documents table: their numbered
sections, as the context layer splits them, and their versions."""

import re

from api import store
from api.models import DocumentName, SectionHeading

HEADING = re.compile(r"^## (\d+)\. (.+)$", re.MULTILINE)
TOPIC = re.compile(r"^\*\*(.+?)\.\*\*", re.MULTILINE)


def sections(document: DocumentName) -> list[SectionHeading]:
    """Each numbered section of a document, with the topics in bold inside it. The
    text before section 1 is section 0."""
    _, *parts = HEADING.split(
        store.found("documents", "Document", name=document)["text"]
    )
    about = SectionHeading(number=0, title="About this document", topics=[])
    return [about] + [
        SectionHeading(number=int(number), title=title, topics=TOPIC.findall(body))
        for number, title, body in zip(
            parts[::3], parts[1::3], parts[2::3], strict=True
        )
    ]


def version(document: DocumentName) -> str:
    """The document's version, such as 2026.2."""
    return store.found("documents", "Document", name=document)["version"]
