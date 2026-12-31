#!/bin/bash
. /lab/env.sh; export WAYLAND_DISPLAY=wayland-0 DISPLAY=:0
"$@"
