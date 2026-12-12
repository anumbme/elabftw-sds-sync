"""Decide which resource a document belongs to.

Each (document, resource) pair gets one decision:
  approve  two independent signals agree (name + CAS number, or name + product name in the PDF)
  review   plausible, but a person has to look at it
  none     nothing similar found
A wrong safety document is worse than a missing one, so every doubt ends in "review".
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from . import names
from .documents import Document

FUZZY_MIN = 0.80   # below this, do not even suggest the match
NAME_AGREE = 0.60  # how similar the names must be when only the CAS number matches


@dataclass
class Resource:
    id: int
    title: str
    cas: set[str]
    invalid_cas: set[str]

    @classmethod
    def from_api(cls, item: dict) -> Resource:
        meta = item.get("metadata") or {}
        if isinstance(meta, str):
            try:
                meta = json.loads(meta)
            except json.JSONDecodeError:
                meta = {}
        fields = (meta or {}).get("extra_fields") or {}
        raw = " ".join(str(f.get("value", "")) for n, f in fields.items()
                       if "CAS" in n.upper() and isinstance(f, dict))
        every = {"-".join(m) for m in names.CAS_RE.findall(raw)}
        valid = {c for c in every if names.is_valid_cas(c)}
        return cls(int(item["id"]), item["title"], valid, every - valid)


@dataclass
class Match:
    decision: str
    method: str
    document: Document
    resource: Resource | None
    score: float
    reason: str


class Matcher:
    def __init__(self, resources: list[Resource], synonyms: dict[str, list[str]] | None = None):
        self.resources = resources
        self.titles = {r.id: names.title_names(r.title) for r in resources}
        self.accepted = {
            r.id: self.titles[r.id] | {names.key(s) for c in r.cas for s in (synonyms or {}).get(c, [])
                                       if len(names.key(s)) >= 3}
            for r in resources}

    def match(self, doc: Document) -> list[Match]:
        k = names.key(doc.name)
        by_name = [r for r in self.resources if k in self.accepted[r.id]]
        if by_name:
            # One name, two different chemicals (e.g. an ambiguous synonym): never decide automatically.
            ambiguous = len({frozenset(r.cas) for r in by_name if r.cas}) > 1
            return [self._judge_name(doc, r, k, ambiguous) for r in by_name]

        by_cas = [r for r in self.resources if r.cas & doc.cas]
        if by_cas:
            return [self._judge_cas(doc, r) for r in by_cas]

        scored = sorted(((names.similarity(doc.name, r.title), r) for r in self.resources),
                        key=lambda x: (-x[0], x[1].id))
        if scored and scored[0][0] >= FUZZY_MIN:
            best = scored[0][0]
            return [Match("review", "fuzzy", doc, r, round(s, 3), "similar name only") for s, r in scored if s == best]
        return [Match("none", "none", doc, None, round(scored[0][0], 3) if scored else 0.0, "no similar resource")]

    def _judge_name(self, doc: Document, r: Resource, k: str, ambiguous: bool) -> Match:
        method = "name" if k in self.titles[r.id] else "synonym"

        def result(decision: str, reason: str) -> Match:
            return Match(decision, method, doc, r, 1.0, reason)

        if ambiguous:
            return result("review", "name fits resources with different CAS numbers")
        if problem := self._qualifier_problem(doc, r):
            return result("review", problem)
        if doc.cas and r.cas and not doc.cas & r.cas:
            return result("review", f"CAS conflict: document {_join(doc.cas)}, resource {_join(r.cas)}")
        if doc.product and not doc.cas & r.cas and not doc.confirms(self.accepted[r.id]):
            return result("review", f"file name fits, but the document is about '{doc.product}'")
        if doc.cas & r.cas:
            return result("approve", "name and CAS number agree")
        if doc.confirms(self.accepted[r.id]):
            return result("approve", "name agrees with file name and document content")
        return result("review", "file name fits, but the content does not confirm it")

    def _judge_cas(self, doc: Document, r: Resource) -> Match:
        score = max(names.similarity(doc.name, r.title), names.similarity(doc.product, r.title))
        decision, reason = "approve", "CAS number agrees and names are similar"
        if len(doc.cas) > 1:
            decision, reason = "review", "document lists several CAS numbers (mixture or kit?)"
        elif problem := self._qualifier_problem(doc, r):
            decision, reason = "review", problem
        elif score < NAME_AGREE:
            decision, reason = "review", "CAS number agrees, but the names differ"
        return Match(decision, "cas", doc, r, round(score, 3), reason)

    @staticmethod
    def _qualifier_problem(doc: Document, r: Resource) -> str:
        a, b = names.qualifiers(doc.name), names.qualifiers(r.title)
        return "" if a == b else f"concentration or isomer differs: document {_join(a)}, resource {_join(b)}"


def _join(values) -> str:
    return ", ".join(sorted(values)) or "not stated"
