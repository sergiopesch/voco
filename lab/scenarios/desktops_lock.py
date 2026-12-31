"""The lock screen on the desktops whose screensaver tells logind nothing, Xfce, MATE and Cinnamon: locked with the
desktop's own shortcut in the middle of a dictation. The dictation and its microphone must stop, the shortcut must do
nothing while locked, nothing may be typed after the lock, and dictation must work again once unlocked. What the docs
say of each is measured too: whether the lock screen empties the clipboard, and what reached the password field.
On the other desktops this is the lab's own lock scenario."""
import time
import vmlib as L
from scenarios import lock as lab_lock

SAVER = {"xfce": "xfce4-screensaver", "mate": "mate-screensaver", "cinnamon": "cinnamon-screensaver", "cinnamon-wayland": "cinnamon-screensaver"}.get(L.DE)


def active():
    out = L.me(f"{SAVER}-command -q 2>&1")[1].lower()
    return "is active" in out
def lock():
    """Ctrl+Alt+L, the lock shortcut of all three; the screensaver's own command where the desktop has none bound."""
    L.q.chord("ctrl+alt+l")
    if L.wait("the lock", active, 6, .3): return "Ctrl+Alt+L"
    L.me(f"{SAVER}-command --lock 2>&1 || {SAVER}-command -l 2>&1", quiet=False)
    return "the screensaver's lock command" if L.wait("the lock", active, 8, .3) else None
def unlock():
    for attempt in range(3):
        L.q.chord("shift"); time.sleep(2.5); L.q.type("tester"); time.sleep(.3); L.q.chord("ret")
        if L.wait("unlock", lambda: not active(), 10, .5): time.sleep(2); return True
        L.q.shot(f"still-locked-{attempt}"); L.q.chord("esc"); time.sleep(4)
    # The lab must go on: end the lock without the password, and say so.
    L.me(f"loginctl unlock-session; sleep 2; {SAVER}-command -q; pkill -f {SAVER}; sleep 1; systemd-run --user --collect -q {SAVER} 2>/dev/null; true", quiet=False); time.sleep(3)
    return False


def run(P):
    if not SAVER: return lab_lock.run(P)
    L.note("the screensaver", L.me(f"pgrep -a -f {SAVER} | head -3; {SAVER}-command -q 2>&1; pgrep -a light-locker; pgrep -a xscreensaver")[1])
    if not L.open_terminal(): return
    L.me("printf 'copied before the lock' | xclip -selection clipboard -i >/dev/null 2>&1 &")
    L.toggle(); time.sleep(.8); speech = L.play(L.clip(L.LONGER[0])); time.sleep(5); before = L.terminal_text()
    how = lock(); time.sleep(1.5); live = L.recording(); at_lock = L.terminal_text(); L.q.shot("locked"); speech.wait()
    L.check("locking stops the dictation and its microphone", bool(how) and not live, f"locked by {how}; still recording={live}; typed before the lock: {len(before)} characters, at it: {len(at_lock)}")
    if not how: L.q.shot("not-locked")
    L.toggle(); time.sleep(1.5); L.check("the shortcut does nothing while locked", not L.recording(), "")
    if L.recording(): L.toggle(); time.sleep(2)
    ok = unlock(); L.check("unlock with the password", ok)
    after = L.terminal_text(); clip = L.me("timeout 3 xclip -selection clipboard -o 2>&1 | head -c 300")[1]
    L.check("nothing typed after the lock", after == at_lock, repr(after[len(at_lock):]))
    L.note("the clipboard after unlocking (the docs: the lock screen empties it on Xfce and Cinnamon)", repr(clip))
    L.q.click(640, 420); time.sleep(.5); got, ref, live = L.dictate(L.terminal_text, L.SHORT)
    L.check("dictation works after unlocking", live and L.good(ref, got), f"live={live} {got!r}"); L.close_terminal()
