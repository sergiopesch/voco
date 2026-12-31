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


def hears(label):
    """Whether the computer's own sound reaches a recorder that isn't VOCO, and whether VOCO's first dictation then
    does. In the first round the first dictation after a power cut heard nothing, on both computers."""
    def level():
        L.app("sh -c 'timeout 5 parecord --raw --rate=16000 --channels=1 --format=s16le /tmp/level.raw'", f"lab-level-{int(time.time())}"); time.sleep(.6); L.play(L.clip(L.SHORT[0])).wait(); time.sleep(5)
        return L.me("python3 -c \"import array; a=array.array('h', open('/tmp/level.raw','rb').read()[:160000]); print(len(a), max(map(abs, a), default=0), int((sum(x*x for x in a)/max(1,len(a)))**.5))\" 2>&1 | tail -1; rm -f /tmp/level.raw")[1]
    if not L.open_terminal(): return
    first = level(); t = S.wall(); tries = []
    for _ in range(2): got, ref, live = L.dictate(L.terminal_text, L.SHORT); tries.append((live, L.good(ref, got), got)); S.at_rest(); time.sleep(1)
    tr = S.trace(t - 1, "dictation|paste:|session_locked|speech")
    detail = f"another recorder heard (samples, peak, mean) {first} before and {level()} after; VOCO's two dictations (listened, right, text) {tries}; trace {S.show(tr, t, 40)}; VOCO said {L.voco_log(5)[-500:]!r}; sound: {L.me('pactl get-source-volume @DEFAULT_SOURCE@; pactl get-source-mute @DEFAULT_SOURCE@; pactl list sources short')[1][:300]!r}"
    try: silent = int(first.split()[1]) < 300
    except (ValueError, IndexError): silent = True
    if silent: L.note(f"{label}: the first dictation arrives", "the computer's own microphone gives no sound, so this says nothing about VOCO; " + detail)
    else: L.check(f"{label}: the first dictation arrives", tries[0][1], detail)
    L.close_terminal()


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
            hears("after the power cut")
    L.close_targets()
