"""VOCO asked to end (SIGTERM, as a sign-out, systemctl or pkill sends it) while it hears a sentence and at rest. VOCO has
a handler that closes the microphone, clears the checkpoint and removes its sockets: does it run, and what becomes of
the words and of the speech worker, which may be in the middle of a request?"""
import time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False


def term(i, hearing):
    name = f"voco TERM #{i} " + ("while it hears" if hearing else "at rest"); before, ids, n = L.terminal_text(), C.ids(), C.mark(); C.dismiss(); pid = C.main()
    if hearing:
        if C.begin(15) is None: return L.check(f"{name}: the dictation started", False, L.voco_log(12))
        speech = L.play(L.clip(L.LONGER[0])); time.sleep(5 + i * .37)
    open_ = C.probe("masks", str(pid)); typed = L.terminal_text()[len(before):]; r = C.crash(pid, "TERM", 40)
    if hearing: speech.wait()
    left = C.left_behind(3); j = C.journal(); ran = "voco.sock" not in left["sockets"].split(); kept = ""
    L.check(f"{name}: its own shutdown ran (its sockets are gone)", ran, f"threads that take SIGTERM with the default action: {open_}; left={left['sockets']!r}; journal={j.get('files')}")
    L.check(f"{name}: it, its worker and its microphone are gone within 5 s", r.get("gone") is not None and max([r["gone"], r.get("microphone") or 0, *r.get("children", {}).values()]) <= 5 and not r["children left"], str(r))
    C.start(); kept = C.kept_since(ids)
    if hearing: L.note(f"{name}: where the words are", f"typed={typed!r}; Review gained={kept!r}; told={C.since(n)}")
    L.check(f"{name}: no crash report names VOCO or its worker", not [x for x in C.reports() if "voco" in x or "python" in x], f"{C.reports()}")


def run(P):
    since = L.now(); C.setup()
    if not L.open_terminal(): return
    C.stop_all(); C.start()
    for i in range(1, P.get("times", 5) + 1): C.step(f"TERM while it hears #{i}", term, i, True)
    C.step("TERM at rest", term, 1, False)
    L.note("what the worker said as it ended", L.sh("journalctl -b --no-pager -o cat | grep -E 'BrokenPipe|Traceback' | sort | uniq -c | tail -5")[1])
    C.finish("chaos_term", since)
