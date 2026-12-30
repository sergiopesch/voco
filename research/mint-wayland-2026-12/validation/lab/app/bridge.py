"""bridge.py: carries far_worker.py's pipes to the real worker beside the lab computer (near_worker.py)."""
import os, socket, threading
for name in ("/tmp/speech-in", "/tmp/speech-out"):
    if not os.path.exists(name): os.mkfifo(name)
while True:
    lines, back = os.open("/tmp/speech-in", os.O_RDONLY), os.open("/tmp/speech-out", os.O_WRONLY)
    s = socket.create_connection(("10.0.2.2", 7100)); s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def answers():
        try:
            while data := s.recv(1 << 16): os.write(back, data)
        except OSError: pass
        os.close(back)

    t = threading.Thread(target=answers); t.start()
    while data := os.read(lines, 1 << 20): s.sendall(data)
    s.shutdown(socket.SHUT_WR); t.join(); os.close(lines)
