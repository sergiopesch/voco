"""The update check against a GitHub that is unreachable, slow, wrong or hostile, and the promise that nothing is
downloaded unless the person chooses Install update. GitHub's names are pointed at a stand-in inside the computer
(/etc/hosts, a certificate authority of the lab in the system's trust), which answers as told and records every
request it gets: which name, which path, which headers. Nothing leaves the computer."""
import json, re, time
import vmlib as L
import scenarios.settings_common as S

NAMES = "api.github.com github.com release-assets.githubusercontent.com objects.githubusercontent.com codeload.github.com raw.githubusercontent.com"
API = "/repos/sergiopesch/voco/releases?per_page=12"
LOG, MODE = "/tmp/lab-gh.log", "/tmp/lab-gh-mode"

SERVER = r'''
import http.server, json, os, socketserver, ssl, sys, time
VERSION = sys.argv[1]
def release(tag, pre=False, name=None):
    return {"tag_name": tag, "name": name or tag, "draft": False, "prerelease": pre, "published_at": "2026-12-01T00:00:00Z", "html_url": "https://example.invalid/not-used", "assets": [{"name": "x.deb", "browser_download_url": "https://example.invalid/x.deb"}]}
class H(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def note(self, mode):
        with open("/tmp/lab-gh.log", "a") as f:
            f.write(json.dumps({"t": time.time(), "mode": mode, "method": self.command, "host": (self.headers.get("Host") or "").split(":")[0], "path": self.path, "headers": dict(self.headers)}) + "\n")
    def send(self, status, body, kind="application/json; charset=utf-8", length=None):
        self.send_response(status); self.send_header("Content-Type", kind); self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Content-Length", str(len(body) if length is None else length)); self.send_header("Connection", "close"); self.end_headers()
        self.wfile.write(body); self.wfile.flush()
    def do_OPTIONS(self):
        self.note("options"); self.send_response(204); self.send_header("Access-Control-Allow-Origin", "*"); self.send_header("Access-Control-Allow-Headers", "*"); self.send_header("Content-Length", "0"); self.end_headers()
    def do_HEAD(self): self.do_GET()
    def do_POST(self): self.do_GET()
    def do_GET(self):
        try: mode = open("/tmp/lab-gh-mode").read().strip()
        except OSError: mode = "current"
        self.note(mode); self.close_connection = True
        host = (self.headers.get("Host") or "").split(":")[0]
        if self.path == "/lab-check": return self.send(404, b"{}")
        if host != "api.github.com":          # a download: never the real thing
            if mode == "slow-download":
                self.send(200, b"x" * 1000, "application/octet-stream", 50_000_000); time.sleep(120); return
            return self.send(200, b"this is not a release of VOCO\n", "application/octet-stream")
        if mode == "current": return self.send(200, json.dumps([release("voco." + VERSION)]).encode())
        if mode == "newer": return self.send(200, json.dumps([release("voco.2099.1.1"), release("voco." + VERSION)]).encode())
        if mode == "beta": return self.send(200, json.dumps([release("voco.2099.2.1-beta.1", True), release("voco." + VERSION)]).encode())
        if mode == "hostile":
            evil = [release("voco.2099.1.1/../../evil"), release("voco.2099.1.1\nx"), release("v2099.1.1"), release("VOCO.2099.1.1"), release("voco.2099.1.1" + "9" * 80),
                    {"tag_name": 5, "draft": False, "prerelease": False}, None, "voco.2099.1.1"]
            return self.send(200, json.dumps(evil).encode())
        if mode == "markup": return self.send(200, json.dumps([release("voco.2099.9.9", name="<img src=x onerror=alert(1)><script>document.title='pwned'</script>" + "A" * 5000)]).encode())
        if mode == "403": return self.send(403, b'{"message":"API rate limit exceeded for 203.0.113.7. (But here\'s the good news: Authenticated requests get a higher rate limit.)","documentation_url":"https://docs.github.com/rest/overview/resources-in-the-rest-api#rate-limiting"}')
        if mode == "500": return self.send(500, b"<html>Unicorn!</html>", "text/html")
        if mode == "html": return self.send(200, b"<html><body>Sign in to the hotel's Wi-Fi to continue</body></html>", "text/html")
        if mode == "empty": return self.send(200, b"")
        if mode == "object": return self.send(200, b'{"message": "Moved"}')
        if mode == "cut": return self.send(200, b'[{"tag_name": "voco.2099.1.1", "draft": fal')
        if mode == "redirect":
            self.send_response(302); self.send_header("Location", "https://github.com/login?return_to=x"); self.send_header("Access-Control-Allow-Origin", "*"); self.send_header("Content-Length", "0"); self.end_headers(); return
        if mode == "huge":
            body = json.dumps([release("voco." + VERSION, name="x" * 1000)] * 30000).encode(); return self.send(200, body)
        if mode == "slow-headers": time.sleep(45); return self.send(200, json.dumps([release("voco." + VERSION)]).encode())
        if mode == "slow-body":
            body = json.dumps([release("voco." + VERSION)]).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Access-Control-Allow-Origin", "*"); self.send_header("Content-Length", str(len(body))); self.end_headers()
            self.wfile.write(body[:20]); self.wfile.flush(); time.sleep(600); return
        if mode == "reset": self.connection.close(); return
        self.send(404, b'{"message":"Not Found"}')
class S(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True; allow_reuse_address = True
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain("/root/lab-gh/server.crt", "/root/lab-gh/server.key")
s = S(("127.0.0.1", 443), H); s.socket = ctx.wrap_socket(s.socket, server_side=True); s.serve_forever()
'''

SETUP = r'''
set -e; mkdir -p /root/lab-gh; cd /root/lab-gh
if [ ! -s ca.crt ]; then
  openssl req -x509 -newkey rsa:2048 -nodes -days 30 -keyout ca.key -out ca.crt -subj "/CN=Lab stand-in authority" -addext "basicConstraints=critical,CA:TRUE" -addext "keyUsage=critical,keyCertSign,cRLSign" 2>/dev/null
  openssl req -newkey rsa:2048 -nodes -keyout server.key -out server.csr -subj "/CN=api.github.com" 2>/dev/null
  printf 'subjectAltName=%s\nbasicConstraints=CA:FALSE\nkeyUsage=digitalSignature,keyEncipherment\nextendedKeyUsage=serverAuth\n' "$(echo NAMES | sed 's/[^ ]*/DNS:&/g; s/ /,/g')" > ext
  openssl x509 -req -in server.csr -CA ca.crt -CAkey ca.key -CAcreateserial -days 30 -out server.crt -extfile ext 2>/dev/null
fi
if command -v update-ca-certificates >/dev/null; then cp ca.crt /usr/local/share/ca-certificates/lab-standin.crt; update-ca-certificates >/dev/null 2>&1
else cp ca.crt /etc/pki/ca-trust/source/anchors/lab-standin.crt; update-ca-trust; fi
grep -q lab-standin /etc/hosts || printf '127.0.0.1 NAMES # lab-standin\n' >> /etc/hosts
systemctl stop lab-gh 2>/dev/null || true; systemctl reset-failed lab-gh 2>/dev/null || true
systemd-run -q --unit=lab-gh python3 /root/lab-gh/server.py VERSION
sleep 1.5; getent hosts api.github.com; curl -sS -m 8 -o /dev/null -w 'stand-in answers: %{http_code}\n' "https://api.github.com/lab-check" || echo CURL-FAILED
'''.replace("NAMES", NAMES)

TEARDOWN = r'''
systemctl stop lab-gh 2>/dev/null; sed -i '/lab-standin/d' /etc/hosts
rm -f /usr/local/share/ca-certificates/lab-standin.crt /etc/pki/ca-trust/source/anchors/lab-standin.crt
if command -v update-ca-certificates >/dev/null; then update-ca-certificates --fresh >/dev/null 2>&1; else update-ca-trust; fi
getent hosts api.github.com | head -2
'''


def mode(name): L.sh(f"printf '%s' {name} > {MODE}; chmod 644 {MODE}")
def requests(clear=False):
    """What the stand-in was asked since the log was last cleared: [(host, path, user agent)]."""
    out = L.sh(f"cat {LOG} 2>/dev/null" + (f"; : > {LOG}" if clear else ""), keep=200000)[1]
    got = []
    for l in out.splitlines():
        try: r = json.loads(l)
        except ValueError: continue
        if r["path"] != "/lab-check": got.append(r)
    return got
def brief(reqs): return [(r["method"], r["host"], r["path"][:90]) for r in reqs]
def only_the_check(reqs): return all(r["host"] == "api.github.com" and r["path"] == API and r["method"] == "GET" for r in reqs)
def status(got=None):
    got = got if got is not None else S.rows()
    return " / ".join(r["text"] for r in got if r["role"] == "status bar" and r["text"])
def checking(got=None): return any(r["role"] == "push button" and r["name"].startswith("Checking") for r in (got if got is not None else S.rows()))
# What a browser engine says of its own errors: no person should have to read these in Settings.
ENGINE = re.compile(r"load failed|json|unexpected|expected pattern|syntaxerror|typeerror|undefined|not an object|iterable|is not a function|cancelled", re.I)
def cache(): return L.me(f"cat {S.C}/update-cache.json 2>&1 | head -c 600")[1]


def check_now(label, seconds=40):
    """Presses Check for updates and waits for its end. Returns (seconds it took or None if it never ended, what Settings says)."""
    requests(True)
    if not S.press("Check for updates", "push button", 0, 8): return None, "no Check for updates button: " + status()
    t = time.monotonic(); time.sleep(.6)
    ended = L.wait(f"{label}: the check to end", lambda: not checking(), seconds, 1)
    return (time.monotonic() - t if ended else None), status()


def run(P):
    S.stop_voco(); L.me(f"rm -f {S.C}/update-cache.json")
    L.sh("mkdir -p /root/lab-gh; cat > /root/lab-gh/server.py", stdin=SERVER)
    rc, out = S.bash(SETUP.replace("VERSION", L.VERSION), root=True, timeout=120); L.log("stand-in:", out[-400:])
    if "stand-in answers: 404" not in out:
        L.check("the lab's stand-in for GitHub answers inside the computer", False, out[-600:]); S.bash(TEARDOWN, root=True); S.restore(); return
    try: body(P)
    finally:
        L.log(S.bash(TEARDOWN, root=True, timeout=120)[1][-200:]); L.me(f"rm -f {S.C}/update-cache.json"); S.restore()


def body(P):
    # 1. The switch for the check at startup: off means no request at all, on any launch.
    mode("newer"); requests(True)
    S.restore({"automaticUpdateChecks": False}); time.sleep(14)
    S.open_settings("Updates"); time.sleep(4); got = requests()
    L.check("Updates: with the startup check switched off VOCO asks GitHub nothing, at startup or when Settings opens", not got, f"{brief(got)} | {status()}")
    took, said = check_now("a newer release")
    got = requests(); L.q.shot("updates-newer")
    L.check("Updates: Check for updates asks GitHub's releases list once and nothing else", took is not None and len(got) == 1 and only_the_check(got), f"{took} s; {said}; {brief(got)}")
    L.check("Updates: a newer release is offered with Install update, and still nothing is downloaded", "2099.1.1" in said and any(r["name"] == "Install update" for r in S.rows()) and only_the_check(requests()), f"{said} | buttons {[r['name'] for r in S.rows() if r['role'] == 'push button'][-8:]}")
    if got:
        h = got[0]["headers"]; host = L.me("hostname")[1].strip()
        private = [k for k, v in h.items() if any(w and w.lower() in f"{k} {v}".lower() for w in ("tester", "alex", "rivers", host)) or k.lower() in ("cookie", "authorization")]
        L.check("Updates: the request carries no name, cookie or token", not private, json.dumps(h)[:900])
    S.hide()

    # 2. On: one request at startup, the answer kept for six hours, nothing downloaded while the release waits.
    S.stop_voco(); L.me(f"rm -f {S.C}/update-cache.json"); requests(True); S.notices_start()
    S.restore(); time.sleep(16); first = requests()
    L.check("Updates: the startup check asks GitHub's releases list once and downloads nothing", len(first) == 1 and only_the_check(first), f"{brief(first)} | told: {S.notices()[:300]} | {cache()[:300]}")
    time.sleep(45); S.open_settings("Updates"); time.sleep(3); S.hide(); time.sleep(2); idle = requests()
    L.check("Updates: a minute with an update waiting, Settings opened and closed: still nothing downloaded", len(idle) == len(first) and only_the_check(idle), str(brief(idle)))
    requests(True); S.stop_voco(); S.start_voco(); time.sleep(14); again = requests()
    L.check("Updates: a second start within six hours uses the saved answer and asks nothing", not again, str(brief(again)))

    # 3. GitHub wrong, slow or hostile: each check must end with a plain reason and leave the button usable.
    if not S.open_settings("Updates"): return L.check("Updates: Settings opens", False)
    reasons = {}
    for m, what, limit in (("403", "GitHub refuses (rate limit)", 12), ("500", "GitHub fails", 12), ("html", "a sign-in page answers instead of GitHub", 12), ("empty", "an empty answer", 12),
                           ("object", "an answer that is no list", 12), ("cut", "an answer cut off", 12), ("redirect", "a redirect elsewhere", 12), ("reset", "a connection closed at once", 12),
                           ("hostile", "release names that are no VOCO releases", 12), ("huge", "a 30 MB answer", 40), ("slow-headers", "a server that never answers", 25), ("current", "the installed release is the latest", 12)):
        mode(m); took, said = check_now(what, limit + 20); got = requests(); reasons[what] = said
        ok = took is not None and took <= limit + 3 and bool(said) and only_the_check(got) and "pwned" not in json.dumps(S.rows()) and not any(r["name"] == "Install update" for r in S.rows())
        L.check(f"Updates: {what}: the check ends with a reason, offers nothing and downloads nothing", ok, f"{'never ended' if took is None else f'{took:.0f} s'}; Settings says: {said!r}; requests {brief(got)}")
        if took is None:
            L.q.shot("updates-stuck-" + m); S.stop_voco(); L.me(f"rm -f {S.C}/update-cache.json"); S.restore({"automaticUpdateChecks": False}); S.open_settings("Updates")
    mode("markup"); took, said = check_now("a real release whose title is markup"); got = S.rows()
    L.check("Updates: a release whose title is markup is offered by its version alone", "2099.9.9" in said and "pwned" not in json.dumps(got) and "<img" not in json.dumps(got), f"{said!r}; {S.said(got)[-300:]}")
    mode("current"); check_now("the installed release again")
    L.check("Updates: after all of it VOCO's window is its own page still", any(r["name"] == "Check for updates" for r in S.rows()), status())

    # 4. The answer's headers arrive, then nothing more.
    mode("slow-body"); took, said = check_now("an answer that stops after its first bytes", 75); got = S.rows()
    L.check("Updates: an answer that stalls after its headers ends in a timeout like one that never starts", took is not None, f"{'still Checking… after 75 s' if took is None else f'{took:.0f} s'}; Settings says: {said!r}")
    if took is None:
        L.q.shot("updates-stalled")
        mode("current"); S.hide(); time.sleep(1); S.open_settings("Updates"); time.sleep(2)
        L.note("Updates: the stalled check, after Settings was hidden and opened again", f"still checking={checking()}; {status()}")
        time.sleep(120)
        L.note("Updates: the stalled check, two more minutes later", f"still checking={checking()}; {status()}")
        S.stop_voco(); L.me(f"rm -f {S.C}/update-cache.json"); S.restore({"automaticUpdateChecks": False}); S.open_settings("Updates")

    # 5. GitHub unreachable: nothing listens.
    L.sh("systemctl stop lab-gh"); took, said = check_now("GitHub unreachable", 30)
    L.q.shot("updates-unreachable"); reasons["GitHub unreachable"] = said
    L.check("Updates: GitHub unreachable: the check ends with a reason", took is not None and took < 20 and bool(said), f"{took}; {said!r}")
    L.sh("cp /etc/hosts /tmp/lab-hosts; cp /etc/nsswitch.conf /tmp/lab-nsswitch; sed -i '/lab-standin/d' /etc/hosts; sed -i 's/^hosts:.*/hosts: files/' /etc/nsswitch.conf")
    try: L.log("without names:", L.me("getent hosts api.github.com || echo none")[1]); took, said = check_now("no name server", 40); reasons["no network"] = said
    finally: L.sh("cat /tmp/lab-nsswitch > /etc/nsswitch.conf; cat /tmp/lab-hosts > /etc/hosts")
    L.check("Updates: no name can be looked up (no network): the check ends with a reason", took is not None and took < 25 and bool(said), f"{took}; {said!r}")
    raw = {k: v for k, v in reasons.items() if ENGINE.search(v)}
    L.check("Updates: every reason is in VOCO's own words, none is the browser engine's", not raw, f"the engine's own: {json.dumps(raw, ensure_ascii=False)} | all: {json.dumps(reasons, ensure_ascii=False)}")
    L.sh(f"systemd-run -q --unit=lab-gh python3 /root/lab-gh/server.py {L.VERSION}; sleep 1.5")

    # 6. The beta channel, then Install update against a GitHub whose files are not VOCO's.
    mode("beta"); took, said = check_now("a newer beta, on the stable channel")
    L.check("Updates: a newer beta is not offered on the stable channel", took is not None and "2099" not in said and not any(r["name"] == "Install update" for r in S.rows()), said)
    mode("newer"); took, said = check_now("a newer release, to install"); requests(True)
    if not any(r["name"] == "Install update" for r in S.rows()): return L.check("Updates: Install update is offered for a newer release", False, said)
    S.notices_start(); S.press("Install update", "push button"); time.sleep(12); got = S.dump("Updates: after Install update against files that are not VOCO's"); asked = requests()
    L.q.shot("updates-install-refused")
    paths = [r["path"] for r in asked]
    L.check("Updates: Install update asks only that release's own files on GitHub", bool(asked) and all(r["host"] == "github.com" and r["path"].startswith("/sergiopesch/voco/releases/download/voco.2099.1.1/") for r in asked), str(brief(asked)))
    left = L.me(f"find {S.STATE}/update -type f 2>/dev/null | head; pgrep -a pkexec; pgrep -af voco-update-helper | grep -v pgrep")[1]
    L.check("Updates: files that are not VOCO's install nothing, are deleted, and VOCO says why", not left.strip() and L.me("voco --version")[1].strip().endswith(L.VERSION) and any(w in S.said(got).lower() for w in ("signature", "couldn", "could not", "failed", "didn")), f"asked {paths}; left: {left!r}; says {S.said(got)[-500:]}; told {S.notices()[:200]}")
    S.press("Close", "push button", 0, 4); S.hide()
