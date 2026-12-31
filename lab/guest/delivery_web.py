"""delivery_web.py: a page with the kinds of field a browser has (input, textarea, contenteditable, password, search),
each reporting what it holds. The lab says which field has the caret by writing its id to /tmp/lab-dweb.focus;
the page asks five times a second. Values go to /tmp/lab-dweb.jsonl as {"t", "id", "v"}."""
import http.server, json, time
PAGE = b"""<!doctype html><meta charset=utf-8><title>lab fields</title>
<style>body{font:16px sans-serif;margin:8px}input,textarea,div.e{display:block;width:94vw;margin:4px 0;font-size:16px}
textarea,div.e{height:22vh;border:1px solid #888;overflow:auto}</style>
<input id=input type=text><input id=password type=password><input id=search type=search>
<textarea id=textarea></textarea><div id=editable class=e contenteditable=true></div>
<script>
const ids=['input','password','search','textarea','editable'];let last='';
const val=e=>e.isContentEditable?e.innerText:e.value;
const send=e=>fetch('/v?id='+e.id,{method:'POST',body:val(e)});
for(const i of ids){const e=document.getElementById(i);e.addEventListener('input',()=>send(e));}
async function tick(){try{const want=(await (await fetch('/focus')).text()).trim();
 if(want&&ids.includes(want)){const e=document.getElementById(want);
  if(document.activeElement!==e){e.focus();if(e.isContentEditable){const r=document.createRange();r.selectNodeContents(e);r.collapse(false);const s=getSelection();s.removeAllRanges();s.addRange(r);}}
  if(want!==last){last=want;fetch('/focused?id='+want+'&has='+document.hasFocus(),{method:'POST',body:''});}}
 }catch(x){} setTimeout(tick,200);}
tick();
// /busy says "MS EVERY": the page's own script then keeps it busy for MS of every EVERY milliseconds.
async function busy(){let every=1000;try{const [ms,n]=(await (await fetch('/busy')).text()).trim().split(' ').map(Number);
 if(ms){every=n;const end=performance.now()+ms;while(performance.now()<end);}}catch(x){} setTimeout(busy,every);}
busy();
</script>"""
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path in ("/focus", "/busy"):
            try: body = open("/tmp/lab-dweb" + self.path.replace("/", ".")).read().encode()
            except OSError: body = b""
            self.send_response(200); self.send_header("Content-Type", "text/plain"); self.send_header("Cache-Control", "no-store"); self.end_headers(); self.wfile.write(body); return
        self.send_response(200); self.send_header("Content-Type", "text/html"); self.end_headers(); self.wfile.write(PAGE)
        open("/tmp/lab-dweb.loaded", "a").write("x")
    def do_POST(self):
        v = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8", "replace")
        ident = self.path.split("id=")[-1].split("&")[0]
        with open("/tmp/lab-dweb.jsonl", "a") as f:
            f.write(json.dumps({"t": time.monotonic(), "id": ident, "v": v, "what": self.path.split("?")[0]}) + "\n")
        self.send_response(204); self.end_headers()
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", 8766), H).serve_forever()
