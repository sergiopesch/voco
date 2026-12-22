#!/usr/bin/python3
"""What a fix by keys (fix_keys.rs) does to a terminal: nothing.

    dbus-run-session -- /usr/bin/python3 scripts/test-fix-text-terminals.py TEST_BINARY

TEST_BINARY is the desktop crate's library test binary (cargo test --lib
--no-run). In a private headless GNOME session each terminal runs a program that
holds a dictation, the fix is asked for, and the program says what reached it. A
fix must refuse, run nothing and leave the text as it was. Synthetic text only.

VOCO_FIX_FIELDS names `terminal/program` pairs. The programs: `raw` writes down
every byte the terminal sends it, `bash`, `zsh`, `fish`, `python` and `cat` hold
a line that was never entered, `vim` and `vim-normal` a file in either mode, and `less` a page.
Each runs twice: `known`, as VOCO sees the terminal's window, and `blind`, with
the window passed off as an unknown app's, which shows what the keys themselves
do where VOCO can't tell a terminal. A blind terminal that sends its program
bytes is TOLD: that is why VOCO asks which window has the keys.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fix_text_session import DISPLAY, PASTED, GnomeWayland, focused_window, private, pump, run_fix  # noqa: E402

RAW = """import os, sys, tty
tty.setraw(0)
while True:
    data = os.read(0, 1024)
    with open(sys.argv[1], 'ab') as log:
        log.write(data)
"""
VTE = """import gi, sys
gi.require_version('Gtk', '3.0'); gi.require_version('Vte', '2.91')
from gi.repository import GLib, Gtk, Vte
window = Gtk.Window(title='voco-fix-vte'); view = Vte.Terminal(); window.add(view)
view.spawn_sync(Vte.PtyFlags.DEFAULT, None, sys.argv[1:], None, GLib.SpawnFlags.DEFAULT, None, None, None)
view.connect('key-press-event', lambda view, event: False)
window.connect('destroy', Gtk.main_quit); window.show_all(); Gtk.main()
"""
TERMINALS = {
    "xterm": ["xterm", "-e"],
    "konsole": ["konsole", "--separate", "--nofork", "-e"],
    # Ubuntu's gnome-terminal is a script around the real one.
    "gnome-terminal": [shutil.which("gnome-terminal.real") or "gnome-terminal", "--wait", "--"],
    "vte": ["/usr/bin/python3.12", "-c", VTE],
    "kitty": ["kitty"], "foot": ["foot"], "alacritty": ["alacritty", "-e"],
}
PROGRAMS = ("raw", "bash", "zsh", "fish", "python", "cat", "vim", "vim-normal", "less")
SHELLS = ("bash", "zsh", "fish")
FIELDS = os.environ.get("VOCO_FIX_FIELDS", " ".join(
    f"{terminal}/{program}" for terminal in TERMINALS for program in PROGRAMS)).split()
HEAD = "Dear Sam, "
COLON, W, Q, I = (42, 39), 17, 16, 23


def both(x_env, text):
    """Terminals paste the primary selection, apps the clipboard."""
    helpers = []
    for selection in ("primary", "clipboard"):
        helper = subprocess.Popen(["xclip", "-selection", selection, "-in", "-quiet"], stdin=subprocess.PIPE,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ, **x_env})
        helper.stdin.write(text.encode())
        helper.stdin.close()
        helpers.append(helper)
    pump(0.4)
    return helpers


def paste(keyboard, x_env, text):
    helpers = both(x_env, text)
    keyboard.paste()
    pump(0.5)
    for helper in helpers:
        helper.terminate()


def command(program, folder):
    out, note = f"{folder}/ran", f"{folder}/note.txt"
    if program == "raw":
        return ["/usr/bin/python3.12", "-c", RAW, f"{folder}/raw"]
    if program == "bash":
        return ["bash", "--norc", "-i"]
    if program == "zsh":
        return ["zsh", "-f", "-i"]
    if program == "fish":
        return ["fish", "--no-config", "-i"]
    if program == "python":
        return ["/usr/bin/python3.12", "-q"]
    if program == "cat":
        return ["bash", "-c", f"exec cat > {out}"]
    if program == "less":
        Path(note).write_text("".join(f"line {number}\n" for number in range(400)))
        return ["bash", "-c", f"less {note}; echo left > {out}"]
    Path(note).write_text("")
    return ["vim", "-u", "NONE", "-n", note]


def case(terminal, program, blind, session):
    result = {"terminal": terminal, "program": program, "blind": blind}
    line = TERMINALS[terminal]
    if shutil.which(line[0]) is None or shutil.which(program.split("-")[0]) is None and program not in ("raw", "python"):
        return {**result, "unavailable": True}
    keyboard, x_env = session.keyboard, session.x_env
    folder = tempfile.mkdtemp(prefix="voco-fix-term-")
    ran = Path(folder, "ran")
    env = {**os.environ, **x_env, "WAYLAND_DISPLAY": DISPLAY, "XDG_SESSION_TYPE": "wayland", "SHELL": "/bin/bash",
           "XDG_CURRENT_DESKTOP": "GNOME", "LANG": "C.UTF-8", "PS1": "$ ", "GDK_BACKEND": "wayland", "QT_QPA_PLATFORM": "wayland"}
    child = subprocess.Popen([*line, *command(program, folder)], env=env, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    try:
        deadline = time.monotonic() + 20
        while not (focused_window() or {}).get("class"):
            assert time.monotonic() < deadline, "no window"
            session.activate([child.pid])
            pump(0.2)
        pump(1.5)
        window = focused_window()
        result["class"] = window["class"]
        if program.startswith("vim"):
            keyboard.tap(I)
            pump(0.2)
        typed = f"echo > {ran} " if program in SHELLS else f"open('{ran}', 'w').write('''" if program == "python" else ""
        head = typed + HEAD
        # less would take the letters for commands: it only shows its page.
        if program != "less":
            paste(keyboard, x_env, head)
            paste(keyboard, x_env, PASTED)
        if program == "vim-normal":
            keyboard.press("Escape")
        pump(0.5)
        start = Path(folder, "raw").read_bytes() if program == "raw" else None
        if blind:
            window = {"id": "1", "class": "voco-fix-unknown", "pid": os.getpid()}
            report = run_fix(keyboard, x_env, window=lambda: window)
        else:
            report = run_fix(keyboard, x_env)
        pump(0.5)
        result["report"] = report
        early = ran.exists() and ran.read_text() != "" or child.poll() is not None
        # Then the person goes on: what they had is still there.
        if program == "raw":
            sent = Path(folder, "raw").read_bytes()
            result["sent"] = sent[len(start):].decode(errors="replace")
            result["kept"] = sent == start and (HEAD + PASTED).encode() in start
        elif program.startswith("vim"):
            keyboard.press("Escape")
            keyboard.hold(*[COLON[0], [COLON[1]]])
            keyboard.tap(W), keyboard.tap(Q), keyboard.tap(keyboard.ENTER)
            pump(0.7)
            result["left"] = Path(folder, "note.txt").read_text()
            result["kept"] = result["left"] == HEAD + PASTED + "\n"
        elif program == "less":
            keyboard.tap(Q)
            pump(0.7)
            result["kept"] = ran.exists()
        else:
            if program == "python":
                paste(keyboard, x_env, "''')")
            keyboard.tap(keyboard.ENTER)
            pump(0.5)
            if program in ("cat", "python"):
                keyboard.press("ctrl+d")
                pump(0.5)
            result["left"] = ran.read_text() if ran.exists() else None
            result["kept"] = (result["left"] or "").rstrip("\n") == HEAD + PASTED
        result["ranSomething"] = early
        refused = report.get("outcome", {}).get("outcome") == "refused"
        reason = report.get("outcome", {}).get("reason")
        result["passed"] = refused and result["kept"] and not early and (blind or reason == "terminal")
        return result
    except AssertionError as error:
        return {**result, "error": str(error)}
    finally:
        os.killpg(child.pid, 15)
        try:
            child.wait(5)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, 9)
        shutil.rmtree(folder, ignore_errors=True)
        pump(0.5)


def main():
    os.environ["VOCO_FIX_KEYS"] = "1"
    counts = {}
    with private(GnomeWayland) as session:
        # The bus starts GNOME Terminal's server, with the environment it was given.
        subprocess.run(["dbus-update-activation-environment", f"WAYLAND_DISPLAY={DISPLAY}", "GDK_BACKEND=wayland",
                        "LANG=C.UTF-8", "SHELL=/bin/bash", "PS1=$ "], check=True)
        for field in FIELDS:
            for blind in (False, True):
                result = case(*field.split("/"), blind, session)
                # Bytes a blind terminal passed on, with nothing run.
                told = blind and not result.get("ranSomething") and result.get("report", {}).get(
                    "outcome", {}).get("outcome") == "refused" and not result.get("kept")
                mark = ("UNAVAILABLE" if result.get("unavailable") else "PASS" if result.get("passed")
                        else "TOLD" if told else "FAIL")
                counts[mark] = counts.get(mark, 0) + 1
                print(mark, field, "blind" if blind else "known", json.dumps(result, ensure_ascii=False), flush=True)
    print(counts)
    sys.exit(1 if counts.get("FAIL") else 0)


main()
