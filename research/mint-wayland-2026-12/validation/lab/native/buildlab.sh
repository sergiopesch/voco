#!/bin/bash
# buildlab.sh CHECKOUT TARGET OUT: CHECKOUT's test binary with lab_paste.rs added to it, at OUT.
# The added test is taken out again.
set -e
here=$(dirname "$(readlink -f "$0")"); cd "$1/apps/desktop/src-tauri"; cp src/insertion.rs "$3.insertion.rs"
python3 - "$here/../lab_paste.rs" <<'P'
import sys
s = open("src/insertion.rs").read(); at = "mod tests {\n    use super::*;\n"
i = s.index(at) + len(at); open("src/insertion.rs", "w").write(s[:i] + open(sys.argv[1]).read() + s[i:])
P
built=$(CARGO_TARGET_DIR=$2 cargo test --locked --lib --no-run 2>&1 | sed -n 's/.*Executable.*(\(.*\)).*/\1/p')
mv "$3.insertion.rs" src/insertion.rs; cp "$built" "$3"
