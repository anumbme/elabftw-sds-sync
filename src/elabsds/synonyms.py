"""Other names for a chemical, stored by CAS number.

A small German/English table ships with the package. `fetch` can add names from PubChem; it is
opt-in and sends nothing but CAS numbers.
"""

from __future__ import annotations

import json
import time
from importlib import resources
from pathlib import Path

import requests

PUBCHEM = "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/name/{cas}/synonyms/JSON"


def load(cache: Path | None = None) -> dict[str, list[str]]:
    table = json.loads(resources.files("elabsds").joinpath("data/synonyms.json").read_text(encoding="utf-8"))
    if cache and cache.exists():
        for cas, extra in json.loads(cache.read_text(encoding="utf-8")).items():
            table[cas] = table.get(cas, []) + extra
    return table


def fetch(cas_numbers: set[str], cache: Path, session=None, pause: float = 0.25) -> tuple[int, list[str]]:
    """Look up CAS numbers that are not cached yet. Returns (number added, CAS numbers that failed)."""
    session = session or requests.Session()
    known = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    added, failed = 0, []
    for cas in sorted(cas_numbers - known.keys()):
        try:
            r = session.get(PUBCHEM.format(cas=cas), timeout=30)
            if r.status_code == 404:
                known[cas] = []
                continue
            r.raise_for_status()
            known[cas] = r.json()["InformationList"]["Information"][0].get("Synonym", [])
            added += 1
        except (requests.RequestException, KeyError, IndexError, ValueError):
            failed.append(cas)
        time.sleep(pause)  # PubChem allows at most 5 requests per second
    cache.write_text(json.dumps(known, ensure_ascii=False, indent=1), encoding="utf-8")
    return added, failed
