"""What the settings scenarios share: VOCO's window read and driven through AT-SPI with its texts and states,
text put into its fields from the clipboard, VOCO started with another environment, and its files as they are."""
import json, re, shlex, time
import vmlib as L

C = L.CONFIG_DIR
STATE = L.STATE_DIR
PLAIN = {"onboardingCompleted": True, "englishSpelling": "british"}

# Runs in the computer. rows(): every showing node of VOCO's window with its role, name, text and states.
AX = r'''
import json, sys, time, warnings, gi
warnings.simplefilter("ignore")
gi.require_version("Atspi", "2.0")
from gi.repository import Atspi, GLib
S = Atspi.StateType
NAMES = (("showing", S.SHOWING), ("sensitive", S.SENSITIVE), ("focused", S.FOCUSED), ("checked", S.CHECKED), ("pressed", S.PRESSED), ("selected", S.SELECTED),
         ("expanded", S.EXPANDED), ("editable", S.EDITABLE), ("invalid", S.INVALID_ENTRY), ("active", S.ACTIVE), ("busy", S.BUSY))
def apps():
    d = Atspi.get_desktop(0)
    return [a for a in (d.get_child_at_index(i) for i in range(d.get_child_count())) if a and "voco" in (a.get_name() or "").lower()]
def walk(n, depth=0):
    if n is None or depth > 60: return
    yield n, depth
    try: kids = [n.get_child_at_index(i) for i in range(min(n.get_child_count(), 500))]
    except GLib.Error: return
    for k in kids: yield from walk(k, depth + 1)
def text(n):
    try:
        c = Atspi.Text.get_character_count(n)
        return Atspi.Text.get_text(n, 0, min(c, 900)) if c else ""
    except Exception: return ""
def rows(hidden=False):
    for a in apps():
        for n, d in walk(a):
            try:
                s = n.get_state_set(); st = [k for k, v in NAMES if s.contains(v)]
                if "showing" not in st and not hidden: continue
                role = {"button": "push button"}.get(n.get_role_name(), n.get_role_name())   # AT-SPI 2.54 and later say "button"
                if role == "image": continue
                yield n, {"d": d, "role": role, "name": (n.get_name() or "").strip(), "text": " ".join(text(n).replace("\ufffc", " ").split()),
                          "desc": (n.get_description() or "").strip(), "st": st, "acts": n.get_n_actions()}
            except GLib.Error: pass
def same(have, want): return have.startswith(want[:-1]) if want.endswith("*") else have == want
def pick(name, role, nth, act):
    got = [(n, r) for n, r in rows() if same(r["name"], name) and (role in ("-", "", r["role"])) and "sensitive" in r["st"] and (r["acts"] or not act)]
    return got[nth] if len(got) > nth else (None, None)
cmd, a = sys.argv[1], sys.argv[2:]
if cmd == "json":
    print("AXJSON " + json.dumps([r for n, r in rows(bool(a)) if r["name"] or r["text"] or r["role"] in ("entry", "combo box", "check box", "toggle button", "radio button", "frame")]))
elif cmd in ("press", "focus"):
    end = time.monotonic() + float(a[3] if len(a) > 3 else 12)
    while True:
        n, r = pick(a[0], a[1] if len(a) > 1 else "-", int(a[2]) if len(a) > 2 else 0, cmd == "press")
        if n is not None:
            try: ok = (n.get_n_actions() and n.do_action(0)) if cmd == "press" else Atspi.Component.grab_focus(n)
            except GLib.Error as e: ok = False; r["error"] = str(e)[:200]
            print("AXJSON " + json.dumps({"ok": bool(ok), **r})); sys.exit(0 if ok else 2)
        if time.monotonic() > end: break
        time.sleep(.25)
    print("AXJSON " + json.dumps({"ok": False, "missing": a[0]})); sys.exit(1)
elif cmd in ("wait", "gone"):
    want, end = a[0].lower(), time.monotonic() + float(a[1] if len(a) > 1 else 10)
    while True:
        hit = next((r for n, r in rows() if want in (r["name"] + " \u241f " + r["text"]).lower()), None)
        if (hit is not None) == (cmd == "wait"): print("AXJSON " + json.dumps(hit or {})); sys.exit(0)
        if time.monotonic() > end: break
        time.sleep(.25)
    print("AXJSON " + json.dumps({"timeout": a[0]})); sys.exit(1)
'''


def run(P):
    L.note("settings_common", "helpers only; nothing to run")


def ax(*args, timeout=60):
    rc, out = L.py(AX, args=" ".join(shlex.quote(str(x)) for x in args), timeout=timeout)
    data = None
    for line in out.splitlines():
        if line.startswith("AXJSON "):
            try: data = json.loads(line[7:])
            except ValueError: pass
    if data is None and out.strip(): L.log("ax", args, "said", out[-400:])
    return rc, data


def rows(hidden=False):
    """Every showing node of VOCO's window (hidden=True: every node, as a closed list's options are):
    dicts with role, name, text, desc, st (states), d (depth)."""
    return ax("json", *(["all"] if hidden else []))[1] or []
def bash(script, root=False, timeout=60, quiet=True):
    """A shell script in the computer, as the person in their session or as root. Returns (status, output)."""
    return (L.sh if root else L.me)("bash -s", timeout=timeout, stdin=script, quiet=quiet)
def line(r): return f"{' ' * min(r['d'], 14)}{r['role']} | {r['name'][:110]} | {r['text'][:260] if r['text'] != r['name'] else '='} | {','.join(s for s in r['st'] if s not in ('showing', 'sensitive'))}"
def dump(label, hidden=False):
    """Puts the whole window in the log, and returns its rows."""
    got = rows(hidden); L.log(f"window: {label}\n" + "\n".join(line(r) for r in got)); return got
def press(name, role="-", nth=0, wait=12):
    rc, r = ax("press", name, role, nth, wait); L.log("press", name, "->", "ok" if rc == 0 else r); return rc == 0
def focus(name, role="-", nth=0, wait=8):
    rc, r = ax("focus", name, role, nth, wait)
    if rc: L.log("focus", name, "->", r)
    return rc == 0
def shows(words, seconds=10):
    """Waits until the window shows these words in a name or a text. Returns that node or None."""
    rc, r = ax("wait", words, seconds, timeout=seconds + 40); return r if rc == 0 else None
def gone(words, seconds=10): return ax("gone", words, seconds, timeout=seconds + 40)[0] == 0
def texts(got=None, roles=("paragraph", "notification", "alert", "status bar", "section", "heading", "label", "list item", "panel", "static")):
    return [r["text"] or r["name"] for r in (got if got is not None else rows()) if r["role"] in roles and (r["text"] or r["name"])]
def alerts(got=None): return [r["text"] or r["name"] for r in (got if got is not None else rows()) if r["role"] in ("notification", "alert") and (r["text"] or r["name"])]
def said(got=None): return " \u241f ".join(texts(got))


def clip(text):
    """Puts text on the clipboard, as a copy in another app does."""
    L.me("cat > /tmp/lab-clip.txt; (setsid xclip -selection clipboard -i /tmp/lab-clip.txt >/dev/null 2>&1 &) ; sleep .5", stdin=text)
def clipboard(): return L.me("timeout 5 xclip -selection clipboard -o 2>/dev/null")[1]
TYPED = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -.,/;'=")
def field(name, role="entry"):
    return next((r for r in rows() if r["role"] == role and same(r["name"], name)), None)
def fill(name, text, role="entry", paste=None):
    """Replaces a field's text as a person does: the keyboard goes to the field, select all, then the text typed, or
    pasted where the lab's keyboard has no key for it. Returns what the field then holds."""
    paste = (not set(text) <= TYPED) if paste is None else paste
    if paste: clip(text)
    if not focus(name, role): return None
    time.sleep(.3); L.q.chord("ctrl+a"); time.sleep(.2)
    if paste: L.q.chord("ctrl+v")
    elif text: L.q.type(text)
    else: L.q.chord("backspace")
    time.sleep(.7); r = field(name, role)
    return r["text"] if r else None
def same(have, want): return have.startswith(want[:-1]) if want.endswith("*") else have == want


def window_active():
    """Whether VOCO's window has the keyboard; None where AT-SPI shows no frame of it to ask (GNOME on Wayland)."""
    f = [r for r in rows() if r["role"] == "frame"]
    return any("active" in r["st"] for r in f) if f else None
def keyboard():
    """Makes sure VOCO's window has the keyboard, as after a person's click on its title."""
    if window_active() is not False: return True
    L.log("VOCO's window is shown without the keyboard, so its name in the window is clicked"); L.click_words("VOCO", 10); time.sleep(.8)
    ok = window_active()
    if not ok: L.q.shot("no-keyboard"); L.note("VOCO's window has the keyboard", "it does not, even after a click on it")
    return ok
def present():
    """A click on VOCO's launcher: it opens the popover, whether or not VOCO was running."""
    if L.voco_pid(): L.me(f"gio launch {L.ENTRY}", 20)
    else: L.launch()
def open_settings(section=None, shot=None):
    """Opens VOCO's Settings as a person does: its launcher, then the popover's Settings button. Returns whether it is open."""
    present(); ok = shows("Hide to tray", 25)
    if not ok: L.q.shot("no-popover"); dump("no popover"); return False
    if not any(r["name"] == "Settings sections" for r in rows()):
        if not press("Settings", "push button", 0, 10): dump("no Settings button"); return False
        if not shows("Settings sections", 12): L.q.shot("no-settings"); dump("Settings did not open"); return False
    time.sleep(1.2); keyboard()
    if section and not press(section, "push button"): return False
    time.sleep(.8)
    if shot: L.q.shot(shot)
    return True
def section(name): ok = press(name, "push button"); time.sleep(.8); return ok
def hide():
    """Hide to tray, and whatever stands in its way is logged."""
    ok = press("Hide to tray", "push button", 0, 6); time.sleep(1.2)
    if shows("Discard and hide", 1): press("Discard and hide"); time.sleep(1)
    return ok


def stop_voco():
    L.quit_voco(); L.me("pkill -9 -x voco; pkill -9 -f 'stream_worker[.]py'; systemctl --user stop lab-voco 2>/dev/null; systemctl --user reset-failed lab-voco 2>/dev/null; true"); time.sleep(1)
def start_voco(env=None, umask=None, wait=True):
    """Starts VOCO as at login, with more environment for it alone ({name: value}) and perhaps another umask."""
    e = " ".join(f"-E {shlex.quote(k + '=' + v)}" for k, v in (env or {}).items())
    u = f"-p UMask={umask}" if umask else ""
    L.me("systemctl --user reset-failed lab-voco 2>/dev/null; systemctl --user stop lab-voco 2>/dev/null")
    rc, out = L.me(f"systemd-run --user --collect -q --unit=lab-voco -p KillMode=process {u} -E VOCO_PERFORMANCE_LOG=1 {e} -- voco")
    if rc: L.log("start_voco", out)
    return L.ready(90) if wait else L.wait("VOCO", L.voco_pid, 30)
def restore(extra=None):
    """The settings every scenario begins and ends with: setup finished, British spelling, VOCO started as at login."""
    stop_voco(); L.me(f"rm -rf {C} ~/.config/voice"); L.seed_config(extra); pid = start_voco(); time.sleep(3); return pid
def write_config(value, mode="600"):
    """Writes config.json as a person's editor would: the text as given (a dict becomes JSON)."""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=1)
    L.me(f"mkdir -p {C} && cat > {C}/config.json && chmod {mode} {C}/config.json", stdin=text)
def read_config(): return L.config()
def fresh(config=None, env=None, umask=None, wipe=True):
    """VOCO from nothing: its settings and state removed, config.json written, started as at login."""
    stop_voco()
    if wipe: L.me(f"rm -rf {C} {STATE} ~/.config/voice")
    L.me(f"mkdir -p {C} && chmod 700 {C}")
    if config is not None: write_config(config)
    return start_voco(env, umask)
def modes(paths=None):
    """'mode owner name' of everything under VOCO's settings and state folders."""
    where = paths or f"{C} {STATE}"
    return L.me(f"find {where} -printf '%m %u %y %p\\n' 2>&1 | sed \"s|$HOME|~|\" | sort -k4")[1]
def loose(listing):
    """The entries that someone else could read or change: any group or other bit, or another owner. What Reset set aside
    keeps its own modes and owner; VOCO's folder around it, which nobody else can enter, is what protects it."""
    bad = []
    for l in listing.splitlines():
        if "/config.recovery-backup-" in l: continue
        p = l.split(" ", 3)
        if len(p) == 4 and p[0].isdigit() and (int(p[0], 8) & 0o077 or p[1] != "tester") and p[2] != "l": bad.append(l)
    return bad
def digest(path): return L.me(f"sha256sum {path} 2>&1 | cut -c1-16; stat -c '%a %U %F' {path} 2>&1")[1].replace("\n", " ")
def notices_start():
    """Begins to record the desktop notifications any program sends (what the person is told outside VOCO's window)."""
    L.me("systemctl --user stop lab-notify 2>/dev/null; rm -f /tmp/lab-notify.log; systemd-run --user --collect -q --unit=lab-notify -- sh -c \"exec stdbuf -oL dbus-monitor --session \\\"interface='org.freedesktop.Notifications',member='Notify'\\\" > /tmp/lab-notify.log 2>&1\"; sleep .7")
def notices():
    """The texts of the notifications since notices_start(): program, title and body of each."""
    out = L.me("grep -E '^   string \"' /tmp/lab-notify.log 2>/dev/null | cut -c11-700 | grep -vE '^\"(|dialog-[a-z]+|voco|VOCO.*png|[a-z-]+)\"$' | tr '\n' ' ' | tail -c 3000")[1]
    return out
def journal(since, pattern="."):
    """VOCO's own lines in the session's journal since a `date +%s` time."""
    return L.me(f"journalctl --user --since=@{since} --no-pager -o cat _COMM=voco 2>/dev/null | grep -E {shlex.quote(pattern)} | tail -40 | cut -c1-330", 40)[1]


PEPPER, WER_PEPPER = ["1919-142785-0000"], .7      # "Illustration long pepper": three words, so LongPepper written as one is two errors of three
def dictate(ids, label, expect=None, refuse=None, wer=.34):
    """One dictation into the open terminal. Checks the microphone opened and the words arrived; expect and refuse are
    words that must and must not be in what was typed. Returns what was typed."""
    if ids == PEPPER and wer is not None: wer = WER_PEPPER
    got, ref, live = L.dictate(L.terminal_text, ids); e = L.wer(ref, got)
    ok = live and "[2~" not in got and (e <= wer if wer is not None else bool(got.strip()))
    for w in expect or []: ok = ok and w in got
    for w in refuse or []: ok = ok and w not in got
    L.check(label, ok, f"live={live} wer={e:.2f} expect={expect} refuse={refuse} got={got!r}")
    if not ok: L.q.shot(re.sub(r"\W+", "-", label)[:40]); L.log("VOCO said:\n" + L.voco_log(25))
    return got


def listed(got=None):
    """The entries My words shows, those scrolled out of sight too."""
    return [r["name"][len("Remove "):] for r in (got if got is not None else rows(True)) if r["role"] == "push button" and r["name"].startswith("Remove ")]
def silence(seconds):
    """How long VOCO kept the microphone closed while nobody pressed anything: None if it stayed closed for all of it."""
    t = time.monotonic()
    while time.monotonic() - t < seconds:
        if L.recording(): return round(time.monotonic() - t, 1)
        time.sleep(.3)
    return None
def rest():
    """The microphone closed, whatever state the last check left VOCO in."""
    for _ in range(3):
        if not L.recording(): return True
        L.toggle(); time.sleep(3)
    return not L.recording()
def trace(n=12, pattern="toggle|surface|recording_state|handoff"):
    """VOCO's own trace of what reached it, without any dictated words: event and time."""
    return L.me(f"cat {STATE}/hotkey-trace.jsonl {STATE}/performance/hotkey*.jsonl 2>/dev/null | grep -E {shlex.quote(pattern)} | tail -{n} | cut -c1-220")[1]
