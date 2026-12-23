"""How the data files are read, and that the real ones agree with each other."""

import re

import pytest

from context import files

DOCUMENT = """---
source:
  system: Tests
  owner: Nobody
  reviewed: "2026-01-01"
version: "1"
---

# A handbook

**Preface.** Before any section.

## 1. Bags

**Lost bags.** Pay for them.

Text with **bold.** inside a line isn't a topic.

### 1. Not a section

**Late bags.** Pay for these too.

## 2. Trips

No topics here.
"""


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """An empty folder to read from, with nothing read yet."""
    monkeypatch.setattr(files, "FOLDER", tmp_path)
    monkeypatch.setattr(files, "SOURCES", {})
    monkeypatch.setattr(files, "SECTIONS", [])
    return tmp_path


def test_a_document_is_split_at_its_numbered_headings(folder):
    (folder / "handbook.md").write_text(DOCUMENT, encoding="utf-8")
    files.split("handbook")
    assert [(s["document"], s["number"], s["title"]) for s in files.SECTIONS] == [
        ("handbook", 0, "About this document"),
        ("handbook", 1, "Bags"),
        ("handbook", 2, "Trips"),
    ]
    preamble, bags, trips = files.SECTIONS
    assert preamble["text"].startswith("# A handbook")
    assert "### 1. Not a section" in bags["text"]
    assert trips["text"] == "## 2. Trips\n\nNo topics here."


def test_a_sections_topics_are_the_bold_openings_of_its_paragraphs(folder):
    (folder / "handbook.md").write_text(DOCUMENT, encoding="utf-8")
    files.split("handbook")
    assert [section["topics"] for section in files.SECTIONS] == [
        ["Preface"],
        ["Lost bags", "Late bags"],
        [],
    ]


def test_a_documents_source_is_its_front_matter_without_the_version(folder):
    (folder / "handbook.md").write_text(DOCUMENT, encoding="utf-8")
    files.split("handbook")
    assert files.SOURCES == {
        "handbook.md": {
            "file": "handbook.md",
            "system": "Tests",
            "owner": "Nobody",
            "reviewed": "2026-01-01",
        }
    }


def test_a_yaml_files_source_is_kept_apart_from_its_contents(folder):
    (folder / "fees.yaml").write_text(
        "source: {system: Tests, owner: Zoë}\nfees: [1, 2]\n", encoding="utf-8"
    )
    assert files.load("fees.yaml") == {"fees": [1, 2]}
    assert files.SOURCES == {
        "fees.yaml": {"file": "fees.yaml", "system": "Tests", "owner": "Zoë"}
    }


def test_a_yaml_file_without_a_source_is_refused(folder):
    (folder / "fees.yaml").write_text("fees: [1, 2]\n", encoding="utf-8")
    with pytest.raises(KeyError, match="source"):
        files.load("fees.yaml")


@pytest.mark.parametrize(
    ("document", "last"), [("policy_wording", 12), ("claims_manual", 14)]
)
def test_the_real_documents_sections_run_in_order_with_none_missed(document, last):
    numbers = [s["number"] for s in files.SECTIONS if s["document"] == document]
    assert numbers == list(range(last + 1))


def test_every_section_the_glossary_and_the_rules_cite_exists():
    held = {(section["document"], section["number"]) for section in files.SECTIONS}
    cited = {
        ("policy_wording", number)
        for term in files.TERMS
        for number in term["sections"]
    }
    for rule in files.RULES:
        for section in rule["sections"]:
            found = re.fullmatch(r"(Policy wording|Claims manual) (\d+)", section)
            assert found, section
            cited.add((found[1].lower().replace(" ", "_"), int(found[2])))
    assert cited <= held
