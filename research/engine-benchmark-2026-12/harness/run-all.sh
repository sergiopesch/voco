#!/usr/bin/env bash
# TEST ONLY: the December benchmark's plan, in stages. Resumable: a run whose
# record already ends with a footer is skipped. Timed runs go one at a time and
# accuracy-only runs go three at a time; both wait for mains power.
#
#   BENCH=... VOCO_REPO=... TC_ROOT=... run-all.sh [STAGE...]   (bench.sh says what each names)
#
# Stages: baseline screens candidates limits drift stress compare, which run by
# default, and checkpoint, Question 3's runs, which runs only when named: it
# needs $BENCH/corpus-b from corpus_b.py and the payloads $BENCH/voco-speech-march
# and $BENCH/voco-speech-jan from convert-checkpoint.sh and checkpoint-worker.sh.
# Results: $BENCH/results/<name>.jsonl, logs in $BENCH/logs, and one
# $BENCH/results/.<stage>.done marker per finished stage.
set -uo pipefail
B=${BENCH:?set BENCH to the benchmark folder}
R=$B/results
H=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
mkdir -p "$R" "$B/logs"
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$R/run-all.log"; }
complete() { grep -q '"footer"' "$R/$1.jsonl" 2>/dev/null; }
mains() { [[ $(cat /sys/class/power_supply/AC/online 2>/dev/null || echo 1) == 1 ]]; }
timed() {  # name config [run.py options]: alone, on mains
  local name=$1 config=$2; shift 2
  complete "$name" && return 0
  until mains; do log "on battery: waiting before $name"; sleep 60; done
  log "start $name (load $(cut -d' ' -f1 /proc/loadavg))"
  bash "$H/bench.sh" run "$config" "$name" "$@"
  log "done $name exit=$? (load $(cut -d' ' -f1 /proc/loadavg))"
}
batch() {  # lines of "name config options...", three at a time: their text doesn't depend on timing
  local line name config
  while read -r line; do
    [[ -n $line ]] || continue
    set -- $line; name=$1 config=$2; shift 2
    complete "$name" && continue
    while (( $(jobs -rp | wc -l) >= 3 )); do wait -n; done
    until mains; do log "on battery: waiting before $name"; sleep 60; done
    ( log "start $name"; bash "$H/bench.sh" run "$config" "$name" "$@"; log "done $name exit=$?" ) &
  done
  wait
}
ratio() {  # processing per audio second of a finished run
  /usr/bin/python3 - "$R/$1.jsonl" <<'EOF'
import json, sys
records = [json.loads(line) for line in open(sys.argv[1]) if '"id"' in line]
audio = sum(r["seconds"] for r in records)
print(round(sum(sum(s[1] for s in r["steps"]) + r["endMs"] for r in records) / 1000 / audio, 3) if audio else 99)
EOF
}
keeps_up() { complete "$1" && /usr/bin/python3 -c "import sys; sys.exit(0 if float(sys.argv[1]) <= 1.2 else 1)" "$(ratio "$1")"; }
SETTINGS=(c2-r2 c2-r4 c2-r5 c7-r7 c13-r13 l30-c2-r5 l30-c7-r7)

stage_baseline() {
  timed voco-r6 voco-r6
  timed tc-nemotron-r6 tc-nemotron-r6
  for config in unified-en-offline labs-unified-offline cohere-nano-offline cohere-2b-offline; do timed "$config" "$config"; done
}
stage_screens() {
  for model in unified-en labs-unified; do
    for setting in "${SETTINGS[@]}"; do timed "screen-$model-$setting" "$model-$setting" --every 10 --give-up-over 1.2; done
    timed "screen-$model-c2-r5-t8" "$model-c2-r5" --every 10 --give-up-over 1.2 --threads 8
  done
  timed screen-moonshine-medium moonshine-medium --every 10 --give-up-over 1.2
  if keeps_up screen-moonshine-medium; then
    timed screen-moonshine-medium-stable moonshine-medium-stable --every 10 --give-up-over 1.2
  fi
}
stage_candidates() {
  for model in unified-en labs-unified; do
    for setting in "${SETTINGS[@]}"; do
      if keeps_up "screen-$model-$setting"; then timed "$model-$setting" "$model-$setting"
      else log "screened out: $model-$setting ($(ratio "screen-$model-$setting") per audio second)"; fi
    done
  done
  for config in moonshine-medium moonshine-medium-stable; do
    if keeps_up "screen-$config"; then timed "$config" "$config"; else log "screened out: $config"; fi
  done
}
stage_limits() {
  for threads in 3 2 1; do timed "voco-r6-t$threads" voco-r6 --threads "$threads"; done
  timed voco-r6-busy16 voco-r6 --busy 16 --every 5
  timed voco-r6-rate48k voco-r6 --condition rate=48000
  timed voco-r6-joined60 voco-r6 --join-minutes 60
  for tempo in 1.25 1.5 0.8; do timed "voco-r6-tempo$tempo" voco-r6 --condition "tempo=$tempo"; done
}
STRESS=(pink=20 pink=10 pink=5 pink=0 babble=20 babble=10 babble=5 babble=0 gain=-20 gain=-40 clip=18 reverb=0.3 reverb=0.6)
stage_stress() {
  { for condition in "${STRESS[@]}"; do echo "voco-r6-${condition/=/} voco-r6 --condition $condition"; done
    echo "voco-r6-nonspeech voco-r6 --nonspeech"; } | batch
}
pick() {  # each model's most accurate full-corpus setting that never revised and kept up (lines 1 and 2)
  local runs=() config
  for config in unified-en-{c2-r2,c2-r4,c2-r5,c7-r7,c13-r13,l30-c2-r5,l30-c7-r7} \
                labs-unified-{c2-r2,c2-r4,c2-r5,c7-r7,c13-r13,l30-c2-r5,l30-c7-r7} moonshine-medium moonshine-medium-stable; do
    complete "$config" && runs+=("/opt/bench/results/$config.jsonl")
  done
  (( ${#runs[@]} )) || return 0
  bash "$H/bench.sh" py /research/engine-benchmark-2026-12/harness/score.py --corpus /opt/bench/corpus \
    --align /research/engine-benchmark-2026-10/results/runs/parakeet-offline.jsonl.xz \
    --out /opt/bench/results/summary-candidates.json "${runs[@]}" > "$B/logs/pick.log" 2>&1 || return 0
  /usr/bin/python3 - "$R/summary-candidates.json" <<'PICK'
import json, sys
best = {}
for run in json.load(open(sys.argv[1])):
    if run["gaveUp"] or not run["complete"] or run["every"] != 1:
        continue
    if run["revisedUtterances"] or run["backlogS"]["over3s"] or run["computePerAudio"] > 0.5:
        continue
    if run["model"] not in best or run["wer"] < best[run["model"]]["wer"]:
        best[run["model"]] = run
print(" ".join(run["name"] for run in best.values()))
PICK
}
stage_compare() {  # COMPARE="unified-en-c7-r7 ..." names the settings; without it, pick chooses them
  local chosen=${COMPARE:-$(pick)} config condition
  log "compare: ${chosen:-no candidate setting passes lines 1 and 2}"
  for config in $chosen; do
    for condition in pink=10 babble=10 babble=5 reverb=0.6 gain=-40 tempo=1.25; do
      echo "$config-${condition/=/} $config --condition $condition"
    done
  done | batch
}
stage_drift() { timed voco-r6-again voco-r6; }
stage_checkpoint() {  # the converted March model as a check of the recipe, then the January one
  local condition
  ( export VOCO_SPEECH=$B/voco-speech-jan; timed voco-jan-r6 voco-r6 )
  ( export VOCO_SPEECH=$B/voco-speech-march; echo "voco-marchconv-r6 voco-r6" | batch )
  { echo "voco-r6-b voco-r6 --corpus /opt/bench/corpus-b"
    echo "tc-nemotron-r6-b tc-nemotron-r6 --corpus /opt/bench/corpus-b"; } | batch
  ( export VOCO_SPEECH=$B/voco-speech-jan
    { echo "voco-jan-r6-b voco-r6 --corpus /opt/bench/corpus-b"
      for condition in pink=10 babble=10 babble=5 reverb=0.6 gain=-40 tempo=1.25; do
        echo "voco-jan-r6-${condition/=/} voco-r6 --condition $condition"
      done
      echo "voco-jan-r6-nonspeech voco-r6 --nonspeech"; } | batch )
}

# The drift check follows the last timed run; stress and compare read text only.
(( $# )) || set -- baseline screens candidates limits drift stress compare
for stage in "$@"; do
  log "stage $stage begins"
  "stage_$stage"
  touch "$R/.$stage.done"
  log "stage $stage ends"
done
