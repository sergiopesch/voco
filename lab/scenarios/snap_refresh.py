"""A newer VOCO arrives while this one runs: this branch's snap over the installed one. The docs say snapd holds an
update back while VOCO runs, until Quit VOCO (docs/install.md, Snap Store). So: a refresh tried while VOCO idles and
while it dictates must be refused and disturb nothing; after VOCO quits nothing of it may be left running, and the
refresh goes through; the new VOCO keeps the settings, GNOME's permission and the shortcut, with no setup again; and
a refresh forced through in the middle of a dictation must not lose the words or leave the microphone open."""
import time
import vmlib as L
from scenarios import snap_lib as S

FILE = "/root/voco.snap"
INSTALL = f"snap install --dangerous {FILE} 2>&1 | tail -3"


def facts(label):
    out = L.sh("snap list voco | tail -1; readlink /snap/voco/current; readlink /home/tester/snap/voco/current; ls /home/tester/snap/voco/")[1]
    L.log(label, "|", out.replace("\n", " | ")); return out


def run(P):
    if L.sh(f"test -s {FILE}")[0] != 0: return L.check("this branch's snap is in the computer", False, L.sh("ls -l /root")[1])
    S.notes_start(); before_facts = facts("before")
    pid = L.voco_pid(); exe = L.sh(f"readlink /proc/{pid}/exe")[1]
    if not L.open_terminal(): return
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("the installed snap dictates before the refresh", live and L.good(ref, got), repr(got)); S.rest()

    # Refused while VOCO runs, idle and in the middle of a dictation.
    t = S.clock(); rc, out = L.sh(INSTALL + "; exit ${PIPESTATUS[0]}", timeout=600)
    L.check("a refresh while VOCO runs is held back", rc != 0 and "running" in out and facts("after a refused refresh") == before_facts and L.voco_pid() == pid, f"rc={rc} {out[-300:]}")
    before = L.terminal_text(); L.toggle(); time.sleep(.8); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(4)
    rc, out = L.sh(INSTALL + "; exit ${PIPESTATUS[0]}", timeout=600); speech.wait(); time.sleep(.7); L.toggle()
    got = L.settle(L.terminal_text, before)[len(before):]; e = L.wer(L.reference(L.LONGER), got)
    L.check("a refresh tried in the middle of a dictation is held back and disturbs nothing", rc != 0 and live and e <= .34 and L.voco_pid() == pid, f"rc={rc} {out[-200:]} live={live} wer={e:.2f} got={got!r}")
    L.note("what snapd and VOCO told the person meanwhile", S.notes(t)); S.rest()

    # Quit as the person does it, then the refresh.
    if L.voco_pid(): L.quit_voco()
    time.sleep(2.5); left = S.scope()
    L.check("after VOCO quits nothing of it is left running", left.strip() == "", left)
    rc, out = L.sh(INSTALL + "; exit ${PIPESTATUS[0]}", timeout=900); facts("after the refresh")
    L.check("with VOCO quit, the refresh goes through", rc == 0 or "is already installed" in out, f"rc={rc} {out[-300:]}")
    L.sh("snap connections voco; snap connect voco:audio-record; snap connect voco:login-session-observe; snap connections voco | grep -c ' - *-$'", quiet=False)

    # The new VOCO, started as at login: no setup again, the same permission and shortcut.
    t = S.clock(); L.start_voco(); new = L.ready(90); time.sleep(8); cfg = L.config() or {}
    exe2 = L.sh(f"readlink /proc/{new}/exe")[1] if new else ""
    L.check("the refreshed VOCO runs from the new revision", bool(new) and exe2 != exe, f"{exe} -> {exe2}")
    words = L.screen_words()
    L.check("the refreshed VOCO keeps its settings and asks for no setup", cfg.get("onboardingCompleted") is True and "allow typing" not in words.lower() and L.me(f"test -s {L.CONFIG_DIR}/remote-desktop-token")[0] == 0, f"{cfg} | {words[:200]}")
    got, ref, live = L.dictate(L.terminal_text, L.SHORT); asked = S.has_dialog()
    L.check("the refreshed VOCO dictates with the same shortcut and GNOME's permission, with no dialog", live and L.good(ref, got) and not asked, f"live={live} dialog={asked} got={got!r} notifications={S.notes(t)}")
    if asked: L.q.shot("refresh-asks-again"); L.q.chord("esc")
    S.rest(); L.note("GNOME's shortcuts after the refresh", S.shortcuts())

    # VOCO ended without its own goodbye, as a crash ends it: what it leaves running, and whether that holds a refresh.
    if P.get("killed", True):
        L.me("pkill -9 -x voco"); time.sleep(3); left = S.scope()
        rc, out = L.sh(INSTALL + "; exit ${PIPESTATUS[0]}", timeout=900)
        L.note("after VOCO is killed in the middle of nothing", f"left running: {left!r}; a refresh then: rc={rc} {out[-200:]}")
        L.sh("snap connect voco:audio-record; snap connect voco:login-session-observe; true")
        L.start_voco(); L.ready(90); time.sleep(8); got, ref, live = L.dictate(L.terminal_text, L.SHORT); S.rest()
        L.check("after a kill, VOCO started again dictates", live and L.good(ref, got), f"live={live} got={got!r}")
        L.quit_voco(); time.sleep(2.5); left2 = S.scope()
        L.check("after a kill, a new start and a quit leave nothing running", left2.strip() == "", left2)
        if rc != 0:
            rc2, out2 = L.sh(INSTALL + "; exit ${PIPESTATUS[0]}", timeout=900)
            L.check("after a kill, a new start and a quit let the refresh through", rc2 == 0, f"rc={rc2} {out2[-200:]}")
            L.sh("snap connect voco:audio-record; snap connect voco:login-session-observe; true")
        L.start_voco(); L.ready(90); time.sleep(8)

    # Forced through in the middle of a dictation, which snapd does itself once a refresh has waited long enough.
    if P.get("forced", True):
        pid = L.voco_pid(); t = S.clock(); before = L.terminal_text(); L.toggle(); time.sleep(.8); live = L.recording(); speech = L.play(L.clip(L.LONGER[0])); time.sleep(4)
        rc, out = L.sh(f"snap install --dangerous --ignore-running {FILE} 2>&1 | tail -3; exit ${{PIPESTATUS[0]}}", timeout=900); speech.wait(); time.sleep(.7)
        still = L.recording(); alive = L.voco_pid() == pid
        if still: L.toggle()
        got = L.settle(L.terminal_text, before)[len(before):]; time.sleep(1.5); open_ = L.recording(); rest = S.paste_clipboard(); e = L.wer(L.reference(L.LONGER), got); both = L.wer(L.reference(L.LONGER), got + " " + rest)
        facts("after the forced refresh")
        L.note("a refresh forced in the middle of a dictation", f"rc={rc} {out[-200:]} | VOCO alive={alive} recording until Stop={still} typed wer={e:.2f} typed+clipboard wer={both:.2f} typed={got!r} clipboard={rest!r} notifications={S.notes(t)}")
        if rc == 0:
            L.check("forced refresh: the microphone is closed after it", not open_, "")
            L.check("forced refresh: the words of the dictation are typed or copied", min(e, both) <= .34, f"typed wer={e:.2f} with clipboard={both:.2f}")
            L.sh("snap connect voco:audio-record; snap connect voco:login-session-observe; true")
            S.rest(); time.sleep(2)
            got, ref, live = L.dictate(L.terminal_text, L.SHORT)
            L.check("forced refresh: the VOCO that was running still dictates afterwards", live and L.good(ref, got), f"live={live} got={got!r} same process={L.voco_pid() == pid} {L.voco_log(6)}"); S.rest()
            # A setting changed now is written by the old VOCO: does the new revision have it after a restart of VOCO?
            L.me("ls -la ~/snap/voco/ ~/snap/voco/*/.config/voco/ 2>&1 | head -40", quiet=False)
            L.quit_voco(); time.sleep(2); L.start_voco(); L.ready(90); time.sleep(8)
            got, ref, live = L.dictate(L.terminal_text, L.SHORT)
            L.check("forced refresh: VOCO started again dictates, with no dialog", live and L.good(ref, got) and not S.has_dialog(), f"live={live} got={got!r}"); S.rest()
    L.close_terminal()
    if P.get("restart", True):
        L.restart(); pid = L.ready(90); time.sleep(8)
        L.check("after the refresh VOCO starts at login", bool(pid), L.me("ls -la ~/snap/voco/current/.config/autostart/ 2>&1")[1])
