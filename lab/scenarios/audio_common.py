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
OWN = re.compile(r'(application\.name|application\.process\.binary|media\.name|node\.name) = "(VOCO|voco|Dictation|[^"]*WebKit[^"]*)"')
def blocks():
    """Every recording stream there is, as pactl lists them; None while the sound server doesn't answer. A virtual or an
    echo-cancelling microphone has a recording stream of its own here, open all the time (round 1 took it for VOCO's)."""
    rc, out = L.me("timeout 4 pactl list source-outputs 2>&1")
    return None if rc else out.split("Source Output #")[1:]
def mic():
    """True while VOCO itself records, whatever other programs do; None while the sound server doesn't answer."""
    b = blocks(); return None if b is None else any(OWN.search(x) for x in b)
voco_mic = mic
def any_mic():
    """True while any program records."""
    b = blocks(); return None if b is None else bool(b)
def streams():
    """The recording streams there are, one line each: who records and from what."""
    b = blocks()
    if b is None: return None
    return [" ".join(re.findall(r'(?:application\.name|application\.process\.binary|media\.name|node\.name) = "[^"]*"', x)) + " " + " ".join(re.findall(r"(?m)^\s*(?:Source|Sample Specification|Corked): .*$", x)).replace("\t", "") for x in b]
def recorded_source():
    """The name of the microphone VOCO records from at this moment, or None."""
    for x in blocks() or []:
        if OWN.search(x) and (m := re.search(r"(?m)^\s*Source: (\d+)", x)):
            for line in sources().splitlines():
                f = line.split("\t")
                if len(f) > 1 and f[0] == m[1]: return f[1]
            return m[1]
def wait_voco(state, seconds=8, step=.25):
    t = time.monotonic()
    while time.monotonic() - t < seconds:
        if mic() is state: return round(time.monotonic() - t, 2)
        time.sleep(step)
    return None
def wait_mic(state, seconds=6, step=.25):
    """Waits until VOCO's own microphone stream is open (state True) or gone (False). Returns the seconds it took, or None."""
    return wait_voco(state, seconds, step)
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


def works(label, mic_no=1, tries=2, name="the next dictation arrives, VOCO not started again", speak=None):
    """A short dictation into the open terminal. The first attempt is the check; a second says whether it was a one-off."""
    rounds = []
    for _ in range(tries):
        before, n0 = L.terminal_text(), len(notes())
        L.toggle(); opened = wait_mic(True, 8)
        if opened is not None:
            (speak or (lambda ids: L.say(ids, mic=mic_no)))(L.SHORT); time.sleep(.7); L.toggle(); wait_mic(False, 8)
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


def mid(label, event, at=5.0, ids=None, expect="stops", undo=None, mic_no=1, after=True, speak=None):
    """One dictation of a 15 s clip with an event `at` seconds into the speech.
    expect: 'stops' (VOCO must close the microphone and say so), 'continues' (the dictation must go on and its
    words arrive), 'either' (one or the other, whichever the sound server makes of the event) or 'observe'
    (only recorded). speak(clip id) starts speech by another way than the built-in microphone and returns something
    with wait(). Returns what happened."""
    ids = ids or L.LONGER; ref = L.reference(ids)
    rest(); pid, n0, before = L.voco_pid(), len(notes()), L.terminal_text()
    L.toggle(); opened = wait_mic(True, 8)
    if opened is None:
        L.check(f"{label}: the dictation started", False, f"said={said(n0)} streams={streams()}"); L.log(log_tail())
        undo and undo(); return None
    speech = speak(ids[0]) if speak else L.play(L.clip(ids[0]), mic_no); time.sleep(at)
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


def race(label, cmd, delays, at="start", undo=None, lead=.45, prepare=None):
    """Fires cmd a moment after the press that starts a dictation (at='start') or that stops one (at='stop').
    Each time VOCO must type the words or say why not, close the microphone, and dictate again. prepare() runs before
    each, undo() after the event."""
    bad, table = [], []
    for d in delays:
        if prepare: prepare()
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


def sox(source, target, *effects):
    """Makes a changed copy of a clip on the runner."""
    subprocess.run(["sox", str(source), str(target), *effects], check=True); return target


# ── Microphones inside the computer ─────────────────────────────────────
FEED = """import sys, time
fifo, raw, per_second = sys.argv[1], sys.argv[2], int(sys.argv[3])
data = open(raw, 'rb').read(); step = per_second // 50 // 4 * 4; t = time.monotonic()
with open(fifo, 'wb', buffering=0) as f:
    for i in range(0, len(data), step):
        f.write(data[i:i + step]); t += step / per_second; time.sleep(max(0, t - time.monotonic()))
"""
def guest_speech():
    """The speech clips, copied into the computer once: ~/speech/<file>."""
    if L.me("test -d ~/speech")[0] != 0: L.put(L.SPEECH, "speech")
def source_names(): return [f[1] for f in (l.split("\t") for l in sources().splitlines()) if len(f) > 1]
def set_default(source):
    """Makes a microphone the system's default, as the sound settings do, and proves it."""
    out = L.me(f"pactl set-default-source {source} 2>&1")[1]
    ok = bool(L.wait(f"{source} as the default", lambda: default_source() == source, 6, .4))
    if not ok: L.log("the default stayed", default_source(), out)
    return ok
def make_mic(tag, rate=48000, channels=2, kind="remap"):
    """A microphone inside the computer. kind 'remap' is what NoiseTorch makes: a null sink at this rate, whose sound a
    remapped source carries; 'virtual' the same with module-virtual-source, which PipeWire names output.<name>; 'pipe'
    a source that really runs at this rate and channel count, fed through a pipe.
    Returns {'source', 'modules', 'how', ...} or None when the sound server makes none."""
    guest_speech(); src, cm = f"labmic_{tag}", "mono" if channels == 1 else "front-left,front-right"
    def found():
        names = source_names(); return next((n for n in (src, f"output.{src}") if n in names), None)
    if kind == "pipe":
        fifo = f"/tmp/labpipe_{tag}"; L.me(f"rm -f {fifo}")
        rc, m = L.me(f"pactl load-module module-pipe-source source_name={src} file={fifo} format=s16le rate={rate} channels={channels} channel_map={cm}")
        name = rc == 0 and L.wait(src, found, 6, .5)
        if not name: L.log("no pipe source:", m); return None
        L.me("cat > ~/labfeed.py", stdin=FEED)
        return {"source": name, "fifo": fifo, "rate": rate, "channels": channels, "modules": [m.strip()], "how": f"module-pipe-source {rate} Hz {channels} ch"}
    sink = f"labsink_{tag}"; rc, m1 = L.me(f"pactl load-module module-null-sink sink_name={sink} rate={rate} channels={channels} channel_map={cm}")
    if rc: L.log("no null sink:", m1); return None
    spec = f"rate={rate} channels={channels} channel_map={cm}"
    rc, m2 = L.me(f"pactl load-module module-{kind}-source source_name={src} master={sink}.monitor {spec}")
    name = rc == 0 and L.wait(src, found, 6, .5)
    if not name:
        L.log(f"module-{kind}-source made no source:", m2); L.me(f"pactl unload-module {m1.strip()}"); return None
    return {"source": name, "sink": sink, "modules": [m2.strip(), m1.strip()], "how": f"module-{kind}-source {spec}"}
def drop_mic(m, source_only=False):
    for i in (m["modules"][:1] if source_only else m["modules"]): L.me(f"pactl unload-module {i}")
def raw_clip(i, rate, channels):
    """A clip as bare 16-bit samples at a rate and channel count, made on the runner, in the computer: its path there."""
    name = f"{i}_{rate}_{channels}.raw"
    if L.me(f"test -s ~/labraw/{name}")[0] != 0:
        subprocess.run(["sox", str(L.clip(i)), "-t", "raw", "-r", str(rate), "-c", str(channels), "-b", "16", "-e", "signed-integer", str(L.W / name)], check=True)
        L.me("mkdir -p ~/labraw"); L.put(L.W / name, f"labraw/{name}")
    return f"~/labraw/{name}"
def say_into(m, ids, wait=True):
    """Plays clips into a microphone made by make_mic. With wait False it returns at once."""
    if m.get("fifo"): cmd = "; ".join(f"timeout 60 python3 ~/labfeed.py {m['fifo']} {raw_clip(i, m['rate'], m['channels'])} {m['rate'] * m['channels'] * 2}; sleep .25" for i in ids)
    else: cmd = "; ".join(f"paplay -d {m['sink']} ~/speech/{L.CLIPS[i]['file']}; sleep .25" for i in ids)
    if wait:
        rc, out = L.me(cmd, timeout=120)
        if out: L.log("the lab's speech player said:", out[-300:])
        return rc
    L.me(f"nohup sh -c '{cmd}' >/dev/null 2>&1 &")
def dictate_into(m, ids, lead=0.5, tail=.9):
    """One dictation of clips played into a microphone inside the computer.
    Returns (what arrived, how long until VOCO recorded, what it said, the microphone it recorded from)."""
    rest(); n0, before = len(notes()), L.terminal_text()
    if m.get("fifo"): [raw_clip(i, m["rate"], m["channels"]) for i in ids]
    L.toggle(); opened = wait_voco(True, 8); source = recorded_source(); time.sleep(lead)
    if opened is not None: say_into(m, ids); time.sleep(tail); L.toggle(); wait_voco(False, 9)
    got = L.settle(L.terminal_text, before, seconds=10)[len(before):] if opened is not None else ""
    return got, opened, said(n0), source


# ── A sound card that is plugged in and pulled out ──────────────────────
# QEMU's USB sound card can only play (round 1: it never gave a microphone), so the kernel's own loopback card stands in
# for a USB microphone: a real ALSA card for the sound server, whose microphone hears what the lab plays into its other
# side. Taking it from its driver is what the kernel does when a cable is pulled: every open stream gets ENODEV and
# udev reports the card gone.
CARDS = ("LabUSB", "LabTwin")
STANDIN = False   # True where the kernel has no loopback card: a microphone of a program's own (pw-loopback) comes and goes instead
def plug(n=0, wait=True):
    """Plugs the nth card in. Returns its microphone's name once the sound server lists it."""
    if STANDIN:
        if L.me(f"systemctl --user is-active -q lab-card{n}")[0]:
            L.me(f"printf '#!/bin/bash\\nexec pw-loopback --capture-props=\"media.class=Audio/Sink node.name=labcard{n}\" --playback-props=\"media.class=Audio/Source node.name=alsa_input.platform-snd_aloop.{n}.standin node.description=LabStandIn\"\\n' > ~/lab-card{n}; chmod +x ~/lab-card{n}; systemctl --user reset-failed lab-card{n} 2>/dev/null")
            L.app(f"/home/tester/lab-card{n}", f"lab-card{n}")
        return L.wait(f"card {n}'s microphone", lambda: card_source(n), 10, .4) if wait else None
    cmd = f"[ -e /sys/bus/platform/drivers/snd_aloop ] || modprobe snd-aloop enable=1,1 index=10,11 id={','.join(CARDS)} pcm_substreams=1,1; [ -e /sys/bus/platform/drivers/snd_aloop/snd_aloop.{n} ] || echo snd_aloop.{n} > /sys/bus/platform/drivers/snd_aloop/bind"
    for _ in range(3 if wait else 1):   # the kernel may still be letting go of the card pulled out last
        rc, out = L.sh(cmd, timeout=40)
        if rc: L.log("plug:", out)
        if wait and (name := L.wait(f"card {n}'s microphone", lambda: card_source(n), 8, .4)): return name
    return None
def card_source(n=0):
    """The nth card's microphone by the sound server's name for it, or None while the card isn't there."""
    name = next((s for s in source_names() if s.startswith(f"alsa_input.platform-snd_aloop.{n}.")), None)
    if name: return name
    for b in L.me("timeout 4 pactl list sources 2>&1")[1].split("Source #")[1:]:
        m = re.search(r"Name: (\S+)", b)
        if m and not m[1].endswith(".monitor") and f'alsa.id = "{CARDS[n]}"' in b: return m[1]
def unplug_cmd(n=0): return f"systemctl --user kill -s KILL lab-card{n}" if STANDIN else f"echo snd_aloop.{n} | sudo -n tee /sys/bus/platform/drivers/snd_aloop/unbind"
def unplug(n=0):
    """Pulls the nth card out. The kernel waits until every program has let go of it, so this doesn't."""
    if STANDIN: L.me(unplug_cmd(n)); return
    L.sh(f"nohup sh -c 'echo snd_aloop.{n} > /sys/bus/platform/drivers/snd_aloop/unbind' >/dev/null 2>&1 &")
def cards_ready():
    """Loads the two cards, copies the speech for them and pulls the second out again. Returns the first one's microphone."""
    L.sh("command -v aplay >/dev/null || (apt-get install -yq alsa-utils || dnf -yq install alsa-utils) 2>&1 | tail -2", timeout=300)
    if L.sh("test -d /root/speech48")[0] != 0:
        d = L.W / "speech48"; d.mkdir(exist_ok=True)
        for c in L.CLIPS.values(): subprocess.run(["sox", str(L.SPEECH / c["file"]), "-r", "48000", "-c", "2", "-b", "16", str(d / c["file"])], check=True)
        L.put(d, "/root/speech48", "root")
    global STANDIN
    src = plug(0)
    if not src and not STANDIN:
        L.sh("modinfo snd-aloop | head -4; cat /proc/asound/cards; aplay -l; dmesg | tail -5", quiet=False); L.me("pactl list cards | head -60", quiet=False)
        STANDIN = True; guest_speech(); src = plug(0); L.note("the kernel's loopback card", f"this computer gave none, so a program's microphone stands in for it: {src}")
    if not src: return None
    if card_source(1): unplug(1); L.wait("the second card gone", lambda: not card_source(1), 10, .4)
    L.log("the card's microphone:", src); L.me(f"pactl list sources | grep -A14 'Name: {src}' | grep -E 'Name|Description|Sample Spec|State'; echo default: $(pactl get-default-source)", quiet=False)
    return src
def card_play(i, n=0):
    """Speaks one clip into the nth card's microphone and returns at once with a process to wait() for."""
    if STANDIN: return subprocess.Popen(L.SSH + ["tester@127.0.0.1", f"{L.ENV} timeout 60 paplay -d labcard{n} ~/speech/{L.CLIPS[i]['file']}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return subprocess.Popen(L.SSH + ["root@127.0.0.1", f"timeout 60 aplay -q -D plughw:CARD={CARDS[n]},DEV=1 /root/speech48/{L.CLIPS[i]['file']}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
def card_say(ids, n=0):
    for i in ids: card_play(i, n).wait(); time.sleep(.25)


CHOSEN, OTHER = ["1919-142785-0000", "652-129742-0000"], ["174-168635-0000"]   # LONG PEPPER ... ASPARAGUS; HE HAD NEVER BEEN FATHER
def which(speakers, tail=.9):
    """One dictation while different people speak into different microphones at the same time. speakers: {name: (clips,
    a function that starts one clip and returns something to wait() for)}. Returns whose words arrived."""
    import threading
    rest(); n0, before = len(notes()), L.terminal_text()
    L.toggle(); opened = wait_voco(True, 8); source = recorded_source()
    if opened is not None:
        time.sleep(.5)
        def talk(ids, start):
            for i in ids: start(i).wait(); time.sleep(.2)
        ts = [threading.Thread(target=talk, args=v) for v in speakers.values()]
        for t in ts: t.start()
        for t in ts: t.join()
        time.sleep(tail); L.toggle(); wait_voco(False, 9)
    got = L.settle(L.terminal_text, before, seconds=9)[len(before):] if opened is not None else ""
    time.sleep(1); heard = [k for k, (ids, _) in speakers.items() if got and matched(L.reference(ids), got) >= .6 * len(L.words(L.reference(ids)))]
    r = {"heard": heard, "opened": opened, "source": source, "said": said(n0), "got": got}; L.log("which", r); return r
