"""VOCO ended as a person ends it (Quit VOCO in the tray menu) and as a logout does (SIGTERM), at rest and in the
middle of a dictation. Round 2: on Wayland SIGTERM never reached VOCO's own goodbye, so its two clipboard helpers
stayed in the snap's cgroup and held back every store update, and GNOME kept the second shortcut VOCO holds while it
dictates. Now each ending must leave nothing: no process, no second shortcut, no typing session, no open microphone;
a refresh must go through at once; the words said must be typed, copied or in Review; and the next VOCO must dictate."""
import time
import vmlib as L
from scenarios import snap_lib as S

WAYS = {"quit": "Quit VOCO in the tray menu", "term": "SIGTERM, as at a logout"}


def ended(way):
    """Ends VOCO that way. Returns seconds until it was gone, or None; False where this desktop shows no tray menu."""
    if way == "quit":
        offered, took = S.quit_from_tray(); return took if offered else False
    t = time.monotonic(); L.me("pkill -TERM -x voco"); gone = L.wait("VOCO to end", lambda: not L.voco_pid(), 15, .2)
    return round(time.monotonic() - t, 1) if gone else None


def one(way, middle, i, refresh):
    """One ending. Returns what it left, as a dict."""
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); S.rest()   # so that its helpers hold the clipboard, as they do after any use
    before, spoke, speech, live, kept = L.terminal_text(), 0.0, None, True, [r[0] for r in S.in_review()]
    if middle:
        L.toggle(); time.sleep(.9); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); spoke = 4.0 + 2.3 * (i % 3); time.sleep(spoke)
    took = ended(way)
    if took is False: speech and speech.wait(); S.rest(); return None
    time.sleep(1.5); row = {"way": way, "middle": middle, "live": live, "took": took, "left": S.scope().strip(), "mic": L.recording(), "sessions": S.typing_sessions(), "shift": "voco-shift" in S.shortcuts()}
    at = L.terminal_text(); speech and speech.wait(); time.sleep(1); row["typed after"] = L.terminal_text()[len(at):]
    if refresh: row["refresh"] = S.refresh()
    if took is None: L.me("pkill -9 -x voco"); time.sleep(1)
    t2 = S.clock(); S.start("-E VOCO_PERFORMANCE_LOG=1"); L.q.click(640, 420); time.sleep(.5); row["told"] = S.notes(t2)
    if middle:
        # What Review got of this dictation, and the best account of the words: typed, in Review, or one after the other.
        typed = at[len(before):]; review = [text for id_, text in S.in_review() if id_ not in kept]; said = len(L.words(L.reference(L.LONGER))) * min(1.0, (spoke + .6) / 15.5)
        ways = [S.beginning(L.LONGER, x) for x in [typed, *review, *[typed + " " + r for r in review]]]; fair = [w for w in ways if w[0] <= .4]; e, k = max(fair, key=lambda w: w[1]) if fair else ways[0]
        row.update(typed=typed[-80:], review=review, words=k, said=round(said), wer=round(e, 2), kept=bool(fair) and k >= said - 6)
    got, ref, live2 = L.dictate(L.terminal_text, L.SHORT); row["next"] = live2 and L.good(ref, got); S.rest()
    if not row["next"]: L.log("the next VOCO didn't dictate:", live2, repr(got), S.notes(t2), "\n" + L.voco_log(15))
    L.log(row); return row


def run(P):
    if not L.SNAP: return L.note("snap_end", "for the snap")
    S.notes_start()
    if not L.open_terminal(): return
    for way in P.get("ways", ["quit", "term"]):
        for middle in (False, True):
            times = int(P.get("middle" if middle else "rest", 3 if middle else 2)); label = f"{WAYS[way]}, {'in the middle of a dictation' if middle else 'at rest'}"
            rows = [one(way, middle, i, i == times - 1) for i in range(times)]
            if None in rows: L.note(label, "this desktop shows VOCO no tray menu"); continue
            n = len(rows); bad = lambda f: [{k: r[k] for k in ("took", "left", "mic", "sessions", "shift", "typed after") if k in r} for r in rows if f(r)]
            L.check(f"{label}: VOCO ends within 5 s", all(r["took"] is not None and r["took"] <= 5 for r in rows), f"seconds: {[r['took'] for r in rows]}")
            L.check(f"{label}: no process of the snap stays", not any(r["left"] for r in rows), f"stayed in {sum(bool(r['left']) for r in rows)} of {n}: {bad(lambda r: r['left'])}")
            L.check(f"{label}: the microphone is closed, GNOME holds no typing session, nothing is typed afterwards", not any(r["mic"] or r["sessions"] > 0 or r["typed after"] for r in rows), f"{bad(lambda r: r['mic'] or r['sessions'] > 0 or r['typed after'])}")
            L.check(f"{label}: GNOME keeps no second shortcut of VOCO's", not any(r["shift"] for r in rows), f"kept in {sum(r['shift'] for r in rows)} of {n}")
            went = [r["refresh"] for r in rows if "refresh" in r]; L.check(f"{label}: a refresh then goes through", all(rc == 0 for rc, _ in went), str(went))
            L.check(f"{label}: the next VOCO dictates", all(r["next"] for r in rows), f"{sum(r['next'] for r in rows)} of {n}")
            if middle:
                L.check(f"{label}: the words said are all typed or in Review", all(r["live"] and r["kept"] for r in rows), str([{k: r[k] for k in ("live", "typed", "review", "words", "said", "wer")} for r in rows]))
                L.check(f"{label}: the next start says that a dictation waits in Review", all(any("Review" in a + b for _, a, b in r["told"]) for r in rows if r["review"]), str([(bool(r["review"]), r["told"]) for r in rows]))
    L.close_terminal(); L.quit_voco(); L.start_voco(); L.ready(90); time.sleep(6)
