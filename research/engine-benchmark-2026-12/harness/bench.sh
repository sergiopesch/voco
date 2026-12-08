#!/usr/bin/env bash
# TEST ONLY: run one harness command in the benchmark container, with no network.
#   bench.sh run CONFIG OUT [run.py options]     -> $BENCH/results/OUT.jsonl, $BENCH/logs/OUT.log
#   bench.sh py SCRIPT [args]                    -> any Python script, paths as the container sees them
#   bench.sh sh COMMAND [args]                   -> any command
#
# BENCH        the benchmark folder: corpus/, models/, results/, logs/        (mounted at /opt/bench)
# VOCO_REPO    a VOCO checkout with its speech runtime provisioned            (research/ at /research)
# VOCO_SPEECH  the speech payload the current engine runs from                (default: $VOCO_REPO/runtime/speech)
# TC_ROOT      src/transcribe.cpp and build/avx2 of build-transcribe-cpp.sh   (mounted at /tc and /tc-build)
set -uo pipefail
B=${BENCH:?set BENCH to the benchmark folder}
REPO=${VOCO_REPO:?set VOCO_REPO to a VOCO checkout}
TC=${TC_ROOT:?set TC_ROOT to the transcribe.cpp folder}
H=/research/engine-benchmark-2026-12/harness
box() {
  podman run --rm --network=none -v "$B":/opt/bench -v "$REPO/research":/research:ro \
    -v "${VOCO_SPEECH:-$REPO/runtime/speech}":/voco-speech:ro -v "$TC/src/transcribe.cpp":/tc:ro -v "$TC/build/avx2":/tc-build:ro \
    -e TRANSCRIBE_LIBRARY=/tc-build/src/libtranscribe.so -e LD_LIBRARY_PATH=/tc-build/src:/tc-build/ggml/src \
    -e PYTHONDONTWRITEBYTECODE=1 localhost/voco-engine-bench:1 "$@"
}
case ${1:-} in
  run) config=$2 out=$3; shift 3
       mkdir -p "$B/${RESULTS:-results}" "$B/logs"
       box /opt/venv/bin/python $H/run.py "$config" --out "/opt/bench/${RESULTS:-results}/$out.jsonl" "$@" > "$B/logs/$out.log" 2>&1 ;;
  py)  shift; box /opt/venv/bin/python "$@" ;;
  sh)  shift; box "$@" ;;
  *)   sed -n '2,5p' "$0"; exit 2 ;;
esac
