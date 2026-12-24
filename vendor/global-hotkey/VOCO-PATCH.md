# VOCO's event-driven X11 shortcut actor patch

This directory vendors crates.io `global-hotkey` **0.8.0**, upstream commit
`2a620bf3852008b568f6d36c2baedcc3dd0822f2`. The original Apache-2.0 and MIT
licenses, normalized/original manifests, platform implementations and examples
are retained. `VOCO-UPSTREAM.json` records the downloaded crate archive checksum
and original file hashes. Cache marker `.cargo-ok`, upstream CI/changelog-tool
configuration and Renovate configuration were omitted; application builds do not
use the vendored examples or their development dependencies.

Both VOCO and tauri-plugin-global-shortcut must resolve to this single patched
copy; `scripts/verify-shortcut-backport.py` rejects a split graph. The crate's
public API is upstream's and, on Linux, one function more, `under_shift`.

The actor waits on the X11 connection fd and a nonblocking UnixStream command signal
with `libc::poll`; idle operation has no periodic wakeup. Command senders queue
before signaling, and the actor rechecks the queue after draining bounded wake
bytes. A full signal buffer is already readable. Buffered x11rb events are drained
before any fd wait; X events therefore do not wait for a 50 ms timer. The actor
schedules no wait deadline, and fd error/hangup closes the actor. The direct libc
dependency is pinned to the application's existing locked 0.2.183, with no library
version upgrade.

Event draining is bounded so a continuous backlog cannot starve command handling
indefinitely. Registration/unregistration propagate actor send or reply-channel
failure instead of reporting success after actor shutdown.

Modified upstream files: `Cargo.toml`, `src/lib.rs`, which exports `under_shift`,
and `src/platform_impl/x11/mod.rs`. New
production module: `src/platform_impl/x11/wake.rs`. The X11 actor's
bulk-registration response now sends one terminal result, avoiding a bounded
reply-channel deadlock on a partial registration failure. Unregister checks all
server replies before reporting success, so a buffered write cannot report a
false success. Original platform code outside X11 is unchanged.

Each hotkey is grabbed on the root window, as upstream does, and also on every
child of the root. A window manager that grabs a modifier key for itself, as
Mutter grabs Super for the overview, replays the keys pressed under it, and the X
server delivers a replayed key ignoring passive grabs on the grab's own window
and its ancestors, which is the root: a Super chord grabbed only there never
fires. The actor selects SubstructureNotify on the root, grabs on a window that
becomes a child of the root, and ungrabs on one that leaves it for a frame,
whose own grab covers it. Only the root grab decides whether a registration
succeeded; errors from the other windows are ignored, since a window can vanish
and another client may hold the same grab on it. Unregistering removes the
grabs from the root and from its children.

`under_shift` is for a program that types with Shift itself, as VOCO's paste keys
do. The X server adds that Shift to a shortcut pressed meanwhile, whose letter
then reached the focused window. Between `under_shift(true)`, which returns once
the server has the grabs, and `under_shift(false)`, each hotkey is also grabbed
with Shift and that chord counts as the hotkey, unless it is a hotkey of its own.

Each hotkey is grabbed on the key that types its letter in the layout in use,
else in another of the keyboard's layouts, else where every keyboard has that
key, as for a layout without Latin letters. Upstream takes the first key with the
letter in any layout, once: with a German layout beside the active English one
Super+Z was grabbed as Super+Y, and with a Russian one alone registration failed.
The actor selects the XKB events for another keymap and another layout, and moves
the grabs. Reading the layout can buffer a press that came behind the change, so
the actor polls again before it waits: waiting on the socket alone would keep that
press until the next X event.

Tests live beside the new module and in the X11 actor. The application's
full-application `super-key` case runs the top-level grabs against a stand-in
that keeps Super as Mutter does.
