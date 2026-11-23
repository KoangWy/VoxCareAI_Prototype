"""Build or check the policy corpus from the customer policy document.

    uv run python scripts/sync_policy_corpus.py           # check: exit 1 if policies.json drifted from the document
    uv run python scripts/sync_policy_corpus.py --write   # rebuild src/voxcare/domain/data/policies.json

``docs/policy/VOXCOM_CUSTOMER_POLICY.md`` is the single source of the VoxCom policy text (version 3.0-demo,
written to match the Specialised Project report of November 2026). Each clause is a ``### Clause X.Y — Title``
heading followed by a marker comment::

    <!-- policy id=POL-WAR-002 category=WARRANTY products=ALL brands=LG conditions="..." -->

and one or more paragraphs of text. The corpus file shipped with the package is generated from it, so the
assistant can only quote what the document says (guide §13.2: "the corpus cannot drift").
"""

from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DOCUMENT = ROOT / "docs" / "policy" / "VOXCOM_CUSTOMER_POLICY.md"
CORPUS = ROOT / "src" / "voxcare" / "domain" / "data" / "policies.json"

CORPUS_ID = "VOXCOM-DEMO-POLICY-V1"  # the corpus identifier of the design's envelopes; the version says what changed
VERSION = "3.0-demo"
HEADER = (
    "[Fictional VoxCom Demo Policy v3.0, Market: VN, Language: EN, Channel: Voice CSKH, Scope: Consumer Electronics]"
)
CATEGORIES = ("SHIPPING", "INSTALLATION", "WARRANTY", "RETURNS", "ORDERS", "SUPPORT")
PRODUCT_CATEGORIES = ("TV_AV", "REFRIGERATOR", "WASHING_MACHINE", "AIR_CONDITIONER", "KITCHEN")
BRANDS = ("Samsung", "LG", "Panasonic", "Electrolux", "Toshiba")

_HEADING = re.compile(r"^### (Clause \d+\.\d+) — (.+?)\s*$")
_MARKER = re.compile(r"^<!--\s*policy\s+(.*?)\s*-->\s*$")


class CorpusError(ValueError):
    pass


def _list_or_all(value: str, allowed: tuple[str, ...], field: str, clause: str) -> str | list[str]:
    if value == "ALL":
        return "ALL"
    items = [item.strip() for item in value.split(",") if item.strip()]
    unknown = [item for item in items if item not in allowed]
    if not items or unknown:
        raise CorpusError(f"{clause}: {field} {unknown or value!r} not in {allowed}")
    return items


def parse(document: str) -> list[dict[str, Any]]:
    clauses: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    body: list[str] = []

    def close() -> None:
        if current is None:
            return
        text = " ".join(" ".join(body).split())
        if not text:
            raise CorpusError(f"{current['clause_ref']}: no text")
        current["content_en"] = text
        clauses.append(current)

    for line in document.splitlines():
        heading = _HEADING.match(line)
        if heading or line.startswith("## ") or line.startswith("# "):
            close()
            current, body = None, []
            if heading:
                current = {"clause_ref": heading.group(1), "title": heading.group(2)}
            continue
        if current is None:
            continue
        marker = _MARKER.match(line.strip())
        if marker:
            fields = dict(part.split("=", 1) for part in shlex.split(marker.group(1)))
            ref = current["clause_ref"]
            missing = {"id", "category", "products", "brands", "conditions"} - set(fields)
            if missing:
                raise CorpusError(f"{ref}: marker misses {sorted(missing)}")
            if fields["category"] not in CATEGORIES:
                raise CorpusError(f"{ref}: category {fields['category']!r} not in {CATEGORIES}")
            current.update(
                policy_id=fields["id"],
                category=fields["category"],
                applicability_rules={
                    "market": "VN",
                    "channel": "VOICE_CSKH",
                    "product_categories": _list_or_all(fields["products"], PRODUCT_CATEGORIES, "products", ref),
                    "brands": _list_or_all(fields["brands"], BRANDS, "brands", ref),
                    "conditions": fields["conditions"],
                    "version_active": VERSION,
                },
            )
            continue
        if line.strip():
            body.append(line.strip())
    close()
    for clause in clauses:
        if "policy_id" not in clause:
            raise CorpusError(f"{clause['clause_ref']}: no policy marker")
    ids = [clause["policy_id"] for clause in clauses]
    if len(set(ids)) != len(ids):
        raise CorpusError("duplicate policy ids")
    return clauses


def build(document: str) -> dict[str, Any]:
    clauses = parse(document)
    counts = {category: sum(c["category"] == category for c in clauses) for category in CATEGORIES}
    return {
        "corpus_id": CORPUS_ID,
        "corpus_version": VERSION,
        "language": "en",
        "market": "VN",
        "channel": "VOICE_CSKH",
        "is_fictional": True,
        "notice": (
            "Fictional prototype demo business terms authored for the VoxCare prototype (VoxCom is a fictional "
            "retailer). These are not real business terms, manufacturer warranty terms, legal advice, statutory "
            "consumer rights, or a guarantee. Generated from docs/policy/VOXCOM_CUSTOMER_POLICY.md by "
            "scripts/sync_policy_corpus.py; edit the document, not this file."
        ),
        "scope_note": (
            f"{len(clauses)} clauses: "
            + ", ".join(f"{count} {category}" for category, count in counts.items())
            + ". Stored categories never include ALL. The policy decisions OPD-01..06 are decided (policy table 3.0, "
            "22 November 2026); their topics are answered with fixed lines written from the clauses."
        ),
        "clauses": [
            {
                "policy_id": clause["policy_id"],
                "clause_ref": clause["clause_ref"],
                "category": clause["category"],
                "title": clause["title"],
                "header": HEADER,
                "content_en": clause["content_en"],
                "source_reference": f"docs/policy/VOXCOM_CUSTOMER_POLICY.md {clause['clause_ref']}",
                "applicability_rules": clause["applicability_rules"],
                "corpus_id": CORPUS_ID,
                "clause_version": VERSION,
                "is_fictional": True,
            }
            for clause in clauses
        ],
    }


def render(corpus: dict[str, Any]) -> str:
    return json.dumps(corpus, ensure_ascii=False, indent=2) + "\n"


def main(argv: list[str]) -> int:
    try:
        expected = render(build(DOCUMENT.read_text(encoding="utf-8")))
    except CorpusError as exc:
        print(f"policy document error: {exc}", file=sys.stderr)
        return 1
    if "--write" in argv:
        CORPUS.write_text(expected, encoding="utf-8")
        print(f"wrote {CORPUS.relative_to(ROOT)} ({len(json.loads(expected)['clauses'])} clauses)")
        return 0
    actual = CORPUS.read_text(encoding="utf-8") if CORPUS.exists() else ""
    if actual.replace("\r\n", "\n") != expected:
        print("policies.json does not match the policy document; run with --write", file=sys.stderr)
        return 1
    print(f"policies.json matches the policy document ({len(json.loads(expected)['clauses'])} clauses)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
