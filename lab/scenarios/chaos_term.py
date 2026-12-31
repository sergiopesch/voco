"""VOCO asked to end (SIGTERM, as a sign-out, systemctl or pkill sends it, and Quit does the same) while it hears a
sentence, just after Stop, after a finished dictation and at rest. What must hold: it and its worker are gone at once,
the words heard so far are in Review, the next start says so once and the start after that says nothing, a dictation
that was finished leaves nothing in Review, and no crash report names the worker."""
import time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False
REF = L.reference(L.LONGER)


def term(i, when):
    name = f"voco TERM #{i} " + {"hearing": "while it hears", "stop": "just after Stop", "done": "after a finished dictation", "rest": "at rest"}[when]
    before, ids, n, t = L.terminal_text(), C.ids(), C.mark(), L.now(); C.dismiss(); pid = C.main(); speech = None
    if when != "rest":
        if C.begin(15) is None: return L.check(f"{name}: the dictation started", False, L.voco_log(12))
        if when == "hearing": speech = L.play(L.clip(L.LONGER[0])); time.sleep(3 + i * 1.37)
        else: time.sleep(.4); L.say(L.LONGER); time.sleep(.5)
        if when == "stop": L.me(f"voco --toggle; sleep {i * .12:.2f}")
        if when == "done": L.toggle(); C.closed(); C.arrived(before); time.sleep(1)
    open_ = C.probe("masks", str(pid)) if when == "rest" else None; typed = L.terminal_text()[len(before):]; r = C.crash(pid, "TERM", 40)
    if speech: speech.wait()
    left = C.left_behind(2); typed = max(typed, L.terminal_text()[len(before):], key=len); files = C.journal().get("files")
    if when == "rest": L.note(f"{name}: did its own shutdown run (its sockets are gone)", f"{'voco.sock' not in left['sockets'].split()}; threads that take SIGTERM with the default action: {open_}; left={left['sockets']!r}; journal={files}")
    L.check(f"{name}: it, its worker and its microphone are gone within 5 s", r.get("gone") is not None and max([r["gone"], r.get("microphone") or 0, *r.get("children", {}).values()]) <= 5 and not r["children left"] and C.clean(left), f"{r} {left}")
    C.start(); L.wait("word of the kept dictation", lambda: C.saved(n), 10 if when == "hearing" else 4, 1); time.sleep(1); kept, told = C.kept_since(ids), C.saved(n)
    if when == "hearing":
        L.check(f"{name}: the words are in Review", C.covers(kept, typed, REF), f"typed={typed!r}; Review gained={kept!r}; journal={files}")
        L.check(f"{name}: the next start says once that they are there", told == 1, f"{told} times: {C.since(n)}"); L.q.shot(f"saved-in-review-{i}")
        m = C.mark(); C.stop_all(); C.start(); time.sleep(4)
        L.check(f"{name}: the start after that says nothing and Review keeps them", not C.saved(m) and C.kept_since(ids) == kept, f"told={C.since(m)}; Review={C.kept_since(ids)!r}")
    elif when == "stop":
        L.check(f"{name}: the words arrived or are in Review, and then the next start says so", min(L.wer(REF, typed), L.wer(REF, kept)) <= .34 and told == int(bool(kept)), f"typed={typed!r}; Review gained={kept!r}; told={C.since(n)}")
    else: L.check(f"{name}: Review gains nothing and the next start says nothing", not kept and not told, f"typed={typed!r}; Review gained={kept!r}; told={C.since(n)}; journal={files}")
    found = C.dumps(t); L.check(f"{name}: no crash report names VOCO or its worker", not found, str(found))


def run(P):
    since = L.now(); C.setup()
    if not L.open_terminal(): return
    C.stop_all(); C.start()
    for i in range(1, P.get("times", 4) + 1): C.step(f"TERM while it hears #{i}", term, i, "hearing")
    for i in range(P.get("stops", 3)): C.step(f"TERM just after Stop #{i}", term, i, "stop")
    C.step("TERM after a finished dictation", term, 1, "done"); C.step("TERM at rest", term, 1, "rest")
    said = L.sh(f"journalctl --since=@{since} --no-pager -o cat | grep -E 'BrokenPipe|Traceback' | sort | uniq -c | tail -5")[1]
    L.check("chaos_term: the worker ends quietly when VOCO goes", "BrokenPipe" not in said and "Traceback" not in said, said)
    C.finish("chaos_term", since)
