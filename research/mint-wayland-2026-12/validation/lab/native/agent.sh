#!/bin/sh
# Brings up the lab computer's network, which only QEMU sees, and the root agent.
for i in /sys/class/net/e*; do ip addr add 10.0.2.15/24 dev "${i##*/}"; ip link set "${i##*/}" up; done
exec python3 /lab/agent.py 7000
