import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from .engine import Store

PAGE = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Switchyard · Decision desk</title>
<style>body{font:16px system-ui;max-width:950px;margin:60px auto;padding:20px;background:#0c1720;color:#e0edf6}h1{font-size:44px}label{display:block;margin:20px 0 8px}input,textarea,select{box-sizing:border-box;width:100%;background:#152b39;color:#e0edf6;border:1px solid #4c6d80;border-radius:8px;padding:12px;font:inherit}textarea{height:130px}button{padding:13px 24px;background:#70d4be;border:0;border-radius:8px;margin-top:20px;cursor:pointer}pre{white-space:pre-wrap;background:#152b39;padding:24px;border-radius:12px}small{color:#96b5c9}</style>
<h1>Switchyard</h1><p>See why a feature decision was made.</p><small>Local evaluation desk · no subject identities retained in metrics</small>
<form id="form"><label for="flag">Feature</label><select id="flag"></select><label for="subject">Subject key</label><input id="subject" value="demo-user-42" required maxlength="512"><label for="attributes">Attributes (JSON)</label><textarea id="attributes">{"plan":"pro","region":"eu"}</textarea><button>Evaluate decision</button></form><h2>Decision trace</h2><pre id="result" aria-live="polite">Choose a feature and evaluate.</pre>
<script>fetch('/v1/flags').then(r=>r.json()).then(d=>d.flags.forEach(f=>{const o=document.createElement('option');o.textContent=f;o.value=f;document.querySelector('#flag').append(o)}));document.querySelector('#form').onsubmit=async e=>{e.preventDefault();try{const r=await fetch('/v1/evaluate',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({flag:document.querySelector('#flag').value,subject:document.querySelector('#subject').value,attributes:JSON.parse(document.querySelector('#attributes').value)})});document.querySelector('#result').textContent=JSON.stringify(await r.json(),null,2)}catch(err){document.querySelector('#result').textContent=String(err)}};</script></html>"""


def make_server(store, host="127.0.0.1", port=8080):
    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError("this unauthenticated demo service only binds to loopback")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass  # Avoid retaining request identities or attributes in access logs.

        def reply(self, status, payload, content_type="application/json"):
            raw = (
                payload.encode()
                if isinstance(payload, str)
                else json.dumps(payload).encode()
            )
            self.send_response(status)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            if self.path == "/":
                return self.reply(200, PAGE, "text/html")
            if self.path == "/health":
                return self.reply(
                    200, {"status": "ok", "revision": store.snapshot().revision}
                )
            if self.path == "/v1/flags":
                return self.reply(200, {"flags": store.snapshot().flags()})
            if self.path == "/v1/metrics":
                return self.reply(200, {"decisions": store.metrics()})
            self.reply(404, {"error": "not found"})

        def do_POST(self):
            if self.path != "/v1/evaluate":
                return self.reply(404, {"error": "not found"})
            if self.headers.get_content_type() != "application/json":
                return self.reply(415, {"error": "expected application/json"})
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 65536:
                    return self.reply(413, {"error": "body must be 1–65536 bytes"})
                self.connection.settimeout(5)
                data = json.loads(self.rfile.read(length))
                if not isinstance(data, dict):
                    raise ValueError("body must be an object")
                result = store.evaluate(
                    data["flag"], data["subject"], data.get("attributes")
                )
                self.reply(200, result)
            except KeyError:
                self.reply(400, {"error": "missing field or unknown feature"})
            except (ValueError, TypeError, TimeoutError):
                self.reply(400, {"error": "invalid evaluation request"})

    return ThreadingHTTPServer((host, port), Handler)


def main():
    parser = argparse.ArgumentParser(
        description="Switchyard local feature decision service"
    )
    parser.add_argument("config")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    server = make_server(Store(args.config), port=args.port)
    print(f"Switchyard listening on http://127.0.0.1:{server.server_port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
