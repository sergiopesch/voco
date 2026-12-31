"""config.json in every state a disk, an editor, an older release or a mistake can leave it in. A file VOCO cannot
read must stay exactly as it is, Settings must show the recovery panel and the shortcut must open no microphone;
Retry must take a repaired file and Reset must keep the old one as a backup. A file VOCO can read must load, lose
only what the contract says it loses, and end owner-only."""
import json, re, time
import vmlib as L
import scenarios.settings_common as S

C = S.C
GOOD = json.dumps(S.PLAIN)
OLD = {"hotkey": "Super+X", "selectedMic": "a-microphone-of-another-computer", "onboardingCompleted": True, "englishSpelling": "american", "futureKey": {"kept": [1, 2]},
       "insertionStrategy": "clipboard", "transcriptTarget": "cursor", "liveCursorMode": True, "transcriptEnhancement": "none", "voiceProfile": None,
       "localLlmEndpoint": "http://localhost:11434", "localLlmModel": "llama3", "openclawAgent": "main", "installChannel": "appimage", "updateChannel": "beta"}
RETIRED = ("insertionStrategy", "transcriptTarget", "liveCursorMode", "transcriptEnhancement", "voiceProfile", "localLlmEndpoint", "localLlmModel", "openclawAgent")

# label, what leaves config.json in that state (a shell line run in the settings folder), run as root?, then
UNREADABLE = [
    ("an empty file", ": > config.json", False, "open"),
    ("JSON cut off in the middle", """printf '{"onboardingCompleted": true, "hotk' > config.json""", False, "retry"),
    ("a number where the shortcut belongs", """printf '{"onboardingCompleted": true, "hotkey": 5}' > config.json""", False, "reset"),
    ("My words as one text", """printf '{"onboardingCompleted": true, "myWords": "Kubernetes"}' > config.json""", False, None),
    ("the word null", "printf null > config.json", False, None),
    ("bytes that are no text", "head -c 3000 /dev/urandom > config.json", False, None),
    ("a folder in its place", "mkdir config.json; echo kept > config.json/inside", False, "reset"),
    ("a link to a settings file kept elsewhere", f"printf '%s' '{GOOD}' > ~/voco-dotfile.json; ln -s ~/voco-dotfile.json config.json", False, None),
    ("a link to nothing", "ln -s /home/tester/nowhere/config.json config.json", False, None),
    ("a named pipe in its place", "mkfifo config.json", False, None),
    ("the settings folder itself a link to a folder kept elsewhere", f"cd ..; rm -rf voco ~/dotfiles-voco; mkdir -m 700 ~/dotfiles-voco; printf '%s' '{GOOD}' > ~/dotfiles-voco/config.json; ln -s ~/dotfiles-voco voco", False, "reset-refused"),
    ("a file that belongs to root and is readable", f"printf '%s' '{GOOD}' > config.json; chown root:root config.json; chmod 644 config.json", True, None),
    ("a file that belongs to root and is unreadable", f"printf '%s' '{GOOD}' > config.json; chown root:root config.json; chmod 600 config.json", True, "reset"),
]


def state(path=f"{C}/config.json"):
    """What stands at the path: its kind, mode, owner, size, target, and a digest of a plain file's bytes."""
    return L.me(f"p={path}; stat -c '%F %a %U %s' $p 2>&1; readlink $p; if [ -f $p ] && [ ! -L $p ] && [ -r $p ]; then sha256sum < $p | cut -c1-16; fi; [ -d $p ] && ls $p")[1].replace("\n", " | ")
def unchanged(before, after):
    """The same thing with the same bytes. VOCO closes a file others could read (AGENTS.md: it fixes the permissions), so
    a plain file's mode may only have become 600."""
    bare = lambda s: re.sub(r"^(regular[a-z ]* file) \d+", r"\1", s)
    return before == after or (bare(before) == bare(after) and re.match(r"regular[a-z ]* file 600 ", after) is not None)
def folder(): return L.me(f"ls -la --time-style=+ {C} 2>&1 | tail -n +2")[1]
def panel(): return any("settings need attention" in (r["text"] + r["name"]).lower() for r in S.rows())


def unreadable(label, prep, root, then):
    S.stop_voco(); L.me(f"rm -rf {C} ~/.config/voice ~/voco-dotfile.json; mkdir -p {C}; chmod 700 {C}")
    (L.sh if root else L.me)(f"cd /home/tester/.config/voco && {{ {prep}; }}")
    before, t0 = state() if "folder itself" not in label else state("~/.config/voco") + " | " + state("~/dotfiles-voco/config.json"), L.now()
    S.notices_start(); S.start_voco(wait=False); time.sleep(7)
    pid, after = L.voco_pid(), state() if "folder itself" not in label else state("~/.config/voco") + " | " + state("~/dotfiles-voco/config.json")
    L.log("the person is told:", S.notices()[:500])
    L.check(f"{label}: VOCO starts and leaves it exactly as it was", bool(pid) and unchanged(before, after), f"before: {before}\nafter: {after}\n{folder()}")
    S.present(); shown = bool(S.shows("settings need attention", 20)); got = S.dump(label)
    L.check(f"{label}: Settings shows the recovery panel", shown, S.said(got)[:700])
    if not shown: L.q.shot("files-" + label[:24])
    L.toggle(); time.sleep(2.5); rec = L.recording()
    if rec: L.toggle(); time.sleep(3)
    L.check(f"{label}: the shortcut opens no microphone while the settings are unreadable", not rec, S.journal(t0, "settings|config|paused")[-500:])
    if then == "open":
        ok = S.press("Open config directory", "push button", 0, 6); time.sleep(5)
        fm = L.me("pgrep -a nautilus; pgrep -a nemo; pgrep -a thunar; pgrep -a dolphin")[1]
        L.check(f"{label}: Open config directory opens the folder in the file manager", ok and bool(fm.strip()), fm[:300] + " | " + state())
        L.q.shot("files-open-directory"); L.me("pkill -x nautilus; pkill -x nemo; pkill -x thunar; pkill -x dolphin; true"); time.sleep(1)
    if then == "retry":
        # The person repairs the file in an editor, then presses Retry.
        S.write_config(GOOD); ok = S.press("Retry loading settings", "push button", 0, 6); went = S.gone("settings need attention", 12)
        L.check(f"{label}: Retry loading settings takes the repaired file", ok and went and state() != before, S.said()[:300])
        by_itself = S.silence(6); L.q.shot("files-after-retry")
        L.check(f"{label}: after Retry nothing records until the person presses the shortcut again", by_itself is None, f"the microphone opened by itself {by_itself} s after Retry; the last press was the refused one before it\n" + S.trace(12))
        S.rest(); time.sleep(1); L.toggle(); time.sleep(2.5); rec = L.recording(); S.rest()
        L.check(f"{label}: after Retry the shortcut opens the microphone again", rec, L.voco_log(8)[-500:])
    if then == "reset-refused":
        ok = S.press("Reset to defaults", "push button", 0, 6) and S.shows("Confirm reset", 6) and S.press("Confirm reset", "push button", 0, 6); time.sleep(3); got = S.dump(label + ", after Reset")
        L.note(f"{label}: what Reset does", f"pressed={bool(ok)}; panel still shown={panel()}; says {S.alerts(got)} | {S.said(got)[:400]} | {L.me('ls -la ~/.config/ | grep voco; ls -la ~/dotfiles-voco')[1][-400:]}")
        L.q.shot("files-linked-folder")
    if then == "reset":
        ok = S.press("Reset to defaults", "push button", 0, 6) and S.shows("Confirm reset", 6) and S.press("Confirm reset", "push button", 0, 6)
        went = S.gone("settings need attention", 15); time.sleep(1); ls, c = folder(), S.read_config()
        kept = L.me(f"for f in {C}/config.recovery-backup-*; do stat -c '%F %a %U %s' $f; [ -f $f ] && [ -r $f ] && sha256sum < $f | cut -c1-16; [ -d $f ] && ls $f; done 2>&1")[1].replace("\n", " | ")
        same = all(part in kept for part in before.split(" | ")[1:] if part) and "config.recovery-backup-" in ls
        L.check(f"{label}: Reset keeps the old file as a backup and writes defaults", bool(ok and went and same and c is not None and not c.get("onboardingCompleted")), f"pressed={bool(ok)} panel gone={went}\nwas: {before}\nbackup: {kept}\nconfig: {json.dumps(c)[:300]}\n{ls}")
        L.check(f"{label}: after Reset the settings are owner-only", not S.loose(S.modes(C)), S.modes(C))
        time.sleep(3); up = S.shows("Which English do you write", 4); L.q.shot("files-reset-" + label[:16])
        L.check(f"{label}: after Reset setup is on the screen and stays there", bool(up), f"told: {S.notices()[-300:]}\n" + S.trace(12))
    L.me("[ -L ~/.config/voco ] && rm -f ~/.config/voco; rm -rf ~/dotfiles-voco")
    (L.sh if root else L.me)("rm -rf /home/tester/.config/voco/config.json /home/tester/.config/voco/config.recovery-backup-*")


def loads(label, prep, expect=None, panel_ok=False, dictate=False):
    """A file VOCO is expected to read. prep: shell in the settings folder. expect(config) names what is wrong, or None."""
    S.stop_voco(); L.me(f"rm -rf {C} ~/.config/voice; mkdir -p {C}; chmod 700 {C}")
    L.me(f"cd {C} && {{ {prep}; }}", timeout=120)
    before, t0, t = state(), L.now(), time.monotonic()
    S.notices_start(); pid = S.start_voco(wait=False); worker = L.wait("the speech worker", L.worker_ready, 25 if panel_ok else 90); took = time.monotonic() - t; time.sleep(2)
    c, after = S.read_config(), state()
    bad = S.journal(t0, "could not load|need attention|was reset|Invalid") + "\nnotifications: " + S.notices()
    wrong = "it is no longer JSON" if c is None else expect(c) if expect else None
    ok = bool(pid and worker) and not wrong and "could not load" not in bad
    L.check(f"{label}: VOCO reads it", ok if ok or not panel_ok else None, f"worker ready={bool(worker)} after {took:.0f} s; {wrong or 'as expected'}\nbefore: {before}\nafter: {after}\n{json.dumps(c)[:400]}\njournal: {bad[-600:]}")
    L.check(f"{label}: the settings folder is owner-only afterwards", not S.loose(S.modes(C)), S.modes(C))
    if dictate and L.open_terminal():
        S.dictate(L.SHORT, f"{label}: dictation works"); L.close_terminal()
    return c, bad


def run(P):
    only = P.get("only")
    for label, prep, root, then in UNREADABLE:
        if only and label not in only: continue
        unreadable(label, prep, root, then)

    if not only or "loads" in only:
        def old(c):
            left = [k for k in RETIRED + ("futureKey",) if k in c]
            if left: return f"still holds {left}"
            if c.get("englishSpelling") != "american" or c.get("updateChannel") != "beta" or c.get("hotkey") != "Super+X": return "a setting it knows was changed"
            if c.get("installChannel") != "github-release": return f"installChannel is {c.get('installChannel')!r}"
        loads("settings of an old release, with keys VOCO retired and one it never knew", f"printf '%s' '{json.dumps(OLD)}' > config.json", old, dictate=True)
        loads("Windows line ends and a final newline", r"""printf '{\r\n  "onboardingCompleted": true,\r\n  "englishSpelling": "american"\r\n}\r\n\r\n' > config.json""", lambda c: None if c.get("englishSpelling") == "american" else "spelling lost")
        loads("a byte order mark before the JSON", r"""printf '\357\273\277{"onboardingCompleted": true, "englishSpelling": "american"}' > config.json""", lambda c: None if c.get("englishSpelling") == "american" else "spelling lost", panel_ok=True)
        loads("the same key twice", """printf '{"onboardingCompleted": true, "englishSpelling": "american", "englishSpelling": "british"}' > config.json""", None, panel_ok=True)
        loads("an update channel VOCO never had", """printf '{"onboardingCompleted": true, "updateChannel": "nightly"}' > config.json""", None, panel_ok=True)
        loads("10 MB, most of it under a key VOCO doesn't know", """python3 -c 'import json; json.dump({"onboardingCompleted": True, "englishSpelling": "american", "notes": ["x" * 100] * 100000}, open("config.json", "w"))'; ls -l config.json""",
              lambda c: None if c.get("englishSpelling") == "american" and "notes" not in c else "the known setting was lost or the unknown key kept", dictate=True)
        loads("a read-only file (0400)", f"printf '%s' '{GOOD}' > config.json; chmod 400 config.json")
        loads("a file with no permissions at all (0000)", f"printf '%s' '{GOOD}' > config.json; chmod 000 config.json", panel_ok=True)
        loads("a file anyone may write, in a folder anyone may enter (0666 in 0777)", f"printf '%s' '{GOOD}' > config.json; chmod 666 config.json; chmod 777 .")
        c, said = loads("a shortcut that is no shortcut", """printf '{"onboardingCompleted": true, "hotkey": "Banana"}' > config.json""", lambda c: None if c.get("hotkey") == "Super+X" else f"hotkey is {c.get('hotkey')!r}", dictate=True)
        L.check("a shortcut that is no shortcut: what VOCO says about it names no other project", "tauri-apps" not in said and "github.com" not in said, said[-500:])
        # The folder of the release before VOCO was called VOCO.
        S.stop_voco(); L.me(f"rm -rf {C} ~/.config/voice; mkdir -p ~/.config/voice; cat > ~/.config/voice/config.json", stdin=json.dumps(OLD))
        t0 = L.now(); pid = S.start_voco(); time.sleep(2); c = S.read_config()
        L.check("settings in the earlier ~/.config/voice folder are taken over", bool(pid) and c is not None and c.get("englishSpelling") == "american" and c.get("updateChannel") == "beta" and not [k for k in RETIRED if k in c],
                f"{json.dumps(c)[:400]}\n{S.modes(C + ' ~/.config/voice')}\n{S.journal(t0, 'voice|migrat|legacy')[-300:]}")
        L.check("settings taken over from ~/.config/voice are owner-only", not S.loose(S.modes(C)), S.modes(C))
    L.me("rm -rf ~/.config/voice ~/voco-dotfile.json"); S.restore()
