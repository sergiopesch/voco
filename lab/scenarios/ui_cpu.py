"""A processor VOCO's speech recognition can't run on. Either the computer has one (the run file's "cpu": "host,-avx2",
with "setup": "none"), or this computer's /proc/cpuinfo, which is where VOCO looks (processor.rs), is covered by a copy
without avx2 for as long as the scenario runs, so that it can come last on any computer. What does a person see on the
first launch, in the voice test, in the panel, at the shortcut, in Settings and Help; is it said once and in words that
name the cause; can every control still be reached; does VOCO sit still (no worker starting over and over) and quit
when asked. Nothing can be dictated on such a computer, so the lab's usual questions after a scenario
are asked only where the processor was covered, once it is uncovered again."""
import time
import vmlib as L
from scenarios import ui_common as C

AFTER = False


def run(P):
    global AFTER
    missing = L.sh("grep -m1 '^flags' /proc/cpuinfo | tr ' ' '\\n' | grep -c -x -E 'avx2|fma|f16c'")[1].strip() != "3"; C.ensure_hidden(); L.quit_voco()
    if missing: return questions(P)
    L.sh("sed 's/ avx2 / /' /proc/cpuinfo > /run/lab-cpuinfo; chmod 644 /run/lab-cpuinfo; mount --bind /run/lab-cpuinfo /proc/cpuinfo", quiet=False)
    try: questions(P)
    finally:
        L.quit_voco(); L.me("pkill -9 -x voco; pkill -9 -f stream_worker.py; true"); L.sh("umount /proc/cpuinfo", quiet=False); L.seed_config(); L.start_voco(); L.ready(90); time.sleep(8); AFTER = True


def questions(P):
    flags = L.me("grep -m1 '^flags' /proc/cpuinfo | tr ' ' '\\n' | grep -c -x -E 'avx2|fma|f16c'")[1].strip()
    if not L.check("this computer's processor lacks what VOCO needs", flags != "3", f"{flags} of avx2, fma, f16c present; model {L.me('grep -m1 name /proc/cpuinfo')[1][:80]}"): return
    L.me("mkdir -p ~/.config/environment.d; echo VOCO_HOTKEY_TRACE=1 > ~/.config/environment.d/voco-ui.conf; systemctl --user set-environment VOCO_HOTKEY_TRACE=1 VOCO_PERFORMANCE_LOG=1"); C.TRACED = True
    C.watch_notifications(); t = C.guest_time()

    # The day it was installed.
    L.me(f"rm -rf {L.CONFIG_DIR} {L.STATE_DIR}"); pid = L.launch(seconds=40); time.sleep(15); C.park()
    nodes = C.tree(); words = C.texts(nodes); said = C.said(t); says = C.panel_says(); C.shot("cpu-first-launch"); L.log("first launch shows:\n" + C.describe(nodes))
    L.check("first launch: VOCO runs and shows a window", bool(pid) and not C.hidden(nodes), f"pid {pid}; window {C.surface(nodes)}")
    L.note("first launch: the window's words", words[:14])
    L.check("first launch: one notification names the processor", len([a for a, b in said if "rocessor" in a + b]) == 1, said)
    L.check("the panel says Processor not supported", bool(says) and "rocessor" in says, says)
    order = C.walk("cpu-first", nodes, None); C.judge("unsupported processor, first window", nodes, order, None)
    m = C.menu(); L.log("tray menu:", C.menu_lines(m))
    if C.press("Continue"):
        time.sleep(1.5); C.press("Start test"); time.sleep(5); words = C.texts(); C.shot("cpu-voice-test"); rec = L.recording()
        L.check("the voice test opens no microphone and the window says the processor is the reason", not rec and any("AVX2" in w or "rocessor" in w for w in words), f"recording {rec}; {words[:14]}")

    C.ensure_hidden()

    # With setup marked as done, as after an upgrade of the computer's settings or a moved disk.
    L.quit_voco(); L.seed_config(); t = C.guest_time(); L.start_voco(); L.wait("VOCO", L.voco_pid, 30); time.sleep(12)
    said = C.said(t); says = C.panel_says(); L.check("started with finished settings: one notification names the processor, and the panel says so", len([a for a, b in said if "rocessor" in a + b]) == 1 and bool(says) and "rocessor" in says, f"notifications {said}; panel {says!r}")
    took = C.show("launcher"); C.park(); time.sleep(1); nodes = C.tree(); C.shot("cpu-popover"); L.log("popover:\n" + C.describe(nodes))
    words = C.texts(nodes); L.check("the popover opens and doesn't call VOCO ready", took is not None and "Ready" not in words, words[:12])
    L.note("the popover names the processor", any("AVX2" in w or "rocessor" in w for w in words))
    if C.press("Settings"):
        time.sleep(3); C.shot("cpu-settings"); L.log("Settings:", C.texts()[:30]); C.press("Help"); time.sleep(1.5); C.shot("cpu-help"); L.log("Help:", C.texts()[:40])
    C.ensure_hidden()

    # The shortcut and the menu's Start.
    t = C.guest_time(); L.toggle(); time.sleep(4); rec = L.recording(); said = C.said(t)
    L.check("the shortcut opens no microphone and says why once", not rec and len(said) <= 1 and any("rocessor" in a + b for a, b in said), f"recording {rec}; notifications {said}")
    t = C.guest_time()
    for _ in range(4): L.toggle(); time.sleep(2)
    L.note("four more presses", f"{len(C.said(t))} notifications: {sorted(set(C.said(t)))}; replaces {[n.get('replaces') for n in C.notes(t)]}")
    L.note("VOCO at rest on this processor", f"{L.usage(15)}; worker processes: {L.me('pgrep -fc stream_worker.py')[1]}; log: {L.voco_log(12)[-900:]}")

    ok = C.panel_menu("Quit VOCO"); gone = L.wait("VOCO to quit", lambda: not L.voco_pid(), 10, .5)
    L.check("Quit VOCO ends it", bool(ok and gone), f"chosen {ok}; gone {bool(gone)}")
    L.check("nothing crashed on this processor", not L.crashes(), "\n".join(L.crashes())[-600:])
