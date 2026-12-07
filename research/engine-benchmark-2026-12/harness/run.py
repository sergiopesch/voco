#!/usr/bin/env python3
"""TEST ONLY: run one engine configuration over the benchmark corpus.

  run.py CONFIG --out FILE.jsonl [--threads N] [--every N] [--condition NAME=VALUE]
                [--busy N] [--give-up-over X] [--join-minutes M | --nonspeech]

Feeds each utterance in 100 ms packets, as VOCO's worker receives them, as fast
as the engine takes them, and records each call's time and the pasteable text
whenever it changes. October's score.py replays those times on a real-time
clock. One configuration per process.

  --condition     a stress condition of stress.py, such as pink=10 or tempo=1.25
  --busy N        N busy loops run beside the engine for the whole run
  --give-up-over  stop once processing time passes X times the audio of every
                  chosen utterance: the run's ratio can no longer be X or less
  --join-minutes  the corpus joined into one dictation of that length
  --nonspeech     the no-speech clips instead of the corpus
"""
import argparse
import hashlib
import json
import os
import pathlib
import sys
import time

import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import engines  # noqa: E402
import stress  # noqa: E402

ROOT = pathlib.Path(os.environ.get("BENCH_ROOT", "/opt/bench"))
VOCO_RUNTIME = os.environ.get("VOCO_RUNTIME", "/voco-speech")
TC_SOURCE = os.environ.get("TC_SOURCE", "/tc")
MODELS = {
    "voco": pathlib.Path(VOCO_RUNTIME) / "models/nemotron-speech-streaming-en-0.6b.q8_0.gguf",
    "nemotron-en": ROOT / "models/nemotron-speech-streaming-en-0.6b-Q8_0.gguf",
    "unified-en": ROOT / "models/parakeet-unified-en-0.6b-Q8_0.gguf",
    "labs-unified": ROOT / "models/nemotron-labs-unified-asr-0.6b-Q8_0.gguf",
    "moonshine-medium": ROOT / "models/moonshine-streaming-medium-Q8_0.gguf",
    "cohere-nano": ROOT / "models/cohere-transcribe-2.0-nano-Q8_0.gguf",
    "cohere-2b": ROOT / "models/cohere-transcribe-2.0-Q8_0.gguf",
}
FRAME_MS = 80  # one encoder frame of the FastConformer models


def buffered(chunk, right, left=70):
    """NVIDIA's (L, C, R) buffered-streaming tuples, in encoder frames."""
    return lambda tc: tc.ParakeetBufferedStreamOptions(left_ms=left * FRAME_MS, chunk_ms=chunk * FRAME_MS,
                                                       right_ms=right * FRAME_MS)


CONFIGS = {
    "voco-r6": ("voco", "voco", dict(context=6)),
    "voco-r1": ("voco", "voco", dict(context=1)),
    "tc-nemotron-r6": ("stream", "nemotron-en", dict(family=lambda tc: tc.ParakeetStreamOptions(att_context_right=6))),
    "moonshine-medium": ("stream", "moonshine-medium", {}),
    "moonshine-medium-stable": ("stream", "moonshine-medium", dict(commit="stable_prefix", view="committed")),
    "cohere-nano-offline": ("offline", "cohere-nano", dict(language="en")),
    "cohere-2b-offline": ("offline", "cohere-2b", dict(language="en")),
    "unified-en-offline": ("offline", "unified-en", {}),
    "labs-unified-offline": ("offline", "labs-unified", dict(language="en")),
}
for left, chunk, right in ((70, 2, 2), (70, 2, 4), (70, 2, 5), (70, 7, 7), (70, 13, 13), (30, 2, 5), (30, 7, 7)):
    setting = f"c{chunk}-r{right}" if left == 70 else f"l{left}-c{chunk}-r{right}"
    window = dict(left=left, chunk=chunk, right=right)
    CONFIGS[f"unified-en-{setting}"] = ("stream", "unified-en", dict(family=buffered(chunk, right, left), **window))
    CONFIGS[f"labs-unified-{setting}"] = ("stream", "labs-unified",
                                          dict(family=buffered(chunk, right, left), language="en", **window))


def peak_rss_mb(engine):
    if isinstance(engine, engines.VocoWorker):
        engine.rss_kb()
        return round(engine.peak_rss_kb / 1024, 1)
    for line in pathlib.Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmHWM:"):
            return round(int(line.split()[1]) / 1024, 1)
    return None


def build(name, threads, rate):
    kind, model, options = CONFIGS[name]
    if kind == "voco":
        return engines.VocoWorker(VOCO_RUNTIME, options["context"], threads, rate)
    tc = engines.transcribe_cpp(TC_SOURCE)
    if kind == "stream":
        return engines.TcStream(tc, str(MODELS[model]), threads,
                                **{k: v for k, v in options.items() if k not in ("left", "chunk", "right")})
    return engines.TcOffline(tc, str(MODELS[model]), threads, **options)


def utterance(engine, audio, rate, keep_text=True, sample=None):
    """One dictation. With keep_text off, a long one records lengths, not every text."""
    packet = rate // 10
    steps, last, violations = [], "", 0
    started = time.perf_counter()
    engine.begin()
    for k, offset in enumerate(range(0, len(audio), packet)):
        t0 = time.perf_counter()
        text = engine.push(audio[offset:offset + packet])
        ms = (time.perf_counter() - t0) * 1000
        if text != last:
            violations += 0 if text.startswith(last) else 1
            steps.append([k, round(ms, 3), text if keep_text else len(text)])
            last = text
        else:
            steps.append([k, round(ms, 3)])
        if sample and k % 600 == 599:
            sample(k)
    t0 = time.perf_counter()
    final = engine.end()
    end_ms = (time.perf_counter() - t0) * 1000
    violations += 0 if final.startswith(last) else 1
    return {"steps": steps, "endMs": round(end_ms, 3), "final": final, "violations": violations,
            "wallMs": round((time.perf_counter() - started) * 1000, 1)}


def busy_loops(count):
    children = []
    for _ in range(count):
        pid = os.fork()
        if pid == 0:
            while True:
                pass
        children.append(pid)
    return children


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("config", choices=sorted(CONFIGS))
    parser.add_argument("--corpus", type=pathlib.Path, default=ROOT / "corpus")
    parser.add_argument("--out", required=True, type=pathlib.Path)
    parser.add_argument("--every", type=int, default=1, help="take every Nth utterance of each set")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--condition", default="")
    parser.add_argument("--busy", type=int, default=0)
    parser.add_argument("--give-up-over", type=float, default=0)
    parser.add_argument("--join-minutes", type=float, default=0)
    parser.add_argument("--nonspeech", action="store_true")
    args = parser.parse_args()
    manifest = [json.loads(line) for line in (args.corpus / "manifest.jsonl").read_text().splitlines() if line]
    total = len(manifest)
    load = lambda index: np.fromfile(args.corpus / f"{manifest[index]['id']}.f32", dtype=np.float32)  # noqa: E731
    chosen = list(range(total))
    if args.every > 1:
        by_set = {}
        for index in chosen:
            by_set.setdefault(manifest[index]["set"], []).append(index)
        chosen = [index for indexes in by_set.values() for index in indexes[::args.every]]
    rate = int(args.condition.partition("=")[2]) if args.condition.startswith("rate=") else engines.RATE
    kind, model, options = CONFIGS[args.config]
    digest = hashlib.sha256(MODELS[model].read_bytes()).hexdigest()
    t0 = time.perf_counter()
    engine = build(args.config, args.threads, rate)
    load_ms = (time.perf_counter() - t0) * 1000
    cpu = next(line.split(":", 1)[1].strip() for line in pathlib.Path("/proc/cpuinfo").read_text().splitlines()
               if line.startswith("model name"))
    header = {"config": args.config, "kind": kind, "model": model, "modelSha256": digest,
              "options": {k: v for k, v in options.items() if not callable(v)}, "threads": args.threads,
              "paced": False, "condition": args.condition, "busy": args.busy, "every": args.every,
              "joinMinutes": args.join_minutes, "giveUpOver": args.give_up_over, "loadMs": round(load_ms, 1), "cpu": cpu, "cpus": os.cpu_count(),
              "loadAverageAtStart": os.getloadavg()[0], "utterances": len(chosen),
              "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    def prepared(index):
        audio, _, scale = stress.apply(args.condition, load(index), manifest[index]["id"], index, load, total)
        return audio, scale

    warm = utterance(engine, prepared(chosen[0])[0], rate)  # VOCO warms its worker before readiness
    header["warmupWallMs"] = warm["wallMs"]
    children = busy_loops(args.busy)
    gave_up = False
    budget_ms = args.give_up_over * 1000 * sum(manifest[index]["seconds"] for index in chosen)
    spent_ms = 0.0
    try:
        with open(args.out, "w") as out:
            if args.nonspeech:
                clips = stress.nonspeech()
                header["utterances"] = len(clips)
                out.write(json.dumps({"header": header}) + "\n")
                for name, audio in clips.items():
                    result = utterance(engine, audio, rate)
                    result.update(id=name, set="nonspeech", seconds=len(audio) / rate)
                    out.write(json.dumps(result) + "\n")
            elif args.join_minutes:
                pieces, refs, seconds, index = [], [], 0.0, 0
                while seconds < args.join_minutes * 60:
                    entry = manifest[chosen[index % len(chosen)]]
                    pieces.append(load(chosen[index % len(chosen)]))
                    refs.append(entry["ref"])
                    seconds += len(pieces[-1]) / engines.RATE
                    index += 1
                header["utterances"] = 1
                out.write(json.dumps({"header": header}) + "\n")
                samples = []
                sample = (lambda k: samples.append([k, engine.rss_kb()])) if isinstance(engine, engines.VocoWorker) else None
                result = utterance(engine, np.concatenate(pieces), rate, keep_text=False, sample=sample)
                result.update(id=f"joined-{args.join_minutes:g}min", set="joined", seconds=round(seconds, 3),
                              joined=index, ref=" ".join(refs), rssKb=samples)
                out.write(json.dumps(result) + "\n")
            else:
                out.write(json.dumps({"header": header}) + "\n")
                for done, index in enumerate(chosen):
                    entry = manifest[index]
                    audio, scale = prepared(index)
                    result = utterance(engine, audio, rate)
                    result.update(id=entry["id"], set=entry["set"], seconds=round(len(audio) / rate, 3), timeScale=scale)
                    out.write(json.dumps(result) + "\n")
                    out.flush()
                    if done % 50 == 0:
                        print(f"{args.out.stem}: {done + 1}/{len(chosen)}", flush=True)
                    spent_ms += sum(step[1] for step in result["steps"]) + result["endMs"]
                    if args.give_up_over and spent_ms > budget_ms:
                        gave_up = True
                        break
            out.write(json.dumps({"footer": {"peakRssMb": peak_rss_mb(engine), "loadAverageAtEnd": os.getloadavg()[0],
                                             "gaveUp": gave_up,
                                             "finished": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}}) + "\n")
    finally:
        for pid in children:
            os.kill(pid, 9)
        engine.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
