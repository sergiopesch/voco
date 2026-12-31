"""Helpers of the layouts scenarios, not a scenario: the desktop's keyboard settings as a person changes them, keys
by their place on the keyboard (QEMU's names are a US keyboard's places), and a dictation that says which key
started and stopped it, so a shortcut that fails is told apart from a paste that fails."""
import json, re, time
import vmlib as L

X11 = L.SESSION == "x11"
SHORT, MID, APOS = L.SHORT, ["251-118436-0000"], L.LONGER   # 2 s; 6 s, two sentences; 15 s with an apostrophe and commas
SHORTCUT = "meta_l+x" if L.OWN_KEY else "f8"


def run(P): pass


# ── Keys ────────────────────────────────────────────────────────────────
def tap(key, hold=.05, gap=.06):
    L.q.key(key, True); time.sleep(hold); L.q.key(key, False); time.sleep(gap)
def press(keys, hold=.08):
    """A sequence of keys by place, space-separated; a+b is a chord."""
    for k in keys.split():
        if "+" in k: L.q.chord(k, hold); time.sleep(.06)
        else: tap(k, max(hold - .03, .03))
def typed(keys, wait=.7, hold=.08, read=None):
    """What the target received for some key presses."""
    read = read or L.terminal_text; before = read(); press(keys, hold); time.sleep(wait); after = read()
    return after[len(before):] if after.startswith(before) else after


# ── The desktop's keyboard settings ─────────────────────────────────────
def set_layout(ids=("us",), options=()):
    """The session's layouts (xkb names such as fr or us+dvorak) and XKB options, set the way this desktop's own
    keyboard settings set them: GNOME's input sources, setxkbmap on X11, KWin's kxkbrc on Plasma Wayland."""
    ids, options = list(ids), list(options)
    lay = ",".join(i.split("+")[0] for i in ids); var = ",".join((i.split("+") + [""])[1] for i in ids)
    if L.DE == "gnome":
        src = "[" + ", ".join(f"('xkb', '{i}')" for i in ids) + "]"; opt = "[" + ", ".join(f"'{o}'" for o in options) + "]"
        rc, out = L.me(f'gsettings set org.gnome.desktop.input-sources xkb-options "{opt}"; gsettings set org.gnome.desktop.input-sources sources "{src}"; sleep 1.5; '
                       "gsettings get org.gnome.desktop.input-sources sources; gsettings get org.gnome.desktop.input-sources xkb-options")
    elif X11:
        rc, out = L.me(f"setxkbmap -layout {lay} -variant '{var}' -option '' {' '.join('-option ' + o for o in options)}; sleep .5; setxkbmap -query")
    elif L.DE == "kde":
        w = "kwriteconfig6 --file kxkbrc --group Layout --key"
        rc, out = L.me(f"{w} Use true; {w} LayoutList {lay}; {w} VariantList '{var}'; {w} ResetOldOptions true; {w} Options '{','.join(options)}'; "
                       "dbus-send --session --type=signal /Layouts org.kde.keyboard.reloadConfig; sleep 1.5; grep -vE '^$' ~/.config/kxkbrc")
    else: rc, out = 1, f"the lab can't set a layout on {L.DE}"
    L.log("layout", ids, options, "->", rc, out.replace("\n", " | ")[-260:]); time.sleep(1.5); return rc == 0


def gnome_sources(pairs):
    """GNOME's input sources, such as [("xkb", "us"), ("ibus", "anthy")]. The first is the one in use at a change."""
    src = "[" + ", ".join(f"('{k}', '{v}')" for k, v in pairs) + "]"
    rc, out = L.me(f'gsettings set org.gnome.desktop.input-sources sources "{src}"; sleep 2; gsettings get org.gnome.desktop.input-sources sources; ibus engine 2>&1 | tail -1')
    L.log("input sources", pairs, "->", rc, out.replace("\n", " | ")[-260:]); return out


def restart_voco():
    """VOCO quit and started again as at login, so it takes its shortcut afresh, as after signing in with this layout."""
    L.quit_voco(); time.sleep(1); L.start_voco(); pid = L.ready(90); time.sleep(5); return pid


# ── A dictation, and how it began and ended ─────────────────────────────
def mic(open_=True, seconds=2.5):
    """Waits until a microphone stream is open (or closed). Returns whether it came to that."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if L.recording() == open_: return True
        time.sleep(.2)
    return False


def slowly(chord, each=.5):
    """A chord as a Slow Keys user presses it: each key held until the desktop takes it, then the next, all of them down."""
    ks = chord.split("+")
    for k in ks: L.q.key(k, True); time.sleep(each)
    for k in reversed(ks): L.q.key(k, False); time.sleep(.05)


def dictation(read, ids, keys=None, during=None, lead=.5, tail=.7, hold=.08, stop=None, command=False, each=0):
    """One dictation into the target `read` reads. `keys` is [(what, chord)], tried in turn to start it; when none
    opens the microphone, `voco --toggle` does, so the paste is still tested. It is stopped with the key that started
    it (or `stop`), else with the command. `during()` runs while the first clip plays. `each`: see slowly().
    Returns {"start": what started it or None, "stop": what stopped it or None, "got": the text that arrived}."""
    keys = [] if command else keys or [("the shortcut", SHORTCUT)]   # command: `voco --toggle` alone, no key at all
    chord = (lambda k: slowly(k, each)) if each else (lambda k: L.q.chord(k, hold))
    if L.recording():
        L.log("a microphone was open before the dictation; closing it"); L.cli_toggle(); mic(False, 4)
    before = read(); start = key = None
    for what, k in keys:
        chord(k)
        if mic(): start, key = what, k; break
    if not start:
        L.cli_toggle()
        if mic(): start = "voco --toggle"
    time.sleep(lead)
    if during:
        p = L.play(L.clip(ids[0])); during(); p.wait(); time.sleep(.25); L.say(ids[1:])
    else: L.say(ids)
    time.sleep(tail); end = None
    stop = stop or key
    if stop:
        chord(stop)
        if mic(False, 3): end = "the shortcut"
    if not end and L.recording():
        L.cli_toggle()
        if mic(False, 4): end = "voco --toggle"
    elif not end: end = "already ended"
    after = L.settle(read, before)
    got = after[len(before):] if after.startswith(before) else after
    return {"start": start, "stop": end, "got": got}


def problems(got, ids, base=None):
    """What is wrong with the text of a dictation of these clips: [] when every word arrived as recognised."""
    ref, bad = L.reference(ids), []
    e = L.wer(ref, got)
    if e > .34: bad.append(f"word error rate {e:.2f}")
    elif e > .15: L.log(f"word error rate {e:.2f} for {got!r}")
    if "[2~" in got or "\x1b" in got: bad.append(f"{got.count('[2~')} escape sequences of a plain Insert")
    odd = sorted({c for c in got if ord(c) > 126 or ord(c) < 32})
    if odd: bad.append(f"characters no recogniser writes: {odd!r}")
    if "'" in ref and e <= .34 and "'" not in got: bad.append("the apostrophe is missing")
    want, have = L.words(ref)[:3], L.words(got)[:5]
    if e <= .34 and sum(w in have for w in want) < 2: bad.append(f"the first words are missing (it begins {' '.join(have)!r})")
    if base is not None and not bad and got.strip() != base.strip(): bad.append("differs from the same clip on the US layout")
    return bad


PASTES = r"""
import collections, glob, json, os, sys
n = collections.Counter()
for f in sorted(glob.glob(os.path.expanduser(sys.argv[1]) + "/**/performance*.jsonl", recursive=True)):
    for l in open(f, errors="replace"):
        if "native_dispatch" not in l: continue
        try: r = json.loads(l)
        except ValueError: continue
        o = r.get("outcome")
        if o: n[o + ("" if o != "dispatched" else f", by {r.get('paste_keys')}, read: {r.get('selection_read')}")] += 1
print("PASTES " + json.dumps(n))
"""
def tally():
    """How many pastes VOCO has sent so far, by outcome, the keyboard that sent them and the read VOCO saw, counted from
    its own timing log (it holds no words). "read: none": VOCO itself saw that no app took the paste."""
    out = L.py(PASTES, args=L.STATE_DIR, timeout=40)[1]
    m = re.search(r"^PASTES (.*)$", out, re.M)
    return json.loads(m[1]) if m else {}
def since(a):
    b = tally(); return {k: b.get(k, 0) - a.get(k, 0) for k in sorted(set(a) | set(b)) if b.get(k, 0) != a.get(k, 0)}


def explain(n=25):
    """VOCO's own last words, for a failure's log."""
    L.log("VOCO said:\n" + L.voco_log(n)); L.log("VOCO's timing log:\n" + L.perf_events("native_dispatch|hotkey|shortcut|paste", 14))


def clipboard():
    return L.me("(xclip -o -selection clipboard 2>/dev/null || wl-paste -n 2>/dev/null) | head -c 500", 15)[1]


def copy(text, hold=20):
    """Puts text on the clipboard and the primary selection the way VOCO does on this desktop, for `hold` seconds at most."""
    if L.DE == "kde" and not X11: cmd = "wl-copy < /tmp/lab-copy; wl-copy --primary < /tmp/lab-copy"
    else: cmd = f"(timeout {hold} xclip -selection primary -i /tmp/lab-copy & timeout {hold} xclip -selection clipboard -i /tmp/lab-copy &)"
    L.me(f"cat > /tmp/lab-copy; {{ {cmd}; }} >/dev/null 2>&1; sleep .5", stdin=text)


def refocus():
    L.q.click(640, 420); time.sleep(.5)


# ── What the person is told ─────────────────────────────────────────────
def listen():
    """Begins to record the desktop's notifications (lab/guest/ui_notes.py)."""
    L.me("systemctl --user stop lab-lnotes 2>/dev/null; rm -f /tmp/lab-lnotes.jsonl"); L.app("python3 /home/tester/guest/ui_notes.py /tmp/lab-lnotes.jsonl", "lab-lnotes"); time.sleep(.8)
def told(clear=True):
    """The notifications of VOCO since listen() or the last call: "title: body" of each, repeats left out."""
    out, seen = L.me("cat /tmp/lab-lnotes.jsonl 2>/dev/null")[1], []
    if clear: L.me(": > /tmp/lab-lnotes.jsonl")
    for l in out.splitlines():
        try: r = json.loads(l)
        except ValueError: continue
        t = f"{r.get('title')}: {r.get('body')}"
        if r.get("title") and t not in seen: seen.append(t)
    return seen
