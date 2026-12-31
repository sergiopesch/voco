"""Hundreds of pastes in a row. Numbered words as fast as VOCO can paste them (twenty a second offered), then a
long steady dictation, then the same while every processor of the computer is busy. Each word must arrive once,
in order, in a terminal (PRIMARY) and in a GTK text widget (CLIPBOARD).

Params: fast, long, loaded (how many words each), targets (raw, gtk)."""
import vmlib as L
from scenarios import delivery_common as C


def run(P):
    if not C.scripted_voco(): C.real_voco(); return
    try:
        for name in P.get("targets", ["raw", "gtk"]):
            target = C.RawTerm("p") if name == "raw" else C.GtkLogger("p")
            if not C.opened(target): continue
            try:
                for label, n, plan in (("as fast as VOCO pastes", P.get("fast", 240), {"every": 1, "burst": 2}), ("a long steady dictation", P.get("long", 300), {"every": 2})):
                    words = C.many(n); got, facts = C.dictate(words, target, **plan)
                    ok = C.exact(f"{target.name}: {n} numbered words, {label}: every word once, in order", got, C.expected(words), facts)
                    if not ok: L.q.shot(f"pace-{name}-{n}"); L.log("VOCO said:\n" + L.voco_log(12))
                stop = C.busy()
                try:
                    words = C.many(P.get("loaded", 150)); got, facts = C.dictate(words, target, every=2)
                    C.exact(f"{target.name}: {len(words.split())} numbered words while every processor is busy: every word once, in order", got, C.expected(words), facts)
                finally: L.me(stop)
            finally: target.close()
    finally:
        L.me("for i in $(seq 16); do systemctl --user stop lab-busy-$i 2>/dev/null; done; true"); C.real_voco()
