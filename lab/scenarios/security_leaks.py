"""Do dictated words stay where VOCO says they stay? Dictations that finish, then dictations cut short by a crash of
VOCO, of its speech worker and of its window's renderer (SIGSEGV in the middle of the speech). After each part the
whole computer is searched as root for what was typed: every writable folder, the journal, and what each core dump
holds. docs/security names two places for dictated text, the crash journal and Review; My words belong in the
settings file alone. The words searched for are sent over standard input and never written in the computer."""
import json, re, time
import vmlib as L
from scenarios import security_base as B

AFTER = False   # VOCO is crashed on purpose here, so this scenario asks vmlib.after's questions itself
FINISHED = [["652-129742-0000"], ["1919-142785-0000"], ["1462-170138-0000"]]
CRASHED = {"voco": ("422-122949-0000", 8), "worker": ("1673-143396-0000", 7), "WebKitWeb": ("251-118436-0000", 4.5)}   # the clip, and the second the crash comes
PHRASES = {"finished": ["asparagus salad", "salted water", "long pepper", "history of dancing", "history of costume", "ernest dowson"],
           "crashed": ["aristocratic society", "gradations of rank", "first proselyte", "mosaic rites", "obstinate perseverance", "no poison lurked", "spear had touched"]}
WORDS = {"finished": ["asparagus"], "crashed": ["proselyte", "ebionites", "nazarenes", "aristocratic", "gradations"]}
MY_WORDS = ["Quimbleford Zanthrope"]
JOURNAL = L.STATE_DIR + "/crash-recovery"
MINE = ("/home/", "/tmp/", "/run/", "/dev/shm/", "/var/tmp/", "/root/")   # where a person's programs write
SETTINGS = [r"/voco/config\.json(\.last)?$"]


def phrases(text):
    """Searches for runs of three words as they were typed; a dictionary on the disk holds no such run."""
    w, out = re.findall(r"[a-z']+", text.lower()), []
    for i in range(len(w) - 2):
        run = w[i:i + 3]
        if sum(map(len, run)) >= 14 and max(map(len, run)) >= 7: out.append("[^a-z]{1,3}".join(map(re.escape, run)))
    return out[:40]


def patterns(part, typed):
    spaced = [p.replace(" ", "[^a-z]{1,3}") for p in PHRASES[part]]
    return {part: sorted(set(spaced + phrases(typed))), part + "-word": WORDS[part]}


def scan(groups, cores=False):
    L.me("rm -f /tmp/lab-term.jsonl")   # the lab's own record of what the terminal was given
    t = time.monotonic(); found = B.tool("security_scan.py", user="root", timeout=1500, stdin=json.dumps({"groups": groups, "cores": cores})) or {}
    L.log(f"searched {found.get('scanned')} files, {found.get('bytes', 0) >> 20} MB, in {time.monotonic() - t:.0f} s; unreadable {found.get('errors')}; too large {found.get('skipped')}")
    return found


def judge(label, found, allowed):
    """Fails for each group of words found outside the places allowed for it. A single word counts only where a
    person's programs write, since the system's own dictionaries hold it too."""
    if not found.get("scanned"): return L.check(f"{label}: the search ran", False, str(found)[:300])
    uid = int(L.me("id -u")[1].strip() or 1000)
    hits = [(f["path"], g, h["count"], h["example"][:100], f["mode"], f["uid"]) for f in found["files"] for g, h in f["found"].items() if not g.endswith("-word") or f["path"].startswith(MINE)]
    for part in sorted({g.replace("-word", "") for g in list(allowed) + [h[1] for h in hits]}):
        mine = [h for h in hits if h[1].replace("-word", "") == part]
        stray = [h for h in mine if not any(re.search(a, h[0]) for a in allowed.get(part, []))]
        kept = sorted({f"{h[0]} (mode {h[4]})" for h in mine if h not in stray})
        L.check(f"{label}: the {part} words are in no file but where VOCO says it keeps them", not stray, f"elsewhere: {stray[:8]} | where allowed: {kept}")
        loose = [h for h in mine if h not in stray and (h[4] != "0o600" or h[5] != uid)]
        if kept: L.check(f"{label}: the files that hold the {part} words are the person's alone (0600)", not loose, str(loose[:4]))
    L.check(f"{label}: the journal holds none of the words", not found.get("journal"), str(found.get("journal"))[:500])
    return hits


def clipboard():
    return L.me("(wl-paste -n 2>/dev/null || xclip -o -selection clipboard 2>/dev/null) | head -c 300", 15)[1]


def finished(rounds):
    """Dictations that run to their end. Returns everything the terminal was given."""
    if not L.open_terminal(): return ""
    typed = ""
    for n in range(rounds):
        for ids in FINISHED:
            if ids == FINISHED[-1] and n == 0:
                # The crash journal while a dictation is under way: there, private, and gone when it ends.
                before = L.terminal_text(); L.toggle(); time.sleep(.8); speech = L.play(L.clip(ids[0])); time.sleep(9)
                during = L.me(f"stat -c '%a %U %s %n' {JOURNAL} {JOURNAL}/* 2>&1")[1]; speech.wait(); time.sleep(.7); L.toggle()
                got = L.settle(L.terminal_text, before)[len(before):]; time.sleep(1.5)
                after = L.me(f"ls -la {JOURNAL} 2>&1")[1]
                L.check("the crash journal exists during a dictation, private to the person", bool(re.search(r"^600 tester \d+ .*active\.json", during, re.M)) and bool(re.search(r"^700 tester", during)), during)
                L.check("the crash journal is gone when the dictation ends", "active.json" not in after and "pending.tmp" not in after, after)
            else:
                got, ref, live = L.dictate(L.terminal_text, ids)
            typed += " " + got
            L.log(f"finished dictation {n + 1}: {got!r}")
    L.note("the clipboard after the last dictation (docs: every phrase is copied, and never restored)", repr(clipboard()))
    L.close_terminal()
    return typed


def segv(pid):
    """SIGSEGV until it takes: Rust's runtime and WebKit swallow the first one sent from outside. Returns how many it took."""
    for n in range(1, 6):
        L.sh(f"kill -SEGV {pid}"); time.sleep(.3)
        if L.sh(f"test ! -e /proc/{pid} || grep -qE '^CoreDumping:.*1|^State:.*(Z|X)' /proc/{pid}/status")[0] == 0: return n
    return None


def dumped(seconds=400):
    """Waits until the system has finished writing core dumps, which hold what this scenario looks for."""
    return L.wait("the core dumps to be written", lambda: L.sh("pgrep -x systemd-coredum")[0] != 0, seconds, 3)


def crash(kind, clip, at, say=L.check):
    """One dictation cut short: SIGSEGV to one of VOCO's processes `at` seconds into the speech. `say` records what was
    found: a check on this branch, a note where another build is only compared."""
    L.ready(90); time.sleep(2)
    fam = B.family(); target = next((p for p, n in fam.items() if n.startswith(kind)), None)
    if not target: return L.check(f"crash of {kind}: the process exists", False, str(fam)), ""
    if not L.open_terminal(): return None, ""
    B.mark(f"crash {kind} begins"); main = L.voco_pid(); start = len(L.terminal_text())
    L.toggle(); time.sleep(.8); live = L.recording(); speech = L.play(L.clip(clip)); time.sleep(at)
    journal = L.me(f"stat -c '%a %s' {JOURNAL}/active.json 2>&1")[1]
    B.mark(f"crash {kind}: SIGSEGV to {target}"); t = time.monotonic(); took = segv(target)
    if not took: speech.wait(); L.close_terminal(); return L.check(f"crash of {kind}: the process takes the signal", False, "five SIGSEGV changed nothing, so nothing was learned"), ""
    closed = B.closes(120, .25); gone = L.wait(f"{kind} to end", lambda: L.sh(f"test -e /proc/{target}")[0] != 0, 240, .5); held = round(time.monotonic() - t, 1)
    speech.wait(); time.sleep(2); typed = L.terminal_text()[start:]; time.sleep(4); later = L.terminal_text()[start:]
    left = B.family(); state = L.me(f"ls -la {JOURNAL} 2>&1 | tail -n +2")[1]
    L.log(f"crash of {kind} ({target}): microphone opened {live}; journal before {journal!r}; process gone {bool(gone)} after {held} s (signal sent {took} times); processes left {left}; journal after: {state}")
    L.log(f"typed before the crash: {typed!r}")
    say(f"crash of {kind}: the microphone had opened and words had been typed", live and (len(typed) > 10 or kind == "WebKitWeb"), f"live={live} typed={typed[:80]!r}")
    say(f"crash of {kind}: the microphone closes", closed is not None and closed < 3, f"closed after {closed} s; the process was gone after {held} s (the kernel keeps a crashed program's connections until its core is written)")
    say(f"crash of {kind}: nothing more is typed afterwards", later == typed, repr(later[len(typed):][:200]))
    if kind == "voco":
        say("crash of voco: none of its processes stays behind", not left, str(left))
        say("crash of voco: the words spoken so far wait in the crash journal, private", bool(re.search(r"-rw------- 1 tester .*active\.json", state)), state)
        L.start_voco(); ok = L.ready(120); time.sleep(6)
        state = L.me(f"stat -c '%a %U %s %n' {JOURNAL} {JOURNAL}/* 2>&1")[1]
        say("after the next start the words are in Review and the crash journal is empty", bool(ok) and "recovered.json" in state and "active.json" not in state, state)
        L.q.shot("leaks-review"); L.q.chord("esc"); time.sleep(1)
    else:
        time.sleep(6); alive = L.voco_pid()
        say(f"crash of {kind}: VOCO itself keeps running", alive == main, f"VOCO was {main}, is {alive or 'gone'}; {L.voco_log(6)[-500:]}")
        if not alive: L.start_voco()
        L.ready(120); time.sleep(4)
        state = L.me(f"ls -la {JOURNAL} 2>&1 | tail -n +2")[1]
        L.note(f"crash of {kind}: what the crash journal holds once VOCO has settled", state)
    B.mark(f"crash {kind} ends"); L.close_terminal()
    return True, typed


def review_files():
    """The Review file is VOCO's to read only when it is a plain file of the person's: a loose mode is tightened and a
    link is never followed."""
    L.quit_voco(); time.sleep(1)
    L.me(f"mkdir -p ~/labsec; printf '%s' '{{\"decoy\": true}}' > ~/labsec/decoy.json; chmod 644 {JOURNAL}/recovered.json 2>/dev/null; rm -f {JOURNAL}/active.json; ln -s ~/labsec/decoy.json {JOURNAL}/active.json; ls -la {JOURNAL}")
    had = L.me(f"test -e {JOURNAL}/recovered.json")[0] == 0
    L.start_voco(); ok = L.ready(120); time.sleep(5)
    state = L.me(f"stat -c '%a %F %n' {JOURNAL}/* 2>&1; echo; cat ~/labsec/decoy.json")[1]
    L.check("Review's file with a loose mode is made private again at the next start", (bool(ok) and bool(re.search(r"^600 regular file .*recovered\.json", state, re.M))) if had else None, state)
    L.check("a link in the crash journal's place is not followed or written through", '{"decoy": true}' in state, state)
    L.me(f"[ -L {JOURNAL}/active.json ] && rm -f {JOURNAL}/active.json; rm -f ~/labsec/decoy.json")


def run(P):
    B.watch(); B.mark("leaks begins"); since = L.now()
    L.check("VOCO starts afresh with a word of the person's own in My words", bool(L.fresh_voco({"myWords": MY_WORDS})), L.me(f"cat {L.CONFIG_DIR}/config.json")[1][:300]); time.sleep(6)
    my = {"mywords": [w.replace(" ", "[^a-z]{1,3}") for w in MY_WORDS] + MY_WORDS[0].split()}

    typed = finished(int(P.get("rounds", 2)))
    L.check("the finished dictations arrived", len(typed.split()) > 20, repr(typed[:200]))
    first = scan({**patterns("finished", typed), **my})
    judge("after dictations that finished", first, {"finished": [], "mywords": SETTINGS})

    spoken = ""
    for kind, (clip, at) in CRASHED.items():
        if kind in P.get("skip", []): continue
        ok, got = crash(kind, clip, float(P.get("at", at))); spoken += " " + got
    crashed = L.crashes(since)
    L.note("crashes the computer recorded (three were made on purpose)", "\n".join(crashed)[-900:])
    L.sh("systemd-analyze cat-config systemd/coredump.conf 2>/dev/null | grep -vE '^#|^$' | head; grep -rh coredump /usr/lib/tmpfiles.d/systemd.conf 2>/dev/null; cat /proc/sys/kernel/core_pattern; ulimit -c", quiet=False)
    if not L.SNAP: review_files()

    dumped(); second = scan({**patterns("finished", typed), **patterns("crashed", spoken), **my}, cores=True)
    judge("after three crashes", second, {"finished": [], "crashed": [r"/voco/crash-recovery/recovered\.json$"], "mywords": SETTINGS})
    cores = second.get("cores", [])
    L.log("core dumps\n" + "\n".join(json.dumps(c)[:700] for c in cores))
    holding = [f"{c['file'][:40]} ({c.get('MB')} MB, mode {c.get('mode')}, {c.get('acl')}): {sorted(c['found'])}" for c in cores if c.get("found")]
    if cores: L.check("a crash writes no dictated words or My words to the disk in a core dump", not holding, f"{len(holding)} of {len(cores)} core dumps hold them: {holding}")
    else: L.note("core dumps", f"none was written here: {second.get('other_crash_folders')}")

    # What vmlib.after asks, with the crashes this scenario made left out.
    L.close_targets(); time.sleep(1.5)
    L.check("leaks: the microphone is closed at rest", not L.recording(), "")
    L.check("leaks: VOCO runs", bool(L.ready(60)), L.voco_log(6)[-400:])
    L.canary("leaks")
    L.fresh_voco(); time.sleep(5)   # Review's entries and My words go, so the next scenario starts clean
    B.mark("leaks ends")
