#!/usr/bin/env python3
"""Build libvoco_fix.so, the search that hears a fix, against the shipped runtime.

It uses the C++ classes inside libnemo_speech_asr.so, so it is compiled with the
headers of the very commits build.py names, exported from a clone and patched as
there, and linked to the libraries that are in --runtime already. The runtime
itself stays as it is.
"""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from build import GGML, HERE, NEMO, PATCHES, archive, digest

SPEECH = HERE.parent / "speech"
SOURCE = SPEECH / "fix_search.cpp"
LIBRARY, RECEIPT = "libvoco_fix.so", "FIX-BUILD.json"
HEADERS = ("include", "src", "ggml/include", "src/asr", "src/asr/decoders", "src/asr/diar", "src/asr/encoder",
           "src/asr/features", "src/asr/pnc", "src/asr/postproc", "src/asr/vad", "src/common",
           "src/common/text_normalization", "src/core", "src/runtime/ggml", "src/speech")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path, help="NeMo-Speech.cpp Git clone with ggml submodule")
    parser.add_argument("--runtime", type=Path, default=SPEECH,
                        help="Folder with the provisioned lib/, which gets the library and its receipt")
    args = parser.parse_args()
    runtime = args.runtime.resolve()
    native = json.loads((runtime / "NATIVE-BUILD.json").read_text())
    if (native["revision"], native["ggmlRevision"]) != (NEMO, GGML):
        raise ValueError("The runtime was built from other commits than build.py names")
    for name in ("lib/libnemo_speech_asr.so", "lib/libggml-base.so.0.12.0"):
        if digest(runtime / name) != native["files"][name]:
            raise ValueError(f"The runtime differs from its receipt: {name}")
    with tempfile.TemporaryDirectory(prefix="voco-fix-") as folder:
        work = Path(folder)
        archive(args.source, NEMO, work / "source", work / "nemo.tar")
        archive(args.source / "ggml", GGML, work / "source/ggml", work / "ggml.tar")
        # The shipped libraries carry the patches, and one of them changes a class.
        for name, expected in PATCHES.items():
            if digest(HERE / name) != expected:
                raise ValueError(f"Patch identity mismatch: {name}")
            subprocess.run(["git", "apply", str(HERE / name)], cwd=work / "source", check=True)
        built = work / LIBRARY
        subprocess.run(
            ["c++", "-std=c++17", "-shared", "-fPIC", "-O2", "-Wall", "-Werror", "-march=x86-64", "-mtune=generic",
             f"-ffile-prefix-map={SPEECH}=/usr/src/voco-native/bridge", f"-ffile-prefix-map={work}=/usr/src/voco-native",
             *[f"-I{work / 'source' / name}" for name in HEADERS], str(SOURCE), "-L" + str(runtime / "lib"),
             "-lnemo_speech_asr", "-lggml-base", "-Wl,-rpath,$ORIGIN/lib", "-o", str(built)], check=True)
        content = built.read_bytes()
        if b"/home/" in content or str(work).encode() in content:
            raise ValueError("A build path leaked into the library")
        # A new file, never written in place: a running worker may have the old one mapped.
        (runtime / LIBRARY).unlink(missing_ok=True)
        (runtime / LIBRARY).write_bytes(content)
        (runtime / LIBRARY).chmod(0o755)
    receipt = dict(schemaVersion=1, revision=NEMO, ggmlRevision=GGML, sourceSha256=digest(SOURCE),
                   compiler=subprocess.check_output(["c++", "--version"], text=True).splitlines()[0],
                   sha256=digest(runtime / LIBRARY))
    (runtime / RECEIPT).write_text(json.dumps(receipt, indent=2) + "\n")
    print(json.dumps({"library": str(runtime / LIBRARY), "sha256": receipt["sha256"]}))


if __name__ == "__main__":
    main()
