#!/bin/bash
# delays.sh: each version against VOCO's IBus engine answering each key after DELAY ms.
cd "$(dirname "$0")"
for d in ${DELAYS:-0 45 80 150 300 600 1200}; do for b in ${BINS:-before after held}; do
  python3 vm.py user "echo $d > /lab/delay; ibus engine voco"
  ./trial.sh ibus$d-$b voco-$b ${N:-10} 1500
done; done
