#!/usr/bin/env bash
# TEST ONLY: the benchmark's downloads, each from a pinned revision and checked
# against the SHA-256 the study ran: October's corpus archives, the candidates'
# GGUF files for transcribe.cpp, and NVIDIA's two checkpoints of VOCO's model.
#   fetch.sh DIR          -> DIR/downloads and DIR/models (about 13 GB)
set -euo pipefail
B=${1:?give the benchmark folder}
hf=https://huggingface.co
mkdir -p "$B/downloads" "$B/models"
get() {  # url file sha256
  local url=$1 out=$2 want=$3
  if [[ ! -s $out ]]; then
    curl --fail --location --retry 8 --retry-delay 5 --retry-all-errors --silent --show-error -C - -o "$out.part" "$url"
    mv "$out.part" "$out"
  fi
  [[ $(sha256sum "$out" | cut -d' ' -f1) == "$want" ]] || { echo "$out: SHA-256 differs from the pin" >&2; exit 1; }
  echo "ok $(basename "$out")"
}
d=$B/downloads
get https://www.openslr.org/resources/12/test-clean.tar.gz "$d/test-clean.tar.gz" 39fde525e59672dc6d1551919b1478f724438a95aa55f874b576be21967e6c23
get https://www.openslr.org/resources/12/test-other.tar.gz "$d/test-other.tar.gz" d09c181bba5cf717b3dee7d4d592af11a3ee3a09e08ae025c5506f6ebe961c29
get https://www.openslr.org/resources/145/manifests.tar.gz "$d/librispeech-pc-manifests.tar.gz" 96d4eae2222b29b66437a21959252419bcd4762e5042e71e023790171054d1c0
fleurs=$hf/datasets/google/fleurs/resolve/70bb2e84b976b7e960aa89f1c648e09c59f894dd/data/en_us
get "$fleurs/audio/test.tar.gz" "$d/fleurs-en_us-test.tar.gz" d9c2e37b41aacd41bc283554a0a82b5476b36887049774ecb2819dcaaa55a356
get "$fleurs/test.tsv" "$d/fleurs-en_us-test.tsv" 74c046239374deeb60fa63f258f907388093a32bcaa3140965f70ef05c79f7ca
get "$hf/datasets/facebook/voxpopuli/resolve/42f01879c780b4a2e90ec0b4f616c2ece526e4f1/en/test-00000-of-00001.parquet" \
  "$d/voxpopuli-en-test.parquet" 02cc7290425ddb95beeabda1d1e81e5e068cd7a25380bcf1fb69071b62610ffa

model() {  # name revision sha256: handy-computer's Q8 GGUF for transcribe.cpp
  get "$hf/handy-computer/$1-gguf/resolve/$2/$1-Q8_0.gguf" "$B/models/$1-Q8_0.gguf" "$3"
}
model parakeet-unified-en-0.6b 843b1b175ace04f5a89d379c79e2518c0d065b25 4b50b6dd862bf6e346929aaf4f5eaacec003bfa3f56462d6c874b41ef2f38795
model nemotron-labs-unified-asr-0.6b b4e9896606dea32ab54d35ad8751e54864fb1af2 53af479a0b724cf53a4c60931bac1808f5cee6d3c0fe52bbd29a310ad8fd662c
model nemotron-speech-streaming-en-0.6b 7df420cc3fb915a3b334560dac712af44fc41ef5 90d8c89714cd31efc88be62a40c6b2bea57e0cc2063af1ffe2c28f1a228ca110
model moonshine-streaming-medium 56302cde2ae162d1357a833d91775bcd06e91e1b f7c9564249b508f6012927ec4f9e536087da53a7047f858ca9975bea5f75299e
model cohere-transcribe-2.0 c5ee570b152bafdede71a08da15a10526d889209 5541edf296d1c2eac72aa299d653ad750dc1161c8986e1a3df560c3f1507d9ca
model cohere-transcribe-2.0-nano e964315c3683c5c767418452ccce0819f455ac11 2afb16bce03e75f2c25aefc3dbc0eaba8734a98a6ddb3bba50147d6b6fcbcd89

# NVIDIA's checkpoints of nemotron-speech-streaming-en-0.6b: March 2026 is the one
# VOCO ships (MODEL-IDENTITY.json), January 2026 the one on the repository's
# nemotron-speech-streaming-jan2026 branch.
nvidia=$hf/nvidia/nemotron-speech-streaming-en-0.6b/resolve
get "$nvidia/ebe59e5a817142986528bbbee5dba8db7b38ed50/nemotron-speech-streaming-en-0.6b.nemo" "$d/nemotron-en-march2026.nemo" \
  283638054c44f6794e74fe9af9048d78a6d9d6c058c12131856c7859a62ac9cd
get "$nvidia/c0acae9cc4163ab0d45cd403fbecbcb0635ee685/nemotron-speech-streaming-en-0.6b.nemo" "$d/nemotron-en-jan2026.nemo" \
  8aa8b21fb8a5b7d06dd05b4c57351fdee68a925c29ac3fccbecb8e5d77455cc2
echo done
