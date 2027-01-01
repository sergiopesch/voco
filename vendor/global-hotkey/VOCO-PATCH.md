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
public API is upstream's with one function more, `hear_through_grabs` (below).

The actor waits on the X11 connection fd and a nonblocking UnixStream command signal
with `libc::poll`; idle operation has no periodic wakeup. Command senders queue
before signaling, and the actor rechecks the queue after draining bounded wake
bytes. A full signal buffer is already readable. Buffered x11rb events are drained
before any fd wait; X events therefore do not wait for a 50 ms timer. The actor
sets a wait deadline only while a hotkey waits for a key another client holds, and
while a key is down whose release the server won't report (both below), and fd
error/hangup closes the actor. The direct libc
dependency is pinned to the application's existing locked 0.2.183, with no library
version upgrade. The direct log dependency, the application's own, reports a hotkey
that waits.

Event draining is bounded so a continuous backlog cannot starve command handling
indefinitely. Registration/unregistration propagate actor send or reply-channel
failure instead of reporting success after actor shutdown.

Modified upstream files: `Cargo.toml`, `src/lib.rs` and
`src/platform_impl/x11/mod.rs`. New production modules, in
`src/platform_impl/x11/`: `wake.rs`, `layout.rs` and `grabbed.rs`. The X11 actor's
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

Upstream grabs the lowest keycode that has the hotkey's symbol in any layout of
the keymap and at any level, and refuses a hotkey no layout has. `layout.rs`
reads the keymap and the layout in use through XKB instead. It takes the key that
types the symbol in that layout, then in the first other layout that has it, and
for a letter or digit that none has, its place on a US keyboard. In a layout a key
lacks, one of its own answers, as XKB's group info for the key says. Which key of a
layout that is depends on the symbol:

- A letter is the key that types it with the hotkey's own Shift, the small letter
  without and the capital with it, and never with AltGr. Upstream looks for the
  capital on any level: a Turkish keyboard has i on one key and I on another, its
  ı key, and Mongolian an X on AltGr with the minus sign.
- A digit is the key in its place on a US keyboard where that has it at all, with
  AltGr too, as in Czech's Russian layout: the application's Settings names the key
  by it. Else it is the key that types it alone or with Shift, never with AltGr, as
  some Hungarian keyboards have 0.
- A number pad key is the key at that place, since Num Lock and the layout change
  what it types: a German decimal key types a comma, and Arabic has its own digits
  there.
- Any other symbol is the key that types it with the fewest modifiers: a UK
  keyboard has [ on its 8 key too, with AltGr, and Neo the arrows on letter keys.
  For a hotkey with Shift, a key that types it alone and one that types it with
  Shift count alike, and the lowest is taken. Without Shift a Russian / is the key
  beside the left Shift, and not the backslash key, which types it with Shift.

A hotkey with Shift beside the same one without it is that one's key
(`typed_keysym`): VOCO adds it during a dictation, for a press that lands while it
holds Shift itself.

A grab names a key by its number, and upstream finds that number once, as it
registers a hotkey, and again to unregister it: with Dvorak set after
registration, the hotkey's own key did nothing and its letter reached the
application, while the key marked with the old letter fired. The actor selects
XKB's events for a new or changed keymap and for the layout in use, since a client
that uses XKB gets no core MappingNotify, and after each burst of them moves each
hotkey, with its grabs on the root and on its children, to the key that types it
then (`follow_layout`). It moves one only once it has the root grab on the new key.
Where another client holds that key, as a desktop can for a moment while it moves
its own shortcuts on the same events, the hotkey stays on its old one, a warning is
logged, and the actor asks again after 250 ms, then twice as long after each
refusal, up to a minute. A hotkey held down through a move is reported released.
The actor sends the grabs it moved, or made on a new window, before it waits for
the next event, or the windows would keep the grab of the layout before.

The keymap is that of the keyboard last typed on, which XInput 2 names, and never
the XTEST keyboard's. The server gives the core keyboard the keymap of whichever
sent the last key, so where the physical keyboards alone have the layout, the
application's own XTEST keys would move each hotkey away and back.

Unregistering removes a hotkey from the key it is on, found by its id, so none
stays grabbed after the layout changed.

Another client's active grab, as an open menu, a window manager's overview or a
remote desktop viewer has, takes every key from a passive one, so a hotkey did
nothing meanwhile and the client got its key. `hear_through_grabs(true)` has the
actor ask for XInput's raw key events on the root, which a client that knows
version 2.1 gets all the same, and for XKB's modifier state, since raw events
name no modifiers (`grabbed.rs`). A raw press of a hotkey's key under exactly its
modifiers counts as its press. Where nobody else has the keyboard, the grab's own
event follows the raw one and changes nothing. The client with the grab gets the
key too. The server then tells the actor of every key anybody presses, so the
application asks only while a press would stop a dictation;
`hear_through_grabs(false)` ends it, and a hotkey still held is then asked for
every 20 ms, as above. A window manager that keeps Super can hand on a press that a
raw event told of when its key is up again: the same time tells that it is the same
press.

Two names in the table of keys (`keycode_to_x11_keysym`) are not upstream's:
`Quote` is the apostrophe, where upstream has a curly quotation mark no US keyboard
types, and `NumLock` is Num Lock, where upstream has F1. Two more, `NumpadEnter`
and `NumpadEqual`, upstream lacks.

Tests live beside the new modules and in the X11 actor.
`scripts/test-shortcut-actor.py` runs them, since Cargo refuses to from the
application. The application's
full-application `super-key` case runs the top-level grabs against a stand-in
that keeps Super as Mutter does, and its `layout-change` case changes and
switches the layout under a registered shortcut. Its X11 delivery suite runs the
grab in one keyboard layout after another, and under another client's grab.
