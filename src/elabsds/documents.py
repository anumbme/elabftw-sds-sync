"""Read what a safety document says about itself."""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader

from . import names

logging.getLogger("pypdf").setLevel(logging.CRITICAL)

PRODUCT_RE = re.compile(
    r"(?:Product name|Trade name|Produktname|Produktbezeichnung|Handelsname)\s*:\s*(.+?)\s*"
    r"(?=\n|Product Number|Produktnummer|CAS\b|$)", re.IGNORECASE)
# Operating instructions name the use first: "Work/Use: solvent Acetone"
USE_RE = re.compile(
    r"(?:T[äa]tigkeit|Work\s*/\s*Use)\s*:\s*(.+?)\s*(?=\n|Gefahren f|Hazards? for|$)", re.IGNORECASE)


@dataclass
class Document:
    path: Path
    sha256: str
    cas: set[str] = field(default_factory=set)
    product: str = ""          # product name printed in an SDS
    use: str = ""              # "use + substance" line of an operating instruction
    readable: bool = True

    @property
    def name(self) -> str:
        return re.sub(r"\s*\(\d+\)$", "", self.path.stem)  # browser copies: "acetone (1).pdf"

    def confirms(self, accepted: set[str]) -> bool:
        """Does the document itself name the substance?

        Whole names only. Searching the full text would find "ethanol" inside "methanol", and
        "iron(III) chloride" inside "iron(III) chloride hexahydrate".
        """
        if self.product:
            return names.key(self.product) in accepted
        w = names.words(self.use)
        return any("".join(w[n:]) in accepted for n in range(min(5, len(w))))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_document(path: Path) -> Document:
    doc = Document(path, sha256(path), cas=names.find_cas(path.stem))
    try:
        reader = PdfReader(str(path))
        text = "\n".join(page.extract_text() or "" for page in reader.pages[:2])
    except Exception:  # damaged or encrypted: matched by file name only, so it always goes to review
        text = ""
    doc.readable = bool(text.strip())
    doc.cas |= names.find_cas(text)
    if m := PRODUCT_RE.search(text):
        doc.product = m.group(1)
    if m := USE_RE.search(text):
        doc.use = m.group(1)
    return doc


def scan(folder: Path) -> list[Document]:
    if not folder.is_dir():
        raise FileNotFoundError(f"Document folder not found: {folder}")
    paths = sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")
    return [read_document(p) for p in paths]
