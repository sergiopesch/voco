"""GNOME Shell itself dies in a Wayland session while VOCO, started by the login, hears a sentence: the session ends under
VOCO. What must hold: no VOCO, worker or open microphone stays behind, and after the next login the words are in Review
and dictation works."""
import time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False


def run(P):
    if L.DE != "gnome" or L.SESSION != "wayland": return L.note("chaos_session", "only for GNOME on Wayland, where the Shell is the display server")
    L.restart(); pid = L.ready(120); time.sleep(8); C.setup()
    if not L.open_terminal(): return
    for i in range(1, P.get("times", 2) + 1):
        name = f"gnome-shell killed in mid-sentence #{i}"; before, ids = L.terminal_text(), C.ids()
        if C.begin(12) is None: L.check(f"{name}: the dictation started", False, L.voco_log(15)); return
        L.play(L.clip(L.LONGER[0])); time.sleep(6.5); typed = L.terminal_text()[len(before):]; pid = C.main()
        for p in C.others("shell"): C.sig(p, "KILL")
        time.sleep(12); L.q.shot(f"shell-gone-{i}"); left = C.left_behind(0); v = L.sh(f"ps -o pid,ppid,stat,etimes,args -p {pid} 2>/dev/null | tail -1; ps -eo pid,ppid,stat,comm,args | grep -E 'stream_worker|WebKit' | grep -v grep | cut -c1-120")[1]
        L.check(f"{name}: no VOCO, worker or microphone stays behind", C.clean(left), f"{left}; {v}")
        L.restart(); L.ready(120); time.sleep(8); C.setup(); kept = C.kept_since(ids)
        L.check(f"{name}: the next login has the words in Review", bool(kept) and len(L.words(kept)) >= len(L.words(typed)) - 3, f"typed={typed!r}; Review={kept!r}")
        L.open_terminal(); got, opened, shut = C.dictate(L.SHORT, 20)
        L.check(f"{name}: dictation works after the next login", opened is not None and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s got={got!r}")
    L.close_targets()
