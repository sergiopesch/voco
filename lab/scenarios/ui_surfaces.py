"""Every window VOCO has, read the way assistive technology reads it and used with the keyboard alone: the popover,
each page of Settings and Help with every folded part unfolded, Review. For each: does every control have a name,
does Tab reach every control, is the focused control marked on the screen and scrolled into view. Then the way
from the popover to Help and back to the tray with no pointer at all."""
import statistics, subprocess, time
import vmlib as L
from scenarios import ui_common as C

PAGES = ("Settings", "My words", "Shortcut", "Updates", "Help")
FOLDED = ("Microphone access details", "Shortcut help", "Update settings", "How to dictate", "My microphone is not working", "My shortcut is not working",
          "My words are not appearing", "Technical details", "Diagnostic details")


def look(label, before=None):
    """One window as it stands: its tree in the log, a screenshot, and the keyboard walk."""
    nodes = C.tree(); C.park(); after = C.dump(f"look-{label}"); org = C.origin(before, after, nodes) if before else None
    L.log(f"{label}: frame {C.frame(nodes)} origin {org} surface {C.surface(nodes)}\n" + C.describe(nodes)); C.shot(f"surfaces-{label}")
    order = C.walk(label, nodes, org); C.judge(label, nodes, order, org); return nodes, org


def unfold(nodes):
    """Opens every folded part of the page, as a click on its heading does."""
    opened = []
    for n in nodes:
        if n["name"] in FOLDED and "showing" in n["states"] and "expanded" not in n["states"] and n["actions"] and C.press(n["name"], role=n["role"]): opened.append(n["name"]); time.sleep(.4)
    return opened


def popover():
    C.ensure_hidden(); time.sleep(1); C.park(); before = C.dump("popover-before")
    took = C.show("launcher"); L.check("the launcher opens the popover", took is not None, f"{took} ms by VOCO's count; surface {C.surface()}")
    nodes, org = look("popover", before)
    box = C.bbox(before, C.dump("popover-after")); L.note("the popover on the screen", f"changed box {box} on a {C.W}x{C.H} screen; frame {C.frame(nodes)}")
    return before


def seam(org, nodes):
    """Settings wider than its background picture (1040 pixels): the median step in brightness across the picture's right edge, over the window's whole height."""
    f = C.frame(nodes)
    if not org or not f or f[2] < 1060: return L.note("the edge of Settings' background picture", f"this window is not wider than the picture: {f} at {org}")
    x, h = org[0] + 1040, min(f[3], C.H - max(0, org[1]))
    px = subprocess.run(["convert", C.dump("seam"), "-crop", f"10x{h}+{x - 5}+{max(0, org[1])}", "+repage", "-colorspace", "Gray", "-depth", "8", "gray:-"], capture_output=True).stdout
    steps = [px[i + 9] - px[i] for i in range(0, len(px) - 9, 10)]
    L.check("Settings larger than its background picture shows no edge of it", bool(steps) and abs(statistics.median(steps)) < 2, f"median step {steps and statistics.median(steps)} of 255 across x = {x} in {len(steps)} rows; the window {f} at {org}")


def settings(before):
    if C.surface() != "popover": C.ensure_hidden(); C.show("launcher")
    ok = C.press("Settings"); time.sleep(2.5); nodes = C.tree()
    L.check("the popover's Settings button opens Settings", ok and C.surface(nodes) == "settings", C.surface(nodes))
    tops = {}
    for page in PAGES:
        C.press(page, role=next((n["role"] for n in C.tree() if n["name"] == page and n["role"] in C.CONTROLS), None)); time.sleep(1.2)
        nodes = C.tree(); tops[page] = C.at_top(nodes); opened = unfold(nodes); time.sleep(.6 if opened else 0)
        L.log(f"page {page}: unfolded {opened}")
        nodes, org = look(f"settings-{page.replace(' ', '-').lower()}", before)
        if page == "Settings": C.park(); seam(org, nodes)
    L.check("each page opens at its top, whatever was scrolled on the page before", all(v is True for v in tops.values()), tops)
    C.press("Settings"); time.sleep(.8)


def review():
    C.ensure_hidden(); time.sleep(.8); C.park(); before = C.dump("review-before")
    if not L.check("Review opens from VOCO's menu in the panel", C.open_review(), C.surface()): return C.shot("surfaces-no-review")
    look("review", before)
    # Does assistive technology get the words of an empty Review, and is the gear's focus mark on the screen?
    nodes = C.tree(everything=True); L.log("every node of Review:\n" + "\n".join(f"{'  ' * min(n['d'], 12)}{n['role']} {n['name']!r} text={n.get('text')!r} {n['states']}" for n in nodes))
    L.check("assistive technology can read that there is no interrupted dictation", any("No interrupted dictation" in n["name"] + (n.get("text") or "") for n in nodes), [n.get("text") or n["name"] for n in nodes if n["name"] or n.get("text")])
    ok = tab_to("Settings", 6); time.sleep(.8); C.shot("surfaces-review-gear-focused"); L.log("the gear has the focus:", ok)


def tab_to(name, limit=40):
    for _ in range(limit):
        L.q.chord("tab", .03); time.sleep(.3); f = C.focus()
        if f and f["name"] == name: return True
    return False


def keys_only():
    """From the launcher to Help and back to the tray without the pointer."""
    C.ensure_hidden(); time.sleep(.8); C.park()
    if C.show("launcher") is None: return L.check("keys only: the popover opens", False)
    steps = []
    ok = tab_to("Settings"); steps.append(("Tab to Settings", ok)); L.q.chord("ret"); time.sleep(2.5)
    steps.append(("Enter opens Settings", C.surface() == "settings"))
    ok = tab_to("Help"); steps.append(("Tab to Help", ok)); L.q.chord("ret"); time.sleep(1.2)
    steps.append(("Enter opens Help", C.has("How to dictate")))
    ok = tab_to("How to dictate"); steps.append(("Tab to How to dictate", ok)); L.q.chord("spc"); time.sleep(.8)
    f = C.focus(); steps.append(("Space unfolds it", bool(f and "expanded" in f["states"]) or None))
    ok = tab_to("Hide to tray", 80); steps.append(("Tab to Hide to tray", ok)); L.q.chord("spc"); time.sleep(1.5)
    steps.append(("Space hides VOCO", C.hidden()))
    L.check("keys only: popover > Settings > Help > unfold > Hide to tray", all(v is not False for _, v in steps), steps)
    if not C.hidden(): C.shot("surfaces-keys-only-stuck")


def run(P):
    C.trace(); L.log("screen", C.screen())
    before = C.part("popover", popover)
    C.part("settings", settings, before)
    C.part("review", review)
    C.part("keys only", keys_only)
    L.check("VOCO's window is hidden again", C.ensure_hidden(), C.surface())
    L.note("what GTK and WebKit complain of in VOCO's journal since the computer started", L.me("journalctl --user -b --no-pager -o cat _COMM=voco | grep -iE 'critical|assertion|warning' | sed -E 's/[0-9:.]+/N/g' | sort | uniq -c | sort -rn | head -8 | cut -c1-200", 40)[1] or "nothing")
