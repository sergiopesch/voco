"""Fcitx 5 with a real engine in use (Pinyin, Mozc or Anthy, Hangul): installed and set up the way its own guide says
for this desktop (KWin's input method on Plasma Wayland; the IM-module variables elsewhere), each engine first proved
to be the one typing. Dictation must start and stop, and every word must arrive, also with a composition left open,
and the engine must still be composing afterwards."""
import re, time, traceback
import vmlib as L
import scenarios.layouts_lib as K

AFTER = True
PACKAGES = {"fedora": "fcitx5 fcitx5-gtk fcitx5-qt fcitx5-chinese-addons fcitx5-anthy fcitx5-hangul fcitx5-mozc fcitx5-autostart",
            "ubuntu": "fcitx5 fcitx5-frontend-gtk3 fcitx5-frontend-gtk4 fcitx5-frontend-qt5 fcitx5-frontend-qt6 fcitx5-chinese-addons fcitx5-anthy fcitx5-hangul fcitx5-mozc",
            "debian": "fcitx5 fcitx5-frontend-gtk3 fcitx5-frontend-gtk4 fcitx5-frontend-qt5 fcitx5-frontend-qt6 fcitx5-chinese-addons fcitx5-anthy fcitx5-hangul fcitx5-mozc"}
ENGINES = [("Pinyin (Chinese)", "pinyin", "你好"), ("Mozc (Japanese)", "mozc", None), ("Anthy (Japanese)", "anthy", None), ("Hangul (Korean)", "hangul", None)]
KWIN = L.DE == "kde" and L.SESSION == "wayland"
IM_ENV = "" if KWIN else "-E GTK_IM_MODULE=fcitx -E QT_IM_MODULE=fcitx -E XMODIFIERS=@im=fcitx"
PROFILE = """[Groups/0]
Name=Default
Default Layout=us
DefaultIM=keyboard-us

[Groups/0/Items/0]
Name=keyboard-us
Layout=

{items}
[GroupOrder]
0=Default
"""


def install():
    pm = "dnf -y install" if L.FAMILY == "fedora" else "DEBIAN_FRONTEND=noninteractive apt-get install -y"
    for p in PACKAGES[L.FAMILY].split():
        rc, out = L.sh(f"{pm} {p} 2>&1 | tail -2", timeout=600); L.log("install", p, "->", rc, out[-160:].replace("\n", " | "))
    have = [e for _, e, _ in ENGINES if L.sh(f"ls /usr/share/fcitx5/inputmethod/{e}.conf /usr/share/fcitx5/addon/{e}.conf 2>/dev/null | head -1")[1].strip()]
    items = "".join(f"[Groups/0/Items/{n + 1}]\nName={e}\nLayout=\n\n" for n, e in enumerate(have))
    L.me("mkdir -p ~/.config/fcitx5 && cat > ~/.config/fcitx5/profile", stdin=PROFILE.format(items=items))
    if KWIN:   # System Settings, Virtual Keyboard: Fcitx 5; KWin then starts it and passes it every key
        L.me("kwriteconfig6 --file kwinrc --group Wayland --key InputMethod /usr/share/applications/org.fcitx.Fcitx5.desktop; grep -A3 Wayland ~/.config/kwinrc", quiet=False)
        L.restart(); L.ready(90); time.sleep(8)
    else:
        L.app("fcitx5", "lab-fcitx"); time.sleep(6)
    rc, out = L.me("pgrep -a fcitx5; fcitx5-remote; fcitx5-remote -n")
    L.log("Fcitx 5:", out.replace("\n", " | ")[-300:]); return have, "fcitx5" in out


def use(engine):
    L.me(f"fcitx5-remote -s {engine}; sleep 1"); return L.me("fcitx5-remote -n")[1].strip()


def open_terminal():
    """The desktop's terminal, with the variables Fcitx's guide gives where the compositor doesn't carry the input method."""
    if KWIN: return L.open_terminal()
    L.me("rm -f /tmp/lab-term.jsonl"); t, run = L.terminal_command("python3 /home/tester/guest/term.py")
    L.app(run, "lab-term", IM_ENV); L.wait("terminal", lambda: L.me("pgrep -f guest/term.py")[0] == 0, 30); time.sleep(3); K.refocus()
    L.focused(L.terminal_text, t); return t


def one(label, engine, expect, P):
    use("keyboard-us")
    if not open_terminal(): return
    now = use(engine); K.refocus(); typed = K.typed("n i h a o spc", wait=1.5)
    composing = typed != "nihao " and now == engine
    L.check(f"Fcitx 5, {label}: the engine is the one typing", True if composing and (not expect or expect in typed) else None,
            f"Fcitx reports {now!r}; the keys N I H A O Space typed {typed!r} (a US keyboard alone types 'nihao ')")
    K.press("ret"); time.sleep(.4)
    t = K.tally(); r = K.dictation(L.terminal_text, K.APOS); bad = K.problems(r["got"], K.APOS)
    L.check(f"Fcitx 5, {label}: the shortcut starts and stops dictation", (r["start"] == "the shortcut" and r["stop"] == "the shortcut") if L.OWN_KEY else None, f"started by {r['start']}, stopped by {r['stop']}")
    L.check(f"Fcitx 5, {label}: the words arrive as recognised", not bad, f"{'; '.join(bad) or 'exact'} | pastes {K.since(t)} | {r['got']!r}")
    if bad: K.explain(); L.q.shot(f"fcitx-{engine}")
    if P.get("long", True):
        t = K.tally(); r = K.dictation(L.terminal_text, L.LONG); bad = K.problems(r["got"], L.LONG)
        L.check(f"Fcitx 5, {label}: a minute of dictation arrives as recognised", not bad, f"{'; '.join(bad) or 'exact'} | pastes {K.since(t)} | {r['got'][:300]!r}")
        if bad: K.explain(); L.q.shot(f"fcitx-{engine}-long")
    K.press("n i"); time.sleep(.5); t = K.tally(); r = K.dictation(L.terminal_text, K.MID)
    got = re.sub(r"^(ni|n i|に|니)\s?", "", r["got"]); bad = [b for b in K.problems(got, K.MID) if not b.startswith("characters no recogniser")]
    K.press("esc"); time.sleep(.3)
    L.check(f"Fcitx 5, {label}: with a composition open, the words arrive whole", not bad, f"{'; '.join(bad) or 'exact'} | pastes {K.since(t)} | {r['got']!r}")
    if bad: K.explain(); L.q.shot(f"fcitx-{engine}-open")
    again = K.typed("n i h a o spc", wait=1.5); K.press("ret")
    L.check(f"Fcitx 5, {label}: the engine still composes after dictating", True if again == typed else None, f"N I H A O Space typed {typed!r} before and {again!r} after")
    L.close_terminal()


def run(P):
    try:
        have, up = install()
        L.check("Fcitx 5 runs in this session", True if up else None, f"engines installed: {have}")
        if not up: L.q.shot("fcitx-not-running"); return
        for label, engine, expect in ENGINES:
            if P.get("only") and engine not in P["only"]: continue
            if engine not in have: L.note(f"Fcitx 5, {label}: not installed here, so not tried"); continue
            try: one(label, engine, expect, P)
            except Exception as e: traceback.print_exc(); L.check(f"Fcitx 5, {label}: ran to its end", False, repr(e)); L.q.shot("fcitx-exception")
            L.close_targets()
    finally:
        L.close_targets(); L.me("fcitx5-remote -s keyboard-us; true")
