"""delivery_term.py LOG [--bracketed]: a raw terminal program that logs every byte it is given, with the time.
Bytes are kept as Latin-1 so a character split between two reads survives; the reader joins and decodes them.
--bracketed asks the terminal for bracketed paste, as shells and editors do, so the brackets show in the log."""
import json, os, sys, time, tty
path = sys.argv[1]
tty.setraw(0)
if "--bracketed" in sys.argv: os.write(1, b"\x1b[?2004h")
with open(path, "a", buffering=1) as f:
    f.write(json.dumps({"t": time.monotonic(), "b": "", "ready": os.getpid()}) + "\n")
    os.write(1, b"READY " + os.path.basename(path).encode() + b"\r\n")
    while b := os.read(0, 65536):
        f.write(json.dumps({"t": time.monotonic(), "b": b.decode("latin-1")}) + "\n")
        os.write(1, b.replace(b"\x1b", b"^["))
