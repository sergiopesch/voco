"""Browser target: a page whose textarea reports what it holds."""
import http.server, json, time
PAGE = b"""<!doctype html><title>lab field</title><textarea id=a autofocus style="width:95vw;height:80vh;font-size:20px"></textarea>
<script>a.focus();a.oninput=()=>fetch('/v',{method:'POST',body:a.value})</script>"""
EDIT = b"""<!doctype html><title>lab field</title><div id=a contenteditable style="width:95vw;height:80vh;font-size:20px;border:1px solid"></div>
<script>a.focus();a.oninput=()=>fetch('/v',{method:'POST',body:a.innerText})</script>"""
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(EDIT if "edit" in self.path else PAGE)
        open("/tmp/lab-web.loaded", "a").write("x")
    def do_POST(self):
        v = self.rfile.read(int(self.headers["Content-Length"])).decode()
        open("/tmp/lab-web.jsonl", "a").write(json.dumps({"t": time.monotonic(), "v": v}) + "\n")
        self.send_response(204); self.end_headers()
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", 8765), H).serve_forever()
