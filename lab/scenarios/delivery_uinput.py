"""GNOME Wayland without the companion: the person turned the VOCO panel off, so VOCO's own keyboard (uinput)
types. The same exact-text checks as with the companion, in fewer targets: a sentence and accented names, a fast
run of numbered words, an app stopped for a moment, and typing while VOCO pastes. A held modifier is a documented
limit of this route (VOCO can't read the keyboard there), so what happens under one is noted, not judged.

Params: parts (targets, pace, stall, typing, held)."""
import time
import vmlib as L
from scenarios import delivery_common as C, delivery_targets as T, delivery_focus as F, delivery_hands as H

PANEL = "voco-panel@sergiopesch.com"


def route(target):
    got, facts = C.dictate(C.many(12), target, every=2)
    keys = sorted({e.get("paste_keys") for e in facts["perf"] if e.get("event") == "native_dispatch" and e.get("paste_keys")})
    C.exact("without the companion, numbered words arrive exactly", got, C.expected(C.many(12)), facts)
    return keys


def run(P):
    if L.DE != "gnome" or L.SESSION != "wayland": L.note("delivery_uinput", "only for GNOME on Wayland"); return
    L.me(f"gnome-extensions info {PANEL} | grep -iE 'state|version'; gnome-extensions disable {PANEL}; sleep 3; gnome-extensions info {PANEL} | grep -i state", quiet=False)
    try:
        if not C.scripted_voco(): return
        parts = P.get("parts", ["targets", "pace", "stall", "typing", "held"])
        raw = C.RawTerm("u")
        if C.opened(raw):
            try:
                keys = route(raw); L.check("with the panel turned off, VOCO's own keyboard types", keys == ["uinput"], f"paste keys: {keys}")
                if "targets" in parts: T.two(raw, label="uinput, " + raw.name)
                if "pace" in parts:
                    words = C.many(240); got, facts = C.dictate(words, raw, every=1, burst=2)
                    C.exact(f"uinput, {raw.name}: 240 numbered words as fast as VOCO pastes: every word once, in order", got, C.expected(words), facts)
                if "typing" in parts: H.typing(P, raw)
                if "held" in parts:
                    words = C.many(40)
                    def during(t0, total):
                        time.sleep(2.0); L.q.key("ctrl", True)
                        try: time.sleep(3.5)
                        finally: L.q.key("ctrl", False)
                    got, facts = C.dictate(words, raw, every=2, during=during, tail=4.0); miss, extra = C.losses(got, C.expected(words))
                    L.note("uinput, Ctrl held for 3.5 s as words go out (a documented limit: VOCO can't read the keyboard here)", f"{miss} of 40 words missing, {extra} extra | {facts['summary']} | {got[:160]!r}")
            finally:
                L.q.key("ctrl", False); raw.close()
        if "targets" in parts:
            for name in ("gtk", "bash", "gnome-text-editor"):
                t = T.make(name)
                if t and C.opened(t):
                    try: T.two(t, label="uinput, " + t.name)
                    finally: t.close()
        if "stall" in parts: F.stalls({"stalls": P.get("stalls", {"0.45": 2, "3.0": 1})})
    finally:
        L.close_targets()
        L.me(f"gnome-extensions enable {PANEL}; sleep 3; gnome-extensions info {PANEL} | grep -i state", quiet=False)
        C.real_voco(); time.sleep(4)
        L.me("voco --check-panel 2>&1 | tail -2", quiet=False)
