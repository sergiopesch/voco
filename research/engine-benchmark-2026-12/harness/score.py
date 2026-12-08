#!/usr/bin/env python3
"""TEST ONLY: score December's runs with October's metrics.

  score.py --corpus DIR --align parakeet-offline.jsonl.xz --out summary.json RUN.jsonl[.xz]...
  score.py --same-text OCTOBER-RUN.jsonl.xz RUN.jsonl      the rig check

A corpus run is scored by October's score.py, unchanged: WER, PER,
capitalisation, word delay, Stop to final, backlog, processing per audio second
and revised utterances. Under a change of pace the reference word times are
scaled by the same factor. Two kinds of run have no October counterpart:

  one long dictation  WER of the whole session, and for each ten minutes of it
                      the errors, the time of a call and the backlog
  no speech           the words typed for each clip; the right number is 0
"""
import argparse
import json
import lzma
import pathlib
import sys
import tempfile

import numpy as np

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "engine-benchmark-2026-10/harness"))
import score as october  # noqa: E402

PACKET_S = 0.1


def read(path):
    opener = lzma.open if path.suffix == ".xz" else open
    with opener(path, "rt") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def name_of(path):
    return path.name.removesuffix(".xz").removesuffix(".jsonl")


def extras(path, lines):
    header = lines[0]["header"]
    footer = next((line["footer"] for line in lines if "footer" in line), {})
    return {"name": name_of(path), "condition": header.get("condition", ""), "busy": header.get("busy", 0),
            "every": header.get("every", 1), "modelSha256": header["modelSha256"],
            "loadAverage": [header.get("loadAverageAtStart"), footer.get("loadAverageAtEnd")],
            "gaveUp": footer.get("gaveUp", False), "complete": bool(footer), "started": header.get("started")}


def corpus_run(path, lines, corpus, alignment, scratch):
    records = [line for line in lines if "id" in line]
    scale = records[0].get("timeScale", 1.0) if records else 1.0
    if scale != 1.0:
        alignment = {key: [[w[0] * scale, w[1] * scale, w[2]] for w in words] for key, words in alignment.items()}
    plain = scratch / (name_of(path) + ".jsonl")
    plain.write_text("".join(json.dumps(line) + "\n" for line in lines))
    result = october.score(plain, corpus, alignment)
    words = sum(len(october.normal(record["final"])) for record in records)
    result.update(extras(path, lines), wordsTyped=words)
    return result


def distance_table(ref, hyp):
    """Levenshtein costs of every prefix pair, a row at a time."""
    codes = {}
    r = np.array([codes.setdefault(word, len(codes)) for word in ref], dtype=np.int64)
    h = np.array([codes.setdefault(word, len(codes)) for word in hyp], dtype=np.int64)
    columns = np.arange(len(h) + 1, dtype=np.int64)
    table = np.empty((len(r) + 1, len(h) + 1), dtype=np.int32)
    table[0] = columns
    for i in range(1, len(r) + 1):
        previous = table[i - 1].astype(np.int64)
        best = np.empty(len(h) + 1, dtype=np.int64)
        best[0] = i
        best[1:] = np.minimum(previous[:-1] + (h != r[i - 1]), previous[1:] + 1)
        # A run of insertions costs one each: min over k <= j of best[k] + (j - k).
        table[i] = np.minimum.accumulate(best - columns) + columns
    return table, r, h


def errors_by_reference_word(ref, hyp):
    """For each reference word, the errors charged to it; insertions go to the word before."""
    table, r, h = distance_table(ref, hyp)
    charged = np.zeros(len(ref) + 1, dtype=np.int64)
    i, j = len(r), len(h)
    while i or j:
        if i and j and table[i, j] == table[i - 1, j - 1] + (r[i - 1] != h[j - 1]):
            charged[i] += int(r[i - 1] != h[j - 1])
            i, j = i - 1, j - 1
        elif i and table[i, j] == table[i - 1, j] + 1:
            charged[i] += 1
            i -= 1
        else:
            charged[i] += 1
            j -= 1
    return charged, int(table[len(r), len(h)])


def long_run(path, lines, corpus):
    record = next(line for line in lines if "id" in line)
    footer = next((line["footer"] for line in lines if "footer" in line), {})
    seconds = record["seconds"]
    # The reference, word by word, with the minute each word's utterance began in.
    ref, minute_of, clock, order = [], [], 0.0, list(corpus)
    for k in range(record["joined"]):
        entry = corpus[order[k % len(order)]]
        words = october.normal(entry["ref"])
        ref += words
        minute_of += [clock / 60] * len(words)
        clock += entry["seconds"]
    hyp = october.normal(record["final"])
    charged, total = errors_by_reference_word(ref, hyp)
    end, buckets = 0.0, {}
    for step in record["steps"]:
        k, ms = step[0], step[1]
        arrival = min((k + 1) * PACKET_S, seconds)
        end = max(arrival, end) + ms / 1000
        bucket = buckets.setdefault(int(arrival // 600), dict(calls=[], backlog=0.0, errors=0, words=0))
        bucket["calls"].append(ms)
        bucket["backlog"] = max(bucket["backlog"], end - arrival)
    for index, minute in enumerate(minute_of):
        bucket = buckets[min(int(minute // 10), max(buckets))]
        bucket["words"] += 1
        bucket["errors"] += int(charged[index + 1]) + (int(charged[0]) if index == 0 else 0)
    compute = sum(step[1] for step in record["steps"]) / 1000 + record["endMs"] / 1000
    memory = [[round((k + 1) * PACKET_S / 60, 1), round(kb / 1024, 1)] for k, kb in record.get("rssKb", []) if kb]
    result = {"kind": "long", "minutes": round(seconds / 60, 1), "utterancesJoined": record["joined"],
              "wer": round(100 * total / max(1, len(ref)), 2), "referenceWords": len(ref), "errors": total,
              "computePerAudio": round(compute / seconds, 3), "revisions": record["violations"],
              "stopToFinalS": round(max(seconds, end) - seconds + record["endMs"] / 1000, 3),
              "byTenMinutes": [{"from": 10 * key, "wer": round(100 * b["errors"] / max(1, b["words"]), 2),
                                "words": b["words"], "callMsP50": october.percentile(b["calls"], 0.5),
                                "callMsP95": october.percentile(b["calls"], 0.95),
                                "callMsMax": october.percentile(b["calls"], 1.0), "backlogMaxS": round(b["backlog"], 3)}
                               for key, b in sorted(buckets.items())],
              "rssMbFirst": memory[0][1] if memory else None, "rssMbLast": memory[-1][1] if memory else None,
              "rssMbPeak": footer.get("peakRssMb"), "rssMbByMinute": memory[::5]}
    result.update(extras(path, lines))
    return result


def no_speech(path, lines):
    clips = []
    for record in (line for line in lines if "id" in line):
        compute = sum(step[1] for step in record["steps"]) / 1000 + record["endMs"] / 1000
        clips.append({"clip": record["id"], "seconds": record["seconds"], "wordsTyped": len(record["final"].split()),
                      "text": record["final"], "revised": record["violations"] > 0,
                      "computePerAudio": round(compute / record["seconds"], 3)})
    result = {"kind": "nospeech", "clips": clips, "wordsTyped": sum(clip["wordsTyped"] for clip in clips)}
    result.update(extras(path, lines))
    return result


def same_text(october_run, run):
    theirs = {line["id"]: line["final"] for line in read(october_run) if "id" in line}
    ours = {line["id"]: line["final"] for line in read(run) if "id" in line}
    shared = sorted(set(theirs) & set(ours))
    different = [key for key in shared if theirs[key] != ours[key]]
    folded = [key for key in different if october.normal(theirs[key]) != october.normal(ours[key])]
    print(f"{len(shared)} utterances in both ({len(theirs)} October, {len(ours)} here); "
          f"{len(shared) - len(different)} with identical final text, {len(different)} different, "
          f"{len(folded)} of them different after normalising")
    for key in different[:8]:
        print(f"  {key}\n    October: {theirs[key]}\n    here:    {ours[key]}")
    return 0 if not different and len(shared) == len(theirs) else 1


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("runs", nargs="*", type=pathlib.Path)
    parser.add_argument("--corpus", type=pathlib.Path)
    parser.add_argument("--align", type=pathlib.Path, help="October's parakeet-offline run, with word times")
    parser.add_argument("--out", type=pathlib.Path)
    parser.add_argument("--same-text", type=pathlib.Path, help="an October run to compare one run's final text with")
    args = parser.parse_args()
    if args.same_text:
        return same_text(args.same_text, args.runs[0])
    corpus = {e["id"]: e for e in map(json.loads, (args.corpus / "manifest.jsonl").read_text().splitlines()) if e}
    alignment = {line["id"]: line["words"] for line in read(args.align) if "words" in line} if args.align else {}
    results = []
    with tempfile.TemporaryDirectory() as scratch:
        for path in args.runs:
            lines = read(path)
            header = lines[0]["header"]
            records = [line for line in lines if "id" in line]
            if header.get("joinMinutes"):
                results.append(long_run(path, lines, corpus))
            elif records and records[0]["set"] == "nonspeech":
                results.append(no_speech(path, lines))
            else:
                results.append(corpus_run(path, lines, corpus, alignment, pathlib.Path(scratch)))
    if args.out:
        args.out.write_text(json.dumps(results, indent=1) + "\n")
    print(f"{'run':30} {'utts':>4} {'WER':>6} {'PER':>5} {'Cap':>5} {'delay p50/p90 s':>16} {'stop p50':>8} "
          f"{'backlog max':>11} {'>3s':>4} {'CPU/audio':>9} {'revised':>7} {'RSS MB':>7}")
    for r in results:
        if r.get("kind") == "long":
            print(f"{r['name']:30} {r['minutes']} min: WER {r['wer']}, CPU/audio {r['computePerAudio']}, "
                  f"revisions {r['revisions']}, RSS {r['rssMbFirst']} -> {r['rssMbLast']} MB")
            for b in r["byTenMinutes"]:
                print(f"    from {b['from']:>2} min: WER {b['wer']:>5}  call p50 {b['callMsP50']} p95 {b['callMsP95']} "
                      f"max {b['callMsMax']} ms  backlog max {b['backlogMaxS']} s")
        elif r.get("kind") == "nospeech":
            print(f"{r['name']:30} words typed for no speech: {r['wordsTyped']}")
            for clip in r["clips"]:
                print(f"    {clip['clip']:14} {clip['wordsTyped']:>3} words  {clip['text'][:80]!r}")
        else:
            delay = f"{r['wordDelayS']['p50']}/{r['wordDelayS']['p90']}"
            mark = " gave up" if r["gaveUp"] else ("" if r["complete"] else " INCOMPLETE")
            print(f"{r['name']:30} {r['utterances']:>4} {r['wer']:>6} {r['per']:>5} {r['capitalisationErrorRate']:>5} "
                  f"{delay:>16} {r['stopToFinalS']['p50']!s:>8} {r['backlogS']['max']!s:>11} {r['backlogS']['over3s']:>4} "
                  f"{r['computePerAudio']:>9} {r['revisedUtterances']:>7} {r['peakRssMb']!s:>7}{mark}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
