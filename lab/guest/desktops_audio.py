"""Finds audio lost on the way: compares a recording with the clip that was spoken, 200 ms at a time.
desktops_audio.py CLIP.wav NAME=RAWFILE:RATE:CHANNELS ... prints one JSON line. Each stretch of speech is looked up in the
recording; speech that comes earlier than it should means the audio before it was cut short by that much."""
import json, sys, wave
import numpy as np
RATE, WIN, HOP = 8000, 1600, 320        # 200 ms windows, 40 ms apart, at 8 kHz

def resample(x, rate):
    n = len(x) * RATE // rate; f = np.fft.rfft(x); m = n // 2 + 1
    f = np.concatenate([f, np.zeros(max(0, m - len(f)))])[:m]
    return np.fft.irfft(f, n) * n / max(1, len(x))
def raw(path, rate, channels):
    a = np.fromfile(path, "<i2").astype(float); a = a[:len(a) // channels * channels].reshape(-1, channels).mean(1)
    return resample(a, rate) if len(a) > rate // 10 else a[:0]
def compare(clip, rec):
    if len(rec) < WIN * 2: return {"seconds": round(len(rec) / RATE, 2), "error": "no recording"}
    n = 1 << int(np.ceil(np.log2(len(clip) + len(rec)))); c = np.fft.irfft(np.fft.rfft(rec, n) * np.conj(np.fft.rfft(clip, n)), n)
    base = int(np.argmax(c)); base -= n if base > n // 2 else 0
    loud = max(250.0, .12 * np.sqrt(np.mean(clip ** 2)) * 3); points = []
    csum = np.concatenate([[0], np.cumsum(rec ** 2)])
    for t in range(0, len(clip) - WIN, HOP):
        w = clip[t:t + WIN]
        if np.sqrt(np.mean(w ** 2)) < loud: continue
        lo = max(0, t + base - 14400); hi = min(len(rec), t + base + 14400 + WIN)      # within 1.8 s of where it should be
        if hi - lo <= WIN: points.append((t, None, 0.0)); continue
        s = rec[lo:hi]; dots = np.correlate(s, w, "valid"); energy = np.sqrt(np.maximum(csum[lo + WIN:hi + 1] - csum[lo:hi - WIN + 1], 1e-9)[:len(dots)] * np.sum(w ** 2))
        score = np.where(energy > 1e3, dots / energy, 0); k = int(np.argmax(score)); points.append((t, lo + k - t, float(score[k])))
    good = [(t, o) for t, o, s in points if o is not None and s >= .8]
    if len(good) < 3: return {"seconds": round(len(rec) / RATE, 2), "error": "the clip isn't in it", "best": round(max([s for *_, s in points] or [0]), 2)}
    # Runs of one offset; a run of a single window is a chance match.
    runs = []
    for t, o in good:
        if runs and abs(runs[-1][2] - o) <= 40: runs[-1][1] = t; runs[-1][3] += 1
        else: runs.append([t, t, o, 1])
    runs = [r for r in runs if r[3] >= 2] or runs
    jumps = [(round(b[0] / RATE, 2), round((a[2] - b[2]) * 1000 / RATE)) for a, b in zip(runs, runs[1:])]
    missing = [t for t, o, s in points if s < .6]
    return {"seconds": round(len(rec) / RATE, 2), "lost_ms": sum(j for _, j in jumps if j > 5), "added_ms": -sum(j for _, j in jumps if j < -5),
            "jumps_at_s": [j for j in jumps if abs(j[1]) > 5][:12], "unheard_windows": f"{len(missing)} of {len(points)}", "unheard_at_s": [round(t / RATE, 2) for t in missing][:12]}

if __name__ == "__main__":
    w = wave.open(sys.argv[1]); clip = resample(np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(float), w.getframerate()); out = {}
    for arg in sys.argv[2:]:
        name, _, rest = arg.partition("="); path, rate, channels = rest.rsplit(":", 2)
        try: out[name] = compare(clip, raw(path, int(rate), int(channels)))
        except Exception as e: out[name] = {"error": repr(e)}
    print("AUDIO" + json.dumps(out))
