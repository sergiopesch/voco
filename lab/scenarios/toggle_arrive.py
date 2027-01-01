"""The first scenario on a desktop that came second in this computer. Where VOCO can't take a shortcut itself, F8 is bound to
`voco --toggle` as docs/install.md says; on GNOME VOCO runs once, which turns its companion on. Then the person signs in
again, which both need, VOCO's trace goes on, and the shortcut must dictate, each press counted once."""
import time
import vmlib as L
from scenarios import toggle_lib as T


def run(P):
    if not L.OWN_KEY: L.bind_f8()
    if not L.voco_pid(): L.start_voco()
    L.ready(90); time.sleep(12); L.restart()
    if not L.ready(60): L.note("VOCO at this desktop's sign-in", "it didn't start by itself, so the lab starts it"); L.start_voco(); L.ready(90)
    time.sleep(8)
    if not T.trace_on() or not L.open_terminal(): return
    if L.DE == "gnome": L.note("the companion on this desktop", L.me("gnome-extensions list --enabled 2>/dev/null | grep -i voco; voco --check-panel 2>&1 | tail -1")[1])
    m = T.mark(); T.one_dictation("the shortcut dictates on this desktop"); c = T.tally(T.events(m))
    L.check("each press reaches VOCO once", T.reached(c) == 2 and c["emitted"] == 2, T.line(c)); L.close_terminal()
