#!/bin/bash
# e2e.sh LABEL APP MODE COUNT WAV: restarts the packaged app, then dictates; says what the worker recognized too.
cd "$(dirname "$0")"; export OUT=${OUT:-/tmp/lab/e2e}
[ "$NOSTART" ] || { timeout 60 python3 vm.py user "/share/app.sh /lab/app-$2 > /dev/null"; sleep ${WARM:-45}; }
: > /tmp/vmshare/near.txt; ./say.sh $1-$2 $3 $4 $5; cp /tmp/vmshare/near.txt $OUT/$1-$2.speech
python3 said.py $OUT/$1-$2.log $OUT/$1-$2.speech
