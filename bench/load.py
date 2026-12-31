"""Temporary: the real speech worker, fed in real time as VOCO feeds it, while other programs use the processors.

Prints one line per run: threads, load, whether the queue ever passed VOCO's three seconds, and how slow each step was."""
import base64, json, os, queue, select, subprocess, sys, threading, time
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parent.parent; FIX = ROOT / "tests/fixtures/speech"
load = lambda n: np.frombuffer((FIX / n).read_bytes()[44:], dtype="<i2").astype(np.float32) / 32768
CLIP = np.concatenate([load(n) for n in ("1462-170138-0000.wav", "84-121123-0000.wav", "251-118436-0000.wav", "422-122949-0000.wav")])
N = len(os.sched_getaffinity(0)); UNIT = 0

def scope(cmd, env=None, **kw):
    """Its own cgroup with the usual weight, as each program of a desktop session has."""
    global UNIT; UNIT += 1; g = f"/sys/fs/cgroup/lb/{UNIT}"
    subprocess.run(["sudo", "mkdir", "-p", g], check=True);
    p = subprocess.Popen(["sh", "-c", 'kill -STOP $$; exec "$@"', "sh", *cmd], env=env, **kw)
    time.sleep(.2); subprocess.run(["sudo", "tee", g + "/cgroup.procs"], input=str(p.pid).encode(), stdout=subprocess.DEVNULL, check=True); os.kill(p.pid, 18)
    return p

def stop_load():
    subprocess.run("pkill -f limits-bench-loop", shell=True); time.sleep(.5)
LOOP = "exec -a limits-bench-loop python3 -c 'while True: pass'"
def start_load(kind):
    if kind == "idle": return
    n, own = {"half, each its own program": (max(1, N // 2), True), "all, one build": (N, False), "all, each its own program": (N, True), "twice over, one build": (2 * N, False)}[kind]
    if own: [scope(["bash", "-c", LOOP]) for _ in range(n)]
    else: scope(["bash", "-c", "for i in $(seq %d); do (%s) & done; wait" % (n, LOOP)])
    time.sleep(3)

class Worker:
    def __init__(self, threads, nice):
        env = {"HOME": "/tmp", "LANG": "C.UTF-8", **({} if threads == "default" else {"NEMO_SPEECH_CPU_THREADS": str(threads)})}
        t = time.monotonic(); self.p = scope(["/usr/bin/python3", "-E", "-s", "-B", str(ROOT / "runtime/speech/stream_worker.py")], env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=open("/tmp/worker-err", "wb"))
        if nice:
            time.sleep(.2); pid = self.p.pid
            subprocess.run(f"for i in 1 2 3 4 5 6; do for t in /proc/{pid}/task/*; do sudo renice -n {nice} -p ${{t##*/}} >/dev/null; done; sleep .5; done &", shell=True)
        self.read(180); self.ready = time.monotonic() - t
    def read(self, timeout):
        if not select.select([self.p.stdout], [], [], timeout)[0]: raise TimeoutError
        line = self.p.stdout.readline()
        if not line: raise RuntimeError("the worker ended: " + open("/tmp/worker-err", errors="replace").read()[-600:])
        return json.loads(line)
    def ask(self, op, seq, timeout=120, **f):
        t = time.monotonic(); self.p.stdin.write((json.dumps({"op": op, "session": "b", "seq": seq, **f}) + "\n").encode()); self.p.stdin.flush()
        r = self.read(timeout); assert "error" not in r, r
        return r, time.monotonic() - t
    def close(self): self.p.kill(); self.p.wait()

def run(threads, kind, nice=0):
    w = None
    try:
        start_load(kind); w = Worker(threads, nice); w.ask("start", 0)
        jobs, st, steps, lock = queue.Queue(), dict(q=0.0, worst=0.0, fail=None, text="", first=None), [], threading.Lock()
        def send():
            while (item := jobs.get()) is not None:
                if st["fail"]: continue
                r, took = w.ask("push", item[0], rate=16000, audio_f32=base64.b64encode(item[1].astype("<f4").tobytes()).decode())
                with lock:
                    st["q"] -= .1; steps.append(took)
                    if r.get("text"): st["text"] = r["text"]; st["first"] = st["first"] or time.monotonic() - t0
        th = threading.Thread(target=send); t0 = time.monotonic(); th.start()
        for i in range(len(CLIP) // 1600):
            if (d := t0 + (i + 1) * .1 - time.monotonic()) > 0: time.sleep(d)
            with lock:
                st["q"] += .1; st["worst"] = max(st["worst"], st["q"])
                if st["q"] > 3: st["fail"] = (i + 1) * .1; break
            jobs.put((i + 1, CLIP[i * 1600:(i + 1) * 1600]))
        jobs.put(None); th.join(); steps.sort(); real = [s for s in steps if s > .02] or [0]
        q = lambda p: real[min(len(real) - 1, int(p * len(real)))] * 1000
        spoken = len(steps) * .1
        print(f"RESULT threads={threads}{f' nice={nice}' if nice else ''} | {kind} | {'INTERRUPTED at %.1f s' % st['fail'] if st['fail'] else 'kept up'} | worst queue {st['worst']:.1f} s | work per second of speech {sum(steps) / max(spoken, .1):.2f} | step p50 {q(.5):.0f} p95 {q(.95):.0f} max {q(1):.0f} ms | first words {st['first'] or 0:.1f} s | words {len(st['text'].split())} | ready after {w.ready:.1f} s", flush=True)
    except Exception as e: print(f"RESULT threads={threads} nice={nice} | {kind} | FAILED {e!r}", flush=True)
    finally: w and w.close(); stop_load()

print("processors", N, open("/proc/cpuinfo").read().split("model name")[1].split("\n")[0], "clip", len(CLIP) / 16000, "s", flush=True)
subprocess.run("sudo mkdir -p /sys/fs/cgroup/lb; echo +cpu | sudo tee /sys/fs/cgroup/cgroup.subtree_control /sys/fs/cgroup/lb/cgroup.subtree_control", shell=True)
CASES = [(t, k, 0) for k in ("idle", "half, each its own program", "all, one build", "all, each its own program", "twice over, one build") for t in (1, 2, 3)]
CASES += [(3, "all, one build", -11), (3, "all, each its own program", -11), (3, "twice over, one build", -11), (1, "twice over, one build", -11), (4, "idle", 0)]
part, parts = map(int, sys.argv[1].split("/"))
for c in CASES[part::parts]: run(*c)
