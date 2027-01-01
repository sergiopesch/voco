"""KDE Plasma on Wayland: its compositor and its panel die under VOCO. KWin comes back by itself and brings Qt programs back
with it, while a GTK program loses its display; the panel holds VOCO's tray icon and shows its notifications. What must
hold: no open microphone, worker or keyboard stays behind, the words are in Review, VOCO starts again and says so, and it
dictates on the desktop that came back."""
import time
import vmlib as L
import scenarios.chaos_common as C

AFTER = False
REF = L.reference(L.LONGER)


def compositor(when):
    name = f"KWin killed {'in mid-sentence' if when == 'hearing' else 'at rest'}"; before, ids, n, pid = L.terminal_text(), C.ids(), C.mark(), C.main(); typed = ""
    if when == "hearing":
        if C.begin(12) is None: return L.check(f"{name}: the dictation started", False, L.voco_log(12))
        L.play(L.clip(L.LONGER[0])); time.sleep(6.5); typed = L.terminal_text()[len(before):]
    old = C.others("kwin"); [C.sig(p, "KILL") for p in old]; time.sleep(3); shut = C.closed(6)
    again = L.wait("KWin to come back", lambda: [p for p in C.others("kwin") if p not in old], 40, 1); time.sleep(12); alive = C.main(); L.q.shot(f"kwin-back-{when}")
    left = C.left_behind(0); L.note(f"{name}: what became of VOCO", f"KWin back={again}; VOCO runs on={alive == pid} (now {alive}); told={C.since(n)}; it said: {L.voco_log(6)[-500:]}")
    if not again: L.check(f"{name}: the desktop comes back", None, "it did not, so the computer is restarted"); L.restart(); L.ready(90); time.sleep(8); C.setup()
    if when == "hearing": L.check(f"{name}: the microphone closes", shut, str(left))
    L.check(f"{name}: a VOCO that ended leaves nothing behind", alive is not None or C.clean(left), str(left))
    L.close_terminal(); L.open_terminal()
    if not C.main(): C.start(); L.wait("word of the kept dictation", lambda: C.saved(n), 10, 1)
    if when == "hearing":
        kept = C.kept_since(ids); L.check(f"{name}: the words are in Review, or VOCO went on and typed them", C.covers(kept, typed, REF) or (alive == pid and bool(C.since(n))), f"typed={typed!r}; Review={kept!r}; told={C.since(n)}")
    got, opened, shut = C.dictate(L.SHORT, 15)
    L.check(f"{name}: dictation works on the desktop that came back", opened is not None and L.good(L.reference(L.SHORT), got), f"microphone after {opened}s got={got!r}; told={C.since(n)}; keyboards={C.probe('vkbd')}")
    if opened is None or not got: L.q.shot(f"kwin-{when}-after"); L.log(L.voco_log(25))


def panel():
    """The panel dies and comes back: VOCO runs on, its tray icon returns and its notifications are shown again."""
    name = "Plasma's panel killed at rest"; icons = lambda: L.me("busctl --user get-property org.kde.StatusNotifierWatcher /StatusNotifierWatcher org.kde.StatusNotifierWatcher RegisteredStatusNotifierItems 2>&1")[1]
    before = icons(); pid = C.main(); old = C.others("plasmashell"); [C.sig(p, "KILL") for p in old]
    again = L.wait("the panel to come back", lambda: [p for p in C.others("plasmashell") if p not in old], 40, 1); time.sleep(10); L.q.shot("panel-back"); C.target(); got, opened, shut = C.dictate(L.SHORT, 15)
    L.check(f"{name}: VOCO runs on and dictates", C.main() == pid and opened is not None and L.good(L.reference(L.SHORT), got), f"panel back={again} microphone after {opened}s got={got!r}")
    L.note(f"{name}: tray icons registered before and after", f"{before} | {icons()}")
    w, n = C.one("web"), C.mark()   # a crash of the window in mid-sentence must still be told
    if C.begin(10) is not None: L.play(L.clip(L.SHORT[0])).wait(); C.sig(w, "KILL"); ok = L.wait("the notice", lambda: C.said(n, "interrupted"), 10, 1); L.q.shot("panel-back-notice"); L.check(f"{name}: VOCO's notices still go out", bool(ok), str(C.since(n)))


def run(P):
    if L.DE != "kde" or L.SESSION != "wayland": return L.note("chaos_compositor", "only for KDE Plasma on Wayland, whose compositor starts again by itself")
    since = L.now(); C.setup()
    if not L.open_terminal(): return
    C.step("the panel dies", panel); C.step("KWin dies in mid-sentence", compositor, "hearing"); C.step("KWin dies at rest", compositor, "rest")
    C.finish("chaos_compositor", since)
