"""What the snap's scenarios share: the notifications VOCO showed, GNOME's Remote Desktop dialog and its orange
icon read by eye, snapd's and GNOME's own records. Not a scenario of its own: no run file lists it."""
import base64, difflib, json, re, shlex, subprocess, time, traceback
import vmlib as L
from scenarios import toggle_lib as T


def run(P): L.note("snap_lib", "helpers only")


def clock():
    """The computer's own clock, in seconds."""
    try: return float(L.sh("date +%s.%N")[1].strip())
    except ValueError: return 0.0


# ── What VOCO told the person ───────────────────────────────────────────
def notes_start():
    """Records every desktop notification of the session from now on."""
    L.me("systemctl --user stop lab-notes 2>/dev/null; rm -f /tmp/lab-notes.log; cat > ~/lab-notes.sh; chmod +x ~/lab-notes.sh",
         stdin="#!/bin/sh\nexec stdbuf -oL dbus-monitor --session \"interface='org.freedesktop.Notifications',member='Notify'\" > /tmp/lab-notes.log 2>&1\n")
    L.app("/home/tester/lab-notes.sh", "lab-notes"); time.sleep(1.5)
    if L.me("systemctl --user is-active lab-notes")[1].strip() != "active": L.log("the notification recorder didn't start:", L.me("cat /tmp/lab-notes.log; journalctl --user -u lab-notes --no-pager | tail -5")[1])


def notes(since=0.0):
    """The notifications shown since a time of the computer's clock: [(seconds after since, title, text)]."""
    out, got = L.me("cat /tmp/lab-notes.log 2>/dev/null")[1], []
    for block in re.split(r"(?m)^method call ", out)[1:]:
        head = block.split("\n", 1)[0]
        if "member=Notify" not in head: continue
        m = re.search(r"time=([\d.]+)", head); t = float(m[1]) if m else 0.0
        s = re.findall(r'(?ms)^   string "(.*?)"$', block)
        if t >= since and len(s) >= 4: got.append((round(t - since, 1), s[2], s[3]))
    return got


def said(since, *words):
    """Whether a notification since then holds every one of the words (case ignored)."""
    return any(all(w.lower() in (s + " " + b).lower() for w in words) for _, s, b in notes(since))


GRAY = ("-colorspace", "Gray")
RED = ("-channel", "R", "-separate", "+channel", "-negate")
PINK = ("-color-matrix", "2.4 -2.4 0 0 0 0 0 0 0", "-channel", "R", "-separate", "+channel", "-negate")


# ── The screen ──────────────────────────────────────────────────────────
def crop(name, x=640, y=0, w=640, h=40, zoom=220):
    """A part of the screen at full size in the job log: the top bar's right half unless told otherwise."""
    p = f"{L.W}/{re.sub(r'[^A-Za-z0-9_.-]+', '-', name)}"
    try:
        L.q.q("screendump", filename=p + ".png", format="png")
        subprocess.run(["convert", p + ".png", "-crop", f"{w}x{h}+{x}+{y}", "+repage", "-resize", f"{zoom}%", "-quality", "60", p + ".jpg"], check=True)
        print(f"SHOT {p.rsplit('/', 1)[1]} {base64.b64encode(open(p + '.jpg', 'rb').read()).decode()}", flush=True)
    except Exception as e: L.log("no crop", name, e)


def orange(rows=34):
    """Runs of orange in the top bar, as [left, right, pixels]: GNOME's remote-access icon and its microphone sign."""
    L.q.q("screendump", filename=f"{L.W}/bar.png", format="png")
    out = subprocess.run(["convert", f"{L.W}/bar.png", "-crop", f"1280x{rows}+0+0", "+repage", "-depth", "8", "txt:-"], capture_output=True, text=True).stdout
    cols = {}
    for m in re.finditer(r"(?m)^(\d+),(\d+): \((\d+),(\d+),(\d+)", out):
        x, r, g, b = int(m[1]), int(m[3]), int(m[4]), int(m[5])
        if r > 190 and 60 < g < 175 and b < 90 and r - g > 60: cols[x] = cols.get(x, 0) + 1
    runs = []
    for x in sorted(cols):
        if runs and x - runs[-1][1] <= 3: runs[-1][1] = x; runs[-1][2] += cols[x]
        else: runs.append([x, x, cols[x]])
    return runs


def new_orange(now, before):
    """The runs of orange that weren't there before."""
    return [r for r in now if not any(abs(r[0] - b[0]) < 5 and abs(r[1] - b[1]) < 5 for b in before)]


def find_words(name, avoid=()):
    """Every place the words stand on the screen, top to bottom: [(x, y, the word after them)]. Reads the screen larger
    and in other colours until a place turns up whose next word isn't one of `avoid`: the same words in a sentence."""
    L.q.q("screendump", filename=f"{L.W}/ocr.png", format="png"); want, found = name.lower().split(), []
    for scale, look in ((100, GRAY), (150, GRAY), (200, GRAY), (200, RED), (300, GRAY)):
        subprocess.run(["convert", f"{L.W}/ocr.png", *look, "-resize", f"{scale}%", f"{L.W}/ocr3.png"])
        rows = [r.split("\t") for r in subprocess.run(["tesseract", f"{L.W}/ocr3.png", "-", "--psm", "11", "tsv"], capture_output=True, text=True).stdout.splitlines()[1:]]
        rows = [r for r in rows if len(r) > 11 and r[11].strip()]
        for i in range(len(rows)):
            if [r[11].strip().lower() for r in rows[i:i + len(want)]] == want:
                l, t, w, h = map(int, rows[i][6:10]); after = rows[i + len(want)][11].strip().lower() if i + len(want) < len(rows) else ""
                found.append(((l + w // 2) * 100 // scale, (t + h // 2) * 100 // scale, after))
        if any(not f[2].startswith(tuple(avoid)) if avoid else True for f in found): break
    return sorted(found, key=lambda f: f[1])


def press_button(name, seconds=20, avoid=("again",), at=None):
    """Clicks a button by its words where the same words also stand in a sentence: the place not followed by `avoid`.
    With `at`, the place the button is known to stand at is clicked when no reading of the screen finds it."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        places = find_words(name, avoid); buttons = [f for f in places if not f[2].startswith(tuple(avoid))]
        if buttons: L.q.click(*buttons[0][:2]); L.log("clicked", name, "at", buttons[0][:2], "of", places); return True
        time.sleep(1)
    if at: L.q.click(*at); L.log("not read on the screen, clicked where it stands:", name, at); return True
    L.log("no button on the screen:", name); return False


LISTED = False   # whether a screen reader finds the snap's controls here: on Debian it does, on Ubuntu AppArmor keeps it out


def push(name, seconds=20, avoid=None, at=None):
    """Presses one of setup's buttons: by its accessible name where this computer lists the window's controls, else by
    its words on the screen. Round 3: no reading of the screen found Debian's white Continue, so nothing was tested there."""
    global LISTED
    if not LISTED: LISTED = "button:" in L.names(); L.log("a screen reader finds the window's buttons here:", LISTED)
    if LISTED:
        rc, out = L.me(f"python3 ~/guest/ax.py press voco {shlex.quote(name)} {min(seconds, 20)}", seconds + 20); L.log("press", name, "->", out.strip()[-120:])
        if rc == 0: return True
    return L.click_words(name, seconds) if avoid is None else press_button(name, seconds, avoid, at)


def eyes(label=None):
    """The words on the screen by two readings: as they are, then VOCO's pink refusals alone, which the plain reading
    misses on VOCO's dark window (round 1 on Ubuntu 26.04)."""
    w = L.screen_words()
    subprocess.run(["convert", f"{L.W}/ocr.png", "-crop", "1020x740+75+40", "+repage", *PINK, "-resize", "250%", f"{L.W}/ocr-pink.png"])
    pink = " ".join(subprocess.run(["tesseract", f"{L.W}/ocr-pink.png", "-", "--psm", "11"], capture_output=True, text=True).stdout.split())
    if label: L.q.shot(label); L.log(f"{label}: {w[:900]}\n    in pink: {pink[:400]}")
    return f"{w} || {pink}"


def near(text, phrase, least=.8):
    """Whether a phrase stands in read words, letters misread here and there allowed."""
    def norm(s): return re.sub(r"[^a-z0-9+ ]", "", s.lower().replace("\u2019", "'")).split()
    t, p = norm(text), norm(phrase); p_ = " ".join(p)
    return max((difflib.SequenceMatcher(None, " ".join(t[i:i + len(p)]), p_).ratio() for i in range(max(1, len(t) - len(p) + 1))), default=0) >= least


def has_dialog():
    """Whether GNOME's Remote Desktop dialog is on the screen, by its title: VOCO's own page names its switch too."""
    w = L.screen_words().lower()
    return "remote desktop" in w and "cancel" in w


def dialog(seconds=8):
    """Where GNOME's Remote Desktop dialog stands: its title, Cancel and the Allow Remote Interaction row, or None."""
    title, cancel, row = (L.click_words(w, seconds, find=True) for w in ("Remote Desktop", "Cancel", "Allow Remote Interaction"))
    L.log("dialog", title, cancel, row)
    return (title, cancel, row) if title and cancel and row else None


def dialog_allow(d=None, switch=True):
    """Answers GNOME's dialog: the switch at the right end of its row (unless switch is False), then Share."""
    d = d or dialog()
    if not d:
        L.q.shot("no-dialog"); rc, out = L.me("python3 ~/guest/ax.py portal", 45); L.log("GNOME's dialog by its accessible names:", out); time.sleep(3); return rc == 0
    title, cancel, row = d; w = title[0] - cancel[0]
    if switch: L.q.click(title[0] + w * 86 // 100, row[1]); time.sleep(1)
    L.q.shot("dialog-before-share"); L.q.click(cancel[0] + 574, title[1]); time.sleep(4); return True


def dialog_cancel(d=None):
    d = d or dialog()
    if not d: L.q.shot("no-dialog"); return False
    L.q.click(*d[1]); time.sleep(2.5); return True


# ── snapd's and GNOME's records ─────────────────────────────────────────
DENIED = "grep -E 'apparmor=\"DENIED\"|type=1326' | grep -E 'snap\\.voco|/snap/voco'"


def denials(show=None, since=None):
    """Every AppArmor and seccomp refusal the computer logged for VOCO's snap, in any boot or since a time of the
    computer's clock, grouped: {what: times}. With show, also prints each kind with its count and one whole line of
    the log under that title."""
    out = L.sh(f"journalctl --no-pager -o short-monotonic {'--since=@%d' % since if since else ''} | {DENIED}", timeout=120, keep=400000)[1]
    groups, example = {}, {}
    for l in out.splitlines():
        f = dict(re.findall(r'(\w+)=("[^"]*"|\S+)', l.replace("msg='", " ")))
        if "apparmor" not in f: key = f"seccomp syscall={f.get('syscall')} comm={f.get('comm')} code={f.get('code')}"
        else:
            for k in ("name", "path"): f[k] = re.sub(r"snap\.voco\.voco-[0-9a-fN-]+", "snap.voco.voco-ID", re.sub(r"/proc/\d+", "/proc/PID", f.get(k, "")))
            f["name"] = re.sub(r":1\.\d+", ":1.N", f["name"])
            keys = ("operation", "class", "bus", "path", "interface", "member", "name", "comm", "requested_mask", "denied_mask", "mask", "peer_label", "peer", "family", "sock_type", "capname", "profile", "label")
            key = " ".join(f"{k}={re.sub(r'[0-9]{4,}', 'N', f[k])}" for k in keys if f.get(k))
        groups[key] = groups.get(key, 0) + 1; example.setdefault(key, l)
    if show:
        L.group(show)
        for k, n in sorted(groups.items(), key=lambda kv: -kv[1]): print(f"{n:6} x {k}\n         e.g. {example[k][:700]}")
        L.end()
    return groups


def shortcuts():
    """GNOME's custom keyboard shortcuts as the session holds them."""
    return L.me("dconf dump /org/gnome/settings-daemon/plugins/media-keys/")[1]


LEFT = 0   # the sessions GNOME itself keeps, one for each of its dialogs that was refused


def gnome_keeps():
    """Counts those with VOCO ended, so that typing_sessions leaves them out from now on. Round 3: three refusals in setup
    left three, and every ending of VOCO after them was reported as one that left a session behind."""
    global LEFT
    LEFT = 0; L.quit_voco(); time.sleep(2); LEFT = max(0, typing_sessions()); L.log("GNOME keeps", LEFT, "sessions of refused dialogs while no VOCO runs"); L.start_voco(); L.ready(90); time.sleep(6)


def typing_sessions():
    """How many remote-desktop sessions GNOME holds now: one while VOCO types through the portal, none at rest."""
    out = L.me("gdbus introspect --session --dest org.gnome.Mutter.RemoteDesktop --object-path /org/gnome/Mutter/RemoteDesktop --recurse 2>&1 | grep -c 'node /org/gnome/Mutter/RemoteDesktop/Session/'")[1]
    try: n = int(out.strip().splitlines()[-1])
    except (ValueError, IndexError): return -1
    return n - LEFT if n >= LEFT else n


def scope():
    """The processes snapd counts as VOCO still running: those in a cgroup of the snap, one 'pid name cgroup' a line."""
    return L.sh("for d in /proc/[0-9]*; do c=$(grep -o 'snap\\.voco\\.[^/]*' $d/cgroup 2>/dev/null | head -1); [ -n \"$c\" ] && echo \"${d#/proc/} $(cat $d/comm 2>/dev/null) $c\"; done; true")[1]


CLIPBOARD = """import gi
gi.require_version('Gtk', '3.0')
from gi.repository import Gtk, Gdk
for n in ('CLIPBOARD', 'PRIMARY'): print(n, repr(Gtk.Clipboard.get(Gdk.Atom.intern(n, False)).wait_for_text()))
"""
def clipboard():
    """The clipboard and the primary selection, read through the X server as any X program reads them."""
    return L.me("GDK_BACKEND=x11 timeout 15 python3 -c " + shlex.quote(CLIPBOARD) + " 2>&1 | tail -3", 30)[1]


def paste_clipboard(read=None):
    """Pastes the clipboard into the lab's terminal as a person does (Ctrl+Shift+V) and returns what arrived."""
    read = read or L.terminal_text; before = read(); L.q.chord("ctrl+shift+v"); time.sleep(.3)
    after = L.settle(read, before, 8); return after[len(before):] if after.startswith(before) else after


# ── VOCO ────────────────────────────────────────────────────────────────
def start_traced():
    """Starts VOCO as at login with its shortcut trace on (docs/troubleshooting.md, Shortcut traces)."""
    L.quit_voco(); time.sleep(1)
    L.me("systemctl --user reset-failed lab-voco 2>/dev/null; systemctl --user stop lab-voco 2>/dev/null")
    L.me("systemd-run --user --collect -q --unit=lab-voco -E VOCO_PERFORMANCE_LOG=1 -E VOCO_HOTKEY_TRACE=1 -- snap run voco")
    pid = L.ready(90); time.sleep(6); return pid


def trace(pattern=".", n=60):
    """The last lines of VOCO's shortcut trace that match a pattern."""
    return L.me(f"tail -c 600000 {L.STATE_DIR}/hotkey-trace.jsonl 2>/dev/null | grep -E {shlex.quote(pattern)} | tail -{n} | cut -c1-260", 30)[1]


def rest(seconds=3.0):
    """Brings VOCO to rest: if a microphone is open, the shortcut once more. Returns whether it rests now."""
    time.sleep(.4)
    for _ in range(3):
        if not L.recording(): return True
        L.toggle(); time.sleep(seconds)
    return not L.recording()


def tap(hold=.06):
    """One press of Super+X, as a quick finger does it. Returns the moment its letter went down."""
    L.q.key("meta_l", True); time.sleep(.03); t = time.monotonic(); L.q.key("x", True); time.sleep(hold)
    L.q.key("x", False); time.sleep(.03); L.q.key("meta_l", False); return t


def finish_test(start=None):
    """Finish test, whose moving dots hide its words from OCR on Ubuntu 24.04: it stands where Start test stood."""
    return push("Finish test", 12, avoid=(), at=start or (174, 682))


START = None   # where the voice test's Start test stood


def go_on(seconds=20):
    """Continue after the voice test: by its words, or, where they aren't read (round 2), by its place beside Test again,
    or, where those aren't read either (round 3), where Start test stood: while typing isn't allowed yet it is there."""
    if push("Continue", seconds): return True
    p = L.click_words("Test again", 6, find=True)
    if p: L.q.click(p[0] - 119, p[1]); L.log("Continue wasn't read, so it is clicked beside Test again", p); return True
    if START: L.q.click(*START); L.log("neither button was read, so Continue is clicked where Start test stood", START)
    return bool(START)


def voice_test():
    """The voice test of setup's second screen. Returns whether its next screen came."""
    global START
    places = find_words("Start test"); at = START = places[-1][:2] if places else None
    if not push("Start test", 30, avoid=("turns", "tums"), at=at): return False
    time.sleep(1.2); L.play(L.clip(L.LONGER[0])).wait(); time.sleep(.5); finish_test(at); time.sleep(3)
    return True


def walk_setup(started=True):
    """First-run setup from its first screen to Done, GNOME's dialog allowed: the lab's own walk with this file's eyes.
    Returns whether VOCO's settings say it is complete."""
    if started: L.launch(); time.sleep(8)
    eyes("walk-1"); ok = push("Continue", 40); time.sleep(2.5)
    if ok and (near(eyes("walk-2"), "Allow typing") or LISTED and "button: Allow typing" in L.names()) and push("Allow typing", 15, avoid=("again",)): time.sleep(3); dialog_allow(); time.sleep(2)
    ok = ok and voice_test() and go_on() and push("Skip for now", 30); time.sleep(3); last = eyes("walk-last")
    ok = ok and push("Done", 20); time.sleep(3)
    done = (L.config() or {}).get("onboardingCompleted") is True and L.me(f"test -s {L.CONFIG_DIR}/remote-desktop-token")[0] == 0
    if not done: L.log("setup didn't complete", ok, last[:400])
    return done


def toggles(n=2):
    """The last Toggle calls VOCO heard, from its shortcut trace: [(ms of VOCO's clock, whether it counted)]."""
    out, got = trace("bus_toggle_received|bus_toggle_repeat_ignored|socket_toggle_received|eval_toggle_entered", 60), []
    for l in out.splitlines():
        m = re.search(r'"t_ms":(\d+)', l)
        if not m: continue
        if "_received" in l: got.append([int(m[1]), False])
        elif "eval_toggle_entered" in l and got: got[-1][1] = True
    return [tuple(g) for g in got[-n:]]


# ── Round 3: ways in, ways out, and sessions ────────────────────────────
FILE = "/root/voco.snap"
CONNECT = "snap connect voco:audio-record; snap connect voco:login-session-observe"


def on_path():
    """Debian gives /snap/bin to login shells only; one link makes `voco` mean the snap in the lab's shell too."""
    if L.me("command -v voco")[0] != 0: L.sh("ln -sf /snap/bin/voco /usr/local/bin/voco"); L.me("command -v voco; voco --version", quiet=False)


def gnome_wayland(): return L.SNAP and L.SESSION == "wayland" and L.DE == "gnome"


def set_up():
    """Whether setup is complete, with GNOME's permission and VOCO's shortcut where this session needs them."""
    done = (L.config() or {}).get("onboardingCompleted") is True
    return done and (not gnome_wayland() or L.me(f"test -s {L.CONFIG_DIR}/remote-desktop-token")[0] == 0 and "voco/" in shortcuts())


def start(env="", unit="lab-voco"):
    """Starts VOCO as at login, with only the variables named, and waits until it rests."""
    L.me(f"systemctl --user reset-failed {unit} 2>/dev/null; systemctl --user stop {unit} 2>/dev/null")
    L.me(f"systemd-run --user --collect -q --unit={unit} -p KillMode=process {env} -- snap run voco"); pid = L.ready(90); time.sleep(6); return pid


def click_launcher():
    """A real click on VOCO's launcher: GIO starts the desktop entry and names it to the program, which `gio launch` doesn't."""
    L.me("cat > /tmp/lab-launch.py", stdin=f"try:\n    from gi.repository import GioUnix as G; G.DesktopAppInfo\nexcept (ImportError, AttributeError): from gi.repository import Gio as G\nG.DesktopAppInfo.new_from_filename('{L.ENTRY}').launch([], None)\n")
    return L.me("systemd-run --user --collect -q -p KillMode=process -- /usr/bin/python3 /tmp/lab-launch.py")


def quit_from_tray():
    """Quit VOCO chosen in the tray menu, as a person ends VOCO. Returns (the menu offered it, seconds until VOCO was gone or None)."""
    found, enabled, menu = T.tray("Quit VOCO")
    if not (found and enabled): L.log("the tray offers no Quit VOCO:", menu); return False, None
    t = time.monotonic(); T.tray("Quit VOCO", True); gone = L.wait("VOCO to end", lambda: not L.voco_pid(), 15, .2)
    return True, round(time.monotonic() - t, 1) if gone else None


def refresh(force=False):
    """This branch's snap once more over the installed one, as a store update: a new revision. Returns (status, snapd's words)."""
    rc, out = L.sh(f"snap install --dangerous {'--ignore-running' if force else ''} {FILE} 2>&1 | tail -3; exit ${{PIPESTATUS[0]}}", timeout=900)
    L.sh(CONNECT + "; true"); return rc, out[-300:]


def in_review():
    """What Review holds, oldest first, as [(id, text)]: only the lab's own public clips were ever dictated here."""
    out = L.me(f"cat {L.STATE_DIR}/crash-recovery/recovered.json 2>/dev/null", keep=60000)[1]
    try: d = json.loads(out)
    except ValueError: return []
    d = d.get("entries", []) if isinstance(d, dict) else d
    return [(e.get("id"), e.get("text", "")) for e in d if isinstance(e, dict)]


def beginning(ids, got):
    """How well some text matches the beginning of the clips, by word error rate, and how many words it has."""
    k = len(L.words(got)); return (L.wer(" ".join(L.reference(ids).split()[:k]), got) if k else 1.0), k


def part(label, f, *a, after=True):
    """One piece of a long scenario: a mistake in it doesn't end the rest, and the questions after a scenario follow it."""
    since = L.now(); L.log("---", label, "begins")
    try: f(*a)
    except SystemExit: raise
    except Exception as e: traceback.print_exc(); L.check(f"{label}: ran to its end", False, repr(e)); L.q.shot(f"{label}-exception")
    if after: L.after(label, since)
