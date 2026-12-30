"""hid.py click X Y | hold NAME[+NAME...] LAST_MS: the last key alone stays down LAST_MS | key NAME[+NAME...] [HOLD_MS] [modsfirst]: acts on the lab computer's emulated hardware, as a hand would (800x600)."""
import json, socket, sys, time
s = socket.socket(socket.AF_UNIX); s.connect(__file__.rsplit("/", 1)[0] + "/qmp"); f = s.makefile("rw")
def q(c, **a):
    f.write(json.dumps({"execute": c, "arguments": a}) + "\n"); f.flush()
    while True:
        r = json.loads(f.readline())
        if "return" in r: return r["return"]
        if "error" in r: raise SystemExit(r)
f.readline(); q("qmp_capabilities")
def send(*e): q("input-send-event", events=list(e))
if sys.argv[1] == "click":
    x, y = int(sys.argv[2]), int(sys.argv[3])
    send({"type": "abs", "data": {"axis": "x", "value": x * 32767 // 800}}, {"type": "abs", "data": {"axis": "y", "value": y * 32767 // 600}})
    time.sleep(.3)
    for down in (True, False):
        send({"type": "btn", "data": {"button": "left", "down": down}}); time.sleep(.15)
elif sys.argv[1] == "hold":
    keys = sys.argv[2].split("+")
    one = lambda k, down: send({"type": "key", "data": {"key": {"type": "qcode", "data": k}, "down": down}})
    for k in keys: one(k, True); time.sleep(.05)
    time.sleep(.1)
    for k in keys[:-1]: one(k, False); time.sleep(.05)
    time.sleep(int(sys.argv[3]) / 1000); one(keys[-1], False)
else:
    keys = sys.argv[2].split("+"); hold = int(sys.argv[3]) / 1000 if len(sys.argv) > 3 else .15
    for down in (True, False):
        for k in keys if down or "modsfirst" in sys.argv else reversed(keys):
            send({"type": "key", "data": {"key": {"type": "qcode", "data": k}, "down": down}}); time.sleep(.05)
        if down: time.sleep(hold)
