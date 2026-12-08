#!/usr/bin/env python3
"""TEST ONLY: the hour-long dictation against the same utterances dictated one by
one: WER by ten minutes, the stretches the joined run left out, and the level
of the FLEURS utterances it dropped and of the ones before them.

  bench.sh py /research/engine-benchmark-2026-12/harness/joined_vs_alone.py voco-r6.jsonl voco-r6-joined60.jsonl

The run names are files in /opt/bench/results; the audio is /opt/bench/corpus.
"""
import collections, json, pathlib, sys
import importlib.util
spec = importlib.util.spec_from_file_location("december", "/research/engine-benchmark-2026-12/harness/score.py")
score = importlib.util.module_from_spec(spec); spec.loader.exec_module(score)
october = score.october
R = pathlib.Path("/opt/bench/results")
corpus = {e["id"]: e for e in map(json.loads, pathlib.Path("/opt/bench/corpus/manifest.jsonl").read_text().splitlines()) if e}
alone = {l["id"]: l["final"] for l in score.read(R / sys.argv[1]) if "id" in l}
joined = next(l for l in score.read(R / sys.argv[2]) if "id" in l)
order, clock = list(corpus), 0.0
ref, bucket_of = [], []
buckets = collections.defaultdict(lambda: dict(words=0, alone=0, joined=0, sets=collections.Counter()))
for k in range(joined["joined"]):
    entry = corpus[order[k % len(order)]]
    words = october.normal(entry["ref"])
    b = buckets[int(clock // 600)]
    b["words"] += len(words); b["sets"][entry["set"]] += 1
    _, errors = score.errors_by_reference_word(words, october.normal(alone[entry["id"]]))
    b["alone"] += errors
    ref += words; bucket_of += [int(clock // 600)] * len(words)
    clock += entry["seconds"]
charged, total = score.errors_by_reference_word(ref, october.normal(joined["final"]))
for i, b in enumerate(bucket_of):
    buckets[b]["joined"] += int(charged[i + 1]) + (int(charged[0]) if i == 0 else 0)
for key, b in sorted(buckets.items()):
    print(f"from {10*key:>2} min  words {b['words']:>5}  one by one {100*b['alone']/b['words']:5.2f}%  joined {100*b['joined']/b['words']:5.2f}%  {dict(b['sets'])}")
print("all: one by one", round(100*sum(b['alone'] for b in buckets.values())/len(ref), 2), "joined", round(100*total/len(ref), 2))
import difflib
hyp = october.normal(joined["final"])
m = difflib.SequenceMatcher(None, ref, hyp, autojunk=False)
runs = []
for tag, i1, i2, j1, j2 in m.get_opcodes():
    if tag != "equal" and i2 - i1 >= 6:
        runs.append((i2 - i1, j2 - j1, i1, j1, j2, bucket_of[i1]))
print("stretches of 6+ reference words not matched:", len(runs), "by bucket", dict(collections.Counter(r[5] for r in runs)),
      "reference words in them", sum(r[0] for r in runs))
# Which utterance each lost stretch starts in, and how far into it.
starts, clock2, n = [], 0.0, 0
for k in range(joined["joined"]):
    entry = corpus[order[k % len(order)]]
    w = len(october.normal(entry["ref"])); starts.append((n, n + w, entry["id"], entry["set"], entry["seconds"])); n += w
for size, got, i1, j1, j2, b in sorted(runs, reverse=True)[:8]:
    a, z, uid, uset, secs = next(s for s in starts if s[0] <= i1 < s[1])
    print(f"  {size:>3} ref words -> {got} typed; starts at word {i1 - a} of {z - a} in {uset} {uid} ({secs:.1f} s)")
    print("     ref:", " ".join(ref[i1:i1 + 14]), "| typed:", " ".join(hyp[j1:j2][:14]))
# Levels: is a dropped utterance quieter than the one before it?
import numpy as np, wave
def level(entry):
    x = np.fromfile(f"/opt/bench/corpus/{entry['id']}.f32", dtype="<f4").astype(np.float64)
    return 20 * np.log10(max(1e-9, np.sqrt(np.mean(x * x)))), 20 * np.log10(max(1e-9, np.abs(x).max()))
lost = collections.Counter()
for tag, i1, i2, j1, j2 in m.get_opcodes():
    if tag == "delete" or (tag == "replace" and (j2 - j1) * 3 < (i2 - i1)):
        for i in range(i1, i2):
            k = next(n for n, s in enumerate(starts) if s[0] <= i < s[1]); lost[k] += 1
rows = []
for k, (a, z, uid, uset, secs) in enumerate(starts):
    if uset != "fleurs" or k == 0: continue
    rms, peak = level(corpus[uid]); prev_rms, _ = level(corpus[starts[k - 1][2]])
    rows.append((lost[k] / max(1, z - a) >= 0.8, rms, peak, rms - prev_rms, secs))
for dropped in (True, False):
    part = [r for r in rows if r[0] == dropped]
    if part:
        print(f"fleurs {'dropped' if dropped else 'typed  '} {len(part):>3}: median level {np.median([r[1] for r in part]):6.1f} dBFS, "
              f"median peak {np.median([r[2] for r in part]):6.1f}, median step from the clip before {np.median([r[3] for r in part]):+5.1f} dB, "
              f"level range {min(r[1] for r in part):.1f} to {max(r[1] for r in part):.1f}")
