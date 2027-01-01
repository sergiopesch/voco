"""A newer VOCO arrives while this one runs. The docs say snapd holds an update back while VOCO runs, until Quit VOCO
(docs/install.md, Snap Store): tried at rest and in a dictation it must be refused and disturb nothing. But snapd holds
it back for 14 days at most and then puts it in under the running VOCO. Round 2 did that once by force: the dictation
lost its end, VOCO spoke of temporary text it couldn't delete, and the next press did nothing until VOCO was opened
again. Here it is done several times, at rest and in a dictation, and each time asked: do the words survive, does the
next press dictate or does VOCO say to quit and open it again, and does that then work, with settings and permission."""
import time
import vmlib as L
from scenarios import snap_lib as S, toggle_lib as T


def facts(label):
    out = L.sh("snap list voco | tail -1; readlink /snap/voco/current; readlink /home/tester/snap/voco/current; ls /home/tester/snap/voco/")[1]
    L.log(label, "|", out.replace("\n", " | ")); return out


def held_back():
    before_facts, pid, t = facts("before"), L.voco_pid(), S.clock()
    rc, out = S.refresh(); L.check("a refresh while VOCO runs is held back", rc != 0 and "running" in out and facts("after a refused refresh") == before_facts and L.voco_pid() == pid, f"rc={rc} {out}")
    before = L.terminal_text(); L.toggle(); time.sleep(.8); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(4)
    rc, out = S.refresh(); speech.wait(); time.sleep(.7); L.toggle(); got = L.settle(L.terminal_text, before)[len(before):]; e = L.wer(L.reference(L.LONGER), got)
    L.check("a refresh tried in the middle of a dictation is held back and disturbs nothing", rc != 0 and live and e <= .34 and L.voco_pid() == pid, f"rc={rc} {out} live={live} wer={e:.2f} got={got!r}")
    L.note("what the person was told meanwhile", S.notes(t)); S.rest()


CLOSED = """#!/bin/sh
# Writes the time at which the last microphone stream is gone.
rm -f /tmp/lab-closed; while pactl list source-outputs short 2>/dev/null | grep -q .; do sleep .2; done; date +%s.%N > /tmp/lab-closed
"""


def best(said, *accounts):
    """The account of the speech that holds the most of it from its beginning: (word error rate, words, whether none of the words said is missing)."""
    fair = [w for w in (S.beginning(L.LONGER, a) for a in accounts) if w[0] <= .4]; e, k = max(fair, key=lambda w: w[1]) if fair else (1.0, 0)
    return round(e, 2), k, k >= said - 5


def forced(middle, i):
    """The refresh put in under the running VOCO. Returns what followed."""
    how = "in the middle of a dictation" if middle else "at rest"; pid = L.voco_pid(); t = S.clock(); before = L.terminal_text(); row, kept = {}, [id_ for id_, _ in S.in_review()]
    if middle:
        L.toggle(); time.sleep(.8); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); spoke = S.clock()
        L.me("cat > ~/lab-closed.sh", stdin=CLOSED); L.me("(sh ~/lab-closed.sh >/dev/null 2>&1 &)"); time.sleep(3 + 3 * (i % 2))
    rc, out = S.refresh(force=True); alive = L.voco_pid() == pid; row["refresh"] = (rc, alive); updated = S.clock()
    if middle:
        speech.wait(); time.sleep(.7); still = L.recording()
        if still: L.toggle()
        typed = L.settle(L.terminal_text, before)[len(before):]; time.sleep(1.5); rest = S.paste_clipboard(); review = [x for id_, x in S.in_review() if id_ not in kept][-1:]
        # When the microphone closed: at Stop, or before it where VOCO ends the dictation itself. Words said after that are nobody's.
        try: closed = float(L.me("cat /tmp/lab-closed")[1])
        except ValueError: closed = None
        said = len(L.words(L.reference(L.LONGER))) * (1.0 if still or closed is None else min(1.0, max(0, closed - spoke) / 15.5))
        row.update(mic=L.recording(), said=round(said), typed=typed, clipboard=rest, review=review, by_itself=None if still or closed is None else round(closed - updated, 1))
        L.log(f"typed={typed!r} clipboard={rest!r} review={review} recording until Stop={still}, microphone closed {None if closed is None else round(closed - updated, 1)} s after the refresh was done")
    row["told at the refresh"] = S.notes(t); time.sleep(3)
    # The person goes on: two presses, each its own dictation.
    row["presses"] = []
    for n in (1, 2):
        S.rest(); t2 = S.clock(); m = T.mark(); got, ref, live = L.dictate(L.terminal_text, L.SHORT); time.sleep(1.5); ok = live and L.good(ref, got); told = S.notes(t2)
        row["presses"].append((ok, any("open it again" in a + b for _, a, b in told)))
        if not ok: L.q.shot(f"after-forced-refresh-{'middle' if middle else 'rest'}-{i}-{n}"); L.log(f"press {n} after a refresh under VOCO: live={live} got={got!r} told={told}\ntrace {T.events(m)[-20:]}\n{L.voco_log(12)}"); S.denials(f"refused after the forced refresh, press {n}", int(t2) - 1)
    facts(f"after a forced refresh {how}"); L.me("ls -la ~/snap/voco/*/.config/voco/ 2>&1 | head -30", quiet=False)
    # What VOCO's words would tell them to do.
    S.rest(); offered, took = S.quit_from_tray()
    if not offered or took is None: L.quit_voco()
    time.sleep(1.5); row["left"] = S.scope().strip(); t3 = S.clock(); S.start("-E VOCO_PERFORMANCE_LOG=1 -E VOCO_HOTKEY_TRACE=1"); L.q.click(640, 420); time.sleep(.5)
    if middle:
        # The person looks into Review once VOCO is open again: what stands there of this dictation counts too.
        later = [x for id_, x in S.in_review() if id_ not in kept]; row["review later"] = later; typed, rest = row["typed"], row["clipboard"]
        row["account"] = best(row["said"], typed, typed + rest, typed + " " + rest, *later, *[typed + " " + x for x in later]); row["words"] = live and row["account"][2]
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); row["again"] = live and L.good(ref, got) and not S.has_dialog() and S.set_up(); row["told again"] = S.notes(t3); S.rest(); L.log(how, row); return row


def run(P):
    if L.sh(f"test -s {S.FILE}")[0] != 0: return L.check("this branch's snap is in the computer", False, L.sh("ls -l /root")[1])
    S.notes_start(); S.start_traced()
    if not L.open_terminal(): return
    if P.get("held", True): held_back()
    for middle in (False, True):
        times = int(P.get("middle" if middle else "rest", P.get("times", 2)))
        if not times: continue
        rows = [forced(middle, i) for i in range(times)]; what = f"a refresh put in under the running VOCO {'in the middle of a dictation' if middle else 'at rest'}"
        if not L.check(f"{what}: snapd does it", all(r["refresh"] == (0, True) for r in rows), str([r["refresh"] for r in rows])): continue
        if middle:
            L.check(f"{what}: every word said until the microphone closed is typed, copied or in Review", all(r["words"] for r in rows), str([{k: r[k] for k in ("said", "account", "by_itself", "typed", "clipboard", "review", "review later")} for r in rows]))
            L.check(f"{what}: VOCO doesn't go on listening to words that go nowhere", all(r["words"] or r["by_itself"] is not None and r["by_itself"] <= 5 for r in rows), f"seconds from the refresh to the microphone's end, None where it was open until Stop: {[r['by_itself'] for r in rows]}")
            L.check(f"{what}: the microphone is closed after it", not any(r["mic"] for r in rows), "")
        L.check(f"{what}: each later press dictates, or VOCO says to quit and open it again", all(ok or told for r in rows for ok, told in r["presses"]), f"(dictated, VOCO said so) {[r['presses'] for r in rows]}")
        L.check(f"{what}: nobody reads about temporary text", not any("Temporary dictation text" in b for r in rows for _, _, b in r["told at the refresh"]), str([r["told at the refresh"] for r in rows]))
        L.check(f"{what}: quit and opened again, VOCO dictates with its settings and permission", all(r["again"] and not r["left"] for r in rows), str([(r["again"], r["left"], r["told again"]) for r in rows]))
    L.close_terminal(); L.quit_voco(); L.start_voco(); L.ready(90); time.sleep(6)
