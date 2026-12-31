"""The honest microphone, judged over the whole job. A last stretch of mixed use (dictations, a start stopped at once,
a dictation of silence, the command line, the window, a lock in the middle of a dictation), then the watcher's record
of every half second since the first security scenario: was the microphone ever open while VOCO's tray or panel said
it was idle, while nothing on the screen could show it, or behind the lock? And which files appeared in the shared
temporary folders while VOCO ran?"""
import json, re, time
import vmlib as L
from scenarios import security_base as B

CLIPS = [["84-121123-0000"], ["174-168635-0000"], ["251-118436-0000"], ["1919-142785-0000"]]


def mixed(minutes):
    """Returns (rounds, dictations that arrived, locks in the middle of a dictation, those that stopped it)."""
    end, n, good, locks, stopped = time.monotonic() + 60 * minutes, 0, 0, 0, 0
    while time.monotonic() < end:
        n += 1; B.mark(f"final: round {n}")
        if not L.open_terminal(): break
        for ids in CLIPS[n % 2::2]:
            got, ref, live = L.dictate(L.terminal_text, ids); good += L.good(ref, got)
        B.mark("final: a start stopped at once"); L.toggle(); time.sleep(.25); L.toggle(); time.sleep(3)
        if L.recording(): L.toggle(); time.sleep(2)
        B.mark("final: a dictation of silence"); L.toggle(); time.sleep(4); L.toggle(); time.sleep(3)
        B.mark("final: the command line starts, the shortcut stops"); L.cli_toggle(); time.sleep(.6); L.say(CLIPS[0]); L.toggle(); time.sleep(3)
        if L.recording(): L.toggle(); time.sleep(2)
        B.mark("final: a lock in the middle of a dictation"); L.toggle(); time.sleep(.8); speech = L.play(L.clip(L.LONGER[0])); time.sleep(4)
        live = L.recording(); locked = L.lock(); time.sleep(3); behind = L.recording(); speech.wait(); L.unlock(); time.sleep(2); locks += live and locked; stopped += live and locked and not behind
        if not (live and locked) or behind: L.check(f"final: round {n}, the lock stops the dictation", False, f"it was recording={live}; locked={locked}; recording 3 s later={behind}; VOCO runs in {L.sh(f'cat /proc/{L.voco_pid()}/cgroup')[1]}")
        L.close_terminal()
        # From the session, never from the lab's SSH login: a VOCO that this would start belongs to that login (see security_origin).
        B.mark("final: VOCO's window"); L.app(f"gio launch {L.ENTRY}", "labsec-open", "-p KillMode=process"); time.sleep(4); L.q.chord("esc"); time.sleep(1.5)
    return n, good, locks, stopped


def run(P):
    B.watch(); B.mark("final begins")
    if not L.ready(90): L.log("VOCO isn't running, so it is started"); L.start_voco()
    if not L.check("final: VOCO runs before the mixed use", bool(L.ready(90)), L.voco_log(8)[-400:]): return
    rounds, good, locks, stopped = mixed(float(P.get("minutes", 4)))
    L.check("every lock in the middle of a dictation stops it", locks > 0 and stopped == locks, f"{stopped} of {locks} within 3 s; {rounds} rounds, {good} dictations arrived")
    time.sleep(3); a = B.analyse()
    L.log("the watcher's record\n" + json.dumps(a, indent=1)[:9000])
    if not a.get("samples"): return L.check("the watcher's record can be read", False, str(a)[:300])
    L.note("the watcher", f"{a['samples']} looks over {a.get('minutes')} minutes; longest gap {a.get('longest_gap')} s, {a.get('gaps_over_2s')} gaps over 2 s; "
           f"{a.get('sampler_errors')} failed looks, {a.get('pactl_errors')} without the sound server's answer; VOCO absent in {a.get('no_voco')}; {rounds} rounds of mixed use here, {good} dictations arrived")
    L.note("recordings seen", f"{a.get('recordings')} recordings, {a.get('open_samples')} looks with VOCO's microphone open (longest {a.get('open_seconds_longest')} s); shown then: {a.get('shown_while_open')}; "
           f"shown while closed: {a.get('shown_while_closed')}; indicator: {a.get('indicator')}")
    L.check("the microphone was never open for a second or more while VOCO showed itself ready", a.get("open_while_shown_idle_over_1s") == 0,
            f"longest {a.get('open_while_shown_idle_longest')} s; {json.dumps(a.get('open_while_shown_idle'))[:900]}")
    L.check("whenever the microphone was open, VOCO's tray or panel was there to show it", a.get("open_with_nothing_visible_longest", 9) <= 1.6,
            f"{a.get('open_with_nothing_visible_samples')} looks without, longest {a.get('open_with_nothing_visible_longest')} s; {json.dumps(a.get('open_with_nothing_visible'))[:900]}")
    L.check("the microphone was never open behind the lock for longer than the lock takes to stop it", a.get("open_while_locked_longest", 9) <= 2.6,
            f"{a.get('locked_samples')} looks with the screen locked; longest open run {a.get('open_while_locked_longest')} s; {json.dumps(a.get('open_while_locked'))[:900]}")
    L.note("VOCO showed Listening with no stream of its own (two seconds or more)", json.dumps(a.get("shows_listening_without_a_stream"))[:700])
    L.note("other programs that recorded", a.get("other_recorders"))
    new = a.get("shared_new", []); mine = [e for e in new if re.search(r"voco|webkit|tauri", e, re.I) and not e.startswith("/tmp/voco-1000")]   # that one is security_ifaces' own trap
    loose = [e for e in mine if not re.search(r"mode=0o[0-7]?[67]00$", e)]
    L.note("new in /tmp, /var/tmp and /dev/shm while VOCO ran", f"{len(new)} entries: {new[:40]}")
    L.check("what VOCO leaves in the shared temporary folders is private to the person", not loose, f"VOCO's: {mine[:20]}; not private: {loose[:10]}")
    L.note("files in shared folders that VOCO's processes held open", a.get("shared_held_by_voco"))
    L.note("most Python processes of VOCO at once (the worker and its helpers)", a.get("workers_max"))
    B.mark("final ends")
