"""One random fault after another, each in the middle of ordinary use: a random process (VOCO, its speech worker, its
window's processes, its clipboard helpers, ibus-daemon, the portal), a random signal (KILL, SEGV, ABRT, TERM, or frozen for
up to twelve seconds), at a random moment (at rest, as the microphone opens, in mid-sentence, just after Stop). After each
one the same questions: did every word heard arrive, or is it in Review, or was the person told; is the microphone closed,
the keyboard normal and nothing left over; and does the very next dictation work? The seed names the storm, so a round can
be repeated."""
import random, time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False
REF = L.reference(L.LONGER)
ENDS = ["KILL", "SEGV", "ABRT"]
#          who        signals                       how the lab ends it                    weight
FAULTS = [("voco",    ENDS + ["TERM", "STOP"],      "-x voco",                             6),
          ("worker",  ENDS + ["TERM", "STOP"],      "-f '[s]tream_worker.py'",             5),
          ("web",     ENDS + ["STOP"],              "-f '[W]ebKitWebProcess'",             4),
          ("net",     ["KILL", "STOP"],             "-f '[W]ebKitNetworkProcess'",         1),
          ("helpers", ["KILL"],                     "'^(xclip|wl-copy)$'",                 2),
          ("ibus",    ["KILL"],                     "-x ibus-daemon",                      1),
          ("portal",  ["KILL"],                     "-f '[x]dg-desktop-portal'",           1)]


def order(s, how, before=""):
    """The guest's own command for a fault, in one go, so that its moment is exact."""
    twice = f"; sleep 0.05; pkill -{s} {how}" if s == "SEGV" else ""   # Rust's runtime and WebKit take a first one
    return f"{before}pkill -{s} {how}{twice}; true"


def one(i, rng, state):
    who, signals, how, _ = rng.choices(FAULTS, [f[3] for f in FAULTS])[0]; s = rng.choice(signals); moment = rng.choice(["rest", "opening", "hearing", "hearing", "stopping"])
    hold = round(rng.uniform(.5, 12), 1) if s == "STOP" else 0; d = {"rest": round(rng.uniform(0, 3), 2), "opening": round(rng.uniform(0, .5), 2), "hearing": round(rng.uniform(1, 9), 1), "stopping": round(rng.uniform(0, .8), 2)}[moment]
    # The window may load again three times in five minutes; a fourth crash is chaos_webkit's subject.
    pid = C.main()
    if who == "web" and s != "STOP":
        state["webs"] = state["webs"] + 1 if state["pid"] == pid else 1
        if state["webs"] > 3: C.stop_all(); C.start(); pid, state["webs"] = C.main(), 1
    state["pid"] = pid; row = {"round": i, "who": who, "signal": s, "moment": moment, "s": d, "frozen s": hold}; L.log("──── storm", row); C.target()
    before, ids, n, t = L.terminal_text(), C.ids(), C.mark(), L.now(); heard = 0.0; go_on = None
    def strike(first=""):
        nonlocal go_on
        L.me(order(s, how, first))
        if s == "STOP": go_on = C.Later(lambda: (time.sleep(hold), L.me(order("CONT", how))))
    if moment == "rest": strike(); time.sleep(d)
    L.toggle()
    if moment == "opening": time.sleep(d); strike()
    opened = bool(L.wait("the microphone", L.recording, 8 + hold, .25)); alive = C.main() == pid
    if not opened and alive and not C.since(n): L.toggle(); row["pressed twice"] = True; opened = bool(L.wait("the microphone", L.recording, 8, .25))
    if opened:
        speech = L.play(L.clip(L.LONGER[0]))
        if moment == "hearing": time.sleep(d); heard = d; strike()
        speech.wait(); time.sleep(.4)
        if moment == "stopping": strike(f"voco --toggle; sleep {d}; "); heard = 15
        elif L.recording(): L.toggle()
        heard = heard or 15
    if go_on: go_on.get(hold + 10); time.sleep(1.5)
    got = C.arrived(before, 15); died = C.main() != pid; open_ = not C.closed(8); letter = None
    if open_ and not died: L.toggle(); open_ = not C.closed(6); row["stopped by a second press"] = True
    if died:
        if not C.main(): C.start()
        else: L.ready(60); time.sleep(6)
        L.wait("word of the kept dictation", lambda: C.saved(n), 6, 1)
    letter = C.typed_letter(); kept = C.kept_since(ids); notes = C.since(n); a, b = L.wer(REF, got), L.wer(REF, kept)
    # What a dead VOCO had heard is what it had typed, or more; the first word takes it about two seconds.
    row["end"] = ("nothing was said" if not opened else "whole" if a <= .34 else "in Review" if C.covers(kept, got, REF) or b <= .34 else "told" if notes else "too early for a word" if heard < 2.5 and not got else "LOST")
    if row["end"] == "in Review" and not notes: row["end"] = "in Review, UNTOLD"
    if row["end"] == "told": row["told"] = notes
    if not opened and not died and not notes: row["end"] = "the press DID NOTHING"
    all_ = C.ps(); left = {"VOCOs": sum(p["kind"] == "voco" and " --" not in p["args"] for p in all_), "workers": sum(p["kind"] == "worker" for p in all_), "keyboards": len(C.probe("vkbd") or []), "microphone": L.recording(), "letter": letter}
    row["left"] = left; wrong = left["VOCOs"] != 1 or left["workers"] > 1 or left["keyboards"] > 1 or left["microphone"] or letter != "a" or open_
    row["strange"] = "[2~" in got or (opened and bool(got.strip("x")) and C.head(REF, got.lstrip("x")) > .5 and a > .34); row["kept by the system"] = C.dumps(t)
    time.sleep(.5); short, o, shut = C.dictate(L.SHORT, 15); row["next"] = o is not None and shut and L.good(L.reference(L.SHORT), short)
    if not row["next"]:
        row["next got"] = short; row["next told"] = C.since(n)[len(notes):]; L.q.shot(f"storm-{i}")
        if L.recording(): L.toggle(); C.closed()
        short, o, shut = C.dictate(L.SHORT, 15); row["the one after"] = o is not None and L.good(L.reference(L.SHORT), short)
    if any(x in row["end"] for x in ("LOST", "UNTOLD", "NOTHING")) or wrong or not row["next"] or row["strange"]: row["evidence"] = {"typed": got, "Review": kept, "told": notes}; L.log(L.voco_log(12))
    L.log("     storm", row); return row, wrong


def run(P):
    since = L.now(); C.setup()
    if not L.open_terminal(): return
    C.stop_all(); C.start(); seed = P.get("seed", 1); rng = random.Random(seed); state, rows, wrong, t0 = {"webs": 0, "pid": None}, [], [], time.monotonic()
    for i in range(1, P.get("rounds", 24) + 1):
        if time.monotonic() - t0 > 60 * P.get("minutes", 22): L.log("the storm's time is up"); break
        try:
            row, bad = one(i, rng, state); rows.append(row); bad and wrong.append(row)
        except Exception as e: L.check(f"storm {seed}, round {i}: ran to its end", False, repr(e)); rows.append({"round": i, "end": "broken", "next": False})
        C.restore(f"storm round {i}")
    of = lambda *w: [r for r in rows if any(x in r["end"] for x in w)]; name = f"storm {seed}, {len(rows)} random faults"; ends = {}
    for r in rows: ends[r["end"]] = ends.get(r["end"], 0) + 1
    L.note(f"{name}: how the dictations ended", str(ends)); [L.log(r) for r in rows]
    L.check(f"{name}: no words are lost without a word to the person", not of("LOST"), f"{len(of('LOST'))}: {of('LOST')}")
    L.check(f"{name}: words kept in Review are always announced", not of("UNTOLD"), f"{len(of('UNTOLD'))}: {of('UNTOLD')}")
    L.check(f"{name}: no press does nothing at all", not of("NOTHING"), f"{len(of('NOTHING'))}: {of('NOTHING')}")
    bad = [r for r in rows if not r["next"]]; L.check(f"{name}: the very next dictation works every time", not bad, f"{len(rows) - len(bad)} of {len(rows)}: {bad}")
    L.check(f"{name}: one VOCO, one worker, a closed microphone and a normal keyboard after each", not wrong, f"{len(wrong)}: {wrong}")
    bad = [r for r in rows if r.get("strange")]; L.check(f"{name}: nothing strange is typed", not bad, f"{len(bad)}: {bad}")
    bad = [r for r in rows if r.get("kept by the system")]; L.check(f"{name}: the system keeps no dump and no report", not bad, f"{len(bad)}: {bad}")
    left = C.probe("state"); L.check(f"{name}: what VOCO keeps stays bounded", bool(left) and left["state"]["bytes"] < 64e6 and len(C.review()) <= 5, f"{ {k: left[k]['bytes'] for k in ('state', 'config', 'runtime', 'tray')} if left else None }; Review entries={len(C.review())}")
    C.finish("chaos_storm", since)
