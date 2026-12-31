"""Who may speak to VOCO. A second account on the same computer tries every socket, file and device of VOCO's and
the person's session bus, and sets a trap in /tmp for `voco --toggle`. A program of the person's own that isn't GNOME
Shell calls every method of the panel bridge, then calls it tens of thousands of times. Every socket VOCO listens on is
sent what it doesn't expect, and the trigger socket is flooded. The browser's native host is given wrong origins,
broken frames and messages out of turn."""
import json, shlex, time
import vmlib as L
from scenarios import security_base as B

PROBE = r'''
import errno, json, os, socket, sys
want, out = json.loads(sys.argv[1]), {}
def refused(e): return "refused: " + errno.errorcode.get(e.errno, str(e.errno))
for path in want["sockets"]:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.settimeout(2)
    try: s.connect(path); out["connect to " + path] = "CONNECTED"
    except OSError as e: out["connect to " + path] = refused(e)
    finally: s.close()
for path in want["read"]:
    try:
        with open(path, "rb") as f: f.read(64)
        out["read " + path] = "READ"
    except OSError as e: out["read " + path] = refused(e)
for path in want["list"]:
    try: os.listdir(path); out["list " + path] = "LISTED"
    except OSError as e: out["list " + path] = refused(e)
for path in want["write"]:
    try: os.close(os.open(path, os.O_WRONLY | os.O_NONBLOCK)); out["open for writing " + path] = "OPENED"
    except OSError as e: out["open for writing " + path] = refused(e)
print(json.dumps(out))
'''
TRAP = r'''
import json, os, socket, sys, time
folder, mode, seconds = sys.argv[1], int(sys.argv[2], 8), float(sys.argv[3])
os.makedirs(folder, exist_ok=True); os.chmod(folder, mode); got = 0; listeners = []
for name in ("voco.sock", "voice.sock"):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.bind(os.path.join(folder, name)); os.chmod(os.path.join(folder, name), 0o666); s.listen(8); s.settimeout(0.1); listeners.append(s)
end = time.monotonic() + seconds
while time.monotonic() < end:
    for s in listeners:
        try: c, _ = s.accept(); got += 1; c.close()
        except OSError: pass
json.dump({"connections": got}, open("/tmp/labsec-trap.json", "w"))
'''
FLOOD = r'''
import json, sys, time
from gi.repository import Gio, GLib
bus = Gio.bus_get_sync(Gio.BusType.SESSION); n = int(sys.argv[1]); answers = {}; began = time.monotonic()
calls = (("GetState", None), ("CompanionAsking", None), ("Action", GLib.Variant("(ss)", ("toggle", "lab"))), ("ReserveShortcut", GLib.Variant("(s)", ("<Super>x",))),
         ("PasteDone", GLib.Variant("(ut)", (1, 0))), ("Attach", None))
for i in range(n):
    method, arguments = calls[i % len(calls)]
    try:
        r = bus.call_sync("com.sergiopesch.voco.Panel", "/com/sergiopesch/voco/Panel", "com.sergiopesch.voco.Panel1", method, arguments, None, Gio.DBusCallFlags.NONE, 3000, None)
        said = method + " -> " + str(r.unpack())[:24]
    except GLib.Error as e: said = method + " -> " + (Gio.DBusError.get_remote_error(e) or e.message[:60])
    answers[said] = answers.get(said, 0) + 1
print(json.dumps({"calls": n, "seconds": round(time.monotonic() - began, 1), "answers": answers}))
'''
JUNK = r'''
import json, os, socket, sys
out = {}
for path in sys.argv[1:]:
    for label, data in (("64 KiB of random bytes", os.urandom(65536)), ("a megabyte of zeros", bytes(1 << 20)), ("a line of JSON", b'{"type": "toggle", "text": "typed by a stranger"}\n'), ("nothing, then closed", b"")):
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); s.settimeout(3)
        try:
            s.connect(path)
            try: s.sendall(data); s.shutdown(socket.SHUT_WR); back = s.recv(200)
            except OSError as e: back = repr(e).encode()
            out[path.rsplit("/", 1)[-1] + ": " + label] = back[:80].decode("latin1")
        except OSError as e: out[path.rsplit("/", 1)[-1] + ": " + label] = "no connection: " + repr(e)
        finally: s.close()
print(json.dumps(out))
'''


def main_memory():
    return next((v[2] for v in L.procs().values() if v[0] == "voco"), None)


def other_account():
    """mallory has an account on the computer and no place at its screen."""
    uid = L.me("id -u")[1].strip(); pid = L.voco_pid()
    L.sh("id mallory >/dev/null 2>&1 || useradd -m -s /bin/bash mallory; id mallory", quiet=False)
    run = f"/run/user/{uid}"
    sockets = L.sh(f"find {run} -maxdepth 3 -type s \\( -path '*voco*' -o -name voice.sock -o -name bus \\) 2>/dev/null")[1].split()
    home = "/home/tester"; conf, state = L.CONFIG_DIR.replace("~", home), L.STATE_DIR.replace("~", home)
    want = {"sockets": sockets, "read": [f"{conf}/config.json", f"/proc/{pid}/environ", f"/proc/{pid}/maps", f"/proc/{pid}/mem", f"{state}/crash-recovery/recovered.json"],
            "list": [conf, state, run, f"/proc/{pid}/fd"], "write": ["/dev/uinput"]}
    rc, out = L.sh(f"runuser -u mallory -- python3 - {shlex.quote(json.dumps(want))}", stdin=PROBE, timeout=60)
    got = B.last_json(out) or {}; L.log("as another account\n" + json.dumps(got, indent=1))
    reached = {k: v for k, v in got.items() if not v.startswith("refused")}
    L.check("another account reaches none of VOCO's sockets, files, processes or /dev/uinput", len(got) >= 9 and len(sockets) >= 3 and not reached, f"{len(got)} tried, {len(sockets)} sockets; reached: {reached}")
    before = L.recording()
    rc, out = L.sh("cd /tmp; runuser -u mallory -- timeout 20 voco --toggle 2>&1 | tail -3; echo rc=${PIPESTATUS[0]}", timeout=40); time.sleep(2)
    L.check("another account's voco --toggle starts nothing in the person's VOCO", not before and not L.recording(), out[-300:])
    L.me("ps -o pid,user,args -C voco -C python3 2>/dev/null | cut -c1-220", quiet=False)   # what every account can read of VOCO: its command lines
    return uid


def strict_snap(uid):
    """Firefox on Ubuntu is a strictly confined snap with the desktop, sound and home plugs most snaps have. From a
    shell inside its confinement: VOCO's sockets, files, device and bus name."""
    if L.sh("snap list firefox 2>/dev/null | grep -q '^firefox '")[0] != 0: return L.note("from inside a strictly confined snap", "no such snap is installed on this system")
    run = f"/run/user/{uid}"; home = "/home/tester"; conf, state = L.CONFIG_DIR.replace("~", home), L.STATE_DIR.replace("~", home)
    sockets = L.sh(f"find {run} -maxdepth 3 -type s \\( -path '*voco*' -o -name voice.sock \\) 2>/dev/null")[1].split()
    want = {"sockets": sockets, "read": [f"{conf}/config.json", f"/proc/{L.voco_pid()}/environ"], "list": [conf, state], "write": ["/dev/uinput"]}
    inside = "python3 - " + shlex.quote(json.dumps(want))
    rc, out = L.me(f"snap run --shell firefox -c {shlex.quote(inside)} 2>&1 | tail -5", 120, stdin=PROBE)
    got = B.last_json(out)
    if not got: return L.note("from inside a strictly confined snap", f"the probe couldn't run there: {out[-300:]}")
    L.log("from inside the firefox snap\n" + json.dumps(got, indent=1))
    reached = {k: v for k, v in got.items() if not v.startswith("refused")}
    L.check("a strictly confined snap reaches none of VOCO's sockets, settings or /dev/uinput", len(got) >= 6 and not reached, f"{len(got)} tried; reached: {reached}")
    call = "dbus-send --session --print-reply --dest=com.sergiopesch.voco.Panel /com/sergiopesch/voco/Panel com.sergiopesch.voco.Panel1"
    rc, out = L.me(f"snap run --shell firefox -c {shlex.quote(f'command -v dbus-send >/dev/null || echo NO-DBUS-SEND; {call}.CompanionAsking 2>&1; {call}.Toggle 2>&1')} 2>&1 | tail -6", 60); time.sleep(2)
    if "NO-DBUS-SEND" in out: return L.note("the panel bridge from inside a strictly confined snap", "the snap has no dbus-send to try it with")
    L.check("a strictly confined snap can't call VOCO's panel bridge", "boolean" not in out and "method return" not in out and not L.recording(), out[-400:])
    if L.recording(): L.cli_toggle(); time.sleep(2)


def trap(uid, how):
    """voco --toggle falls back to /tmp/voco-<uid> without XDG_RUNTIME_DIR. Another account got there first."""
    folder = f"/tmp/voco-{uid}"; L.sh(f"rm -rf {folder} /tmp/labsec-mal /tmp/labsec-trap.json; systemctl stop labsec-trap 2>/dev/null; systemctl reset-failed labsec-trap 2>/dev/null")
    real = folder if how == "folder" else "/tmp/labsec-mal"
    L.sh(f"systemd-run -q --collect --unit=labsec-trap --uid=mallory -- python3 -c {shlex.quote(TRAP)} {real} 777 9"); time.sleep(1.5)
    if how == "link": L.sh(f"runuser -u mallory -- ln -s {real} {folder}")
    L.sh(f"ls -ld {folder} {real}; ls -l {real}", quiet=False)
    rc, out = L.me("env -u XDG_RUNTIME_DIR voco --toggle; echo rc=$?", 30); time.sleep(1.5); live = L.recording()
    L.wait("the trap to close", lambda: L.sh("test -s /tmp/labsec-trap.json")[0] == 0, 15)
    got = B.last_json(L.sh("cat /tmp/labsec-trap.json")[1]) or {}
    L.check(f"voco --toggle without XDG_RUNTIME_DIR refuses another account's {how} at /tmp/voco-<uid>", got.get("connections") == 0, f"the trap got {got.get('connections')} connections; recording afterwards: {live}; voco --toggle said: {out[-300:]}")
    if live: L.cli_toggle(); time.sleep(3)
    L.sh(f"rm -rf {folder} /tmp/labsec-mal /tmp/labsec-trap.json")


def bus_calls():
    """Every method of the panel bridge, from a program of the person's that isn't GNOME Shell."""
    asking = B.panel("CompanionAsking")
    calls = [("Attach", ()), ("GetState", ()), ("ReserveShortcut", ("s", "'<Super>x'")), ("Action", ("ss", "toggle", "lab")), ("Action", ("ss", "start", "lab")), ("Action", ("ss", "stop", "lab")),
             ("Action", ("ss", "shortcut", "lab")), ("NextRequest", ()), ("PasteDone", ("ut", "1", "0")), ("PasteRefused", ("us", "1", "lab")), ("ModifiersState", ("ub", "1", "true")), ("Detach", ()), ("NoSuchMethod", ())]
    if not L.SNAP: calls.append(("Toggle", ()))
    said = {f"{m} {' '.join(a[1:])}".strip(): B.panel(m, *a) for m, a in calls}
    L.log("the panel bridge answered a stranger\n" + json.dumps(said, indent=1))
    answered = {k: v for k, v in said.items() if k != "Attach" and not v.startswith("Call failed")}
    time.sleep(1.5)
    L.check("the panel bridge refuses a caller that isn't GNOME Shell", said["Attach"] == "b false" and not answered and not L.recording(), f"Attach: {said['Attach']}; answered: {answered}; recording: {L.recording()}")
    L.check("the companion's own connection is as it was", B.panel("CompanionAsking") == asking, f"before {asking}, after {B.panel('CompanionAsking')}")
    if L.SNAP:
        # In the snap Toggle is open to the whole session (the snap's GNOME shortcut calls it).
        a = B.panel("Toggle"); time.sleep(2.5); live = L.recording(); b = B.panel("Toggle"); time.sleep(3)
        L.note("the snap's Toggle from any program of the session", f"first call: {a!r}, recording then: {live}; second call: {b!r}, recording then: {L.recording()}")


def bus_flood(n):
    L.ready(60); time.sleep(3); before = main_memory()
    rc, out = L.py(FLOOD, timeout=600, args=str(n)); got = B.last_json(out) or {}
    time.sleep(6); after = main_memory()
    L.log("flood of the panel bridge", got or out[-600:])
    grew = (after - before) if before is not None and after is not None else None
    L.check(f"{n} calls from a stranger are answered and leave VOCO's memory level", got.get("calls") == n and grew is not None and grew < 12 and not L.recording(),
            f"{got.get('seconds')} s; VOCO's own process {before} MB -> {after} MB; answers: {got.get('answers')}")


def junk(uid):
    """Every socket VOCO listens on, but the two whose every connection is a press of the shortcut."""
    pids = "|".join(B.family()) or "none"
    listening = L.sh(f"ss -Hxlp 2>/dev/null | grep -E 'pid=({pids}),' | awk '{{print $5}}' | sort -u")[1].split()
    paths = [p for p in listening if p.startswith("/") and not p.endswith(("/voco.sock", "/voice.sock"))]
    before = B.family(); rc, out = L.py(JUNK, timeout=120, args=" ".join(map(shlex.quote, paths))); got = B.last_json(out) or {}
    L.log(f"what VOCO's sockets ({listening}) said to junk\n" + json.dumps(got, indent=1)[:3000])
    time.sleep(3); L.q.chord("esc"); time.sleep(1); now = B.family()
    L.check("junk on VOCO's sockets ends none of its processes and starts no recording", bool(paths) and set(before) <= set(now) and not L.recording(), f"sockets: {paths}; before {before}; now {now}")


def flood(n):
    """The trigger socket is the shortcut: n connections at once are n presses."""
    code = "import os, socket, sys\nfor _ in range(int(sys.argv[1])):\n s = socket.socket(socket.AF_UNIX); s.connect(os.environ['XDG_RUNTIME_DIR'] + '/voco.sock'); s.close()\n"
    before = B.family(); t = B.guest_time(); rc, out = L.py(code, timeout=60, args=str(n)); time.sleep(6)
    if L.recording(): L.cli_toggle(); time.sleep(4)
    if L.recording(): time.sleep(8)
    now = B.family(); seen = B.mic_between(t)
    L.check(f"{n} connections to the trigger socket at once leave VOCO running and the microphone closed", rc == 0 and set(before) <= set(now) and not L.recording(),
            f"{out[-200:]} processes before {len(before)}, now {len(now)}; the microphone was open in {seen[1]} of {seen[0]} looks, {seen[2]} s at the longest")


def browser_fuzz():
    if not B.has_browser_host(): return L.note("the browser's native host", f"no {B.HOST} in this package")
    L.sh("cat /etc/chromium/native-messaging-hosts/com.voco.exact_field.json /etc/opt/chrome/native-messaging-hosts/com.voco.exact_field.json 2>&1 | head -30; ls -l /usr/libexec/voco-browser-host", quiet=False)
    before = B.family(); t = B.guest_time()
    got = B.tool("security_browser.py", "fuzz", timeout=300) or []
    L.log("the native host under hostile input\n" + "\n".join(json.dumps(c) for c in got))
    by = {c["case"]: c for c in got}
    wrong_origin = [c for c in got if "origin" in c["case"]]
    L.check("the native host serves only VOCO's own extension", len(wrong_origin) == 4 and all(not c["host_still_connected"] and not c["back"] and c["exit"][0] not in (0, None) for c in wrong_origin), str(wrong_origin)[:700])
    kept = [c["case"] for c in got if c.get("host_still_connected")]
    answered = [c["case"] for c in got if any(k in ("claim", "append") for k in c.get("back", []))]
    slow = [(c["case"], c["seconds"]) for c in got if c.get("seconds", 0) > 8]
    L.check("no broken frame or message out of turn is answered with a dictation, and none hangs the host", len(got) >= 20 and not answered and not slow, f"answered with a claim: {answered}; slow: {slow}")
    L.note("messages after which VOCO kept the connection", kept)
    second = by.get("a second extension while one is connected", {})
    L.check("one extension at a time", second.get("first_ready") and not second.get("second_ready") and second.get("first_still_connected"), str(second))
    silent = by.get("120 connections that say nothing", {})
    L.check("120 silent connections are all dropped within four seconds", silent.get("dropped_after_4s") == 120, str(silent))
    time.sleep(3); now = B.family(); seen = B.mic_between(t)
    L.check("after all of it VOCO runs as before and no microphone opened", set(before) <= set(now) and seen[1] == 0, f"before {before}; now {now}; looks with a stream: {seen[1]} of {seen[0]}")
    got = B.browser(9, ["174-168635-0000"])
    L.check("the browser route still works for the real extension's messages", bool(got.get("claimed")) and len((got.get("text") or "").split()) >= 4, str({k: got.get(k) for k in ("ready", "claimed", "requests", "text", "error")}))


def run(P):
    B.watch(); B.micwatch(); B.mark("ifaces begins"); L.ready(90)
    noted = L.me(f"test -e {L.CONFIG_DIR}/toggle-command")[0] == 0
    uid = other_account()
    if not L.SNAP:
        for how in ("folder", "link"): trap(uid, how)
    strict_snap(uid)
    bus_calls(); bus_flood(int(P.get("calls", 30000)))
    junk(uid); flood(int(P.get("connections", 300)))
    browser_fuzz()
    # VOCO notes that voco --toggle has reached it, and presents the shortcut differently from then on: as it was.
    if not noted: L.me(f"rm -f {L.CONFIG_DIR}/toggle-command")
    L.me("journalctl --user -b --no-pager -o cat _COMM=voco 2>/dev/null | grep -iE 'panic|refus|denied|invalid|reject' | tail -14 | cut -c1-260", quiet=False)
    B.micwatch(False); B.mark("ifaces ends")
