"""Made-up data and a pretend eLabFTW server, for the demo and the tests. Nothing here is real lab data."""

from __future__ import annotations

import csv
import hashlib
import json
import re
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

API_KEY = "demo-key"

# id, title, CAS number as typed in the notebook
ITEMS = [
    (1, "ACETONE", "67-64-1"), (2, "ETHANOL", "64-17-5"), (3, "ETHANOL 70%", "64-17-5"), (4, "METHANOL", "67-56-1"),
    (5, "GLYCEROL", "56-81-5"), (6, "HYDROCHLORIC ACID", "7647-01-0"), (7, "SODIUM CHLORIDE", "7647-14-5"),
    (8, "IRON(III) CHLORIDE", "7705-08-0"), (9, "IRON(III) CHLORIDE HEXAHYDRATE", "10025-77-1"),
    (10, "OLEIC ACID", "112-80-1"), (11, "DIMETHYL SULFOXIDE (DMSO)", "67-68-5"), (12, "TOLUENE", "108-88-3"),
    (13, "SODIUM HYDROGEN CARBONATE", "144-55-8"), (14, "ACETONE", "67-64-1"),
    (15, "NITRIC ACID", "7697-37-3"),  # typo on purpose: the checksum does not fit
    (16, "DEMO BUFFER A", ""),
]
# file name, lines in the PDF, correct resource ids
DOCS = [
    ("Acetone en", ["Product name : Acetone", "CAS-No. : 67-64-1"], [1, 14]),
    ("Aceton de", ["Produktname : Aceton", "CAS-Nr. : 67-64-1"], [1, 14]),
    ("Ethanol en", ["Product name : Ethanol", "CAS-No. : 64-17-5"], [2]),
    ("Ethanol 70% en", ["Product name : Ethanol 70%", "CAS-No. : 64-17-5"], [3]),
    ("Methanol en", ["Product name : Methanol", "CAS-No. : 67-56-1"], [4]),
    ("Glycerin de", ["Produktname : Glycerin", "CAS-Nr. : 56-81-5"], [5]),
    ("Salzsäure de", ["Tätigkeit: Lösungsmittel Salzsäure", "Gefahren für Mensch und Umwelt"], [6]),
    ("Hydrochloric acid en", ["Work/Use: solvent Hydrochloric acid", "Hazards for humans"], [6]),
    ("Natriumchlorid de", ["Produktname : Natriumchlorid", "CAS-Nr. : 7647-14-5"], [7]),
    ("Iron(III) chloride en", ["Work/Use: synthesis Iron(III) chloride", "Hazards for humans"], [8]),
    ("Eisen(III)-chlorid Hexahydrat de", ["Produktname : Eisen(III)-chlorid Hexahydrat", "CAS-Nr. : 10025-77-1"], [9]),
    ("Ölsäure de", ["Tätigkeit: Lösungsmittel Ölsäure", "Gefahren für Mensch und Umwelt"], [10]),
    ("DMSO en", ["Product name : Dimethyl sulfoxide", "CAS-No. : 67-68-5"], [11]),
    ("Toluol de", ["Produktname : Toluol", "CAS-Nr. : 108-88-3"], [12]),
    ("Natriumbicarbonat de", ["Produktname : Natriumbicarbonat", "CAS-Nr. : 144-55-8"], [13]),
    ("Nitric acid en", ["Product name : Nitric acid", "CAS-No. : 7697-37-2"], [15]),
    ("Demo Buffer A en", ["Product name : Demo Buffer A"], [16]),
    ("Glycerol anhydrous grade", ["Product name : Glycerol anhydrous", "CAS-No. : 56-81-5"], [5]),
    ("Oelic acid en", ["Product name : Oleic acid"], [10]),                       # typo in the file name
    ("Toluene en", ["Product name : Xylene", "CAS-No. : 1330-20-7"], []),          # wrong content
    ("Methanol de", ["Produktname : Ethanol"], []),                               # wrong content, no CAS
    ("Iron(III) chloride de", ["Produktname : Eisen(III)-chlorid Hexahydrat"], [9]),  # wrong file name
    ("Hand sanitizer", ["Product name : Hand sanitizer", "CAS 64-17-5", "CAS 67-63-0"], []),  # mixture
    ("Ethanal en", ["Product name : Ethanal", "CAS-No. : 75-07-0"], []),          # looks like ethanol, is not
    ("Demo Buffer B en", ["Product name : Demo Buffer B"], []),                   # no resource for it
]


def make_pdf(lines: list[str]) -> bytes:
    """A minimal one-page PDF, so the project needs no PDF-writing library."""
    def esc(s: str) -> bytes:
        return re.sub(rb"([\\()])", rb"\\\1", s.encode("cp1252", "replace"))
    text = b"".join(b"(" + esc(s) + b") Tj T*\n" for s in lines)
    stream = b"BT /F1 12 Tf 18 TL 60 760 Td\n" + text + b"ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    out, offsets = b"%PDF-1.4\n", []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % n + obj + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 6\n0000000000 65535 f \n" + b"".join(b"%010d 00000 n \n" % o for o in offsets)
    return out + b"trailer << /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref


def items() -> list[dict]:
    return [{"id": i, "title": t, "category_title": "Chemical",
             "metadata": json.dumps({"extra_fields": {"CAS": {"type": "text", "value": cas}}})} for i, t, cas in ITEMS]


def write_samples(folder: Path) -> Path:
    """Write the sample PDFs and labels.csv. Returns the folder with the PDFs."""
    pdfs = folder / "documents"
    pdfs.mkdir(parents=True, exist_ok=True)
    for name, lines, _ in DOCS:
        (pdfs / f"{name}.pdf").write_bytes(make_pdf(["DEMO FILE - NOT A REAL SAFETY DATA SHEET", *lines]))
    with open(folder / "labels.csv", "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["document", "item_ids"])
        w.writerows([f"{n}.pdf", ";".join(map(str, ids)) or "none"] for n, _, ids in DOCS)
    return pdfs


def make_server(port: int = 0) -> ThreadingHTTPServer:
    """Pretend eLabFTW on this computer only. Attachments live in memory in `server.uploads`."""
    data = {i["id"]: i for i in items()}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, code: int, body) -> None:
            raw = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _route(self, body: bytes = b""):
            self.server.requests.append((self.command, self.path))
            if self.server.fail:
                return self._json(self.server.fail.pop(0), {})
            if self.headers.get("Authorization") != API_KEY:
                return self._json(403, {})
            u = urlparse(self.path)
            if u.path == "/api/v2/items":
                q = parse_qs(u.query)
                start, size = int(q["offset"][0]), int(q["limit"][0])
                page = list(data.values())[start:start + size]
                return self._json(200, [{k: v for k, v in i.items() if k != "metadata"} for i in page])
            m = re.fullmatch(r"/api/v2/items/(\d+)(/uploads)?", u.path)
            if not m or int(m[1]) not in data:
                return self._json(404, {})
            item_id = int(m[1])
            if not m[2]:
                return self._json(200, data[item_id])
            files = self.server.uploads.setdefault(item_id, [])
            if self.command == "GET":
                return self._json(200, files)
            msg = BytesParser(policy=HTTP).parsebytes(
                b"Content-Type: " + self.headers["Content-Type"].encode() + b"\r\n\r\n" + body)
            part = next(p for p in msg.iter_parts() if p.get_filename())
            files.append({"real_name": part.get_filename(),
                          "hash": hashlib.sha256(part.get_payload(decode=True)).hexdigest()})
            self._json(201, {})

        def do_GET(self):
            self._route()

        def do_POST(self):
            self._route(self.rfile.read(int(self.headers["Content-Length"])))

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.uploads, server.requests, server.fail = {}, [], []
    return server
