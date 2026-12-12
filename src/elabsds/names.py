"""Chemical names and CAS numbers: normalisation and comparison."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

# Words found in SDS file names that are not part of the chemical name.
NOISE = {
    "SDS", "MSDS", "SDB", "SAFETY", "DATA", "SHEET", "SHEETS", "DATASHEET", "SICHERHEITSDATENBLATT",
    "BETRIEBSANWEISUNG", "OPERATING", "INSTRUCTION", "INSTRUCTIONS", "EN", "DE", "ENGLISH", "GERMAN", "COPY",
}
UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "AE", "Ö": "OE", "Ü": "UE", "ß": "ss"})
# Lookarounds instead of \b, so that "_67-64-1" still matches ("_" is a word character).
CAS_RE = re.compile(r"(?<![\d-])(\d{2,7})-(\d{2})-(\d)(?![\d-])")
DATE_RE = re.compile(r"(?<!\d)(?:19|20)\d{2}[-_.]\d{2}[-_.]\d{2}(?!\d)")
PERCENT_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*%")
STEREO_RE = re.compile(r"\(\s*([+\-−–±])\s*\)")


def is_valid_cas(cas: str) -> bool:
    """The last digit of a CAS number is a checksum over the others, so most typos can be detected."""
    if not CAS_RE.fullmatch(cas):
        return False
    digits = cas.replace("-", "")
    total = sum(pos * int(d) for pos, d in enumerate(reversed(digits[:-1]), start=1))
    return total % 10 == int(digits[-1])


def find_cas(text: str) -> set[str]:
    """Every CAS number in the text whose checksum is correct."""
    return {c for c in ("-".join(m) for m in CAS_RE.findall(text)) if is_valid_cas(c)}


def words(text: str) -> list[str]:
    text = CAS_RE.sub(" ", DATE_RE.sub(" ", text.translate(UMLAUTS)))
    text = PERCENT_RE.sub(" ", text)
    return [w for w in re.sub(r"[^A-Z0-9]+", " ", text.upper()).split() if w not in NOISE]


def key(text: str) -> str:
    """Comparison key: 'Iron(III)-chloride en' -> 'IRONIIICHLORIDE'."""
    return "".join(words(text))


def qualifiers(text: str) -> frozenset[str]:
    """Concentration and optical rotation. The key ignores them, but they decide whether an SDS applies."""
    found = {f"{float(p.replace(',', '.')):g}%" for p in PERCENT_RE.findall(text)}
    found |= {"(-)" if s in "-−–" else f"({s})" for s in STEREO_RE.findall(text)}
    return frozenset(found)


def title_names(title: str) -> set[str]:
    """Keys a resource title stands for: the whole title, plus a trailing '(abbreviation)' and the part before it."""
    names = {key(title)}
    m = re.search(r"^(.+?)\s+\(([^()]{3,})\)\s*$", title)
    if m:
        names |= {key(m.group(1)), key(m.group(2))}
    return {n for n in names if len(n) >= 3}


def similarity(a: str, b: str) -> float:
    """Fuzzy score from 0 to 1. Only ever used to suggest a match for review."""
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return 0.0
    ratio = SequenceMatcher(None, "".join(wa), "".join(wb)).ratio()
    contained = 0.9 if set(wa) <= set(wb) or set(wb) <= set(wa) else 0.0
    return max(ratio, contained)
