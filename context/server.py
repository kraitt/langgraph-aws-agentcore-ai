"""The context layer: an MCP server that answers from data governance's files.

Every tool only reads, and every answer is JSON that names the files it came from.
"""

import json
from typing import Any, Literal

from mangum import Mangum
from mangum.types import LambdaContext, LambdaEvent
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations

from context.files import DOCUMENTS, PLANS, RECORDS, RULES, SECTIONS, SOURCES, TERMS
from context.files import TOPICS as REFERENCE_DATA

PORT = 8006


def answer(files: list[str], **found: Any) -> str:
    """An answer as JSON, with the sources of the files it came from."""
    named = {**found, "sources": [SOURCES[file] for file in files]}
    return json.dumps(named, ensure_ascii=False)


def holds(text: str, query: str) -> bool:
    """Whether a text holds every word of a query, whatever its case."""
    return all(word in text.casefold() for word in query.casefold().split())


def lookup_term(term: str) -> str:
    """Look up a term the policy wording defines, with the sections it comes from."""
    for each in TERMS:
        if each["term"].casefold() == term.strip().casefold():
            return answer(["glossary.yaml"], **each)
    return answer(
        ["glossary.yaml"],
        message=f"The glossary doesn't define {term!r}. It defines these terms.",
        terms=[each["term"] for each in TERMS],
    )


def describe_fields(record: Literal["claim", "policy", "previous_claim"]) -> str:
    """Describe what each field means in a claim, a policy or a previous claim."""
    [found] = [each for each in RECORDS if each["record"] == record]
    return answer(["data_dictionary.yaml"], **found)


def get_plan(plan: Literal["economy", "premium", "first"]) -> str:
    """Get a plan's limits, waiting periods and deductible, and the add-ons."""
    [found] = [each for each in PLANS["plans"] if each["plan"] == plan]
    return answer(
        ["plans.yaml"],
        **found,
        deductible_applies_to=PLANS["deductible_applies_to"],
        add_ons=PLANS["add_ons"],
    )


def get_claim_rules() -> str:
    """Get the filing window, look-back, repeat claims and meals rules."""
    return answer(["claim_rules.yaml"], rules=RULES)


def search_reference_data(query: str) -> str:
    """Find outside events, places and products whose facts hold every word given."""
    facts = [
        {"topic": topic["topic"], "fact": fact}
        for topic in REFERENCE_DATA
        for fact in topic["facts"]
        if holds(fact, query)
    ]
    return answer(["reference_data.yaml"], facts=facts)


def search_documents(query: str) -> str:
    """Find the sections of the wording and the manual that hold every word given."""
    found = [section for section in SECTIONS if holds(section["text"], query)]
    sections = [
        {
            **{name: value for name, value in section.items() if name != "text"},
            "file": f"{section['document']}.md",
        }
        for section in found
    ]
    files = [f"{document}.md" for document in DOCUMENTS]
    held = {section["file"] for section in sections}
    return answer([file for file in files if file in held] or files, sections=sections)


def read_section(
    document: Literal["policy_wording", "claims_manual"], number: int
) -> str:
    """Read one numbered section of the policy wording or the claims manual in full."""
    for section in SECTIONS:
        if (section["document"], section["number"]) == (document, number):
            return answer([f"{document}.md"], **section)
    raise ValueError(f"There's no section {number} in {document}")


TOOLS = [
    lookup_term,
    describe_fields,
    get_plan,
    get_claim_rules,
    search_reference_data,
    search_documents,
    read_section,
]


def build_server(security: TransportSecuritySettings | None = None) -> FastMCP:
    """The server, stateless, with its answers as plain JSON."""
    server = FastMCP(
        "undercover-context",
        port=PORT,
        stateless_http=True,
        json_response=True,
        transport_security=security,
    )
    for tool in TOOLS:
        server.add_tool(
            tool,
            annotations=ToolAnnotations(readOnlyHint=True),
            structured_output=False,
        )
    return server


def handler(event: LambdaEvent, context: LambdaContext) -> dict[str, Any]:
    """Answer one request on Lambda with a fresh server, since a server's session
    manager runs only once. FastMCP would refuse the Function URL's host, and the
    URL's IAM auth guards it instead."""
    security = TransportSecuritySettings(enable_dns_rebinding_protection=False)
    app = build_server(security).streamable_http_app()
    return Mangum(app, lifespan="auto")(event, context)
