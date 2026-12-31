"""PulseAudio itself instead of PipeWire, in an X11 session, where the docs say VOCO works with its window recording:
dictation, fifty starts and stops, the default microphone changed while idle and mid-dictation, PulseAudio killed
mid-dictation and while idle, the microphone muted, suspended and removed, and a chosen microphone that is missing."""
import time
import vmlib as L
from scenarios import audio_common as A

MASK = "pipewire.socket pipewire.service pipewire-pulse.socket pipewire-pulse.service wireplumber.service"


def to_pulseaudio():
    """Makes PulseAudio the session's sound server, as on a system that never moved to PipeWire, and restarts."""
    L.close_targets()
    L.sh("export DEBIAN_FRONTEND=noninteractive; apt-get install -y pulseaudio 2>&1 | tail -12", timeout=900, quiet=False)
    L.sh(f"systemctl --global mask {MASK} 2>&1 | tail -3; systemctl --global enable pulseaudio.socket pulseaudio.service 2>&1 | tail -2", quiet=False)
    L.restart(); pid = L.ready(120); time.sleep(10); A.watch(); A.facts()
    name = L.me("timeout 5 pactl info | grep 'Server Name'")[1]
    L.log("VOCO's log:\n" + L.voco_log(30))
    return pid, name


def virtual_source(name="labvirt"):
    """A second microphone under PulseAudio: a null sink and a source that carries what is played into it."""
    A.guest_speech()
    rc, m1 = L.me(f"pactl load-module module-null-sink sink_name={name}_sink")
    rc2, m2 = L.me(f"pactl load-module module-remap-source source_name={name} master={name}_sink.monitor source_properties=device.description={name}")
    if rc or rc2: L.log("no virtual source:", m1, m2); return None
    return {"source": name, "sink": f"{name}_sink", "modules": [m2.strip(), m1.strip()], "how": "remap-source"}


def run(P):
    pid, name = to_pulseaudio()
    L.check("PulseAudio itself is the sound server in this X11 session", "pulseaudio" in name.lower() and "pipewire" not in name.lower(), name)
    L.check("VOCO starts with PulseAudio itself", bool(pid), L.voco_log(8))
    chose = A.voco_lines("Recording with|PipeWire serials", 4)
    L.check("VOCO leaves the recording to its window there", "Recording with the window" in chose if chose else None, chose or "VOCO's output isn't kept on this desktop")
    L.check("nothing records while VOCO is idle", A.mic() is False, A.streams())
    if not L.open_terminal(): return
    A.works("PulseAudio itself", tries=3); L.note("streams while idle after a dictation", A.streams())
    home = A.default_source(); only = P.get("only")
    def on(what): return not only or what in only
    pa = lambda c: (lambda: L.me(c))

    if on("many"):
        bad = []
        for i in range(P.get("starts", 30)):
            before = L.terminal_text(); L.toggle(); opened = A.wait_mic(True, 8); L.say(L.SHORT, gap=0); time.sleep(.5 + (i % 5) * .15); L.toggle(); closed = A.wait_mic(False, 9)
            got = L.settle(L.terminal_text, before, seconds=8)[len(before):]
            if opened is None or closed is None or not L.good(L.reference(L.SHORT), got): bad.append((i, opened, closed, got)); A.rest(); time.sleep(2)
        L.check(f"{P.get('starts', 30)} dictations in a row with PulseAudio itself: each arrives and closes the microphone", not bad, f"{P.get('starts', 30) - len(bad)} good; bad: {bad}")
        L.log("VOCO's log:\n" + A.log_tail(8))
    if on("long"):
        got, ref, live = L.dictate(L.terminal_text, L.LONG); L.check("a minute-long dictation with PulseAudio itself", live and L.good(ref, got), f"wer={L.wer(ref, got):.2f} got={got[-200:]!r}")
    if on("default"):
        v = virtual_source()
        if v:
            L.me("pactl list short sources; echo default: $(pactl get-default-source)", quiet=False)
            # The default changes while VOCO is idle: no stream may open by itself.
            L.me(f"pactl set-default-source {v['source']}"); time.sleep(4)
            L.check("the default microphone changed while idle: no stream opens by itself", A.mic() is False, A.streams())
            L.me(f"pactl set-default-source {home}"); time.sleep(4)
            L.check("the default microphone changed back while idle: no stream opens by itself", A.mic() is False, A.streams())
            # Mid-dictation: VOCO must not switch microphones silently.
            r = A.safe(A.mid, "another microphone made the default mid-dictation (PulseAudio itself)", pa(f"pactl set-default-source {v['source']}"), expect="either", after=False)
            L.note("where VOCO's stream was after the default changed", r and r.get("got"))
            time.sleep(3); L.check("after that dictation no stream stays open", A.mic() is False, A.streams())
            L.me(f"pactl set-default-source {home}"); time.sleep(4)
            L.check("the default changed back after that dictation: no stream opens by itself", A.mic() is False, A.streams())
            A.works("after the default changes"); A.drop_mic(v)
    if on("server"):
        A.safe(A.mid, "PulseAudio killed mid-dictation", pa("pkill -9 -x pulseaudio"), expect="stops")
        L.me("pkill -9 -x pulseaudio"); time.sleep(.3); A.works("PulseAudio killed while idle, the shortcut at once")
        A.safe(A.mid, "PulseAudio restarted mid-dictation", pa("systemctl --user restart pulseaudio.service"), expect="stops")
        A.safe(A.mid, "PulseAudio frozen for 12 s mid-dictation", pa("pkill -STOP -x pulseaudio"), expect="stops", undo=lambda: (L.me("pkill -CONT -x pulseaudio"), time.sleep(1.5)))
    if on("source"):
        A.safe(A.mid, "the microphone muted mid-dictation (PulseAudio itself)", pa("pactl set-source-mute @DEFAULT_SOURCE@ 1"), expect="observe", undo=pa("pactl set-source-mute @DEFAULT_SOURCE@ 0"))
        A.safe(A.mid, "the microphone suspended mid-dictation (PulseAudio itself)", pa(f"pactl suspend-source {home} 1"), expect="either", undo=pa(f"pactl suspend-source {home} 0"))
        card = L.me("pactl list short cards | awk 'NR==1{print $2}'")[1].strip(); prof = L.me("pactl list cards | awk '/Active Profile/{print $3; exit}'")[1].strip()
        if card and prof:
            A.safe(A.mid, "the card's profile switched off mid-dictation (PulseAudio itself)", pa(f"pactl set-card-profile {card} off"), expect="stops",
                   undo=lambda: (time.sleep(2), L.me(f"pactl set-card-profile {card} {prof}"), time.sleep(2)))
    if on("chosen"):
        # A microphone chosen earlier that isn't there: VOCO must say so and use the default.
        cfg = L.config() or {}; L.quit_voco(); L.seed_config({**{k: v for k, v in cfg.items() if k not in L.SEED}, "selectedMic": "label:A microphone that was unplugged"})
        L.start_voco(); L.ready(90); time.sleep(6); n0 = len(A.notes())
        A.works("a chosen microphone that is missing", tries=2, name="VOCO dictates from the system's default")
        L.check("a chosen microphone that is missing: VOCO says the microphone changed", any("icrophone" in s for s, _ in A.said(n0)), A.said(n0))
        L.quit_voco(); L.seed_config({k: v for k, v in cfg.items() if k not in L.SEED}); L.start_voco(); L.ready(90); time.sleep(6)
    time.sleep(3); L.check("at the end nothing records", A.mic() is False, A.streams()); L.close_terminal()
