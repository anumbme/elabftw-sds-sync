"""Command line: demo, match, review, upload, synonyms, label, benchmark."""

from __future__ import annotations

import argparse
import configparser
import os
import sys
import threading
import webbrowser
from collections import Counter
from pathlib import Path

from . import benchmark, demo, documents, report, review, synonyms
from .client import ApiError, ElabClient
from .matching import Matcher, Resource


def load_config(path: Path) -> dict:
    cp = configparser.ConfigParser(interpolation=None)
    cp.read(path, encoding="utf-8-sig")
    return {
        "url": os.environ.get("ELAB_URL") or cp.get("elabftw", "url", fallback=""),
        "api_key": os.environ.get("ELAB_API_KEY") or cp.get("elabftw", "api_key", fallback=""),
        "category": cp.get("elabftw", "category", fallback="Chemical"),
        "comment": cp.get("elabftw", "comment", fallback="Safety document"),
        "folder": cp.get("documents", "folder", fallback=""),
    }


def load_resources(client: ElabClient, category: str) -> list[Resource]:
    # The list call leaves out the metadata (CAS number), so each resource is read once.
    return [Resource.from_api(client.get_item(i["id"])) for i in client.list_items(category)]


def run_match(client: ElabClient, folder: Path, category: str, table: dict, out: Path) -> list[dict]:
    resources = load_resources(client, category)
    matcher = Matcher(resources, table)
    docs = documents.scan(folder)
    rows = report.to_rows([m for d in docs for m in matcher.match(d)])
    if out.exists():  # keep earlier review answers, as long as the file content is still the same
        answers = {(r["sha256"], r["item_id"]): r for r in report.read(out) if r["reviewed_at"]}
        for r in rows:
            old = answers.get((r["sha256"], str(r["item_id"])))
            if old and r["decision"] == "review":
                r["approved"], r["reviewed_at"] = old["approved"], old["reviewed_at"]
    report.write(out, rows)
    count = Counter(r["decision"] for r in rows)
    print(f"{len(docs)} documents, {len(resources)} resources")
    print(f"  approve: {count['approve']} pairs   review: {count['review']} pairs   no match: {count['none']} documents")
    for r in resources:
        if r.invalid_cas:
            print(f"  CAS number with a typo: #{r.id} {r.title}: {', '.join(sorted(r.invalid_cas))}")
    print(f"Report: {out}")
    return rows


def print_results(results: list[dict]) -> int:
    for r in results:
        print(f"  [{r['status']:8}] {r['document']} -> #{r['item_id']} {r['item_title']} ({r['detail']})")
    count = Counter(r["status"] for r in results)
    print("Summary:", ", ".join(f"{k}={v}" for k, v in count.items()) or "nothing approved")
    return 1 if count["error"] else 0


def serve_review(path: Path, port: int) -> None:
    server = review.make_server(path, port)
    url = f"http://127.0.0.1:{server.server_port}/"
    print(f"Review page: {url}   (stop with Ctrl+C)")
    webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def cmd_demo(args) -> int:
    folder = Path(args.folder)
    pdfs = demo.write_samples(folder)
    server = demo.make_server()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        client = ElabClient(f"http://127.0.0.1:{server.server_port}", demo.API_KEY)
        table = synonyms.load()
        print("1. Match")
        rows = run_match(client, pdfs, "Chemical", table, folder / "report.csv")
        print("\n2. Upload to the pretend server")
        code = print_results(report.upload_rows(client, rows, "demo", True, folder / "upload_log.csv"))
        print("\n3. Accuracy on the made-up sample (not a real-world result)")
        labels = benchmark.read_labels(folder / "labels.csv")
        docs = documents.scan(pdfs)
        print(benchmark.as_table(benchmark.evaluate(docs, load_resources(client, ""), table, labels), len(docs)))
        print(f"\nNext: python -m elabsds review --report \"{folder / 'report.csv'}\"")
        return code
    finally:
        server.shutdown()
        server.server_close()


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # Windows consoles may not use UTF-8
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="elabsds", description="Match safety documents to eLabFTW resources.")
    p.add_argument("--config", default="config.ini")
    p.add_argument("--synonyms", default="synonyms_cache.json", help="file with names fetched from PubChem")
    sub = p.add_subparsers(dest="cmd", required=True)

    def add(name, text, **arguments):
        s = sub.add_parser(name, help=text)
        for flag, kw in arguments.items():
            s.add_argument("--" + flag.replace("_", "-"), **kw)

    rep = {"default": "report.csv"}
    add("demo", "run everything on made-up data", folder={"default": "demo"})
    add("match", "compare documents with eLabFTW and write the report", docs={}, report=rep)
    add("review", "open the local review page", report=rep, port={"type": int, "default": 8765})
    add("upload", "attach approved documents (dry run unless --apply)", report=rep, limit={"type": int},
        apply={"action": "store_true"}, log={"default": "upload_log.csv"})
    add("synonyms", "fetch more names from PubChem (sends CAS numbers only)")
    add("label", "write a random sample to label by hand", docs={}, n={"type": int, "default": 200},
        out={"default": "labels.csv"})
    add("benchmark", "measure accuracy against your labels", docs={}, labels={"default": "labels.csv"})
    args = p.parse_args(argv)

    try:
        if args.cmd == "demo":
            return cmd_demo(args)
        if args.cmd == "review":
            serve_review(Path(args.report), args.port)
            return 0
        cfg = load_config(Path(args.config))
        cache = Path(args.synonyms)
        if args.cmd in ("match", "label", "benchmark"):
            folder = args.docs or cfg["folder"]
            if not folder:
                p.error("give the document folder with --docs or in config.ini")
        if args.cmd == "label":
            if Path(args.out).exists():
                p.error(f"{args.out} exists already; your labels would be overwritten")
            n = benchmark.write_template(documents.scan(Path(folder)), Path(args.out), args.n)
            print(f"{n} documents to label in {args.out}")
            return 0
        client = ElabClient(cfg["url"], cfg["api_key"])
        if args.cmd == "match":
            run_match(client, Path(folder), cfg["category"], synonyms.load(cache), Path(args.report))
        elif args.cmd == "upload":
            results = report.upload_rows(client, report.read(Path(args.report)), cfg["comment"], args.apply,
                                         Path(args.log), args.limit)
            if not args.apply:
                print("DRY RUN - add --apply to upload")
            return print_results(results)
        elif args.cmd == "synonyms":
            cas = {c for r in load_resources(client, cfg["category"]) for c in r.cas}
            added, failed = synonyms.fetch(cas, cache)
            print(f"{added} CAS numbers looked up, {len(failed)} failed")
        elif args.cmd == "benchmark":
            labels = benchmark.read_labels(Path(args.labels))
            docs = documents.scan(Path(folder))
            results = benchmark.evaluate(docs, load_resources(client, cfg["category"]), synonyms.load(cache), labels)
            print(benchmark.as_table(results, len(labels)))
        return 0
    except (ApiError, OSError, ValueError) as ex:
        print(f"Error: {ex}", file=sys.stderr)
        return 1
