"""A login with no sound server at all (PipeWire, its PulseAudio service and WirePlumber masked), the shortcut pressed,
and the sound server started afterwards: VOCO must start, say why it can't record, and dictate once the server is there,
without being started again."""
import time
import vmlib as L
from scenarios import audio_common as A

UNITS = "pipewire.socket pipewire.service pipewire-pulse.socket pipewire-pulse.service wireplumber.service pulseaudio.socket pulseaudio.service"


def run(P):
    A.facts(); L.close_targets()
    L.me(f"systemctl --user mask {UNITS} 2>&1 | tail -3; systemctl --user stop {UNITS} 2>&1 | tail -2", quiet=False)
    L.restart(); pid = L.ready(120); time.sleep(10); A.watch()
    L.me(f"systemctl --user is-active {UNITS} | tr '\\n' ' '; ls -la /run/user/$(id -u)/pulse/ 2>&1 | tail -3; timeout 4 pactl info 2>&1 | head -3", quiet=False)
    L.check("no sound server at login: VOCO starts all the same", bool(pid), L.voco_log(10))
    L.log("VOCO's log:\n" + L.voco_log(25))
    if not L.open_terminal(): return
    n0, before = len(A.notes()), L.terminal_text()
    L.toggle(); time.sleep(7); told = A.said(n0)
    L.check("no sound server at login: the shortcut gets a reason a person can act on", bool(told), told)
    L.q.shot("no-sound-server"); L.log("VOCO's log:\n" + A.log_tail(10))
    n1 = len(A.notes()); L.toggle(); time.sleep(7)
    L.check("no sound server at login: a second press says so again", bool(A.said(n1)), A.said(n1))
    L.check("no sound server at login: the refused presses type nothing", L.terminal_text() == before, repr(L.terminal_text()[len(before):]))
    L.check("no sound server at login: VOCO is the same process", L.voco_pid() == pid and bool(pid), f"{pid} -> {L.voco_pid()}")
    # The sound server arrives.
    start = "pipewire.socket pipewire-pulse.socket pipewire.service wireplumber.service pipewire-pulse.service" if not P.get("pulseaudio") else "pulseaudio.socket pulseaudio.service"
    L.me(f"systemctl --user unmask {UNITS} 2>&1 | tail -2; systemctl --user daemon-reload; systemctl --user start {start} 2>&1 | tail -3", quiet=False)
    back = A.server_back(40); time.sleep(3); A.facts()
    L.check("the sound server starts afterwards", back, A.sources())
    ok = A.works("the sound server started after VOCO", tries=3)
    L.check("the sound server started after VOCO: VOCO is still the same process", L.voco_pid() == pid and bool(pid), f"{pid} -> {L.voco_pid()}")
    L.log("VOCO's log:\n" + L.voco_log(20)); L.note("streams once at rest", A.streams())
    time.sleep(3); L.check("the sound server started after VOCO: no stream is open at rest", A.mic() is False, A.streams())
    if not ok or L.SESSION == "x11":
        # An X11 session chose its recorder with no server to ask; later scenarios get a VOCO that asked one.
        L.quit_voco(); L.start_voco(); L.ready(90); time.sleep(6); A.works("VOCO started again with the sound server there")
    L.close_terminal()
