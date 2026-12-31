"""Microphones of every shape: sources at 8 to 192 kHz, mono and stereo, an echo-cancelling source, another program
recording at the same time, a program that holds the sound card for itself, and speech that is clipping-loud or barely
audible. The words must arrive, or VOCO must say why not; nothing may crash or stay open."""
import time
import vmlib as L
from scenarios import audio_common as A

FORMATS = [(8000, 1), (16000, 1), (22050, 2), (44100, 2), (48000, 1), (96000, 2), (192000, 2)]
CLIPS = ["174-168635-0000", "84-121123-0000"]


def shapes(P):
    home = A.default_source()
    for rate, channels in P.get("formats", FORMATS):
        tag = f"{rate}_{channels}"; m = A.make_mic(tag, rate, channels)
        if not m: L.note(f"a {rate} Hz {channels}-channel microphone", "the sound server made none"); continue
        L.me(f"pactl set-default-source {m['source']}; sleep 1; echo default: $(pactl get-default-source); pactl list sources | grep -A12 'Name: {m['source']}' | grep -E 'Name|Sample Spec|Channel Map|State'", quiet=False)
        got, opened, told = A.dictate_into(m, CLIPS); ref = L.reference(CLIPS)
        L.check(f"a {rate} Hz {channels}-channel microphone: the words arrive", opened is not None and L.good(ref, got), f"{m['how']}; recorded={opened} wer={L.wer(ref, got):.2f} got={got!r} said={told}")
        if opened is None or not L.good(ref, got): L.log("VOCO's log:\n" + A.log_tail(8)); L.log(A.streams())
        A.rest(); L.me(f"pactl set-default-source {home}"); A.drop_mic(m); time.sleep(1)
    L.me(f"pactl set-default-source {home}; sleep 1; pactl list short sources; echo default: $(pactl get-default-source)", quiet=False)
    A.works("after the microphones of every shape")


def removed(P):
    """A microphone inside the computer taken away in the middle of a dictation, and at the moment of a start."""
    home = A.default_source(); m = A.make_mic("gone", 48000, 2)
    if not m: return L.note("a virtual microphone removed", "the sound server made none")
    L.me(f"pactl set-default-source {m['source']}; sleep 1")
    A.rest(); n0, before = len(A.notes()), L.terminal_text(); ref = L.reference(L.LONGER)
    L.toggle(); opened = A.wait_voco(True, 8); A.say_into(m, L.LONGER, wait=False); time.sleep(6)
    A.drop_mic(m, source_only=True); closed = A.wait_voco(False, 10); time.sleep(10)
    got = L.settle(L.terminal_text, before, seconds=8)[len(before):]; told = A.said(n0)
    L.check("a virtual microphone removed mid-dictation: VOCO closes its stream and says so", opened is not None and closed is not None and bool(told), f"opened={opened} closed after {closed} s said={told}")
    L.note("a virtual microphone removed mid-dictation: words", f"{A.matched(ref, got)} of about {A.spoken(L.LONGER, 6)} said before it arrived: {got!r}")
    L.log("VOCO's log:\n" + A.log_tail(8)); A.drop_mic(m); L.me(f"pactl set-default-source {home}; sleep 1.5")
    A.works("after the virtual microphone was removed")


def echo_cancel(P):
    home = A.default_source()
    rc, mod = L.me("pactl load-module module-echo-cancel source_name=labecho sink_name=labechosink aec_method=webrtc", quiet=False)
    if rc or not L.wait("the echo-cancel source", lambda: "labecho" in A.sources(), 8, .5):
        L.me("pactl list short modules | tail -5; journalctl --user -b --no-pager -u pipewire-pulse | tail -5", quiet=False)
        if rc == 0: L.me(f"pactl unload-module {mod.strip()}")
        return L.note("an echo-cancelling source", f"the sound server made none: {mod[-200:]}")
    L.me("pactl set-default-source labecho; sleep 1.5; echo default: $(pactl get-default-source); pactl list short sources", quiet=False)
    A.rest(); n0, before = len(A.notes()), L.terminal_text(); ref = L.reference(L.LONGER)
    L.toggle(); opened = A.wait_voco(True, 8); time.sleep(.6); L.say(L.LONGER); time.sleep(.9); L.toggle(); A.wait_voco(False, 9)
    got = L.settle(L.terminal_text, before, seconds=10)[len(before):]
    L.check("an echo-cancelling source as the default: the words arrive", opened is not None and L.good(ref, got), f"recorded={opened} wer={L.wer(ref, got):.2f} got={got!r} said={A.said(n0)}")
    if not L.good(ref, got): L.log("VOCO's log:\n" + A.log_tail(8)); L.log(A.streams())
    A.rest(); L.me(f"pactl set-default-source {home}; pactl unload-module {mod.strip()}; sleep 1.5"); A.works("after the echo-cancelling source")


def others(P):
    """Another program records from the same microphone before, during and after a dictation."""
    L.me("rm -f /tmp/audio-other.wav"); L.app("parecord --file-format=wav /tmp/audio-other.wav", "audio-other"); time.sleep(2)
    n0, before = len(A.notes()), L.terminal_text(); ref = L.reference(L.LONGER)
    L.toggle(); opened = A.wait_voco(True, 8); time.sleep(.5); L.say(L.LONGER); time.sleep(.9); L.toggle(); closed = A.wait_voco(False, 9)
    got = L.settle(L.terminal_text, before, seconds=10)[len(before):]
    L.check("another program records all along: the dictation arrives", opened is not None and L.good(ref, got), f"wer={L.wer(ref, got):.2f} got={got!r} said={A.said(n0)}")
    L.check("another program records all along: VOCO's own stream closes at Stop, the other's stays", closed is not None and A.mic() is True, A.streams())
    # The other program comes and goes during a dictation.
    n0, before = len(A.notes()), L.terminal_text()
    L.toggle(); opened = A.wait_voco(True, 8); time.sleep(.5); speech = L.play(L.clip(L.LONGER[0]))
    for _ in range(4): time.sleep(1.2); L.me("systemctl --user stop audio-other"); time.sleep(1.2); L.app("parecord --file-format=wav /tmp/audio-other2.wav", "audio-other")
    speech.wait(); time.sleep(.9); L.toggle(); A.wait_voco(False, 9); got = L.settle(L.terminal_text, before, seconds=10)[len(before):]
    L.check("another program starts and stops recording four times mid-dictation: the dictation arrives", opened is not None and L.good(ref, got) and not A.said(n0), f"wer={L.wer(ref, got):.2f} got={got!r} said={A.said(n0)}")
    L.me("systemctl --user stop audio-other; ls -l /tmp/audio-other*.wav", quiet=False); time.sleep(1)
    L.check("no stream is left once both have stopped", A.mic() is False, A.streams())


def busy_card(P):
    """A program that opens the sound card itself, as an old ALSA program does, while PipeWire had let go of it."""
    if L.me("command -v arecord")[0] != 0: return L.note("the sound card held by another program", "no arecord in this computer")
    time.sleep(8)   # the idle source lets go of the device
    L.me("arecord -l | head -8; cat /proc/asound/cards", quiet=False)
    L.app("arecord -D hw:0,0 -f S16_LE -r 48000 -c 2 -t raw /dev/null", "audio-busy"); time.sleep(2)
    held = L.me("systemctl --user is-active audio-busy; journalctl --user -u audio-busy --no-pager | tail -3", quiet=False)[1]
    if not held.startswith("active"): return L.note("the sound card held by another program", f"arecord couldn't hold it: {held[-200:]}")
    n0, before = len(A.notes()), L.terminal_text()
    L.toggle(); opened = A.wait_voco(True, 8); L.say(L.SHORT); time.sleep(6); told = A.said(n0); still = A.voco_mic()
    L.log("held card:", {"stream seen after": opened, "said": told, "stream still open": still, "streams": A.streams()}); L.log("VOCO's log:\n" + A.log_tail(8))
    if still: L.toggle(); A.wait_voco(False, 9); time.sleep(1); told = A.said(n0)
    got = L.settle(L.terminal_text, before, seconds=6)[len(before):]
    L.check("the sound card held by another program: VOCO says the microphone gives nothing", bool(told), f"stream={opened} still open after 8 s={still} got={got!r} said={told}")
    L.me("systemctl --user stop audio-busy"); time.sleep(2); A.server_back(); A.works("after the card was let go")


def levels(P):
    """The same sentence shouted into clipping and whispered at the edge of hearing."""
    src = L.clip(L.LONGER[0]); ref = L.reference(L.LONGER)
    for label, effects in (("clipping-loud (+30 dB)", ["gain", "30"]), ("loud (+12 dB)", ["gain", "12"]), ("quiet (-30 dB)", ["gain", "-30"]), ("barely audible (-50 dB)", ["gain", "-50"])):
        wav = A.sox(src, L.W / "level.wav", *effects)
        A.rest(); n0, before = len(A.notes()), L.terminal_text()
        L.toggle(); opened = A.wait_mic(True, 8); time.sleep(.5); L.play(wav).wait(); time.sleep(.9); L.toggle(); closed = A.wait_mic(False, 9)
        got = L.settle(L.terminal_text, before, seconds=10)[len(before):]; told = A.said(n0)
        L.note(f"speech {label}", f"wer={L.wer(ref, got):.2f} said={told} got={got!r}")
        L.check(f"speech {label}: the dictation starts, stops and leaves nothing open", opened is not None and closed is not None, f"opened={opened} closed={closed} {A.streams()}")
    for volume in ("150%", "30%", "0%"):
        L.me(f"pactl set-source-volume @DEFAULT_SOURCE@ {volume}"); A.rest(); n0, before = len(A.notes()), L.terminal_text()
        L.toggle(); opened = A.wait_mic(True, 8); time.sleep(.5); L.say(L.LONGER); time.sleep(.9); L.toggle(); A.wait_mic(False, 9)
        got = L.settle(L.terminal_text, before, seconds=10)[len(before):]; told = A.said(n0)
        L.note(f"the microphone at {volume}", f"wer={L.wer(ref, got):.2f} said={told} got={got!r}")
    L.me("pactl set-source-volume @DEFAULT_SOURCE@ 100%"); A.works("after the levels")


def run(P):
    if not A.begin(): return L.close_terminal()
    for part in (shapes, removed, echo_cancel, others, busy_card, levels):
        if P.get("only") and part.__name__ not in P["only"]: continue
        L.log("part", part.__name__)
        try: part(P)
        except Exception as e:
            import traceback; traceback.print_exc(); L.check(f"{part.__name__}: ran to its end", False, repr(e)); A.rest()
    L.note("streams at the end", A.streams()); L.me("pactl list short modules | grep -E 'null-sink|virtual|remap|echo' ; pactl list short sources", quiet=False)
    L.close_terminal()
