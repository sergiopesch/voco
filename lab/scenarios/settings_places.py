"""Where VOCO keeps its files and who may read them. Started under umask 000, on a first run, over files someone left
open to everyone, and after every kind of write (a setting, My words, the start-at-login entry, the update check,
a dictation), the settings and state folders must be the owner's alone. Then VOCO with its folders somewhere else:
XDG_CONFIG_HOME, XDG_STATE_HOME and XDG_DATA_HOME in paths with spaces and non-ASCII letters, missing, unwritable,
relative or empty, and a HOME with spaces and non-ASCII letters. Dictation must work wherever the files can live."""
import json, shlex, time
import vmlib as L
import scenarios.settings_common as S

C, STATE = S.C, S.STATE
GOOD = json.dumps(S.PLAIN)
AUTO = "~/.config/autostart"


def listing(where=f"{C} {STATE} {AUTO}"): return S.modes(where)
def owner_only(label, where=f"{C} {STATE}"):
    ls = listing(where); bad = S.loose(ls)
    return L.check(label, not bad and "config.json" in ls, ("open to others:\n" + "\n".join(bad) + "\n\nall:\n" if bad else "") + ls[:2500])


def umask_zero():
    # 1. A first run with nothing there.
    S.stop_voco(); S.bash(f"rm -rf {C} {STATE} ~/.config/voice ~/.config/autostart.lab; mv {AUTO} ~/.config/autostart.lab 2>/dev/null; touch /tmp/lab-stamp; sleep 1.1")
    S.start_voco(umask="0000", wait=False); time.sleep(9)
    L.me("grep -i umask /proc/$(pgrep -x voco | head -1)/status", quiet=False)
    owner_only("umask 000, first run: the settings and state VOCO creates are the owner's alone")
    # 2. Files someone left open to everyone.
    S.stop_voco(); S.bash(f"mkdir -p {C} {STATE}; cd {C}; rm -rf {STATE}/performance; printf '%s' '{GOOD}' > config.json; touch config.json.last update-cache.json; chmod 666 config.json config.json.last update-cache.json; chmod 777 .; chmod -R a+rwX {STATE}")
    before = listing()
    S.start_voco(umask="0000"); time.sleep(3)
    owner_only("umask 000, files left open to everyone: a start closes the settings and state again")
    L.log("they were:\n" + before[:1200])
    # 3. Every kind of write.
    if S.open_settings():
        S.press("American English", "radio button"); time.sleep(1)
        sw = [r for r in S.rows() if r["name"].startswith("Start VOCO when you sign in") and r["role"] not in ("label", "static", "paragraph", "section")]
        if sw: S.press(sw[0]["name"], sw[0]["role"]); time.sleep(1.2); S.press(sw[0]["name"], sw[0]["role"]); time.sleep(1.2)
        S.section("My words"); S.fill("Word or name*", "Kubernetes"); S.press("Add", "push button", 0, 3); time.sleep(1)
        S.section("Updates"); S.press("Check for updates", "push button", 0, 5); time.sleep(8)
        S.hide(); time.sleep(1)
    c = S.read_config() or {}
    L.log("after the writes:", json.dumps(c)[:300])
    if L.open_terminal(): S.dictate(L.SHORT, "umask 000: dictation works"); L.close_terminal()
    owner_only("umask 000, after a setting, My words, the login switch, an update check and a dictation: still the owner's alone")
    auto = listing(AUTO); entry = [l for l in auto.splitlines() if l.endswith("voco-login.desktop")]
    folder = [l for l in auto.splitlines() if l.endswith("/autostart")]
    L.check("umask 000: the start-at-login entry VOCO writes can be changed by nobody else", bool(entry) and not (int(entry[0].split()[0], 8) & 0o022), auto)
    # docs/security: the desktop's shared startup folder is the one whose permissions VOCO leaves alone.
    L.note("umask 000: the autostart folder, which VOCO made because none was there", auto)
    others = L.me("find ~ -xdev -newer /tmp/lab-stamp -perm /022 ! -type l 2>/dev/null | sed \"s|$HOME|~|\" | grep -v -e '/lab-' -e '^~/guest' | head -40")[1]
    L.note("umask 000: everything under the home folder that VOCO's run left writable by others", others or "nothing")
    S.stop_voco(); S.bash(f"rm -rf {AUTO}; mv ~/.config/autostart.lab {AUTO} 2>/dev/null; true")


def place(label, env, prep="", seed=None, dictation=True, expect_files=None, root_prep=""):
    """VOCO started with this environment. seed: the folder (in the computer) that gets finished-setup settings."""
    S.stop_voco()
    if root_prep: S.bash(root_prep, root=True)
    if prep: S.bash(prep)
    if seed: S.bash(f"mkdir -p {shlex.quote(seed)}; chmod 700 {shlex.quote(seed)}; printf '%s' '{GOOD}' > {shlex.quote(seed)}/config.json; chmod 600 {shlex.quote(seed)}/config.json")
    L.me("touch /tmp/lab-stamp; sleep 1.1"); t0 = L.now(); S.notices_start()
    S.start_voco(env=env, wait=False); worker = L.wait("the speech worker", L.worker_ready, 40); time.sleep(3)
    pid = L.voco_pid()
    L.check(f"{label}: VOCO starts", bool(pid), L.voco_log(12)[-600:])
    got = ""
    if dictation and L.open_terminal():
        got = S.dictate(L.SHORT, f"{label}: dictation works"); L.close_terminal()
    new = L.me("find ~ /opt/lab-ro -xdev -newer /tmp/lab-stamp -type f 2>/dev/null | grep -i -e voco -e autostart | grep -v -e '/lab-' -e '/\\.cache/' | sed \"s|$HOME|~|\" | sort | head -30")[1]
    L.log(f"{label}: files written since the start:\n{new}\nVOCO says: {S.journal(t0, 'config|settings|state|permission|denied|could not|cannot|No such')[-500:]}\ntold: {S.notices()[:300]}")
    if expect_files is not None:
        L.check(f"{label}: its files are where the environment says", all(e in new for e in expect_files[0]) and not any(e in new for e in expect_files[1]), f"wanted {expect_files[0]}, not {expect_files[1]}\n{new}")
    return pid, new, got


def places():
    cfg, st, data = "/home/tester/My Settings/\u043a\u043e\u043d\u0444\u0438\u0433 \u00f1", "/home/tester/My State/\u00e9tat \u72b6\u614b", "/home/tester/My Data/donn\u00e9es"
    env = {"XDG_CONFIG_HOME": cfg, "XDG_STATE_HOME": st, "XDG_DATA_HOME": data}
    clean = "rm -rf ~/'My Settings' ~/'My State' ~/'My Data' ~/.config/voco ~/.local/state/voco"
    # Missing folders, first run: VOCO must make them, there and nowhere else.
    pid, new, _ = place("XDG folders with spaces and non-ASCII letters, not there yet", env, clean, dictation=False,
                        expect_files=(["~/My Settings/", "/voco/config.json"], ["~/.config/voco/"]))
    ls = S.modes(shlex.quote(cfg) + " " + shlex.quote(st))
    L.check("XDG folders with spaces and non-ASCII letters: what VOCO creates there is the owner's alone", "config.json" in ls and not [l for l in S.loose(ls) if "/voco" in l], ls[:1500])
    # The same with setup finished: a dictation, and the state it writes.
    pid, new, _ = place("XDG folders with spaces and non-ASCII letters, setup finished", env, clean, seed=cfg + "/voco",
                        expect_files=(["~/My State/"], ["~/.config/voco/", "~/.local/state/voco/"]))
    L.check("XDG folders elsewhere: the start-at-login entry is in that XDG_CONFIG_HOME", L.me(f"test -s {shlex.quote(cfg)}/autostart/voco-login.desktop")[0] == 0, L.me(f"ls -la {shlex.quote(cfg)}/autostart ~/.config/autostart 2>&1")[1][-500:])
    if S.open_settings("My words"):
        S.fill("Word or name*", "Kubernetes"); S.press("Add", "push button", 0, 3); time.sleep(1.2); S.hide()
        saved = L.me(f"cat {shlex.quote(cfg)}/voco/config.json")[1]
        L.check("XDG folders elsewhere: a change in Settings is saved in that XDG_CONFIG_HOME", "Kubernetes" in saved, saved[:300])
    S.stop_voco(); S.bash(clean)

    # HOME itself with spaces and non-ASCII letters.
    home = "/home/tester/\u00c5sa \u03a9 home \u00fc"
    place("HOME with spaces and non-ASCII letters", {"HOME": home}, f"rm -rf {shlex.quote(home)}; mkdir -p {shlex.quote(home)}; chmod 700 {shlex.quote(home)}", seed=home + "/.config/voco",
          expect_files=(["home \u00fc/.local/state/voco/"], ["~/.config/voco/"]))
    S.stop_voco(); S.bash(f"rm -rf {shlex.quote(home)}")

    # Unwritable, relative and empty.
    ro = "mkdir -p /opt/lab-ro; chown root:root /opt/lab-ro; chmod 755 /opt/lab-ro; rm -rf /opt/lab-ro/*"
    pid, new, _ = place("XDG_CONFIG_HOME where the person may not write", {"XDG_CONFIG_HOME": "/opt/lab-ro"}, "rm -rf ~/.config/voco", dictation=False, root_prep=ro)
    S.present(); time.sleep(4); got = S.dump("XDG_CONFIG_HOME unwritable"); L.q.shot("places-config-unwritable")
    L.toggle(); time.sleep(2.5); rec = L.recording()
    if rec: L.toggle(); time.sleep(3)
    L.check("XDG_CONFIG_HOME unwritable: VOCO says its settings need attention rather than run on settings it cannot keep", any("need attention" in (r["text"] + r["name"]) for r in got) or None, f"microphone at the shortcut={rec}; nothing in ~/.config/voco: {L.me('ls ~/.config/voco 2>&1')[1][:120]}; window: {S.said(got)[:500]}")
    place("XDG_STATE_HOME where the person may not write", {"XDG_STATE_HOME": "/opt/lab-ro"}, f"rm -rf {C} {STATE}", seed="/home/tester/.config/voco", root_prep=ro, expect_files=([], ["/opt/lab-ro/"]))
    place("XDG_DATA_HOME where the person may not write", {"XDG_DATA_HOME": "/opt/lab-ro"}, f"rm -rf {C} {STATE}", seed="/home/tester/.config/voco", root_prep=ro, expect_files=([], ["/opt/lab-ro/"]))
    L.check("XDG_DATA_HOME where the person may not write: VOCO runs, or tells the person why it can't", bool(L.voco_pid()) or "VOCO" in S.notices(), f"running={L.voco_pid()}; told: {S.notices()[-300:]!r}; {L.voco_log(8)[-500:]}")
    place("XDG_CACHE_HOME where the person may not write", {"XDG_CACHE_HOME": "/opt/lab-ro"}, f"rm -rf {C} {STATE}", seed="/home/tester/.config/voco", root_prep=ro, expect_files=([], ["/opt/lab-ro/"]))
    pid, new, _ = place("a relative XDG_CONFIG_HOME and XDG_STATE_HOME, which the XDG rules say to ignore", {"XDG_CONFIG_HOME": "relative/config", "XDG_STATE_HOME": "relative/state"}, f"rm -rf {C} {STATE} ~/relative /relative 2>/dev/null",
                        seed="/home/tester/.config/voco", expect_files=([], ["relative/"]))
    place("an empty XDG_CONFIG_HOME, which the XDG rules say to ignore", {"XDG_CONFIG_HOME": "", "XDG_STATE_HOME": ""}, f"rm -rf {C} {STATE} ~/relative", seed="/home/tester/.config/voco", expect_files=(["~/.local/state/voco/"], []))
    S.stop_voco(); S.bash("rm -rf /opt/lab-ro", root=True); L.me("rm -rf ~/relative")


def run(P):
    only = P.get("only")
    if not only or "umask" in only: umask_zero()
    if not only or "places" in only: places()
    S.restore()
