"""Recheck kernel echo on isolated Linux PTYs. No user terminal or shell involved."""

import json
import os
import pty
import select
import termios
from pathlib import Path

for row in json.loads(Path(__file__).with_name("tty-echo.json").read_text()):
    master, slave = pty.openpty()
    try:
        flags = termios.ICANON | termios.ECHO | termios.ECHOCTL
        if termios.tcgetattr(slave)[3] & flags != flags:
            raise RuntimeError("Expected a canonical PTY with ECHO and ECHOCTL")
        data = bytes.fromhex(row["input_hex"])
        os.write(master, data)
        echo = b""
        while len(echo) < len(row["echo"]) and select.select([master], [], [], 1)[0]:
            echo += os.read(master, 4096)
        ready = bool(select.select([slave], [], [], 0)[0])
        if echo.decode() != row["echo"] or ready != row["ready_to_read"]:
            raise RuntimeError((data, echo, ready))
        print(data.hex(), echo.decode())
    finally:
        os.close(master)
        os.close(slave)
