"""The CSV report that connects matching, review and upload."""

from __future__ import annotations

import csv
import os
from datetime import datetime
from pathlib import Path

from .client import ApiError, ElabClient
from .documents import sha256
from .matching import Match

FIELDS = ["approved", "decision", "document", "item_id", "item_title", "method", "score", "reason",
          "reviewed_at", "sha256", "path"]
LOG_FIELDS = ["time", "status", "document", "item_id", "item_title", "detail"]


def to_rows(matches: list[Match]) -> list[dict]:
    return [{
        "approved": "yes" if m.decision == "approve" else "",
        "decision": m.decision,
        "document": m.document.path.name,
        "item_id": m.resource.id if m.resource else "",
        "item_title": m.resource.title if m.resource else "",
        "method": m.method, "score": m.score, "reason": m.reason, "reviewed_at": "",
        "sha256": m.document.sha256, "path": str(m.document.path),
    } for m in matches]


def write(path: Path, rows: list[dict], fields: list[str] = FIELDS) -> None:
    tmp = path.with_name(path.name + ".tmp")  # write fully, then swap: a crash cannot leave half a report
    with open(tmp, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    os.replace(tmp, path)


def read(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def _is_attached(uploads: list[dict], digest: str, name: str) -> bool:
    if any(u.get("hash") == digest for u in uploads):
        return True
    # Older servers may not send a hash; then the file name is the only evidence.
    return any(u.get("real_name") == name and not u.get("hash") for u in uploads)


def upload_rows(client: ElabClient, rows: list[dict], comment: str, apply: bool, log: Path,
                limit: int | None = None) -> list[dict]:
    """Attach approved rows. Safe to repeat: files that are already attached are skipped."""
    todo = [r for r in rows if r["approved"] == "yes" and r["item_id"]][:limit]
    results = []
    for r in todo:
        path, item_id = Path(r["path"]), int(r["item_id"])
        try:
            if not path.exists():
                status, detail = "error", "file not found"
            elif sha256(path) != r["sha256"]:
                status, detail = "error", "file changed after matching - run match again"
            else:
                uploads = client.list_uploads(item_id)
                if _is_attached(uploads, r["sha256"], path.name):
                    status, detail = "skipped", "already attached"
                elif any((u.get("real_name") or "").lower() == path.name.lower() for u in uploads):
                    status, detail = "conflict", "a different file with this name is attached"
                elif not apply:
                    status, detail = "dry-run", "would be attached"
                else:
                    client.upload(item_id, path, comment)
                    ok = _is_attached(client.list_uploads(item_id), r["sha256"], path.name)
                    status, detail = ("uploaded", "verified") if ok else ("error", "not listed after upload")
        except ApiError as ex:
            status, detail = "error", str(ex)
        entry = {"time": datetime.now().isoformat(timespec="seconds"), "status": status, "document": path.name,
                 "item_id": item_id, "item_title": r["item_title"], "detail": detail}
        results.append(entry)
        if apply:  # log line by line, so nothing is lost if the run stops
            is_new = not log.exists()
            with open(log, "a", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=LOG_FIELDS)
                if is_new:
                    w.writeheader()
                w.writerow(entry)
    return results
