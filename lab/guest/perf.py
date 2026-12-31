"""perf.py: how fast the speech worker ran, from its own timing log (no words, only times)."""
import glob, json, os, sys
root = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~/.local/state/voco") + "/stream-performance"
ms, first, last = [], [], len(sys.argv) > 2 and sys.argv[2] == "last"
for f in sorted(glob.glob(root + "/*.jsonl"), key=os.path.getmtime):
    for l in open(f, errors="replace"):
        try: r = json.loads(l)
        except ValueError: continue
        if last and r.get("event") == "request_completed" and r.get("op") == "start": ms, first = [], []   # only the newest dictation
        if r.get("event") == "request_completed" and r.get("op") == "push": ms.append(r["total_ms"])
        if r.get("event") == "first_hypothesis": first.append(r["elapsed_ms"])
if not ms: print("no worker timings"); sys.exit()
ms.sort(); q = lambda p: ms[min(len(ms) - 1, int(p * len(ms)))]
late = sum(m > 100 for m in ms)
print(f"{len(ms)} packets of 100 ms: p50={q(.5):.0f}ms p95={q(.95):.0f}ms p99={q(.99):.0f}ms max={ms[-1]:.0f}ms; slower than real time: {late} ({100 * late / len(ms):.1f}%); "
      f"work per second of speech={sum(ms) / len(ms) / 100:.2f}s; first words after (median)={sorted(first)[len(first) // 2] if first else 0:.0f}ms over {len(first)} dictations")
