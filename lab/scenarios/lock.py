"""The lock screen: locking in the middle of a dictation stops it and closes the microphone, the shortcut does
nothing while locked, nothing is typed into the lock screen or after it, and dictation works again once unlocked."""
import time
import vmlib as L


def run(P):
    if not L.open_terminal(): return
    L.toggle(); time.sleep(.8); speech = L.play(L.clip(L.LONGER[0])); time.sleep(5)
    ok = L.lock(); time.sleep(1.5); live = L.recording(); at_lock = L.terminal_text(); speech.wait()
    L.check("locking stops the dictation and its microphone", ok and not live, f"locked={ok} still recording={live}")
    if not ok: L.q.shot("not-locked")
    L.toggle(); time.sleep(1.5); L.check("the shortcut does nothing while locked", not L.recording(), "")
    ok = L.unlock()
    if not ok: L.q.shot("still-locked")
    L.check("unlock", ok); L.check("nothing typed after the lock", L.terminal_text() == at_lock, repr(L.terminal_text()[len(at_lock):]))
    L.q.click(640, 420); got, ref, live = L.dictate(L.terminal_text, L.SHORT); L.check("dictation works after unlocking", L.good(ref, got), repr(got)); L.close_terminal()
