"""What the snap's scenarios share: the notifications VOCO showed, GNOME's Remote Desktop dialog and its orange
icon read by eye, snapd's and GNOME's own records. Not a scenario of its own: no run file lists it."""
import base64, re, shlex, subprocess, time
import vmlib as L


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


def find_words(name):
    """Every place the words stand on the screen, top to bottom: [(x, y, the word after them)]."""
    L.q.q("screendump", filename=f"{L.W}/ocr.png", format="png"); want, found = name.lower().split(), []
    for scale in (100, 150, 200, 300):
        subprocess.run(["convert", f"{L.W}/ocr.png", "-colorspace", "Gray", "-resize", f"{scale}%", f"{L.W}/ocr3.png"])
        rows = [r.split("\t") for r in subprocess.run(["tesseract", f"{L.W}/ocr3.png", "-", "--psm", "11", "tsv"], capture_output=True, text=True).stdout.splitlines()[1:]]
        rows = [r for r in rows if len(r) > 11 and r[11].strip()]
        for i in range(len(rows)):
            if [r[11].strip().lower() for r in rows[i:i + len(want)]] == want:
                l, t, w, h = map(int, rows[i][6:10]); after = rows[i + len(want)][11].strip().lower() if i + len(want) < len(rows) else ""
                found.append(((l + w // 2) * 100 // scale, (t + h // 2) * 100 // scale, after))
        if found: break
    return sorted(found, key=lambda f: f[1])


def press_button(name, seconds=20, avoid=("again",)):
    """Clicks a button by its words where the same words also stand in a sentence: the place not followed by `avoid`."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        places = find_words(name); buttons = [f for f in places if not f[2].startswith(avoid)]
        if buttons: L.q.click(*buttons[0][:2]); L.log("clicked", name, "at", buttons[0][:2], "of", places); return True
        time.sleep(1)
    L.log("no button on the screen:", name); return False


def has_dialog():
    """Whether GNOME's Remote Desktop dialog is on the screen, by its words."""
    w = L.screen_words().lower()
    return "remote interaction" in w or "remote desktop" in w


def dialog(seconds=8):
    """Where GNOME's Remote Desktop dialog stands: its title, Cancel and the Allow Remote Interaction row, or None."""
    title, cancel, row = (L.click_words(w, seconds, find=True) for w in ("Remote Desktop", "Cancel", "Allow Remote Interaction"))
    L.log("dialog", title, cancel, row)
    return (title, cancel, row) if title and cancel and row else None


def dialog_allow(d=None, switch=True):
    """Answers GNOME's dialog: the switch at the right end of its row (unless switch is False), then Share."""
    d = d or dialog()
    if not d: L.q.shot("no-dialog"); return False
    title, cancel, row = d; w = title[0] - cancel[0]
    if switch: L.q.click(title[0] + w * 86 // 100, row[1]); time.sleep(1)
    L.q.shot("dialog-before-share"); L.q.click(cancel[0] + 574, title[1]); time.sleep(4); return True


def dialog_cancel(d=None):
    d = d or dialog()
    if not d: L.q.shot("no-dialog"); return False
    L.q.click(*d[1]); time.sleep(2.5); return True


# ── snapd's and GNOME's records ─────────────────────────────────────────
def denials(show=None):
    """Every AppArmor and seccomp refusal the computer logged for VOCO's snap, in any boot, grouped: {what: times}.
    With show, also prints each kind with its count and one whole line of the log under that title."""
    out = L.sh("journalctl --no-pager -o short-monotonic | grep -E 'apparmor=\"DENIED\"|type=1326' | grep -E 'snap\\.voco|/snap/voco'", timeout=120)[1]
    groups, example = {}, {}
    for l in out.splitlines():
        f = dict(re.findall(r'(\w+)=("[^"]*"|\S+)', l))
        if "apparmor" not in f: key = f"seccomp syscall={f.get('syscall')} comm={f.get('comm')} code={f.get('code')}"
        else:
            f["name"] = re.sub(r"\d{3,}", "N", re.sub(r"/proc/\d+", "/proc/PID", f.get("name", "")))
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


def typing_sessions():
    """How many remote-desktop sessions GNOME holds now: one while VOCO types through the portal, none at rest."""
    out = L.me("gdbus introspect --session --dest org.gnome.Mutter.RemoteDesktop --object-path /org/gnome/Mutter/RemoteDesktop --recurse 2>&1 | grep -c 'node /org/gnome/Mutter/RemoteDesktop/Session/'")[1]
    try: return int(out.strip().splitlines()[-1])
    except (ValueError, IndexError): return -1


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
