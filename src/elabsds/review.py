"""Local review page: the PDF next to the suggested resource, with Approve and Reject."""

from __future__ import annotations

import json
import secrets
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import report

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><title>SDS review</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
:root{color-scheme:light dark;--line:#8886;--ok:#1f7a4d;--no:#b3372f}
*{box-sizing:border-box}body{margin:0;font:15px/1.5 system-ui,sans-serif;display:grid;grid-template-columns:minmax(300px,400px) 1fr;height:100vh}
aside{padding:24px;border-right:1px solid var(--line);overflow:auto}iframe{border:0;width:100%;height:100%}
h1{font-size:15px;margin:0 0 20px}dt{font-size:13px;opacity:.7;margin-top:16px}dd{margin:0;font-size:17px;overflow-wrap:anywhere}
.row{display:flex;gap:8px;margin:24px 0 12px}button{font:inherit;padding:8px 14px;border:1px solid var(--line);border-radius:6px;background:none;color:inherit;cursor:pointer}
.ok{background:var(--ok);color:#fff}.no{background:var(--no);color:#fff}button:focus-visible{outline:3px solid #4a90d9;outline-offset:2px}
@media(max-width:800px){body{grid-template-columns:1fr;grid-template-rows:auto 60vh;height:auto}aside{border:0}}
</style><aside><h1 id="count" aria-live="polite"></h1><div id="body"></div></aside><iframe id="pdf" title="Document"></iframe>
<script>
const token=__TOKEN__;let rows=[],at=0;const $=id=>document.getElementById(id);
function field(dl,label,value){const t=document.createElement('dt'),d=document.createElement('dd');t.textContent=label;d.textContent=value;dl.append(t,d)}
function show(){const open=rows.filter(r=>!r.done).length;$('count').textContent=open+' of '+rows.length+' left to review';
 const b=$('body');b.replaceChildren();if(!rows.length){b.textContent='Nothing to review.';return}
 const r=rows[at],dl=document.createElement('dl');field(dl,'Document',r.document);field(dl,'Suggested resource','#'+r.item_id+' '+r.item_title);
 field(dl,'Why it needs review',r.reason);field(dl,'Current answer',r.done?(r.approved==='yes'?'Approved':'Rejected'):'Open');b.append(dl);
 const add=(box,text,cls,fn)=>{const x=document.createElement('button');x.textContent=text;x.className=cls;x.onclick=fn;box.append(x)};
 const a=document.createElement('div');a.className='row';add(a,'Approve','ok',()=>save('yes'));add(a,'Reject','no',()=>save('no'));
 const n=document.createElement('div');n.className='row';add(n,'Previous','',()=>go(-1));add(n,'Next','',()=>go(1));b.append(a,n);
 const src='/pdf/'+r.index+'?t='+token;if($('pdf').getAttribute('src')!==src)$('pdf').src=src}
function go(d){at=(at+d+rows.length)%rows.length;show()}
async function save(v){const r=rows[at];const q=await fetch('/decide',{method:'POST',headers:{'X-Token':token},body:JSON.stringify({index:r.index,approved:v})});
 if(!q.ok){alert('Not saved. Is the review program still running?');return}r.approved=v;r.done=true;
 const next=rows.findIndex((x,i)=>i>at&&!x.done),any=rows.findIndex(x=>!x.done);at=next>=0?next:any>=0?any:at;show()}
fetch('/rows',{headers:{'X-Token':token}}).then(r=>r.json()).then(d=>{rows=d;at=Math.max(0,d.findIndex(r=>!r.done));show()})
</script></html>"""


def make_server(report_path: Path, port: int = 8765) -> ThreadingHTTPServer:
    rows = report.read(report_path)
    token = secrets.token_urlsafe(24)
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code: int, body: bytes, ctype: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _local_host(self) -> bool:  # stops other websites from reaching this page through DNS tricks
            return self.headers.get("Host") in (f"127.0.0.1:{self.server.server_port}",
                                                f"localhost:{self.server.server_port}")

        def do_GET(self):
            path, _, query = self.path.partition("?")
            if not self._local_host():
                return self._send(403, b"{}")
            if path == "/":
                return self._send(200, PAGE.replace("__TOKEN__", json.dumps(token)).encode(), "text/html; charset=utf-8")
            if token not in (self.headers.get("X-Token"), query.removeprefix("t=")):
                return self._send(403, b"{}")
            if path == "/rows":
                with lock:
                    data = [{"index": i, "document": r["document"], "item_id": r["item_id"], "reason": r["reason"],
                             "item_title": r["item_title"], "approved": r["approved"], "done": bool(r["reviewed_at"])}
                            for i, r in enumerate(rows) if r["decision"] == "review"]
                return self._send(200, json.dumps(data).encode())
            if path.startswith("/pdf/") and (n := path[5:]).isdigit() and int(n) < len(rows):
                f = Path(rows[int(n)]["path"])  # only files listed in the report can be opened
                if f.is_file():
                    return self._send(200, f.read_bytes(), "application/pdf")
            self._send(404, b"{}")

        def do_POST(self):
            if not self._local_host() or self.headers.get("X-Token") != token:
                return self._send(403, b"{}")
            try:
                data = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 10_000)))
                index, answer = data["index"], data["approved"]
                valid = type(index) is int and 0 <= index < len(rows) and answer in ("yes", "no") \
                    and rows[index]["decision"] == "review"
            except (ValueError, KeyError, TypeError):
                valid = False
            if self.path != "/decide" or not valid:
                return self._send(400, b"{}")
            with lock:
                rows[index]["approved"] = answer
                rows[index]["reviewed_at"] = datetime.now().isoformat(timespec="seconds")
                report.write(report_path, rows)
            self._send(200, b"{}")

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.token = token
    return server
