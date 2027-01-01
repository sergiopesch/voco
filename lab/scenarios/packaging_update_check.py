"""The update check in a real desktop: what VOCO's Updates page and its notification say for every answer GitHub, or the
network in its place, can give. First GitHub itself. Then a stand-in for api.github.com inside the computer (its own
certificate authority, which the computer is told to trust, and one line in /etc/hosts; github.com, where the packages
are, stays the real one): the newest release, a newer one, none, prereleases, junk, refusals with and without the header
that lets a page read them, a server error, silence, half an answer, a sign-in page, a wrong certificate, nobody there.
Then the kept answer in every broken state, the check switched off, the network that comes ten minutes late, and Install
update for a release that GitHub doesn't have. packaging_update_journey takes its offers from the same stand-in."""
import json, re, time
import vmlib as L
from scenarios import packaging_common as C
from scenarios import settings_common as S

V = C.RELEASED
NEWER, BETA = "2099.1.0", "2099.2.0-beta.1"     # releases that exist nowhere
HOME = "/opt/lab/github"
CACHE = f"{L.CONFIG_DIR}/update-cache.json"
SERVER = r'''
import http.server, json, os, ssl, sys, time
HOME = os.path.dirname(os.path.abspath(__file__))
def release(v):
    # "!2099.1.0" is a draft, and what doesn't begin with a digit is a tag as it is
    raw = v.lstrip("!"); return {"tag_name": "voco." + raw if raw[0].isdigit() else raw, "name": "VOCO " + raw, "draft": v.startswith("!"), "prerelease": "-" in raw,
            "published_at": "2026-12-20T10:00:00Z", "html_url": "https://github.com/sergiopesch/voco/releases/tag/voco." + raw, "body": "x" * 200, "assets": []}
class Answer(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def send(self, status, body, kind="application/json; charset=utf-8", cors=True, length=None):
        self.send_response(status); self.send_header("Content-Type", kind); self.send_header("Content-Length", str(length or len(body))); self.send_header("Cache-Control", "no-store")
        if cors: self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers(); self.wfile.write(body); self.wfile.flush()
    def do_OPTIONS(self): self.do_GET()
    def do_GET(self):
        mode = json.load(open(HOME + "/mode.json"))
        with open(HOME + "/requests.jsonl", "a") as f: f.write(json.dumps({"t": time.time(), "method": self.command, "path": self.path, "headers": list(self.headers.items())}) + "\n")
        kind, cors = mode.get("kind", "list"), mode.get("cors", True); whole = json.dumps([release(v) for v in mode.get("versions", [])]).encode()
        try:
            if kind == "list": self.send(200, whole, cors=cors)
            elif kind == "status": self.send(mode["status"], json.dumps({"message": mode.get("message", "API rate limit exceeded")}).encode(), cors=cors)
            elif kind == "body": self.send(200, mode["body"].encode(), mode.get("type", "application/json"), cors=cors)
            elif kind == "silent": time.sleep(40)
            elif kind == "half": self.send(200, whole[:len(whole) // 2], cors=cors, length=len(whole)); time.sleep(40)
            elif kind == "cut": self.send(200, whole[:len(whole) // 2], cors=cors, length=len(whole)); self.close_connection = True
            elif kind == "late": time.sleep(mode["seconds"]); self.send(200, whole, cors=cors)
        except OSError: pass
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); name = sys.argv[1]; context.load_cert_chain(f"{HOME}/{name}.pem", f"{HOME}/{name}.key")
http.server.ThreadingHTTPServer.daemon_threads = True
server = http.server.ThreadingHTTPServer(("127.0.0.1", 443), Answer); server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False); server.serve_forever()
'''
MAKE = f"""set -e; mkdir -p {HOME}; cd {HOME}; cat > server.py
printf '[req]\\ndistinguished_name=dn\\n[dn]\\n[ca]\\nbasicConstraints=critical,CA:TRUE\\nkeyUsage=critical,keyCertSign,cRLSign\\nsubjectKeyIdentifier=hash\\n[leaf]\\nbasicConstraints=critical,CA:FALSE\\nkeyUsage=critical,digitalSignature\\nextendedKeyUsage=serverAuth\\nsubjectAltName=DNS:api.github.com\\n' > lab.cnf
for ca in ca stranger; do openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 30 -config lab.cnf -extensions ca -subj "/CN=VOCO lab $ca" -keyout $ca.key -out $ca.pem 2>/dev/null; done
for pair in good:ca bad:stranger; do n=${{pair%:*}}; ca=${{pair#*:}}
openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -config lab.cnf -subj /CN=api.github.com -keyout $n.key -out $n.csr 2>/dev/null
openssl x509 -req -in $n.csr -CA $ca.pem -CAkey $ca.key -CAcreateserial -days 20 -extfile lab.cnf -extensions leaf -out $n.pem 2>/dev/null; done
"""
TRUST = f"cp {HOME}/ca.pem /usr/local/share/ca-certificates/voco-lab.crt; update-ca-certificates 2>&1 | tail -1" if C.APT else f"cp {HOME}/ca.pem /etc/pki/ca-trust/source/anchors/voco-lab.pem; update-ca-trust"
DISTRUST = "rm -f /usr/local/share/ca-certificates/voco-lab.crt; update-ca-certificates --fresh 2>&1 | tail -1" if C.APT else "rm -f /etc/pki/ca-trust/source/anchors/voco-lab.pem; update-ca-trust"
UNIT = f"[Service]\\nExecStart=/usr/bin/python3 {HOME}/server.py %%i\\nRestart=no\\n[Install]\\nWantedBy=multi-user.target\\n"
ASK = "curl -sS -m 25 -o /tmp/lab-gh.body -D - -H 'Accept: application/vnd.github+json' -H 'Origin: tauri://localhost' 'https://api.github.com/repos/sergiopesch/voco/releases?per_page=12' 2>&1 | tr -d '\\r' | grep -iE '^(HTTP|access-control-allow-origin|x-ratelimit|retry-after|server|curl)' | head -12"


# ── The stand-in ────────────────────────────────────────────────────────
def answer(kind="list", **more):
    """What api.github.com answers from now on."""
    L.sh(f"cat > {HOME}/mode.new && mv {HOME}/mode.new {HOME}/mode.json", stdin=json.dumps({"kind": kind, **more}))
def serve(name="good"):
    """Starts the stand-in with its good certificate or the one nobody trusts; None leaves nobody at the address."""
    L.sh("systemctl disable --now lab-github@good lab-github@bad 2>/dev/null; systemctl reset-failed 'lab-github@*' 2>/dev/null; true")
    if name: L.sh(f"systemctl enable --now lab-github@{name} 2>&1 | tail -1; sleep .7")
def stand_in():
    """Puts the stand-in in GitHub's place for api.github.com. It outlives a restart. Returns whether the computer takes it for GitHub."""
    rc, out = L.sh(MAKE + f"printf '{UNIT}' > /etc/systemd/system/lab-github@.service; systemctl daemon-reload; {TRUST}; grep -q '# labstand' /etc/hosts || echo '127.0.0.1 api.github.com # labstand' >> /etc/hosts; resolvectl flush-caches 2>/dev/null; true", stdin=SERVER, timeout=180)
    answer(versions=[V, C.EARLIER]); serve(); said = L.sh(ASK, "tester")[1]; kept = L.sh("grep -c tag_name /tmp/lab-gh.body; rm -f /tmp/lab-gh.body")[1].strip()
    return L.check("the lab's stand-in answers as api.github.com, with a certificate the computer trusts", bool(re.search(r"^HTTP/1.1 200", said, re.M)) and kept == "1", f"rc={rc} {out[-300:]}\n{said} {L.sh('systemctl status lab-github@good --no-pager 2>&1 | tail -6')[1][-500:]}")
def stand_down():
    """GitHub itself again."""
    serve(None); L.sh(f"sed -i '/# labstand$/d' /etc/hosts; {DISTRUST}; rm -rf {HOME} /etc/systemd/system/lab-github@.service; systemctl daemon-reload; resolvectl flush-caches 2>/dev/null; true", timeout=180)
def asked():
    """The requests the stand-in got since forget()."""
    return [json.loads(l) for l in L.sh(f"cat {HOME}/requests.jsonl 2>/dev/null")[1].splitlines() if l.startswith("{")]
def forget(): L.sh(f"rm -f {HOME}/requests.jsonl")


# ── The page ────────────────────────────────────────────────────────────
OFFER = rf"VOCO {re.escape(NEWER)} is available on the stable channel"
CURRENT = r"This installation is current for the selected update channel"
WIFI = r"Check your internet connection, and sign in if your Wi-Fi asks you to\. Then check again"
AWAY = rf"VOCO couldn.t reach GitHub\. {WIFI}"
SLOW = rf"GitHub took too long to answer\. {WIFI}"
JUNK = rf"The answer VOCO got wasn.t GitHub.s list of releases\. {WIFI}"
NONE = r"No matching releases were found for the selected update channel"
def limit(status): return rf"GitHub refused the check \(status {status}\), as it does when one network asks too often\. Check again in an hour"
def broken(status): return rf"GitHub couldn.t answer \(status {status}\)\. Check again later"
def page(): return " ␟ ".join(dict.fromkeys(t for r in S.rows() for t in (r["name"], r["text"]) if t))
def says(pattern, seconds=25):
    """Waits for the page to say this. Returns (whether it does, seconds, everything it says)."""
    t = time.monotonic(); said = ""
    while time.monotonic() - t < seconds:
        said = page()
        if re.search(pattern, said): return True, round(time.monotonic() - t, 1), said
        time.sleep(.6)
    return False, round(time.monotonic() - t, 1), said
def short(said): return said.split("Installed version", 1)[-1][:600]
def ask(pattern, seconds=25):
    """Check for updates, and the page's words after it. Words that are there already count only once the answer is in."""
    had = len(asked()) if pattern == CURRENT else None; S.press("Check for updates", "push button")
    if had is not None: L.wait("the stand-in to be asked", lambda: len(asked()) > had, 8, .5); time.sleep(.5)
    return says(pattern, seconds)
def fresh(cache=None, updates=True, wait=True):
    """VOCO opened anew with this kept answer (None: none), as at sign-in; then its Updates page."""
    L.quit_voco(); L.me("pkill -9 -f '[s]tream_worker.py'; true"); L.me(f"rm -rf {CACHE}"); L.sh(f"rm -rf /home/tester/{CACHE[2:]}")
    if cache: cache()
    forget(); C.notices_start(); L.start_voco(); pid = L.ready(90)
    if wait: time.sleep(4)
    if updates: S.open_settings("Updates")
    return pid


# ── The parts ───────────────────────────────────────────────────────────
def real_github():
    """GitHub itself, and the same question asked by curl at that moment. The lab's computers share their addresses with many others, so
    GitHub may refuse; what VOCO says must fit what GitHub did."""
    fresh(updates=False); S.open_settings("Updates"); S.press("Check for updates", "push button"); time.sleep(1)
    ok, took, said = says(rf"{CURRENT}|is available on the stable channel|{AWAY}|{SLOW}|{JUNK}|GitHub refused the check|GitHub couldn.t answer", 25); got = L.sh(ASK, "tester")[1]; L.q.shot("check-github")
    status = (re.findall(r"^HTTP/\S+ (\d+)", got, re.M) or ["none"])[-1]; readable = "access-control-allow-origin" in got.lower()
    L.note("GitHub itself: what it answered curl just after, and what VOCO's page says", f"status {status}, a page may read it: {readable}\n{got}\nVOCO after {took}s: {short(said)}")
    fine, no = (bool(re.search(p, said)) for p in (rf"{CURRENT}|is available on the stable channel", "GitHub refused the check"))
    if status == "200" and readable: L.check("GitHub itself answers, and VOCO understands it", fine or (None if no else False), short(said))   # the limit can fall between the two questions
    elif status in ("403", "429") and readable: L.check("GitHub itself refuses, and VOCO says so", no or (None if fine else False), short(said))
    else: L.note("GitHub itself couldn't be asked, or its refusal can't be read by a page: what VOCO makes of it", short(said))


CASES = (   # the answer, what the page must say, within how many seconds
    ("the newest release is the installed one", dict(versions=[V, C.EARLIER]), CURRENT, 8),
    ("a newer release", dict(versions=[V, NEWER, C.EARLIER]), OFFER, 8),
    ("a newer release, which answers after 9 seconds", dict(kind="late", seconds=9, versions=[NEWER]), OFFER, 16),
    ("a newer draft and a newer prerelease", dict(versions=["!2099.9.0", BETA, V]), CURRENT, 8),
    ("only older releases", dict(versions=["2026.0.1", C.EARLIER]), CURRENT, 8),
    ("no release at all", dict(versions=[]), NONE, 8),
    ("only prereleases", dict(versions=[BETA]), NONE, 8),
    ("tags that aren't VOCO's", dict(versions=["nightly.2099", "voco.2099", "voco.2099.1.0/../../x"]), NONE, 8),
    ("GitHub's hourly limit (403)", dict(kind="status", status=403), limit(403), 8),
    ("GitHub's other limit (429)", dict(kind="status", status=429), limit(429), 8),
    ("GitHub out of order (500)", dict(kind="status", status=500), broken(500), 8),
    ("GitHub out of order (503)", dict(kind="status", status=503), broken(503), 8),
    ("the repository gone (404)", dict(kind="status", status=404), broken(404), 8),
    ("a server that takes the question and says nothing", dict(kind="silent"), SLOW, 19),
    ("half an answer, then nothing", dict(kind="half", versions=[NEWER] * 8), SLOW, 19),
    ("half an answer, then the line is cut", dict(kind="cut", versions=[NEWER] * 8), JUNK, 8),
    ("a sign-in page in GitHub's place", dict(kind="body", type="text/html", body="<!doctype html><title>Welcome to our Wi-Fi</title><form>Sign in</form>"), JUNK, 8),
    ("an object in place of the list", dict(kind="body", body='{"message":"Moved Permanently"}'), JUNK, 8),
    ("null", dict(kind="body", body="null"), JUNK, 8),
)
UNREAD = (  # answers without the header that lets a page read them: to VOCO they look as if nobody had answered
    ("a refusal a page may not read (403)", dict(kind="status", status=403, cors=False)), ("a refusal a page may not read (429)", dict(kind="status", status=429, cors=False)),
    ("a sign-in page a page may not read", dict(kind="body", type="text/html", body="<title>Wi-Fi</title>", cors=False)),
)


def words():
    """Every answer, asked for by hand on one open page. Between them a good one, so that no page shows the case before."""
    answer(versions=[V]); fresh()
    def good(after): answer(versions=[V]); ok, took, said = ask(CURRENT, 12); return ok or L.check(f"Check for updates works again after: {after}", False, short(said)) or False
    good("the start")
    for name, how, pattern, within in CASES:
        answer(**how); before = len(asked()); ok, took, said = ask(pattern, within + 14); n = len(asked()) - before
        L.check(f"{name}: the page says what it means, in time", ok and took <= within + 4 and n >= 1, f"after {took}s, {n} request(s): {short(said)}")
        if pattern in (OFFER,): L.check(f"{name}: Install update is offered", "Install update" in said, short(said))
        elif "Install update" in said: L.check(f"{name}: Install update isn't offered", False, short(said))
        if name in ("a newer release", "GitHub's hourly limit (403)", "a sign-in page in GitHub's place"): L.q.shot("check-" + re.sub(r"[^a-z0-9]+", "-", name.lower()))
        good(name)
    for name, how in UNREAD:
        answer(**how); ok, took, said = ask(AWAY, 20); L.check(f"{name}: the page says that VOCO couldn't reach GitHub", ok, f"after {took}s: {short(said)}"); good(name)
    for name, who in (("a certificate nobody vouches for, as behind a filter or a sign-in page", "bad"), ("nobody at the address", None)):
        serve(who); ok, took, said = ask(AWAY, 20); L.check(f"{name}: the page says that VOCO couldn't reach GitHub", ok, f"after {took}s: {short(said)}"); serve(); good(name)
    sent = asked(); what = sorted({f"{r['method']} {r['path']}" for r in sent}); names = sorted({k.lower() for r in sent for k, v in r["headers"]})
    who = L.sh("hostname; cat /etc/machine-id")[1].split() + ["tester", "Alex", "Rivers"]; told = json.dumps([r["headers"] for r in sent])
    L.check("what VOCO sends to GitHub: one question for the public list, nothing that names the person or the computer", what == ["GET /repos/sergiopesch/voco/releases?per_page=12"] and "cookie" not in names and not any(w in told for w in who), f"{what}\nheaders {names}\n{json.dumps(sent[-1]['headers'])[:700] if sent else ''}")


def automatic():
    """The check at the start: one notification for a new release, none when VOCO is opened again, and nothing at all when it is switched off."""
    answer(versions=[NEWER, V]); fresh(updates=False, wait=False); note_ = L.wait("the notification", lambda: [t for t in C.notices() if "is available" in t], 40, 2) or []
    L.q.shot("check-notified"); told = C.notices()
    L.check("a newer release at the start: the person is told, and how to install it", len(note_) == 1 and re.search(rf"VOCO {re.escape(NEWER)} is available on the stable channel\. Open VOCO.s Settings, then Updates, to install it", note_[0]) is not None and len(asked()) == 1, f"{told}; {len(asked())} request(s)")
    S.open_settings("Updates"); ok, took, said = says(OFFER, 20); L.check("a newer release at the start: the Updates page offers Install update", ok and "Install update" in said, short(said)); S.hide()
    L.quit_voco(); forget(); C.notices_start(); L.start_voco(); L.ready(90); time.sleep(25); again = [t for t in C.notices() if "is available" in t]
    L.check("VOCO opened again within six hours: no second notification, and GitHub isn't asked again", not again and not asked(), f"{again} {len(asked())} request(s)")
    S.open_settings("Updates"); ok, took, said = says(OFFER, 20); L.check("VOCO opened again: the page still offers Install update", ok and "Install update" in said, short(said)); S.hide()
    L.quit_voco(); time.sleep(1); L.me(f"rm -f {CACHE}"); L.seed_config({"automaticUpdateChecks": False}); forget(); C.notices_start(); L.start_voco(); L.ready(90); time.sleep(30)
    L.check("update checks only when the person chooses: GitHub isn't asked at the start", not asked() and not [t for t in C.notices() if "available" in t], f"{len(asked())} request(s) {C.notices()}")
    S.open_settings("Updates"); ok, took, said = ask(OFFER, 15); L.check("update checks only when the person chooses: Check for updates asks, and finds the release", ok and len(asked()) == 1, f"{len(asked())} request(s) {short(said)}"); S.hide()
    L.quit_voco(); time.sleep(1); L.me(f"rm -f {CACHE}"); answer(versions=[BETA, NEWER, V]); L.seed_config({"updateChannel": "beta"}); forget(); L.start_voco(); L.ready(90); time.sleep(5); S.open_settings("Updates")
    ok, took, said = says(rf"VOCO {re.escape(BETA)} is available on the beta channel", 20); L.check("the beta channel: the newer prerelease is offered", ok, short(said)); S.hide()
    L.quit_voco(); L.seed_config()


def kept(**more):
    release = {"version": NEWER, "name": "", "url": f"https://github.com/sergiopesch/voco/releases/tag/voco.{NEWER}", "publishedAt": None, "prerelease": False}
    state = {"status": "up-to-date", "currentVersion": V, "latestRelease": {**release, "version": V, "url": release["url"].replace(NEWER, V)}, "lastCheckedAt": more.pop("at"), "error": None}
    return json.dumps({"channel": more.pop("channel", "stable"), "state": {**state, **more}})
def caches():
    """The kept answer in every state a disk, a clock or another program can leave it in. Every one says "current" or nothing readable, while a
    newer release is out: VOCO must ask again and offer it."""
    clock = lambda shift: L.sh(f"date -u -d '{shift}' +%Y-%m-%dT%H:%M:%S.000Z")[1].strip()
    def text(body, mode="600"): return lambda: L.me(f"umask 077; cat > {CACHE}; chmod {mode} {CACHE}", stdin=body)
    def script(command): return lambda: (L.sh if "chown" in command else L.me)(f"c=/home/tester/{CACHE[2:]}; {command}")
    now, answerable = clock("now"), 0
    for name, put in (("cut off in the middle", text(kept(at=now)[:90])), ("empty", text("")), ("not JSON at all", text("\x01\x02 rubbish")), ("JSON of another shape", text('{"channel": 7, "state": []}')),
                      ("seven hours old", text(kept(at=clock("7 hours ago")))), ("from a clock that was a year ahead", text(kept(at=clock("1 year")))), ("without a time", text(kept(at=None))), ("of an earlier VOCO", text(kept(at=now, currentVersion=C.EARLIER))),
                      ("of the other channel", text(kept(at=now, channel="beta"))), ("a folder", script("mkdir $c")), ("a link to another file", script("echo keep-me > /home/tester/lab-precious; ln -s /home/tester/lab-precious $c")),
                      ("root's own file", script("echo '{}' > $c; chown root: $c; chmod 600 $c"))):
        answer(versions=[NEWER, V]); pid = fresh(put); ok, took, said = says(OFFER, 25); ok = ok and "Install update" in said; answerable += ok
        L.check(f"the kept answer is {name}: VOCO starts, asks GitHub again and offers the release", bool(pid) and ok and len(asked()) >= 1, f"{len(asked())} request(s) {short(said)}")
        S.hide()
    L.check("the kept answer was a link: the file behind it is untouched", L.me("cat ~/lab-precious")[1].strip() == "keep-me", L.me("cat ~/lab-precious; ls -la ~/.config/voco")[1][-500:]); L.me("rm -f ~/lab-precious")
    answer(versions=[NEWER, V]); fresh(text(kept(at=now))); ok, took, said = says(CURRENT, 15); L.check("a good kept answer, minutes old: VOCO believes it and doesn't ask", ok and not asked(), f"{len(asked())} request(s) {short(said)}"); S.hide()
    L.log(f"{answerable} of 12 broken answers were asked for again"); L.sh(f"rm -rf /home/tester/{CACHE[2:]}")


def late():
    """A computer whose network comes after its desktop: the first check fails, and VOCO must ask again by itself ten minutes later."""
    serve(None); t = time.monotonic(); fresh(updates=False, wait=False); time.sleep(40); early = C.notices(); answer(versions=[NEWER, V]); serve(); forget(); L.canary("no network at sign-in")
    hit = L.wait("the second check", lambda: [x for x in C.notices() if "is available" in x], max(0, 690 - (time.monotonic() - t)), 5); at = round(time.monotonic() - t); first = asked()
    L.check("the network comes late: VOCO asks again by itself within eleven minutes and tells the person of the release", bool(hit) and len(first) == 1 and 560 < at < 690, f"told {hit} {at}s after the start; {len(first)} request(s); said at the start: {early}"); L.q.shot("check-late")
    L.check("the network comes late: nothing troubled the person at the start", not early, str(early)); time.sleep(20)
    L.check("the network comes late: once answered, GitHub isn't asked again", len(asked()) == 1, f"{len(asked())} requests")


def missing():
    """Install update for a release that has no package: GitHub's real answer is 404."""
    answer(versions=[NEWER, V]); fresh(); says(OFFER, 20); S.press("Install update", "push button"); ok, took, said = says(r"The update didn.t install", 60); L.q.shot("check-no-package")
    L.check("Install update for a release without a package: it ends, says so, and that nothing was installed", ok and "This release has no package for this system yet" in said and "Nothing was installed" in said and C.installed(V), f"after {took}s: {short(said)}")
    L.check("Install update for a release without a package: no password is asked for, and nothing stays", L.sh("pgrep -x pkexec")[0] != 0 and not L.me("ls -A ~/.local/state/voco/update 2>/dev/null")[1].strip(), L.sh("pgrep -a pkexec")[1])
    S.press("Close", "push button"); ok, took, said = says(r"Install update", 10); L.check("Install update for a release without a package: after Close the page offers it again", ok, short(said)); S.hide()


def run(P):
    if L.PKG != "branch": return L.note("packaging_update_check", "needs this branch's package")
    C.setup(); C.mend(); since = L.now()
    if L.config() is None: L.seed_config()
    def part(name, f):
        if (not P.get("only") or name in P["only"]) and name not in P.get("skip", []): C.step(name, f)
    part("GitHub itself", real_github)
    try:
        if not stand_in(): return
        for name, f in (("the words", words), ("the automatic check", automatic), ("the kept answer", caches), ("a release without a package", missing), ("the network comes late", late)):
            part(name, f)
            if L.sh("systemctl is-active lab-github@good")[1].strip() != "active": serve()
    finally:
        stand_down(); L.quit_voco(); L.sh(f"rm -rf /home/tester/{CACHE[2:]}"); L.seed_config(); L.start_voco(); L.ready(90); time.sleep(4)
    L.check("the update check, all of it: nothing crashed", not L.crashes(since), "\n".join(L.crashes(since))[-500:])
