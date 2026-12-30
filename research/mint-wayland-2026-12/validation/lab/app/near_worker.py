"""near_worker.py LOG COMMAND...: runs the real speech worker for each far_worker.py, and logs what it recognized."""
import json, socket, subprocess, sys, threading, time


def serve(s):
    took = []
    w = subprocess.Popen(sys.argv[2:], stdin=subprocess.PIPE, stdout=subprocess.PIPE); s.sendall(w.stdout.readline())
    for line in s.makefile("rb"):
        w.stdin.write(line); w.stdin.flush(); began = time.monotonic(); out = w.stdout.readline(); took.append(time.monotonic() - began); s.sendall(out); op = json.loads(line)["op"]
        if op != "push": print(f"# {len(took)} requests, slowest {1000 * max(took):.0f} ms, total {sum(took):.1f} s", file=open(sys.argv[1], "a")); took.clear()
        if op != "push": print(op, out.decode().strip(), file=open(sys.argv[1], "a"), flush=True)
    w.stdin.close(); w.wait(); s.close()


listener = socket.create_server(("127.0.0.1", 7100))
while True:
    s, _ = listener.accept(); s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    threading.Thread(target=serve, args=(s,), daemon=True).start()
