"""Reads what dbus-monitor wrote about VOCO's panel protocol and says, for the time since T0 (wall clock, seconds), what
the GNOME companion asked and what VOCO answered: one JSON list of [ms since T0, what, answer, ms until the answer]."""
import json, re, sys
t0, until = float(sys.argv[1]), float(sys.argv[2])
HEAD = re.compile(r"^(method call|method return|error|signal) time=([\d.]+) sender=(\S+) -> destination=(\S+)(?: serial=(\d+))?(.*)$")
calls, out, msg = {}, [], None
def done(m):
    if not m or not t0 - .5 <= m["t"] <= until: return
    ms = round((m["t"] - t0) * 1000); args = " ".join(m["args"])[:80]
    if m["kind"] == "signal" and m["member"] != "NameOwnerChanged": return
    if m["kind"] == "signal": out.append([ms, "NAME " + ("gone" if m["args"][-1:] == ['string ""'] else "owned"), None, None]); return
    if m["kind"] == "method call":
        row = [ms, m["member"] + (" " + args.replace('string "', '"') if m["member"] == "Action" else ""), None, None]; calls[(m["sender"], m["serial"])] = (row, m["t"]); out.append(row); return
    key = (m["dest"], m["reply"])
    if key in calls:
        row, at = calls.pop(key); row[2] = ("ERROR " + re.sub(r".*error_name=(\S+).*", r"\1", m["rest"]) + " " if m["kind"] == "error" else "") + (args if not row[1].startswith("GetState") else "ok"); row[3] = round((m["t"] - at) * 1000)
for line in open("/tmp/lab-bus.txt", errors="replace"):
    h = HEAD.match(line)
    if h:
        done(msg); rest = h[6]; member = re.search(r"member=(\w+)", rest); reply = re.search(r"reply_serial=(\d+)", rest)
        msg = dict(kind=h[1], t=float(h[2]), sender=h[3], dest=h[4], serial=h[5], rest=rest, member=member[1] if member else "", reply=reply[1] if reply else "", args=[])
        if msg["kind"] == "method call" and "voco.Panel1" not in rest: msg = None
    elif msg and line.startswith(" ") and len(msg["args"]) < 4: msg["args"].append(line.strip())
done(msg); out.sort(key=lambda r: r[0]); short, polls = [], 0
for r in out:
    # The polls and the renewals that were answered as they should be are only counted.
    if (r[1] == "GetState" and r[2] == "ok" and (r[3] or 0) < 300) or (r[1] == "ReserveShortcut" and r[2] == "boolean true" and (r[3] or 0) < 300 and any(x[1] == "ReserveShortcut" for x in short)): polls += 1; continue
    if r[1] in ("NextRequest", "ModifiersState", "PasteDone"): continue
    short.append(r)
print(json.dumps({"calls": short[:40], "quick-polls": polls}))
