"""Measure matching accuracy against labels made by a person.

Labels CSV: document,item_ids   (several ids separated by ";", "none" if no resource fits, empty = not labelled)
"""

from __future__ import annotations

import csv
import math
import random
from pathlib import Path

from . import names
from .documents import Document
from .matching import FUZZY_MIN, Matcher, Resource


def wilson(hits: int, total: int) -> tuple[float, float]:
    """95% confidence interval for a proportion; also sensible for small samples."""
    if not total:
        return 0.0, 1.0
    z, p = 1.96, hits / total
    centre = p + z * z / (2 * total)
    spread = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total))
    d = 1 + z * z / total
    return max(0.0, (centre - spread) / d), min(1.0, (centre + spread) / d)


def read_labels(path: Path) -> dict[str, set[int]]:
    labels = {}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            value = r["item_ids"].strip()
            if value:
                labels[r["document"]] = set() if value.lower() == "none" else {int(i) for i in value.split(";")}
    return labels


def write_template(docs: list[Document], path: Path, n: int, seed: int = 0) -> int:
    """A random sample to label by hand. It shows no suggestions, so they cannot influence the labels."""
    sample = random.Random(seed).sample(docs, min(n, len(docs)))
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["document", "item_ids", "path"])
        w.writerows([d.path.name, "", str(d.path)] for d in sample)
    return len(sample)


def evaluate(docs: list[Document], resources: list[Resource], synonyms: dict, labels: dict[str, set[int]]) -> list[dict]:
    docs = [d for d in docs if d.path.name in labels]
    if len({d.path.name for d in docs}) != len(docs):
        raise ValueError("Two documents share a file name, so the labels are ambiguous.")
    plain, full = Matcher(resources), Matcher(resources, synonyms)

    def fuzzy_only(d: Document) -> set[int]:
        score, best = max(((names.similarity(d.name, r.title), r.id) for r in resources), default=(0, 0))
        return {best} if score >= FUZZY_MIN else set()

    def approved(m: Matcher, decisions=("approve",)):
        return lambda d: {x.resource.id for x in m.match(d) if x.resource and x.decision in decisions}

    methods = {
        "fuzzy name only (baseline)": fuzzy_only,
        "rules without synonyms": approved(plain),
        "rules with synonyms": approved(full),
        "rules with synonyms + suggestions for review": approved(full, ("approve", "review")),
    }
    truth = {(d.path.name, i) for d in docs for i in labels[d.path.name]}
    out = []
    for name, predict in methods.items():
        pred = {(d.path.name, i) for d in docs for i in predict(d)}
        hits = len(pred & truth)
        low, high = wilson(hits, len(pred))
        out.append({"method": name, "pairs": len(pred), "correct": hits, "wrong": len(pred) - hits,
                    "precision": hits / len(pred) if pred else None, "precision_low": low, "precision_high": high,
                    "recall": hits / len(truth) if truth else None})
    return out


def as_table(results: list[dict], n_docs: int) -> str:
    def pct(x):
        return "-" if x is None else f"{x:.0%}"
    lines = [f"{n_docs} labelled documents", "",
             "| Method | Pairs | Wrong | Precision (95% CI) | Recall |", "| --- | --- | --- | --- | --- |"]
    lines += [f"| {r['method']} | {r['pairs']} | {r['wrong']} | {pct(r['precision'])} "
              f"({pct(r['precision_low'])}-{pct(r['precision_high'])}) | {pct(r['recall'])} |" for r in results]
    return "\n".join(lines)
