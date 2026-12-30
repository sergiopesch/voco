#!/bin/bash
# late.sh: the second review's slow terminal, LATE ms late, alone and beside a program that reads first.
# TRIALS trials of ten back-to-back pastes for each, taking turns.
cd "$(dirname "$0")"; late=${LATE:-175}
for i in $(seq ${TRIALS:-5}); do for b in ${BINS:-held final}; do
  ./trial.sh late$late-$b-$i voco-$b 10 0 vte-late-$late
  ./trial.sh late$late-reader-$b-$i voco-$b 10 0 vte-late-$late-reader
done; done
