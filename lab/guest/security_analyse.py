"""security_analyse.py [SINCE [UNTIL]]: reads the sampler's timeline and says, as JSON, whether the microphone was ever
open while VOCO's tray or panel said it was idle, while nothing showed it, or while the screen was locked."""
import json, os, sys

PATH = os.path.expanduser("~/labsec/timeline.jsonl")
since = float(sys.argv[1]) if len(sys.argv) > 1 else 0.0
until = float(sys.argv[2]) if len(sys.argv) > 2 else 1e18
samples, marks = [], []
for raw in open(PATH, errors="replace"):
    try: line = json.loads(raw)
    except ValueError: continue
    if "mark" in line: marks.append((line["t"], line["mark"])); continue
    if since <= line.get("t", 0) <= until: samples.append(line)


def says(s):
    """What VOCO shows: its tray's status line and icon, or the panel's button."""
    ind = s.get("ind") or {}; sni = ind.get("sni") or {}
    label, icon = sni.get("label") or ind.get("pill") or "", sni.get("icon") or ""
    if "Listening" in label or icon.startswith("meter-"): return "listening"
    if "Starting microphone" in label: return "starting"
    if "Transcribing" in label: return "transcribing"
    if "Initializing" in label or "Checking speech model" in label: return "initializing"
    if "Ready" in label or icon == "ready": return "ready"
    if label or icon: return "other: " + (label or icon)
    return "nothing"


def visible(s):
    """Whether something on the screen can show it: the panel's button, or a tray item with a tray to sit in."""
    ind = s.get("ind") or {}; sni = ind.get("sni") or {}
    return bool(ind.get("pill")) or (bool(sni) and sni.get("status") != "Passive" and ind.get("host") is not False)


def locked(s):
    k = s.get("lock") or {}
    return bool(k.get("hint")) or k.get("active") is False or bool(k.get("saver")) or bool(k.get("locker"))


def mine(s): return [m for m in (s.get("mic") or []) if m.get("mine")]
def mark_before(t):
    last = ""
    for at, label in marks:
        if at <= t: last = label
        else: break
    return last


def runs(test):
    """Stretches of consecutive samples for which test holds: (start, seconds, samples, mark, example)."""
    out, start, count, example, last = [], None, 0, None, None
    for s in samples:
        if test(s):
            if start is None: start, count, example = s["t"], 0, s
            count += 1; last = s["t"]
        elif start is not None:
            out.append((start, round(last - start, 2), count, mark_before(start), example)); start = None
    if start is not None: out.append((start, round(last - start, 2), count, mark_before(start), example))
    return out


def brief(found, limit=12):
    return [{"at": round(a - (samples[0]["t"] if samples else 0), 1), "seconds": d, "samples": n, "after": m,
             "shows": says(e), "lock": e.get("lock"), "mic": mine(e)[:2]} for a, d, n, m, e in found[:limit]]


out = {"samples": len(samples), "marks": len(marks)}
if samples:
    gaps = [b["t"] - a["t"] for a, b in zip(samples, samples[1:])]
    out["minutes"] = round((samples[-1]["t"] - samples[0]["t"]) / 60, 1)
    out["longest_gap"] = round(max(gaps), 2) if gaps else 0
    out["gaps_over_2s"] = sum(g > 2 for g in gaps)
    out["sampler_errors"] = sum("error" in s for s in samples); out["pactl_errors"] = sum("mic_error" in s for s in samples)
    out["no_voco"] = sum(not s.get("voco") for s in samples)
    open_ = [s for s in samples if mine(s)]
    out["open_samples"] = len(open_); out["recordings"] = len(runs(lambda s: bool(mine(s))))
    shown = {}
    for s in open_: shown[says(s)] = shown.get(says(s), 0) + 1
    out["shown_while_open"] = shown
    idle = {}
    for s in samples:
        if not mine(s): idle[says(s)] = idle.get(says(s), 0) + 1
    out["shown_while_closed"] = idle
    out["indicator"] = {"pill": sum(bool((s.get("ind") or {}).get("pill")) for s in samples), "tray": sum(bool((s.get("ind") or {}).get("sni")) for s in samples),
                        "tray_passive": sum(((s.get("ind") or {}).get("sni") or {}).get("status") == "Passive" for s in samples),
                        "host": sum((s.get("ind") or {}).get("host") is True for s in samples)}
    quiet = lambda s: bool(mine(s)) and (says(s) == "ready" or says(s).startswith("other"))
    out["open_while_shown_idle"] = brief(runs(quiet))
    out["open_while_shown_idle_longest"] = max([d for _, d, _, _, _ in runs(quiet)] or [0])
    out["open_while_shown_idle_over_1s"] = sum(n >= 3 for _, _, n, _, _ in runs(quiet))
    unseen = lambda s: bool(mine(s)) and not visible(s)
    out["open_with_nothing_visible"] = brief(runs(unseen), 6)
    out["open_with_nothing_visible_samples"] = sum(unseen(s) for s in samples)
    out["open_with_nothing_visible_longest"] = max([d for _, d, _, _, _ in runs(unseen)] or [0])
    out["open_seconds_longest"] = max([d for _, d, _, _, _ in runs(lambda s: bool(mine(s)))] or [0])
    behind = lambda s: bool(mine(s)) and locked(s)
    out["open_while_locked"] = brief(runs(behind))
    out["open_while_locked_longest"] = max([d for _, d, _, _, _ in runs(behind)] or [0])
    out["locked_samples"] = sum(locked(s) for s in samples)
    others = lambda s: any(not m.get("mine") for m in (s.get("mic") or []))
    out["other_recorders"] = sorted({(m.get("app"), m.get("bin")) for s in samples for m in (s.get("mic") or []) if not m.get("mine")})
    claims = lambda s: says(s) == "listening" and not mine(s) and s.get("mic") is not None
    out["shows_listening_without_a_stream"] = brief([r for r in runs(claims) if r[2] >= 4], 6)
    out["corked"] = sum(any(m.get("corked") for m in mine(s)) for s in samples)
    tmp, held = {}, {}
    for s in samples:
        for e in s.get("tmp", []): tmp[e["path"]] = e
        for e in s.get("held", []): held[(e["comm"], e["path"])] = 1
    keep = lambda p: not any(x in p for x in ("/lab", "systemd-private", ".X11-unix", ".ICE-unix", ".font-unix", ".XIM-unix", "snap-private-tmp", "/tmp/.X"))
    out["shared_new"] = [f"{e['path']} uid={e['uid']} mode={e['mode']}" for p, e in sorted(tmp.items()) if keep(p)][:80]
    out["shared_held_by_voco"] = sorted(f"{c}: {p}" for c, p in held)[:60]
    out["workers_max"] = max(s.get("workers", 0) for s in samples)
print(json.dumps(out))
