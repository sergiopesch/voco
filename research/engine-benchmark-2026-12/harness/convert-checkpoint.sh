#!/usr/bin/env bash
# TEST ONLY: convert one of NVIDIA's .nemo checkpoints to the Q8 GGUF that VOCO's
# runtime loads, with NVIDIA's own converter at the NeMo-Speech.cpp commit VOCO
# pins, in a container with no network. The checkpoint is a pickle, so the
# container sees only the checkpoint, the converter and the output folder.
#   convert-checkpoint.sh NEMO_SPEECH_SRC CHECKPOINT.nemo OUT.gguf
# NEMO_SPEECH_SRC is a checkout of https://github.com/NVIDIA/NeMo-Speech.cpp at
# a5b6953c4a579a2bbd1c0913ad8a85c2a4d99953.
set -euo pipefail
src=$(realpath "${1:?give the NeMo-Speech.cpp checkout}")
nemo=$(realpath "${2:?give the .nemo checkpoint}")
out=${3:?give the GGUF to write}
commit=a5b6953c4a579a2bbd1c0913ad8a85c2a4d99953
[[ $(git -C "$src" rev-parse HEAD) == "$commit" ]] || { echo "$src is not at $commit" >&2; exit 1; }
[[ ! -e $out ]] || { echo "$out exists" >&2; exit 1; }
mkdir -p "$(dirname "$out")"
folder=$(realpath "$(dirname "$out")")
podman run --rm --network=none -v "$src":/nemo-speech:ro -v "$nemo":/in/checkpoint.nemo:ro -v "$folder":/out \
  -w /nemo-speech -e PYTHONDONTWRITEBYTECODE=1 -e HOME=/tmp localhost/voco-engine-convert:1 \
  /opt/convert/bin/python convert_model.py /in/checkpoint.nemo --outfile "/out/$(basename "$out")" --outtype q8_0 --q8-layout block
sha256sum "$out"
