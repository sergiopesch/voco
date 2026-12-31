"""The sound server itself at its edges: another program changes PipeWire's sample rate or buffer size in the middle of
a dictation, as music programs do; the person tries to move VOCO's recording to another microphone; the volume is
changed thousands of times a second; some speaker carries a name of 600 characters; and more and more sources until
VOCO's list of 128 is full. VOCO must keep dictating from the microphone, or say what is wrong, and recover."""
import time
import vmlib as L
from scenarios import audio_common as A


def graph(P):
    """PipeWire's own clock settings changed mid-dictation: how often does the dictation end?"""
    if L.me("command -v pw-metadata")[0]: return L.note("PipeWire's clock changed mid-dictation", "no pw-metadata here")
    ref = L.reference(L.LONGER); set_ = lambda k, v: L.me(f"pw-metadata -n settings 0 {k} {v} >/dev/null 2>&1")
    for label, key, values in (("sample rate", "clock.force-rate", P.get("rates", [44100, 96000, 44100, 96000, 44100, 96000])), ("buffer size", "clock.force-quantum", P.get("quanta", [128, 2048, 64, 1024]))):
        ended, wrong = [], []
        for v in values:
            set_(key, 0); time.sleep(1); A.rest(); n0, before = len(A.notes()), L.terminal_text()
            L.toggle(); opened = A.wait_voco(True, 8); time.sleep(.4); speech = L.play(L.clip(L.LONGER[0])); time.sleep(5); set_(key, v)
            closed = A.wait_voco(False, 5); speech.wait(); time.sleep(.9); still = A.mic()
            if still: L.toggle(); A.wait_voco(False, 9)
            got = L.settle(L.terminal_text, before, seconds=9)[len(before):]; row = (v, "closed after", closed, sorted(set(A.said(n0))), f"wer={L.wer(ref, got):.2f}", got)
            L.log(label, row)
            if closed is not None: ended.append(row)
            elif opened is None or not L.good(ref, got): wrong.append(row)
        set_(key, 0); time.sleep(1); L.log("VOCO's log:\n" + A.log_tail(8))
        L.check(f"PipeWire's {label} changed mid-dictation {len(values)} times: the dictation goes on and its words arrive", not ended and not wrong, f"ended {len(ended)} of {len(values)}: {ended}; went on with wrong words: {wrong}")
    A.works("after PipeWire's clock changes")


def moved(P):
    """The person drags VOCO's recording to another microphone in the sound mixer."""
    m = A.make_mic("mixer")
    if not m: return L.note("VOCO's recording moved to another microphone", "no second microphone")
    def move():
        i = next((x.split("\n")[0].strip() for x in A.blocks() or [] if A.OWN.search(x)), None)
        L.me(f"pactl move-source-output {i} {m['source']}; echo status=$?", quiet=False); time.sleep(.5); L.log("VOCO records from", A.recorded_source())
    A.safe(A.mid, "VOCO's recording moved to another microphone in the mixer", move, expect="either"); A.drop_mic(m)


FLOOD = """import subprocess, sys, threading
def run(n):
    for i in range(n): subprocess.run(["pactl", "set-source-volume", "@DEFAULT_SOURCE@", f"{80 + i % 20}%"])
ts = [threading.Thread(target=run, args=(int(sys.argv[1]),)) for _ in range(8)]
[t.start() for t in ts]; [t.join() for t in ts]
"""


def flood(P):
    """The microphone's level changed as fast as eight programs can, for the whole of a dictation."""
    L.me("cat > ~/labflood.py", stdin=FLOOD)
    A.safe(A.mid, "the microphone's level changed without a pause mid-dictation", lambda: L.app("python3 /home/tester/labflood.py 400", "lab-flood"), at=1.0, expect="continues",
           undo=lambda: L.me("systemctl --user stop lab-flood 2>/dev/null; pactl set-source-volume @DEFAULT_SOURCE@ 100%"))


def long_name(P):
    """A speaker (not the microphone) with a very long name: does it keep VOCO from recording at all?"""
    for n in P.get("lengths", [400, 600]):
        rc, m = L.me(f"pactl load-module module-null-sink sink_name=labname sink_properties=device.description={'x' * n}")
        if rc: L.note(f"a speaker whose name has {n} characters", m[-200:]); continue
        time.sleep(1.5); A.works(f"a speaker whose name has {n} characters", name="VOCO still dictates from the built-in microphone")
        L.me(f"pactl unload-module {m.strip()}"); time.sleep(1); A.rest(); A.works(f"the speaker with {n} characters gone")


def many(P):
    """More and more sound devices: where is the edge?"""
    base = len(A.source_names())
    for total in P.get("totals", [64, 128, 129]):
        L.me(f"for i in $(seq 1 {total - len(A.source_names())}); do pactl load-module module-null-sink sink_name=labmany_$RANDOM$RANDOM >/dev/null; done", timeout=240); time.sleep(3)
        n = len(A.source_names()); A.works(f"{n} sources", name="VOCO still dictates from the built-in microphone" if n > 128 else "a dictation arrives")
    L.me("pactl list short modules | awk '/labmany_/{print $1}' | while read m; do pactl unload-module $m; done", timeout=240)
    L.wait("the devices gone", lambda: len(A.source_names()) <= base, 40, 1); A.rest(); A.works("the many sources gone")


def run(P):
    if not A.begin(): return L.close_terminal()
    home = A.default_source()
    for part in (graph, moved, flood, long_name, many):
        if P.get("only") and part.__name__ not in P["only"]: continue
        L.log("part", part.__name__); A.safe(part, P); A.rest()
        if A.default_source() != home: A.set_default(home)
    L.me("pactl list short modules | grep -E 'null-sink|remap' ; pactl list short sources", quiet=False); L.note("streams at the end", A.streams()); L.close_terminal()
