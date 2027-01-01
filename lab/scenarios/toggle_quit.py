"""VOCO ended in the middle of a dictation, politely (SIGTERM, as Quit and the end of a session do) and rudely
(SIGKILL): it must be gone at once with its speech worker, the microphone closed, no key left held down in the
desktop, and the next VOCO must start and dictate. After a kill the words spoken must be in Review."""
import json, time
import vmlib as L
from scenarios import toggle_lib as T

JOURNAL = f"{L.STATE_DIR}/crash-recovery"


def journal():
    """How many entries Review holds and how many characters each has (never the words)."""
    rc, out = L.me(f"cat {JOURNAL}/recovered.json 2>/dev/null")
    try: data = json.loads(out)
    except ValueError: data = None
    entries = data if isinstance(data, list) else (data or {}).get("entries", []) if isinstance(data, dict) else []
    sizes = [len(json.dumps(e)) for e in entries] if isinstance(entries, list) else []
    active = L.me(f"test -e {JOURNAL}/active.json && echo yes")[1].strip() == "yes"
    return {"review": len(sizes), "sizes": sizes, "ids": [hash(json.dumps(e)) for e in entries] if sizes else [], "active-file": active}


def said(seconds):
    """About how many of the 15 s clip's words had been spoken after this many seconds."""
    return round(len(L.words(L.reference(L.LONGER))) * min(1.0, seconds / 15.5))


def clipboard():
    return L.me("timeout 3 wl-paste -n 2>/dev/null | head -c 400; timeout 3 xclip -o -selection clipboard 2>/dev/null | head -c 400")[1]


def end_mid_dictation(signal, n, P):
    """Dictates the 15 s clip and ends VOCO at a different moment each time. Returns the rows it measured."""
    rows, bad = [], []
    for i in range(n):
        before = L.terminal_text(); T.press(); live = bool(L.wait("the microphone", L.recording, 8, .3))
        voice = L.play(L.clip(L.LONGER[0])); spoke = 3.0 + (i * 0.83) % 8.0; time.sleep(spoke)
        typed = T.new_text(before); t = time.monotonic(); L.me(f"pkill -{signal} -x voco")
        gone = bool(L.wait("VOCO to end", lambda: not L.voco_pid(), 8, .15)); took = time.monotonic() - t
        time.sleep(1.2); who = T.people(); rec = L.recording()
        if who["workers"]: time.sleep(4); who = T.people()
        voice.wait(); time.sleep(.5)
        # A key VOCO was holding for a paste when it died would still be down: these letters would come out as capitals.
        mid = T.new_text(before); L.q.type("ab"); time.sleep(.8); after = T.new_text(before); tail = after[len(mid):] if after.startswith(mid) else after
        words = len(L.words(typed)); late = mid[len(typed):] if mid.startswith(typed) else mid
        j = journal(); clip = clipboard() if P.get("clipboard", True) else ""
        row = dict(i=i, started=live, gone=gone, took=round(took, 2), workers=who["workers"], voco=who["voco"], xclip=who["xclip"], recording=rec,
                   typed_words=words, of=said(spoke), after_end=late[-60:], keys=tail, review=j["review"], active_file=j["active-file"],
                   clipboard_words=len(L.words(clip)))
        rows.append(row)
        if not live or not gone or who["workers"] or who["voco"] or rec or tail != "ab" or T.leak(mid, True): bad.append(row)
        if not gone: L.me("pkill -9 -x voco; true"); time.sleep(1)
        if who["workers"]: L.me("pkill -9 -f stream_worke[r].py; true")
        if tail != "ab": L.q.shot(f"keys-after-{signal}-{i}"); L.q.chord("shift"); L.q.chord("ctrl"); L.q.chord("alt")   # let go of whatever was left down
        T.start_loose(); pid = L.ready(90); time.sleep(5)
        if not pid: bad.append({"i": i, "restart": "VOCO did not start again", "log": L.voco_log(12)})
        # What a dictation that was cut short had heard and not typed is for Review, where the next start puts it.
        row["kept"] = journal()["ids"] != j["ids"]
    return rows, bad


def tray_quit(P):
    """Quit VOCO chosen in the tray menu while a dictation runs. The GNOME panel refuses this (its Quit is off while
    dictating, "Quitting would end a dictation before its words are out"); the tray menu is counted here."""
    found, enabled, menu = T.tray("Quit VOCO")
    if not found: return L.note("Quit VOCO in the tray menu", f"no tray menu here: {menu}")
    rows = []
    for i in range(P.get("tray_quits", 4)):
        before = L.terminal_text(); T.press(); live = bool(L.wait("the microphone", L.recording, 8, .3))
        voice = L.play(L.clip(L.LONGER[0])); spoke = 5.0 + i * 2.2; time.sleep(spoke)
        offered = T.tray("Quit VOCO")[1]; typed = T.new_text(before); T.tray("Quit VOCO", True)
        gone = bool(L.wait("VOCO to end", lambda: not L.voco_pid(), 8, .15)); t = time.monotonic(); rec = L.recording()
        # The worker may be in the middle of a piece of speech: it ends once it reads that VOCO is gone.
        if gone: L.wait("the worker to end", lambda: T.people()["workers"] == 0, 12, .3)
        outlived = round(time.monotonic() - t, 1); who = T.people(); rec = rec and L.recording(); voice.wait(); time.sleep(.5)
        mid = T.new_text(before); j = journal(); clip = clipboard()
        rows.append(dict(i=i, started=live, quit_offered=offered, gone=gone, workers=who["workers"], worker_outlived_s=outlived, recording=rec, typed_words=len(L.words(mid)), of=said(spoke + .6),
                         typed_at_quit=len(L.words(typed)), review=j["review"], active_file=j["active-file"], clipboard_words=len(L.words(clip))))
        if not gone: T.press(); time.sleep(3)
        else: T.start_loose()
        L.ready(90); time.sleep(5)
        row = rows[-1]; row["kept"] = journal()["ids"] != j["ids"]
    left = [r for r in rows if r["gone"] and (r["workers"] or r["recording"])]
    L.check("Quit VOCO from the tray while dictating leaves no speech worker and no open microphone", not left, f"{left}")
    lost = [(r["typed_words"], r["of"]) for r in rows if r["gone"] and r["typed_words"] < r["of"] - 3 and not r["kept"]]
    L.note("Quit VOCO from the tray while dictating: (offered, VOCO ended, words typed, about how many had been said, Review entries, words on the clipboard)",
           [(r["quit_offered"], r["gone"], r["typed_words"], r["of"], r["review"], r["clipboard_words"]) for r in rows])
    L.note("tray Quit: seconds the speech worker outlived VOCO", [r["worker_outlived_s"] for r in rows])
    L.check(f"Quit VOCO from the tray while dictating ({sum(r['gone'] for r in rows)} times): words not typed yet are in Review after the next start", not lost, f"{len(lost)} lost: (words typed, about how many had been said) {lost}")


def run(P):
    if not T.trace_on(): return
    if not L.open_terminal(): return
    L.quit_voco(); time.sleep(1.2); T.start_loose(); L.ready(90); time.sleep(6)
    since = L.now(); j0 = journal(); L.note("Review before", j0)
    rows, bad = end_mid_dictation("TERM", P.get("terms", 12), P)
    L.check(f"SIGTERM in the middle of {len(rows)} dictations: VOCO and its worker end, the microphone closes, no key stays down, VOCO starts again", not bad, f"{len(bad)} wrong: {bad[:6]}")
    L.note("SIGTERM: (words typed, about how many had been said, Review entries, words on the clipboard, seconds VOCO took to end)",
           [(r["typed_words"], r["of"], r["review"], r["clipboard_words"], r["took"]) for r in rows])
    lost = [(r["typed_words"], r["of"]) for r in rows if r["typed_words"] < r["of"] - 3 and not r["kept"]]
    L.check(f"SIGTERM in the middle of {len(rows)} dictations: words not typed yet are in Review after the next start", not lost, f"{len(lost)} lost: (words typed, about how many had been said) {lost}; kept in Review {sum(r['kept'] for r in rows)} of {len(rows)}")
    T.one_dictation("after the SIGTERMs a dictation is whole")
    j1 = journal()
    rows, bad = end_mid_dictation("KILL", P.get("kills", 4), P)
    L.check(f"SIGKILL in the middle of {len(rows)} dictations: the worker ends too, the microphone closes, no key stays down, VOCO starts again", not bad, f"{len(bad)} wrong: {bad[:6]}")
    j2 = journal()
    L.check("after each kill the words VOCO had heard are in Review", all(r["kept"] for r in rows), f"{sum(r['kept'] for r in rows)} of {len(rows)}; before {j1}, after {j2}")
    L.note("SIGKILL rows", [(r["typed_words"], r["of"], r["review"], r["workers"], r["keys"]) for r in rows])
    T.one_dictation("after the SIGKILLs a dictation is whole")
    if "tray_quit" not in P.get("skip", []): tray_quit(P); T.one_dictation("after the tray's Quit a dictation is whole")
    L.me(f"ls -la {JOURNAL}/ 2>&1 | tail -6; ls -la $XDG_RUNTIME_DIR/voco* $XDG_RUNTIME_DIR/voco/ 2>&1 | head -14", quiet=False)
    new = [c for c in L.crashes(since) if "voco" in c.lower() and "SIGKILL" not in c]
    L.check("quit: nothing crashed by itself", not new, new)
    T.restart_voco()   # back under the lab's own unit for the scenarios that follow
    L.close_terminal()
