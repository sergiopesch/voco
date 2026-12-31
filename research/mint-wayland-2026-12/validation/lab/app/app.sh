#!/bin/bash
# app.sh BIN: (re)starts the packaged app with BIN in place of /usr/bin/voco, in the signed-in session, listening to a private sink.
pkill '^(voco|app-)'; sleep 3
mkdir -p ~/.config/voco; [ -f ~/.config/voco/config.json ] || echo '{"onboardingCompleted":true,"automaticUpdateChecks":false,"startAtLogin":false,"englishSpelling":"british"}' > ~/.config/voco/config.json
pactl list short sinks | grep -qw lab || { pactl load-module module-null-sink media.class=Audio/Duplex sink_name=lab sink_properties=device.description=LabMic rate=44100 channels=2; sleep 1; }
pw-metadata -n settings 0 clock.force-rate 44100 >/dev/null; pw-metadata -n settings 0 clock.force-quantum 4096 >/dev/null
pactl set-default-sink lab; pactl set-default-source lab
pgrep pacat >/dev/null || (setsid nohup pacat --device=lab /dev/zero >/dev/null 2>&1 &)
pgrep -f bridge.py >/dev/null || (setsid nohup python3 /share/bridge.py >/tmp/bridge.log 2>&1 &); sleep 2
cd ~; VOCO_STREAM_WORKER=/share/far_worker.py VOCO_PERFORMANCE_LOG=1 RUST_LOG=info setsid nohup $1 > /tmp/voco.log 2>&1 < /dev/null &
