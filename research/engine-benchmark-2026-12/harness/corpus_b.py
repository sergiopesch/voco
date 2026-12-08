#!/usr/bin/env python3
"""TEST ONLY: a held-out corpus from October's pinned downloads.

  corpus_b.py --downloads DIR --out DIR

The same four sources and the same sizes of step as October's corpus.py, shifted
so that no utterance is shared with it:

  ls-clean   LibriSpeech-PC test-clean, every 24th utterance from the 13th
  ls-other   LibriSpeech-PC test-other, every 36th utterance from the 19th
  fleurs     FLEURS en_us test, every 5th sentence ID from the 3rd, its lowest file name
  voxpopuli  VoxPopuli en test, first 3-20 s utterance of the 61st to 120th speakers
"""
import argparse
import csv
import io
import json
import pathlib
import sys
import tarfile

import soundfile as sf

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "engine-benchmark-2026-10/harness"))
import corpus as october  # noqa: E402


def librispeech(downloads, out, entries):
    with tarfile.open(downloads / "librispeech-pc-manifests.tar.gz") as manifests:
        texts = {}
        for member in manifests.getmembers():
            name = member.name.rsplit("/", 1)[-1]
            for split in ("test-clean", "test-other"):
                if member.isfile() and split in name and name.endswith(".json"):
                    for line in manifests.extractfile(member).read().decode().splitlines():
                        if line.strip():
                            row = json.loads(line)
                            texts.setdefault(split, {})[pathlib.Path(row["audio_filepath"]).stem] = row["text"]
    for split, step, label in (("test-clean", 24, "ls-clean"), ("test-other", 36, "ls-other")):
        chosen = sorted(texts[split])[step // 2::step]
        wanted = set(chosen)
        originals, audio = {}, {}
        with tarfile.open(downloads / f"{split}.tar.gz") as archive:
            for member in archive:
                name = member.name.rsplit("/", 1)[-1]
                if name.endswith(".trans.txt"):
                    for line in archive.extractfile(member).read().decode().splitlines():
                        utt, _, text = line.partition(" ")
                        if utt in wanted:
                            originals[utt] = text
                elif name.endswith(".flac") and name[:-5] in wanted:
                    data, rate = sf.read(io.BytesIO(archive.extractfile(member).read()), dtype="float32")
                    audio[name[:-5]] = october.to_16k_mono(data, rate)
        for utt in chosen:
            october.write(out, entries, {"id": f"{label}-{utt}", "set": label, "speaker": utt.split("-")[0],
                                         "ref": originals[utt], "ref_pc": texts[split][utt]}, audio[utt])


def fleurs(downloads, out, entries):
    with open(downloads / "fleurs-en_us-test.tsv", newline="") as stream:
        rows = list(csv.reader(stream, delimiter="\t", quoting=csv.QUOTE_NONE))
    by_sentence = {}
    for row in rows:
        by_sentence.setdefault(int(row[0]), []).append(row)
    chosen = {}
    for sentence in sorted(by_sentence)[2::5]:
        row = min(by_sentence[sentence], key=lambda r: r[1])
        chosen[row[1]] = row
    with tarfile.open(downloads / "fleurs-en_us-test.tar.gz") as archive:
        for member in archive:
            name = member.name.rsplit("/", 1)[-1]
            if name in chosen:
                row = chosen[name]
                data, rate = sf.read(io.BytesIO(archive.extractfile(member).read()), dtype="float32")
                october.write(out, entries, {"id": f"fleurs-{row[0]}-{name[:-4]}", "set": "fleurs", "speaker": "unknown",
                                             "ref": row[2], "ref_pc": row[2]}, october.to_16k_mono(data, rate))
    missing = set(chosen) - {e["id"].split("-", 2)[2] + ".wav" for e in entries if e["set"] == "fleurs"}
    if missing:
        raise SystemExit(f"FLEURS audio missing for {sorted(missing)[:3]}")


def voxpopuli(downloads, out, entries):
    import pyarrow.parquet as pq
    table = pq.read_table(downloads / "voxpopuli-en-test.parquet").to_pylist()
    by_speaker = {}
    for row in sorted(table, key=lambda r: r["audio_id"]):
        if not (row.get("raw_text") or "").strip():
            continue
        data, rate = sf.read(io.BytesIO(row["audio"]["bytes"]), dtype="float32")
        speaker = row["speaker_id"]
        if 3 <= len(data) / rate <= 20 and speaker not in by_speaker:
            by_speaker[speaker] = (row, october.to_16k_mono(data, rate))
    for speaker in sorted(by_speaker, key=lambda s: int(s) if str(s).isdigit() else 10**9)[60:120]:
        row, audio = by_speaker[speaker]
        october.write(out, entries, {"id": f"voxpopuli-{row['audio_id']}", "set": "voxpopuli", "speaker": str(speaker),
                                     "ref": row["raw_text"], "ref_pc": row["raw_text"]}, audio)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--downloads", required=True, type=pathlib.Path)
    parser.add_argument("--out", required=True, type=pathlib.Path)
    parser.add_argument("--not-in", type=pathlib.Path, help="October's manifest: fail if any utterance is shared")
    args = parser.parse_args()
    for name, expected in october.DOWNLOADS.items():
        if october.sha256(args.downloads / name) != expected:
            raise SystemExit(f"{name}: SHA-256 differs from October's pin")
    args.out.mkdir(parents=True, exist_ok=False)
    entries = []
    librispeech(args.downloads, args.out, entries)
    fleurs(args.downloads, args.out, entries)
    voxpopuli(args.downloads, args.out, entries)
    if args.not_in:
        theirs = {json.loads(line)["id"] for line in args.not_in.read_text().splitlines() if line}
        shared = theirs & {entry["id"] for entry in entries}
        if shared:
            raise SystemExit(f"{len(shared)} utterances are in both corpora, such as {sorted(shared)[:3]}")
    (args.out / "manifest.jsonl").write_text("".join(json.dumps(entry) + "\n" for entry in entries))
    summary = {}
    for entry in entries:
        item = summary.setdefault(entry["set"], {"utterances": 0, "minutes": 0.0, "speakers": set()})
        item["utterances"] += 1
        item["minutes"] += entry["seconds"] / 60
        item["speakers"].add(entry["speaker"])
    print(json.dumps({k: {"utterances": v["utterances"], "minutes": round(v["minutes"], 1),
                          "speakers": len(v["speakers"])} for k, v in summary.items()}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
