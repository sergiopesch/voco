"""How quickly VOCO answered GNOME's companion between two moments of the clock (argv: from, to): for each call how many,
the slowest answer, how many came later than the 1.5 s the companion waits, how many never came; and each time the
companion let go of VOCO (Detach) or took it again (Attach). Reads what toggle_busmon.sh wrote."""
import json, re, sys
t0, until = float(sys.argv[1]), float(sys.argv[2])
HEAD = re.compile(r"^(method call|method return|error) time=([\d.]+) sender=(\S+) -> destination=(\S+)(?: serial=(\d+))?(.*)$")
open_, calls, grabs = {}, {}, []
for line in open("/tmp/lab-bus.txt", errors="replace"):
    h = HEAD.match(line)
    if not h: continue
    t, rest = float(h[2]), h[6]
    if h[1] == "method call":
        member = re.search(r"member=(\w+)", rest)
        if "voco.Panel1" in rest and member and member[1] != "NextRequest" and t0 <= t <= until:   # NextRequest waits up to 20 s on purpose
            open_[(h[3], h[5])] = (member[1], t)
            if member[1] in ("Attach", "Detach"): grabs.append([round((t - t0) * 1000), member[1]])
        continue
    reply = re.search(r"reply_serial=(\d+)", rest); key = (h[4], reply[1] if reply else "")
    if key in open_:
        name, at = open_.pop(key); calls.setdefault(name, []).append((t - at) * 1000)
late = {}
for name, at in open_.values():
    if until - at > 2: late[name] = late.get(name, 0) + 1   # a younger one may still be answered
print(json.dumps({"calls": {n: [len(calls.get(n, [])) + late.get(n, 0), round(max(calls.get(n, [0]))), sum(ms > 1500 for ms in calls.get(n, [])), late.get(n, 0)] for n in sorted(set(calls) | set(late))}, "grabs": grabs}))
