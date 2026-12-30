"""far_worker.py: stands in for VOCO's speech worker in the lab computer, which emulates its processor and is
too slow for speech. The worker may use no network, so it hands its lines to bridge.py through two pipes."""
import os, threading
to, back = os.open("/tmp/speech-in", os.O_WRONLY), os.open("/tmp/speech-out", os.O_RDONLY)


def copy(source, target, last):
    while data := os.read(source, 1 << 20):
        while data: data = data[os.write(target, data):]
    if last: os._exit(0)


threading.Thread(target=copy, args=(back, 1, True), daemon=True).start()
copy(0, to, True)
