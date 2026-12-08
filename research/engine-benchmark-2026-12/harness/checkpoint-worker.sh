#!/usr/bin/env bash
# TEST ONLY: a copy of VOCO's speech payload that loads another checkpoint.
# VOCO's worker refuses any model but the one whose SHA-256 adapters.py names, so
# the copy differs from the payload in exactly two things: the model file, and
# that one digest line. Everything else, the runtime library included, is the
# payload's own bytes.
#   checkpoint-worker.sh SPEECH MODEL.gguf OUT     SPEECH is a provisioned runtime/speech
set -euo pipefail
speech=$(realpath "${1:?give the provisioned runtime/speech}")
model=$(realpath "${2:?give the GGUF to load}")
out=${3:?give the folder to create}
name=nemotron-speech-streaming-en-0.6b.q8_0.gguf
[[ ! -e $out ]] || { echo "$out exists" >&2; exit 1; }
mkdir -p "$out/models"
tar -C "$speech" --exclude="./models/$name" --exclude=__pycache__ -cf - . | tar -C "$out" -xf -
cp --reflink=auto "$model" "$out/models/$name"
digest=$(sha256sum "$out/models/$name" | cut -d' ' -f1)
grep -q "^MODEL_SHA256='[0-9a-f]\{64\}'$" "$out/adapters.py" || { echo "adapters.py has no MODEL_SHA256 line" >&2; exit 1; }
sed -i "s/^MODEL_SHA256='[0-9a-f]\{64\}'$/MODEL_SHA256='$digest'/" "$out/adapters.py"
echo "model $digest"
# The whole difference from the payload, for the record: one line.
diff -r -q -x "$name" -x __pycache__ "$speech" "$out" || true
diff "$speech/adapters.py" "$out/adapters.py" || true
