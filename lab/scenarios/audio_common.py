"""Helpers of the audio scenarios, with no checks of its own: the notifications VOCO sends, whether a microphone
stream is open, a dictation with an event in its middle, an event raced against a start or a stop, and whether
VOCO still dictates afterwards without being started again."""
import re, subprocess, time
import vmlib as L

AFTER = False
NOTES = "/tmp/audio-notes.txt"
WATCH = r"""#!/bin/bash
rule="type='method_call',interface='org.freedesktop.Notifications',member='Notify'"
if command -v dbus-monitor >/dev/null; then exec dbus-monitor --session "$rule" >> /tmp/audio-notes.txt 2>&1
else exec busctl --user monitor --match "$rule" >> /tmp/audio-notes.txt 2>&1; fi
"""


def run(P): L.note("audio_common", "helpers only")


# ── What VOCO says ──────────────────────────────────────────────────────
def watch():
    """Records every desktop notification the session is asked to show, from now on. Call again after a restart."""
    if L.me("systemctl --user is-active -q audio-notes && test -e /tmp/audio-notes.txt")[0] == 0: return True
    L.me("cat > ~/audio-notes.sh; chmod +x ~/audio-notes.sh; systemctl --user stop audio-notes 2>/dev/null; systemctl --user reset-failed audio-notes 2>/dev/null; : > /tmp/audio-notes.txt", stdin=WATCH)
    L.app("/home/tester/audio-notes.sh", "audio-notes"); time.sleep(2)
    L.py("""from gi.repository import Gio, GLib
try: Gio.bus_get_sync(Gio.BusType.SESSION).call_sync('org.freedesktop.Notifications', '/org/freedesktop/Notifications', 'org.freedesktop.Notifications', 'Notify', GLib.Variant('(susssasa{sv}i)', ('lab', 0, '', 'lab probe', 'the watcher works', [], {}, 2000)), None, 0, 3000, None)
except GLib.Error as e: print(e.message)
""")
    time.sleep(1.5); ok = any(s == "lab probe" for _, s, _ in notes())
    if not ok: L.me("systemctl --user status audio-notes --no-pager 2>&1 | tail -6; head -c 1500 /tmp/audio-notes.txt", quiet=False)
    L.check("the lab can see desktop notifications", ok or None, "" if ok else "no probe seen: 'says so' checks read VOCO's log instead")
    return ok


def notes():
    """Every notification so far, oldest first: (app, summary, body)."""
    out, found = L.me(f"cat {NOTES} 2>/dev/null", timeout=40)[1], []
    for block in re.split(r"(?m)^(?=method call |.{0,3}Type=method_call)", out):
        s = []
        for line in block.splitlines():
            if m := re.match(r'\s+(?:string|STRING) "(.*)$', line): s.append(re.sub(r'";?$', "", m[1]))
        if len(s) >= 4: found.append((s[0], s[2], s[3]))
    return found
def said(since):
    """What VOCO itself said since notes()[since]: (summary, body)."""
    return [(s, b) for a, s, b in notes()[since:] if a == "VOCO"]
def voco_lines(pattern, n=14):
    """VOCO's own last lines that match a pattern, wherever this desktop keeps a program's output."""
    return L.me(f"(journalctl --user -b --no-pager -o short-precise _COMM=voco 2>/dev/null; cat ~/.xsession-errors ~/voco.log 2>/dev/null) | grep -aiE '{pattern}' | tail -{n} | cut -c1-260")[1]
def log_tail(n=14):
    """VOCO's own last lines about capture, for the log."""
    return voco_lines("capture|interrupt|microphone|pulse|source|record", n)


# ── The microphone ──────────────────────────────────────────────────────
def mic():
    """True while some program records, False while none does, None while the sound server doesn't answer."""
    rc, out = L.me("timeout 4 pactl list source-outputs 2>&1")
    return None if rc else "Source Output" in out
def streams():
    """The recording streams there are, one line each: who records and from what."""
    rc, out = L.me("timeout 4 pactl list source-outputs 2>&1")
    if rc: return None
    return [" ".join(re.findall(r'(?:application\.name|application\.process\.binary|media\.name|node\.name) = "[^"]*"', b)) + " " + " ".join(re.findall(r"(?m)^\s*(?:Source|Sample Specification|Corked): .*$", b)).replace("\t", "") for b in out.split("Source Output #")[1:]]
def voco_mic():
    """True while VOCO itself records, whatever other programs do; None while the sound server doesn't answer."""
    rc, out = L.me("timeout 4 pactl list source-outputs 2>&1")
    return None if rc else any('application.name = "VOCO"' in b or 'media.name = "Dictation"' in b or "WebKit" in b for b in out.split("Source Output #")[1:])
def wait_voco(state, seconds=8, step=.25):
    t = time.monotonic()
    while time.monotonic() - t < seconds:
        if voco_mic() is state: return round(time.monotonic() - t, 2)
        time.sleep(step)
    return None
def wait_mic(state, seconds=6, step=.25):
    """Waits until a microphone stream is open (state True) or none is (False). Returns the seconds it took, or None."""
    t = time.monotonic()
    while time.monotonic() - t < seconds:
        if mic() is state: return round(time.monotonic() - t, 2)
        time.sleep(step)
    return None
def rest(seconds=8):
    """Leaves VOCO at rest: a dictation that still runs is stopped with the shortcut."""
    if mic() is not True: return True
    L.toggle(); ok = wait_mic(False, seconds)
    if ok is None: L.log("rest: a stream is still open:", streams())
    time.sleep(.8); return ok is not None
def server_back(seconds=30):
    """Waits until the sound server answers and lists a microphone that is not a monitor."""
    cmd = "timeout 4 pactl info >/dev/null 2>&1 && timeout 4 pactl list short sources 2>/dev/null | grep -v '\\.monitor' | grep -q . && timeout 4 pactl get-default-source 2>/dev/null | grep -v '\\.monitor$' | grep -q ."
    return bool(L.wait("the sound server and a microphone", lambda: L.me(cmd)[0] == 0, seconds, .5))
def default_source(): return L.me("timeout 4 pactl get-default-source 2>&1")[1].strip()
def sources(): return L.me("timeout 4 pactl list short sources 2>&1")[1]
def facts(label=""):
    L.me("pipewire --version 2>&1 | tail -1; wireplumber --version 2>&1 | tail -1; timeout 5 pactl info 2>&1 | grep -E 'Server Name|Server Version|Default S|Default Sample'; echo sources:; timeout 5 pactl list short sources; echo cards:; timeout 5 pactl list short cards; systemctl --user is-active pipewire pipewire-pulse wireplumber pipewire-pulse.socket pulseaudio 2>&1 | tr '\\n' ' '", quiet=False)


# ── Words ───────────────────────────────────────────────────────────────
def kept(ref, got):
    """How many of the reference's first words arrived: the longest beginning of it that what arrived matches
    (word error rate at most .34)."""
    r, h = L.words(ref), L.words(got); d, best = list(range(len(h) + 1)), 0
    for i, a in enumerate(r, 1):
        p, d[0] = d[0], i
        for j, b in enumerate(h, 1): p, d[j] = d[j], min(d[j] + 1, d[j - 1] + 1, p + (a != b))
        if d[-1] / i <= .34: best = i
    return best
def matched(ref, got):
    """How many of the reference's words arrived, in order (the longest common run of words, gaps allowed)."""
    r, h = L.words(ref), L.words(got); d = [0] * (len(h) + 1)
    for a in r:
        p = 0
        for j, b in enumerate(h, 1): p, d[j] = d[j], p + 1 if a == b else max(d[j], d[j - 1])
    return d[-1]
def duration(ids):
    import wave
    total = 0
    for i in ids:
        with wave.open(str(L.clip(i))) as w: total += w.getnframes() / w.getframerate()
    return total
def spoken(ids, seconds):
    """About how many of the clips' words had been said this many seconds into them."""
    return int(len(L.words(L.reference(ids))) * min(1, seconds / duration(ids)))


def works(label, mic_no=1, tries=2, name="the next dictation arrives, VOCO not started again"):
    """A short dictation into the open terminal. The first attempt is the check; a second says whether it was a one-off."""
    rounds = []
    for _ in range(tries):
        before, n0 = L.terminal_text(), len(notes())
        L.toggle(); opened = wait_mic(True, 8)
        if opened is not None:
            L.say(L.SHORT, mic=mic_no); time.sleep(.7); L.toggle(); wait_mic(False, 8)
        got = L.settle(L.terminal_text, before, seconds=9)[len(before):] if opened is not None else ""
        ok = opened is not None and L.good(L.reference(L.SHORT), got)
        rounds.append({"ok": ok, "opened": opened, "got": got, "said": said(n0)})
        if ok: break
        rest(); time.sleep(3)
    L.check(f"{label}: {name}", rounds[0]["ok"], rounds)
    if not rounds[0]["ok"]: L.q.shot(f"works-{label}"); L.log("VOCO's log:\n" + log_tail())
    return rounds[-1]["ok"]


def begin():
    """What every audio scenario starts with: the notification watcher, the sound server's facts, a terminal that has
    the keyboard and a dictation that arrives. Where the first doesn't arrive, VOCO is started afresh once (the lab's
    notes: Ubuntu 24.04 GNOME Wayland after a restart of the computer)."""
    watch(); facts()
    if not L.open_terminal(): return False
    if works("before anything", tries=1, name="a dictation arrives"): return True
    L.q.shot("before-anything"); L.log("VOCO is started afresh, as the lab's notes say for a first dictation that doesn't arrive")
    L.close_terminal(); L.fresh_voco(); time.sleep(6); watch()
    if not L.open_terminal(): return False
    return works("after VOCO was started afresh", name="a dictation arrives")


def mid(label, event, at=5.0, ids=None, expect="stops", undo=None, mic_no=1, after=True):
    """One dictation of a 15 s clip with an event `at` seconds into the speech.
    expect: 'stops' (VOCO must close the microphone and say so), 'continues' (the dictation must go on and its
    words arrive), 'either' (one or the other, whichever the sound server makes of the event) or 'observe'
    (only recorded). Returns what happened."""
    ids = ids or L.LONGER; ref = L.reference(ids)
    rest(); pid, n0, before = L.voco_pid(), len(notes()), L.terminal_text()
    L.toggle(); opened = wait_mic(True, 8)
    if opened is None:
        L.check(f"{label}: the dictation started", False, f"said={said(n0)} streams={streams()}"); L.log(log_tail())
        undo and undo(); return None
    speech = L.play(L.clip(ids[0]), mic_no); time.sleep(at)
    seen = L.terminal_text()[len(before):]
    t = time.monotonic(); event(); took = round(time.monotonic() - t, 2)
    closed = wait_mic(False, 12, .3) if expect != "continues" else None
    first_said = said(n0)
    speech.wait(); time.sleep(1.0)
    if undo: undo()
    server_back()
    # A frozen or dead server can't say whether the stream is gone: ask again now that it answers.
    if closed is None and expect != "continues": time.sleep(1.5); closed = None if mic() else "by the time the server answered"
    still = mic()
    if still: L.toggle(); stopped = wait_mic(False, 9)
    else: stopped = 0
    got = L.settle(L.terminal_text, before, seconds=12)[len(before):]
    told = said(n0); k = matched(ref, got); due = spoken(ids, at)
    r = {"opened": opened, "event took": took, "on screen at the event": len(L.words(seen)), "arrived": len(L.words(got)), "kept": k, "spoken by then": due,
         "closed after": closed, "open at the end": still, "said": told, "said within 12 s": first_said, "got": got}
    L.log(label, r); L.log("VOCO's log:\n" + log_tail(8))
    same = L.voco_pid() == pid and bool(pid)
    L.check(f"{label}: VOCO is the same process", same, f"{pid} -> {L.voco_pid()}")
    if expect == "either": expect = "continues" if still else "stops"; L.log(label, "was taken as", expect)
    if expect == "stops":
        L.check(f"{label}: VOCO closes the microphone", closed is not None and not still, f"closed after {closed} s; open at the end: {still}; {streams()}")
        L.check(f"{label}: VOCO says so", bool(told), told)
        L.check(f"{label}: the words said before it are on the screen", k >= max(1, due - 12) if due >= 4 else None, f"{k} of about {due} words said before the event arrived ({len(L.words(seen))} were on screen at that moment): {got!r}")
    elif expect == "continues":
        L.check(f"{label}: the dictation goes on and its words arrive", bool(still) and L.good(ref, got), f"open until stopped: {still}; wer={L.wer(ref, got):.2f} got={got!r}")
        L.check(f"{label}: VOCO reports no interruption", not told, told)
    else:
        L.note(f"{label}: what happened", f"microphone closed by itself: {closed}; said: {told}; {k} of {len(L.words(ref))} words arrived ({due} said before the event): {got!r}")
    if stopped is None: L.check(f"{label}: the shortcut stops the dictation afterwards", False, streams())
    if after: works(label)
    return r


def safe(fn, *a, **k):
    """Runs one step; a step that raises is recorded and the scenario goes on."""
    try: return fn(*a, **k)
    except Exception as e:
        import traceback; traceback.print_exc()
        L.check(f"{a[0] if a and isinstance(a[0], str) else fn.__name__}: ran to its end", False, repr(e))
        try: server_back(20); rest()
        except Exception: traceback.print_exc()


def armed(cmd, delay):
    """Runs a shell command in the session `delay` seconds from now, without waiting for it."""
    L.me(f"nohup sh -c 'sleep {delay:.2f}; {cmd}' >/dev/null 2>&1 &")


def race(label, cmd, delays, at="start", undo=None, lead=.45):
    """Fires cmd a moment after the press that starts a dictation (at='start') or that stops one (at='stop').
    Each time VOCO must type the words or say why not, close the microphone, and dictate again."""
    bad, table = [], []
    for d in delays:
        rest(); pid, n0, before = L.voco_pid(), len(notes()), L.terminal_text(); ref = L.reference(L.SHORT)
        if at == "start":
            t = time.monotonic(); armed(cmd, lead + d); time.sleep(max(0, lead - (time.monotonic() - t)))
            L.toggle(); time.sleep(max(1.2, d + .8))
            if undo: undo()
            server_back(); opened = wait_mic(True, 6)
            if opened is not None: L.say(L.SHORT); time.sleep(.7); L.toggle(); wait_mic(False, 9)
        else:
            L.toggle(); opened = wait_mic(True, 8)
            if opened is not None:
                L.say(L.SHORT); time.sleep(.5)
                t = time.monotonic(); armed(cmd, lead + d); time.sleep(max(0, lead - (time.monotonic() - t)))
                L.toggle(); time.sleep(max(1.5, d + 1))
                if undo: undo()
                server_back(); wait_mic(False, 9)
        got = L.settle(L.terminal_text, before, seconds=9)[len(before):]; told = said(n0); still = mic()
        outcome = "typed" if L.good(ref, got) else "said" if told else "nothing"
        if still: rest()
        again = None
        if outcome != "typed":   # is VOCO still usable, at the first press?
            b2 = L.terminal_text(); L.toggle(); o2 = wait_mic(True, 8)
            if o2 is not None: L.say(L.SHORT); time.sleep(.7); L.toggle(); wait_mic(False, 9)
            g2 = L.settle(L.terminal_text, b2, seconds=9)[len(b2):]; again = o2 is not None and L.good(ref, g2)
            if not again: rest()
        same = L.voco_pid() == pid and bool(pid)
        row = {"delay": d, "outcome": outcome, "opened": opened, "got": got, "said": told, "open afterwards": still, "next works": again, "same process": same}
        table.append(row); L.log(label, row)
        if outcome == "nothing" or still or again is False or not same: bad.append(row); L.log("VOCO's log:\n" + log_tail(10))
    counts = {o: sum(r["outcome"] == o for r in table) for o in ("typed", "said", "nothing")}
    L.check(f"{label}: every time VOCO types the words or says why not, closes the microphone and dictates again", not bad, f"{counts} over {len(table)}; bad: {bad}")
    return table


def plug_usb():
    """Plugs the USB microphone in; QEMU may still be letting go of the last one."""
    for _ in range(4):
        try: L.q.plug_usb_mic(); return True
        except RuntimeError as e: L.log("plug:", e); time.sleep(3)
    return False
def unplug_usb():
    try: L.q.unplug_usb_mic(); return True
    except RuntimeError as e: L.log("unplug:", e); return False


def sox(source, target, *effects):
    """Makes a changed copy of a clip on the runner."""
    subprocess.run(["sox", str(source), str(target), *effects], check=True); return target


# ── Microphones inside the computer ─────────────────────────────────────
def guest_speech():
    """The speech clips, copied into the computer once: ~/speech/<id>.wav."""
    if L.me("test -d ~/speech")[0] != 0: L.put(L.SPEECH, "speech")
def make_mic(tag, rate=48000, channels=2):
    """A microphone inside the computer: a null sink at this rate and channel count, and a virtual source that carries
    what is played into it. Returns {'source', 'sink', 'modules', 'how'} or None when the sound server makes none."""
    guest_speech()
    sink, src, cm = f"labsink_{tag}", f"labmic_{tag}", "mono" if channels == 1 else "front-left,front-right"
    rc, m1 = L.me(f"pactl load-module module-null-sink sink_name={sink} rate={rate} channels={channels} channel_map={cm}")
    if rc: L.log("no null sink:", m1); return None
    spec = f" rate={rate} channels={channels} channel_map={cm}"
    for module, extra in (("module-virtual-source", spec), ("module-remap-source", spec), ("module-virtual-source", ""), ("module-remap-source", "")):
        rc, m2 = L.me(f"pactl load-module {module} source_name={src} master={sink}.monitor{extra}")
        if rc == 0 and L.wait(src, lambda: src in sources(), 6, .5):
            return {"source": src, "sink": sink, "modules": [m2.strip(), m1.strip()], "how": module + extra}
        L.log(module + extra, "made no source:", m2)
        if rc == 0: L.me(f"pactl unload-module {m2.strip()}")
    L.me(f"pactl unload-module {m1.strip()}"); return None
def drop_mic(m, source_only=False):
    for i in (m["modules"][:1] if source_only else m["modules"]): L.me(f"pactl unload-module {i}")
def say_into(m, ids, wait=True):
    """Plays clips into a microphone made by make_mic. With wait False it returns at once."""
    files = " ".join(f"~/speech/{L.CLIPS[i]['file']}" for i in ids)
    cmd = f"for f in {files}; do paplay -d {m['sink']} $f; sleep .25; done"
    if wait: return L.me(cmd, timeout=120)
    L.me(f"nohup sh -c '{cmd}' >/dev/null 2>&1 &")
def dictate_into(m, ids, lead=0.5, tail=.9):
    """One dictation of clips played into a microphone inside the computer. Returns (what arrived, whether VOCO recorded, what it said)."""
    rest(); n0, before = len(notes()), L.terminal_text()
    L.toggle(); opened = wait_voco(True, 8); time.sleep(lead)
    if opened is not None: say_into(m, ids); time.sleep(tail); L.toggle(); wait_voco(False, 9)
    got = L.settle(L.terminal_text, before, seconds=10)[len(before):] if opened is not None else ""
    return got, opened, said(n0)
