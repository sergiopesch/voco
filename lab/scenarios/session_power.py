"""VOCO ended in the middle of a dictation, each way a computer does it: asked to end (SIGTERM, what a shutdown
and a logout send), killed, restarted with `systemctl reboot`, and cut off as by a power loss. After the next
start VOCO must run once, with the microphone closed, and the words it had recognized must be in Review unless
they reached the app or the clipboard; no way of ending may lose words in silence."""
import json, time
import vmlib as L
from scenarios import session_lib as S

JOURNAL = f"{L.STATE_DIR}/crash-recovery"


def review():
    """Review's entries, newest first, as VOCO keeps them: [{id, text, createdAt}]."""
    try: r = json.loads(L.me(f"cat {JOURNAL}/recovered.json 2>/dev/null")[1] or "[]")
    except ValueError: r = []
    return r if isinstance(r, list) else []
def active():
    """The checkpoint of the dictation that runs now, or None."""
    try: return json.loads(L.me(f"cat {JOURNAL}/active.json 2>/dev/null")[1])
    except ValueError: return None


def dictating(lead):
    """A dictation with speech under way for `lead` seconds: the text before it, whether it listened, the speech, and the
    checkpoint and the app's text just before the end."""
    if not L.open_terminal(): return None
    before = L.terminal_text(); live = S.start_dictation(); speech = S.Speech(S.TALK[:2]); time.sleep(lead)
    return {"before": before, "live": live, "speech": speech, "held": (active() or {}).get("text", ""), "typed": L.terminal_text()[len(before):]}


def ended(label, known, d, reread=True):
    """What is left after VOCO ended mid-dictation and started again: its processes, Review's new entries, and the
    recognized words that are now nowhere: not in the app, not in Review, not on the clipboard."""
    d["speech"].stop(); pids = S.voco_pids(); time.sleep(2); now = review(); new = [e for e in now if e.get("id") not in known]
    typed = L.terminal_text()[len(d["before"]):] if reread else d["typed"]
    held, kept, clip = L.words(d["held"]), L.words(new[0]["text"] if new else ""), L.words(S.clipboard())
    tail = held[len(L.words(typed)):]   # recognized, and not yet in the app when VOCO ended
    lost = tail if tail and kept[-len(tail):] != tail and clip[-len(tail):] != tail and not (kept and L.wer(" ".join(held), " ".join(kept)) <= .3) else []
    L.note(f"{label}: where the words are", f"listening={d['live']}; recognized before the end: {len(held)} words; in the app: {len(L.words(typed))}; in Review: {len(kept)} ({len(new)} new entries, {len(now)} in all); on the clipboard: {len(clip)}; "
           f"active checkpoint left: {active() is not None}; recognized={d['held']!r}; app={typed!r}; review={' '.join(kept)[:300]!r}")
    return pids, new, lost, held, kept


def run(P):
    S.prepare()
    known = {e.get("id") for e in review()}
    L.note("Review before", f"{len(known)} entries; journal folder: {L.me(f'ls -la {JOURNAL} 2>&1 | tail -6')[1]}")

    # 1. Asked to end, as a shutdown or a logout asks every program.
    d = dictating(P.get("lead", 6.0))
    if d:
        t0 = S.wall()
        L.sh("pkill -TERM -x voco"); gone = bool(S.until(lambda: not S.voco_pids(), 10, .3)); time.sleep(1); rec = L.recording(); left = active()
        tr = S.trace(t0 - 1, "clean_exit|paste:|dictation_desktop_remainder|session_locked|dictation_recovery")
        S.native_start(); time.sleep(6)
        pids, new, lost, held, kept = ended("asked to end (SIGTERM)", known, d)
        L.check("SIGTERM mid-dictation: VOCO ends, the microphone closes, and it starts again once", gone and not rec and len(pids) == 1, f"ended={gone} recording afterwards={rec} now pids={pids}; checkpoint left on disk={left is not None}; trace {S.show(tr, t0)}")
        L.check("SIGTERM mid-dictation: no recognized words are lost", d["live"] and bool(held) and not lost, f"{len(lost)} of {len(held)} recognized words are neither in the app, in Review nor on the clipboard: {' '.join(lost)[:300]!r}")
        known |= {e.get("id") for e in new}; L.close_terminal()

    # 2. Killed, as when the computer runs out of memory.
    d = dictating(P.get("lead", 6.0))
    if d:
        L.sh("pkill -KILL -x voco"); gone = bool(S.until(lambda: not S.voco_pids(), 10, .3)); time.sleep(1.5); rec = L.recording()
        orphans = L.sh("pgrep -a -f 'stream_worker.py|WebKitWebProcess|WebKitNetworkProcess' | cut -c1-90")[1]
        S.native_start(); time.sleep(6)
        pids, new, lost, held, kept = ended("killed (SIGKILL)", known, d)
        L.check("SIGKILL mid-dictation: the microphone closes and VOCO starts again once", gone and not rec and len(pids) == 1, f"ended={gone} recording afterwards={rec} now pids={pids}; processes left a moment after the kill: {orphans!r}")
        L.check("SIGKILL mid-dictation: the recognized words are in Review", d["live"] and bool(held) and len(new) == 1 and not lost, f"new entries={len(new)}; missing words: {' '.join(lost)[:300]!r}")
        known |= {e.get("id") for e in new}; L.close_terminal()

    # 3. The computer is restarted while VOCO listens.
    if P.get("reboot", True):
        d = dictating(P.get("lead", 6.0))
        if d:
            L.restart(); d["speech"].stop(); pid = L.ready(120); time.sleep(8); S.watch_start()
            pids, new, lost, held, kept = ended("restart (systemctl reboot)", known, d, reread=False)
            L.check("restart mid-dictation: VOCO starts once at the next login, at rest", len(pids) == 1 and bool(pid) and not L.recording(), f"pids={pids}")
            L.check("restart mid-dictation: the recognized words are in Review after the next start", d["live"] and bool(held) and len(new) >= 1 and L.wer(" ".join(held), " ".join(kept)) <= .5,
                    f"new entries={len(new)}; recognized {len(held)} words before the restart ({len(L.words(d['typed']))} had reached the app), Review holds {len(kept)}: {' '.join(kept)[:200]!r}")
            known |= {e.get("id") for e in new}

    # 4. The power goes: no signal, nothing written after this instant.
    if P.get("reset", True):
        d = dictating(P.get("lead", 6.0))
        if d:
            L.q.q("system_reset"); d["speech"].stop(); time.sleep(10); L.up(); ok = L.wait("the desktop", lambda: L.me(f"pgrep -x {L.UP}")[0] == 0, 150, 2); time.sleep(12)
            if L.DE == "gnome": L.q.chord("esc")
            pid = L.ready(120); time.sleep(8); S.watch_start()
            pids, new, lost, held, kept = ended("power cut (reset)", known, d, reread=False)
            L.check("power cut mid-dictation: VOCO starts once at the next login, at rest", bool(ok) and len(pids) == 1 and bool(pid) and not L.recording(), f"desktop={bool(ok)} pids={pids}")
            L.check("power cut mid-dictation: the recognized words are in Review after the next start", d["live"] and bool(held) and len(new) >= 1 and L.wer(" ".join(held), " ".join(kept)) <= .5,
                    f"new entries={len(new)}; recognized {len(held)} words before the cut ({len(L.words(d['typed']))} had reached the app), Review holds {len(kept)}: {' '.join(kept)[:200]!r}")
    L.close_targets()
