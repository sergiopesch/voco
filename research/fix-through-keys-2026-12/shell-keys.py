#!/usr/bin/env python3
"""What a line editor at a terminal makes of the chords' escape sequences, with
no desktop: each sequence, as xterm sends it, into a half-typed command.
"""
import os
import pty
import select
import signal

SEQUENCES = {"Shift+Page Up": b"\x1b[5;2~", "Shift+Page Down": b"\x1b[6;2~", "Ctrl+Insert": b"\x1b[2;5~",
             "Shift+Left": b"\x1b[1;2D", "Ctrl+Shift+Left": b"\x1b[1;6D", "Right": b"\x1b[C", "Shift+Home": b"\x1b[1;2H"}


def read(terminal, quiet=0.4):
    out = b""
    while select.select([terminal], [], [], quiet)[0]:
        try:
            out += os.read(terminal, 65536)
        except OSError:
            break
    return out


for shell in (["bash", "--norc", "-i"], ["zsh", "-f", "-i"], ["fish", "--no-config", "-i"], ["dash", "-i"], ["python3", "-q"]):
    for name, sequence in SEQUENCES.items():
        child, terminal = pty.fork()
        if child == 0:
            os.environ.update(TERM="xterm-256color", PS1="$ ")
            os.execvp(shell[0], shell)
        read(terminal, 1)
        os.write(terminal, b"echo half typed")
        read(terminal)
        os.write(terminal, sequence)
        print(f"{shell[0]}\t{name}\t{read(terminal)!r}", flush=True)
        os.kill(child, signal.SIGKILL)
        os.waitpid(child, 0)
        os.close(terminal)
