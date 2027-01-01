"""The snap's recognition beside programs that keep every processor busy. The packages get a higher priority for it from
RealtimeKit, which the strict snap can't reach; it now asks the desktop portal, which passes a snap's request on from
version 1.20 (worker_priority.rs). CI's portal can't show that: it knows the snap there only by a test hook and refuses.
So on a real desktop: does VOCO say that it got the priority, do the worker's threads have it, and do all the words of
five sentences arrive while every processor works? Where no priority is to be had, as on Ubuntu 24.04, words may be cut
short, but then VOCO must say so."""
import re, time
import vmlib as L
from scenarios import snap_lib as S, starve_kit as K

NICE = -11   # what VOCO asks for, as PipeWire does


def threads():
    """The speech worker's threads by their nice level: {level: how many}."""
    out = L.me("ps -L -o ni= -p $(pgrep -f stream_worker.py | head -1)")[1]; levels = [int(x) for x in re.findall(r"-?\d+", out)]
    return {n: levels.count(n) for n in sorted(set(levels))}


def spoken(label, ids):
    """One dictation of these clips. Returns (word error rate, whether VOCO listened until Stop, what it said, what arrived)."""
    S.rest(); t, before = S.clock(), L.terminal_text(); L.toggle(); live = L.wait("the microphone", L.recording, 15, .2); time.sleep(.5)
    if live: L.say(ids); time.sleep(1)
    still = L.recording()
    if still: L.toggle()
    got = L.settle(L.terminal_text, before, 45, 4)[len(before):]; told = S.notes(t); e = L.wer(L.reference(ids), got)
    L.log(f"{label}: live={bool(live)} until Stop={still} wer={e:.2f} {len(L.words(got))} of {len(L.words(L.reference(ids)))} words, threads {threads()}, told {told}\n{L.voco_log(4)}"); S.rest(); return e, bool(live) and still, told, got


def run(P):
    if not L.SNAP: return L.note("snap_urgent", "for the snap")
    S.notes_start(); S.start("-E VOCO_PERFORMANCE_LOG=1")
    portal = L.sh("dpkg-query -W -f '${Version}' xdg-desktop-portal")[1].strip(); kit = L.sh("dpkg-query -W -f '${Version}' rtkit 2>&1")[1].strip(); v = tuple(int(x) for x in re.findall(r"\d+", portal)[:2])
    answer = lambda: next((l for l in reversed(L.voco_log(300).splitlines()) if "Speech worker" in l), "")
    L.wait("what VOCO says of its priority", answer, 45); said, has = answer(), threads(); passes = v >= (1, 20)
    fact = f"portal {portal}, RealtimeKit {kit}; VOCO: {said[-200:]!r}; the worker's threads by nice level {has}"
    if passes: L.check("the portal gives the snap's recognition its priority, and its threads have it", "with priority" in said and has.get(NICE, 0) > 0, fact)
    else: L.note("the snap's recognition has the usual priority here, as documented for this portal", fact)
    if passes and "with priority" not in said: S.denials("refused around that request", int(S.clock()) - 200)
    if not L.open_terminal(): return
    e, whole, told, got = spoken("nothing else running", L.LONG); L.check("five sentences in one dictation arrive", whole and e <= .34, f"wer={e:.2f} told={told} got={got!r}")
    for each in P.get("loads", [1, 2]):
        n = each * K.cpus(); K.busy(n); time.sleep(3)
        try: e, whole, told, got = spoken(f"{n} busy loops", L.LONG)
        finally: K.idle()
        ok = whole and e <= .34; fact = f"wer={e:.2f} listened until Stop={whole} told={told} got={got!r}"
        if has.get(NICE, 0) and each == 1: L.check("with the priority the five sentences arrive beside one busy program for each processor", ok, fact)
        else: L.note(f"five sentences beside {each} busy programs for each processor", fact)
        L.check(f"beside {each} busy programs for each processor no word is lost without a word from VOCO", ok or bool(told), fact); time.sleep(4)
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("once the computer is quiet again the snap dictates", live and L.good(ref, got), f"live={live} got={got!r}"); S.rest(); L.close_terminal()
