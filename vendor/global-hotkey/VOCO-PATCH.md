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
public API is upstream's.

The actor waits on the X11 connection fd and a nonblocking UnixStream command signal
with `libc::poll`; idle operation has no periodic wakeup. Command senders queue
before signaling, and the actor rechecks the queue after draining bounded wake
bytes. A full signal buffer is already readable. Buffered x11rb events are drained
before any fd wait; X events therefore do not wait for a 50 ms timer. The actor
sets a wait deadline only while a key is down whose release the server won't
report, and for a few seconds after a hotkey's new key was taken (both below),
and fd error/hangup closes the actor. The direct libc
dependency is pinned to the application's existing locked 0.2.183, with no library
version upgrade.

Event draining is bounded so a continuous backlog cannot starve command handling
indefinitely. Registration/unregistration propagate actor send or reply-channel
failure instead of reporting success after actor shutdown.

Modified upstream files: `Cargo.toml` and `src/platform_impl/x11/mod.rs`. New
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
becomes a child of the root, and gives up all its grabs on one that leaves it for
a frame, whose own grab covers it. Only the root grab decides whether a registration
succeeded; errors from the other windows are ignored, since a window can vanish
and another client may hold the same grab on it. Unregistering removes the
grabs from the root and from its children.

The server ends a grab when its window is unmapped or destroyed, and then the
hotkey's release reaches nobody: the press was lost, and the next one was taken
for its release. Each hotkey therefore remembers the window its press came
through (`Held`). When that window goes, the actor asks the server every 20 ms
whether the key is still down, and reports the release once it is up. A key that
repeats meanwhile through another window's grab is no second press.

A grab names a key by its number, and upstream finds that number once, when the
hotkey is registered, in the core keyboard mapping. The key that types a
hotkey's symbol is another one after the layout changes, or when another of the
keyboard's layouts comes into use: with Dvorak set after registration, the
hotkey's own key did nothing and its letter reached the application, while the
key marked with the old letter fired. The actor now reads the keyboard through
XKB (`Layout`): a hotkey is the lowest key that types its symbol in the layout
in use, else in any layout. For a letter that is the key that types it with the
hotkey's own Shift: the small letter without Shift, the capital with it.
Upstream looks for the capital on any level, and a Turkish keyboard has i on
one key and I on another, its ı key. A hotkey with Shift beside the same one
without it is that one's key (`typed_keysym`): VOCO adds it during a dictation,
for a press that lands while it holds Shift itself. Any symbol but a letter or a
digit is the key that types it alone or with Shift, before one that has it on
another level: a UK keyboard has [ on its 8 key too, with AltGr, and Neo the
arrows on letter keys, where upstream takes the lowest of them. For a hotkey
without Shift the key that types it alone comes first: a Russian keyboard has /
beside the left Shift, and with Shift on its backslash key. Where no layout
has the symbol, as with Russian alone, a letter or a digit is its key on a US
keyboard (`us_position`), where upstream refuses the hotkey. The core mapping
decides only where XKB gives no map. It asks XKB for NewKeyboardNotify,
MapNotify for key symbols and StateNotify for the layout in use alone, since a
client that uses XKB gets no core MappingNotify for a new keyboard, and after
each burst of them moves every hotkey to the key that types it then
(`follow_keyboard`), on the root and on its children. The actor sends what moved
before it waits for the next event, or the windows would keep the grab of the
layout before. A hotkey that has no such key, or whose new key another client
holds, stays where it is; in the second case the actor tries again four times
over some four seconds, since a desktop moves its own shortcuts on the same
events and may leave that key a moment later (`TRY_AGAIN`). One held down
through a move is reported released. Unregistering removes a hotkey from the key
it is grabbed on, found by its id, where upstream looked the key up again and so
left the old grab behind after a layout change.

A number pad key is the key at that place (`number_pad_key`), since Num Lock and
the layout change what it types: a German decimal key types a comma, and Arabic
has its own digits there.

Two names in the table of keys (`keycode_to_x11_keysym`) are not upstream's:
`Quote` is the apostrophe, where upstream has a quotation mark no US keyboard
types and refuses the hotkey, and `NumLock` is Num Lock, where upstream has F1.
Two more, `NumpadEnter` and `NumpadEqual`, upstream lacks.

Tests live beside the new module and in the X11 actor.
`scripts/test-shortcut-actor.py` runs them, since Cargo refuses to from the
application. The application's
full-application `super-key` case runs the top-level grabs against a stand-in
that keeps Super as Mutter does, and its `layout-change` case changes and
switches the layout under a registered shortcut.
