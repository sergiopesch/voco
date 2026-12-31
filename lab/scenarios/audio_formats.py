"""Microphones of every shape: sources at 8 to 192 kHz, mono and stereo, virtual ones as noise suppressors make them, an
echo-cancelling source, EasyEffects, speech on one side only, another program recording at the same time, a program that
holds the sound card for itself, and speech that is clipping-loud or barely audible. The words must arrive, or VOCO must
say why not; nothing may crash or stay open."""
import time
import vmlib as L
from scenarios import audio_common as A

# (kind, rate, channels): 'pipe' really runs at the rate, 'remap' is what NoiseTorch makes, 'virtual' its older sibling.
FORMATS = [("pipe", 8000, 1), ("pipe", 16000, 1), ("pipe", 44100, 2), ("pipe", 96000, 2), ("pipe", 192000, 1),
           ("remap", 48000, 2), ("remap", 16000, 1), ("virtual", 48000, 2), ("virtual", 16000, 1)]
CLIPS = ["174-168635-0000", "84-121123-0000"]


def shapes(P):
    home = A.default_source(); ref = L.reference(CLIPS)
    for kind, rate, channels in P.get("formats", FORMATS):
        what = f"a virtual microphone ({kind}, {rate} Hz, {channels} ch)"; m = A.make_mic(f"{kind}_{rate}", rate, channels, kind)
        if not m: L.note(what, "the sound server made none"); continue
        is_default = A.set_default(m["source"])
        L.me(f"echo default: $(pactl get-default-source); pactl list sources | grep -A12 'Name: {m['source']}' | grep -E 'Name|Sample Spec|Channel Map|State'", quiet=False)
        for n in range(P.get("each", 2)):
            got, opened, told, source = A.dictate_into(m, CLIPS); ok = opened is not None and L.good(ref, got)
            L.check(f"{what} #{n + 1}: VOCO records it and the words arrive", ok if is_default else None, f"{m['how']}; default={is_default} recorded after {opened} s from {source} wer={L.wer(ref, got):.2f} got={got!r} said={told}")
            if not ok: L.log("VOCO's log:\n" + A.log_tail(8)); L.log(A.streams())
        A.rest(); A.set_default(home); A.drop_mic(m); time.sleep(1)
    L.me("pactl list short sources; echo default: $(pactl get-default-source)", quiet=False)
    A.works("after the microphones of every shape")


def removed(P):
    """A virtual microphone taken away in the middle of a dictation, as when NoiseTorch is closed."""
    home = A.default_source(); m = A.make_mic("gone", 48000, 2)
    if not m: return L.note("a virtual microphone removed", "the sound server made none")
    A.set_default(m["source"]); ref = L.reference(L.LONGER)
    A.rest(); n0, before = len(A.notes()), L.terminal_text()
    L.toggle(); opened = A.wait_voco(True, 8); source = A.recorded_source(); A.say_into(m, L.LONGER, wait=False); time.sleep(6)
    A.drop_mic(m, source_only=True); closed = A.wait_voco(False, 10); time.sleep(10)
    got = L.settle(L.terminal_text, before, seconds=8)[len(before):]; told = A.said(n0); k = A.matched(ref, got)
    L.check("a virtual microphone removed mid-dictation: VOCO closes its stream and says so", opened is not None and closed is not None and bool(told), f"opened={opened} from {source}; closed after {closed} s said={told}")
    L.check("a virtual microphone removed mid-dictation: the words said before it are on the screen", k >= A.spoken(L.LONGER, 5) - 8, f"{k} of about {A.spoken(L.LONGER, 6)}: {got!r}")
    L.log("VOCO's log:\n" + A.log_tail(8)); A.rest(); A.drop_mic(m); A.set_default(home); time.sleep(1.5)
    A.works("after the virtual microphone was removed")


def echo_cancel(P):
    """PulseAudio's and PipeWire's own echo and noise cancelling in front of the microphone, as many people run it."""
    home = A.default_source()
    rc, mod = L.me("pactl load-module module-echo-cancel source_name=labecho sink_name=labechosink aec_method=webrtc", quiet=False)
    if rc or not L.wait("the echo-cancel source", lambda: "labecho" in A.source_names(), 8, .5):
        L.me("pactl list short modules | tail -5; journalctl --user -b --no-pager -u pipewire-pulse | tail -5", quiet=False)
        if rc == 0: L.me(f"pactl unload-module {mod.strip()}")
        return L.note("an echo-cancelling source", f"the sound server made none: {mod[-200:]}")
    is_default = A.set_default("labecho"); L.me("pactl list short sources", quiet=False)
    for n in range(P.get("each", 2) + 1):
        A.rest(); n0, before = len(A.notes()), L.terminal_text(); ref = L.reference(L.LONGER)
        L.toggle(); opened = A.wait_voco(True, 8); source = A.recorded_source(); time.sleep(.6); L.say(L.LONGER); time.sleep(.9); L.toggle(); A.wait_voco(False, 9)
        got = L.settle(L.terminal_text, before, seconds=10)[len(before):]; ok = opened is not None and L.good(ref, got)
        L.check(f"an echo-cancelling source as the default #{n + 1}: the words arrive", ok if is_default else None, f"recorded after {opened} s from {source} wer={L.wer(ref, got):.2f} got={got!r} said={A.said(n0)}")
        if not ok: L.log("VOCO's log:\n" + A.log_tail(8)); L.log(A.streams())
    A.rest(); A.set_default(home); L.me(f"pactl unload-module {mod.strip()}"); time.sleep(1.5); A.works("after the echo-cancelling source")


def easyeffects(P):
    """EasyEffects, the usual noise-suppression program: first it takes every recording for itself while the default
    stays the built-in microphone, then its own source is the default."""
    if L.FAMILY == "fedora": L.sh("dnf -yq install easyeffects 2>&1 | tail -3", timeout=900, quiet=False)
    else: L.sh("export DEBIAN_FRONTEND=noninteractive; apt-get install -yq easyeffects 2>&1 | tail -3", timeout=900, quiet=False)
    if L.me("command -v easyeffects")[0]: return L.note("EasyEffects in front of the microphone", "not installable here")
    L.me("easyeffects --version 2>&1 | tail -1; gsettings set com.github.wwmm.easyeffects process-all-inputs true 2>&1; gsettings set com.github.wwmm.easyeffects.streaminputs plugins \"['rnnoise#0']\" 2>&1", quiet=False)
    L.app("easyeffects --gapplication-service", "lab-ee")
    src = L.wait("EasyEffects' source", lambda: next((s for s in A.source_names() if "easyeffects" in s.lower() and not s.endswith(".monitor")), None), 25, 1)
    if not src:
        L.me("systemctl --user status lab-ee --no-pager | tail -8; pactl list short sources", quiet=False); L.me("systemctl --user stop lab-ee")
        return L.note("EasyEffects in front of the microphone", "it made no source")
    home = A.default_source(); time.sleep(3); L.q.shot("easyeffects")
    for label, default in (("EasyEffects takes every recording, the built-in microphone stays the default", home), ("EasyEffects' own source is the default", src)):
        A.set_default(default); ref = L.reference(L.LONGER)
        for n in range(2):
            A.rest(); n0, before = len(A.notes()), L.terminal_text()
            L.toggle(); opened = A.wait_voco(True, 8); source = A.recorded_source(); time.sleep(.8); L.say(L.LONGER); time.sleep(1.2); L.toggle(); A.wait_voco(False, 9)
            got = L.settle(L.terminal_text, before, seconds=10)[len(before):]; ok = opened is not None and L.good(ref, got)
            L.check(f"{label} #{n + 1}: the words arrive", ok, f"recorded after {opened} s from {source} wer={L.wer(ref, got):.2f} got={got!r} said={A.said(n0)}")
            if not ok: L.log("VOCO's log:\n" + A.log_tail(8)); L.log(A.streams())
    # The program is closed while it carries the dictation.
    A.safe(A.mid, "EasyEffects closed mid-dictation", lambda: L.me("systemctl --user kill -s KILL lab-ee; pkill -9 -x easyeffects; true"), expect="either", undo=lambda: A.set_default(home))
    L.me("systemctl --user stop lab-ee 2>/dev/null; pkill -9 -x easyeffects; true"); A.set_default(home); time.sleep(2); A.works("after EasyEffects")


def channels(P):
    """Speech on one side only, as from an audio interface with its microphone in input 1 or 2, and on both sides in
    opposite phase, as some laptops' microphone pairs and balanced cables give it: VOCO averages the two sides."""
    ref = L.reference(L.LONGER); src = L.clip(L.LONGER[0])
    for label, effects, must in (("on the left side only", ("remix", "1", "0"), True), ("on the right side only", ("remix", "0", "1"), True),
                                 ("on both sides in opposite phase", ("remix", "1", "1i"), None), ("with a constant offset", ("gain", "-6", "dcshift", "0.2"), True)):
        wav = A.sox(src, L.W / "side.wav", *effects); A.rest(); n0, before = len(A.notes()), L.terminal_text()
        L.toggle(); opened = A.wait_mic(True, 8); time.sleep(.5); L.play(wav).wait(); time.sleep(.9); L.toggle(); A.wait_mic(False, 9)
        got = L.settle(L.terminal_text, before, seconds=10)[len(before):]; ok = opened is not None and L.good(ref, got)
        L.check(f"speech {label}: the words arrive", ok or (False if must else None), f"opened={opened} wer={L.wer(ref, got):.2f} said={A.said(n0)} got={got!r}")
    A.works("after the one-sided speech")


def others(P):
    """Another program records from the same microphone before, during and after a dictation."""
    L.me("rm -f /tmp/audio-other.wav"); L.app("parecord --file-format=wav /tmp/audio-other.wav", "audio-other"); time.sleep(2)
    n0, before = len(A.notes()), L.terminal_text(); ref = L.reference(L.LONGER)
    L.toggle(); opened = A.wait_voco(True, 8); time.sleep(.5); L.say(L.LONGER); time.sleep(.9); L.toggle(); closed = A.wait_voco(False, 9)
    got = L.settle(L.terminal_text, before, seconds=10)[len(before):]
    L.check("another program records all along: the dictation arrives", opened is not None and L.good(ref, got), f"wer={L.wer(ref, got):.2f} got={got!r} said={A.said(n0)}")
    L.check("another program records all along: VOCO's own stream closes at Stop, the other's stays", closed is not None and A.any_mic() is True, A.streams())
    # The other program comes and goes during a dictation.
    n0, before = len(A.notes()), L.terminal_text()
    L.toggle(); opened = A.wait_voco(True, 8); time.sleep(.5); speech = L.play(L.clip(L.LONGER[0]))
    for _ in range(4): time.sleep(1.2); L.me("systemctl --user stop audio-other"); time.sleep(1.2); L.app("parecord --file-format=wav /tmp/audio-other2.wav", "audio-other")
    speech.wait(); time.sleep(.9); L.toggle(); A.wait_voco(False, 9); got = L.settle(L.terminal_text, before, seconds=10)[len(before):]
    L.check("another program starts and stops recording four times mid-dictation: the dictation arrives", opened is not None and L.good(ref, got) and not A.said(n0), f"wer={L.wer(ref, got):.2f} got={got!r} said={A.said(n0)}")
    L.me("systemctl --user stop audio-other; ls -l /tmp/audio-other*.wav", quiet=False); time.sleep(1)
    L.check("no stream is left once both have stopped", A.any_mic() is False, A.streams())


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
    for part in (shapes, removed, echo_cancel, channels, others, busy_card, levels, easyeffects):
        if P.get("only") and part.__name__ not in P["only"]: continue
        L.log("part", part.__name__)
        try: part(P)
        except Exception as e:
            import traceback; traceback.print_exc(); L.check(f"{part.__name__}: ran to its end", False, repr(e)); A.rest()
    L.note("streams at the end", A.streams()); L.me("pactl list short modules | grep -E 'null-sink|virtual|remap|echo' ; pactl list short sources", quiet=False)
    L.close_terminal()
