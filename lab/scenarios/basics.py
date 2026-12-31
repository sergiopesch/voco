"""Everyday use: nothing recorded at rest, dictation into the desktop's terminal, a text editor and Firefox, and one
long dictation of five clips in a row."""
import vmlib as L


def run(P):
    L.check("no microphone open while idle", not L.recording())
    L.note("idle use", L.usage())
    L.suite("shortcut", ("terminal", "editor", "browser") if L.DE == "gnome" else ("terminal", "browser"))
    L.suite("long dictation", ("terminal",), clips=(L.LONG,))
    L.performance("basics"); L.note("use after dictating", L.usage(10))
