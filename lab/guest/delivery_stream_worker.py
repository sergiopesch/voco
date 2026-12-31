"""delivery_stream_worker.py: a stand-in for VOCO's speech worker that says exactly what a plan tells it to.

VOCO starts it in place of stream_worker.py (VOCO_STREAM_WORKER) with the same sandbox and the same protocol, so
capture, the queue, the renderer's chunking and every paste are VOCO's own; only the words are scripted. That
gives the lab the exact text a dictation must leave in an app, and a pace it controls.

The plan (~/lab-delivery-plan.json), read at each session start:
  {"steps": [[packet, "text so far"], ...], "final": "the whole text" or null, "slow_ms": 0}
A push answers with the text of the last step whose packet number (100 ms of audio each) has come, when it is new.
Finish answers "final", or the last text when it is null. Every answer is logged with its time to
/tmp/lab-delivery-worker.jsonl."""
import json, os, sys, time

PLAN, LOG = os.path.expanduser("~/lab-delivery-plan.json"), "/tmp/lab-delivery-worker.jsonl"
out = os.fdopen(os.dup(1), "w", buffering=1)
os.dup2(2, 1)


def log(**fields):
    with open(LOG, "a") as f: f.write(json.dumps({"t": time.monotonic(), **fields}) + "\n")


def plan():
    try: return json.load(open(PLAN))
    except (OSError, ValueError) as e:
        log(op="plan-error", error=repr(e)); return {}


print(json.dumps({"ready": True, "worker_run_id": "lab-delivery"}), file=out, flush=True)
log(op="ready", pid=os.getpid())
steps, final, slow, pushes, emitted, active = [], None, 0, 0, None, None
while True:
    line = sys.stdin.buffer.readline()
    if not line: break
    try:
        r = json.loads(line); op, session, seq, text = r.get("op"), r.get("session"), r.get("seq"), None
        if op == "start":
            p = plan(); steps, final, slow = p.get("steps", []), p.get("final"), p.get("slow_ms", 0)
            pushes, emitted, active = 0, None, session; log(op="start", steps=len(steps))
        elif op == "push" and session == active:
            pushes += 1; now = None
            for at, so_far in steps:
                if at <= pushes: now = so_far
            if now is not None and now != emitted:
                text = emitted = now; log(op="push", pushes=pushes, text=text, last=bool(steps) and now == steps[-1][1])
        elif op == "finish" and session == active:
            text = final if final is not None else emitted
            emitted, active = text, None; log(op="finish", pushes=pushes, text=text)
        elif op == "cancel":
            if session == active: active = None
            log(op="cancel", pushes=pushes)
        if slow and op == "push": time.sleep(slow / 1000)
        print(json.dumps({"session": session, "seq": seq, "text": text, "mode": "append-only"}), file=out, flush=True)
    except Exception as e:   # never leave VOCO without an answer
        log(op="error", error=repr(e))
        print(json.dumps({"session": None, "seq": None, "error": "stream request rejected: lab"}), file=out, flush=True)
