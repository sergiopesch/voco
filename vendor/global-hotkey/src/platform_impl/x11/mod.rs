// Copyright 2022-2022 Tauri Programme within The Commons Conservancy
// SPDX-License-Identifier: Apache-2.0
// SPDX-License-Identifier: MIT

use std::collections::BTreeMap;
use std::os::fd::AsFd;
use std::sync::Mutex;
use std::time::{Duration, Instant};

mod grabbed;
mod layout;
mod wake;

use crossbeam_channel::Sender;
use keyboard_types::{Code, Modifiers};
use x11rb::connection::Connection;
use x11rb::errors::ReplyError;
use x11rb::protocol::xproto::{
    ChangeWindowAttributesAux, ConnectionExt, EventMask, GrabMode, KeyButMask, Keycode, ModMask,
    Window,
};
use x11rb::protocol::{xinput, xkb, ErrorKind, Event};
use x11rb::rust_connection::RustConnection;
use xkeysym::RawKeysym;

use crate::{hotkey::HotKey, Error, GlobalHotKeyEvent};

enum ThreadMessage {
    RegisterHotKey(HotKey, Sender<crate::Result<()>>),
    RegisterHotKeys(Vec<HotKey>, Sender<crate::Result<()>>),
    UnRegisterHotKey(HotKey, Sender<crate::Result<()>>),
    UnRegisterHotKeys(Vec<HotKey>, Sender<crate::Result<()>>),
    HearThroughGrabs(bool),
    DropThread,
}

/// The actor of the last manager made, for hear_through_grabs.
static ACTOR: Mutex<Option<wake::WakeSender<ThreadMessage>>> = Mutex::new(None);

/// VOCO: see lib.rs, and grabbed.rs for how.
pub fn hear_through_grabs(hear: bool) {
    let actor = ACTOR.lock().unwrap_or_else(|poisoned| poisoned.into_inner());
    if let Some(actor) = &*actor {
        let _ = actor.send(ThreadMessage::HearThroughGrabs(hear));
    }
}

pub struct GlobalHotKeyManager {
    thread_tx: wake::WakeSender<ThreadMessage>,
}

impl GlobalHotKeyManager {
    pub fn new() -> crate::Result<Self> {
        let (thread_tx, thread_rx) = wake::channel()?;
        std::thread::spawn(move || {
            if let Err(_err) = events_processor(thread_rx) {
                #[cfg(feature = "tracing")]
                tracing::error!("{}", _err);
            }
        });
        *ACTOR.lock().unwrap_or_else(|poisoned| poisoned.into_inner()) = Some(thread_tx.clone());
        Ok(Self { thread_tx })
    }

    pub fn register(&self, hotkey: HotKey) -> crate::Result<()> {
        let (tx, rx) = crossbeam_channel::bounded(1);
        self.thread_tx
            .send(ThreadMessage::RegisterHotKey(hotkey, tx))?;

        rx.recv().map_err(|_| {
            std::io::Error::new(
                std::io::ErrorKind::BrokenPipe,
                "X11 shortcut actor stopped before replying",
            )
        })?
    }

    pub fn unregister(&self, hotkey: HotKey) -> crate::Result<()> {
        let (tx, rx) = crossbeam_channel::bounded(1);
        self.thread_tx
            .send(ThreadMessage::UnRegisterHotKey(hotkey, tx))?;

        rx.recv().map_err(|_| {
            std::io::Error::new(
                std::io::ErrorKind::BrokenPipe,
                "X11 shortcut actor stopped before replying",
            )
        })?
    }

    pub fn register_all(&self, hotkeys: &[HotKey]) -> crate::Result<()> {
        let (tx, rx) = crossbeam_channel::bounded(1);
        self.thread_tx
            .send(ThreadMessage::RegisterHotKeys(hotkeys.to_vec(), tx))?;

        rx.recv().map_err(|_| {
            std::io::Error::new(
                std::io::ErrorKind::BrokenPipe,
                "X11 shortcut actor stopped before replying",
            )
        })?
    }

    pub fn unregister_all(&self, hotkeys: &[HotKey]) -> crate::Result<()> {
        let (tx, rx) = crossbeam_channel::bounded(1);
        self.thread_tx
            .send(ThreadMessage::UnRegisterHotKeys(hotkeys.to_vec(), tx))?;

        rx.recv().map_err(|_| {
            std::io::Error::new(
                std::io::ErrorKind::BrokenPipe,
                "X11 shortcut actor stopped before replying",
            )
        })?
    }
}

impl Drop for GlobalHotKeyManager {
    fn drop(&mut self) {
        let _ = self.thread_tx.send(ThreadMessage::DropThread);
    }
}

// XGrabKey works only with the exact state (modifiers)
// and since X11 considers NumLock, ScrollLock and CapsLock a modifier when it is ON,
// we also need to register our shortcut combined with these extra modifiers as well
fn ignored_mods() -> [ModMask; 4] {
    [
        ModMask::default(), // modifier only
        ModMask::M2,        // NumLock
        ModMask::LOCK,      // CapsLock
        ModMask::M2 | ModMask::LOCK,
    ]
}

// VOCO: a window manager that grabs a modifier key for itself, as Mutter grabs
// Super for the overview, replays the keys pressed under it, and the server
// delivers a replayed key ignoring passive grabs on the window of the grab it
// released and on that window's ancestors. That window is the root, so a grab
// on the root alone never sees a Super chord there. Each hotkey is therefore
// also grabbed on every child of the root, which a replay does reach. A window
// can vanish at any time and another client may hold the same grab on it, so
// these requests' errors are ignored; the root grab alone decides whether a
// registration succeeds.
fn grab_on(conn: &RustConnection, window: Window, keycode: Keycode, mods: ModMask) {
    for m in ignored_mods() {
        if let Ok(cookie) = conn.grab_key(
            false,
            window,
            mods | m,
            keycode,
            GrabMode::ASYNC,
            GrabMode::ASYNC,
        ) {
            cookie.ignore_error();
        }
    }
}

fn ungrab_on(conn: &RustConnection, window: Window, keycode: Keycode, mods: ModMask) {
    for m in ignored_mods() {
        if let Ok(cookie) = conn.ungrab_key(keycode, window, mods | m) {
            cookie.ignore_error();
        }
    }
}

/// The root's children now. A query that fails leaves the root grab alone.
fn top_level_windows(conn: &RustConnection, root: Window) -> Vec<Window> {
    conn.query_tree(root)
        .ok()
        .and_then(|cookie| cookie.reply().ok())
        .map(|reply| reply.children)
        .unwrap_or_default()
}

/// Every registered hotkey, on a window that has just become a child of the
/// root, or off one that has just left it for a frame, whose own grab covers it.
fn follow_top_level_window(
    conn: &RustConnection,
    hotkeys: &BTreeMap<Keycode, Vec<HotKeyState>>,
    window: Window,
    top_level: bool,
) {
    for (keycode, states) in hotkeys {
        for state in states {
            if top_level {
                grab_on(conn, window, *keycode, state.mods);
            } else {
                ungrab_on(conn, window, *keycode, state.mods);
            }
        }
    }
}

/// The root grab, which decides whether the hotkey is this client's. Refused,
/// nothing of it is left.
fn grab_root(
    conn: &RustConnection,
    root: Window,
    keycode: Keycode,
    mods: ModMask,
) -> Result<(), ReplyError> {
    let mode = GrabMode::ASYNC;
    for m in ignored_mods() {
        let result = conn.grab_key(false, root, mods | m, keycode, mode, mode)?;
        if let Err(err) = result.check() {
            ungrab_on(conn, root, keycode, mods);
            return Err(err);
        }
    }
    Ok(())
}

/// VOCO: how long to wait before asking again for a key another client holds. A
/// desktop moves its own grabs to a new layout about when the actor does; a
/// program that keeps the key is asked twice as long after each time.
const ASK_AGAIN: Duration = Duration::from_millis(250);
const ASK_AGAIN_AT_MOST: Duration = Duration::from_secs(60);

/// VOCO: the keymap has changed, or which of its layouts is in use. A grab stays
/// on the key it was made for, which can type another letter now, so each hotkey
/// moves to the key that types its own, with its grabs. One pressed as it moves
/// is released here: the key that comes up is no longer its key. Where another
/// client holds the new key, or another hotkey here with the same modifiers, the
/// hotkey stays on the old one, which still works. Returns whether any did.
fn follow_layout(
    conn: &RustConnection,
    root: Window,
    hotkeys: &mut BTreeMap<Keycode, Vec<HotKeyState>>,
    keyboard: &mut Option<xinput::DeviceId>,
) -> bool {
    let Ok(layout) = layout::Layout::read(conn, keyboard) else {
        return false;
    };
    let held: Vec<(Keycode, u32)> = hotkeys
        .iter()
        .flat_map(|(key, states)| states.iter().map(|state| (*key, state.id)))
        .collect();
    let mut refused = false;
    for (from, id) in held {
        let Some(mut state) = forget(hotkeys, from, id) else {
            continue;
        };
        let to = layout.keycode(state.keysym).unwrap_or(from);
        if to == from {
            state.refused = None;
            hotkeys.entry(from).or_default().push(state);
            continue;
        }
        let occupied = hotkeys
            .get(&to)
            .is_some_and(|states| states.iter().any(|other| other.mods == state.mods));
        if occupied || grab_root(conn, root, to, state.mods).is_err() {
            refused = true;
            if state.refused.replace(to) != Some(to) {
                log::warn!(
                    "Another program holds the shortcut's key in this keyboard layout, \
                     keycode {to}: the shortcut stays on keycode {from} until it lets go"
                );
            }
            hotkeys.entry(from).or_default().push(state);
            continue;
        }
        ungrab_on(conn, root, from, state.mods);
        for window in top_level_windows(conn, root) {
            ungrab_on(conn, window, from, state.mods);
            grab_on(conn, window, to, state.mods);
        }
        if std::mem::take(&mut state.pressed) {
            GlobalHotKeyEvent::send(GlobalHotKeyEvent {
                id: state.id,
                state: crate::HotKeyState::Released,
            });
        }
        state.refused = None;
        hotkeys.entry(to).or_default().push(state);
    }
    refused
}

/// Drops a hotkey's entry, and its key's when it was the last one there.
fn forget(
    hotkeys: &mut BTreeMap<Keycode, Vec<HotKeyState>>,
    keycode: Keycode,
    id: u32,
) -> Option<HotKeyState> {
    let states = hotkeys.get_mut(&keycode)?;
    let position = states.iter().position(|state| state.id == id)?;
    let state = states.remove(position);
    if states.is_empty() {
        hotkeys.remove(&keycode);
    }
    Some(state)
}

/// The hotkeys on a key an XInput event names.
fn hotkeys_on(
    hotkeys: &mut BTreeMap<Keycode, Vec<HotKeyState>>,
    key: u32,
) -> impl Iterator<Item = &mut HotKeyState> {
    let key = Keycode::try_from(key).ok();
    key.and_then(|key| hotkeys.get_mut(&key)).into_iter().flatten()
}

/// Releases those of `states` whose press was heard (grabbed.rs).
fn release_heard<'a>(states: impl Iterator<Item = &'a mut HotKeyState>) {
    for state in states.filter(|state| state.pressed && state.heard) {
        GlobalHotKeyEvent::send(GlobalHotKeyEvent {
            id: state.id,
            state: crate::HotKeyState::Released,
        });
        state.pressed = false;
        state.heard = false;
    }
}

#[inline]
fn register_hotkey(
    conn: &RustConnection,
    root: Window,
    hotkeys: &mut BTreeMap<Keycode, Vec<HotKeyState>>,
    keyboard: &mut Option<xinput::DeviceId>,
    hotkey: HotKey,
) -> crate::Result<()> {
    let (mods, key) = (
        modifiers_to_x11_mods(hotkey.mods),
        keycode_to_x11_keysym(hotkey.key),
    );

    let Some(key) = key else {
        return Err(Error::FailedToRegister(format!(
            "Unknown scancode for key: {}",
            hotkey.key
        )));
    };

    // VOCO: a hotkey is one entry wherever its key is now, so one registered
    // before the layout changed is found too.
    if hotkeys.values().flatten().any(|e| e.id == hotkey.id()) {
        return Err(Error::AlreadyRegistered(hotkey));
    }

    let keycode = layout::Layout::read(conn, keyboard)
        .map_err(Error::FailedToRegister)?
        .keycode(key);

    let Some(keycode) = keycode else {
        return Err(Error::FailedToRegister(format!(
            "Unable to find keycode for key: {}",
            hotkey.key
        )));
    };

    grab_root(conn, root, keycode, mods).map_err(|err| match err {
        ReplyError::X11Error(err) if err.error_kind == ErrorKind::Access => {
            Error::AlreadyRegistered(hotkey)
        }
        ReplyError::X11Error(err) => Error::FailedToRegister(format!("{err:?}")),
        ReplyError::ConnectionError(err) => Error::FailedToRegister(err.to_string()),
    })?;

    let entry = hotkeys.entry(keycode).or_default();
    match entry.iter().find(|e| e.mods == mods) {
        None => {
            let state = HotKeyState {
                id: hotkey.id(),
                keysym: key,
                mods,
                pressed: false,
                heard: false,
                refused: None,
            };
            entry.push(state);
            for window in top_level_windows(conn, root) {
                grab_on(conn, window, keycode, mods);
            }
            Ok(())
        }
        Some(_) => Err(Error::AlreadyRegistered(hotkey)),
    }
}

#[inline]
fn unregister_hotkey(
    conn: &RustConnection,
    root: Window,
    hotkeys: &mut BTreeMap<Keycode, Vec<HotKeyState>>,
    hotkey: HotKey,
) -> crate::Result<()> {
    // The key it is on, not the one that types it: the layout can have changed
    // since, and a grab left behind would keep that key from every app.
    let held = hotkeys.iter().find_map(|(keycode, states)| {
        let state = states.iter().find(|state| state.id == hotkey.id())?;
        Some((*keycode, state.mods))
    });
    let Some((keycode, modifiers)) = held else {
        return Ok(());
    };

    let mut removed = true;
    for m in ignored_mods() {
        removed &= conn
            .ungrab_key(keycode, root, modifiers | m)
            .map_err(|_| ())
            .and_then(|cookie| cookie.check().map_err(|_| ()))
            .is_ok();
    }
    // A successful unregister must be processed by the server before callers
    // register another binding or claim cleanup. Queued writes are insufficient.
    if !removed {
        return Err(Error::FailedToUnRegister(hotkey));
    }
    for window in top_level_windows(conn, root) {
        ungrab_on(conn, window, keycode, modifiers);
    }

    forget(hotkeys, keycode, hotkey.id());
    Ok(())
}

struct HotKeyState {
    id: u32,
    keysym: RawKeysym,
    pressed: bool,
    /// Whether its last press was heard from a raw event (grabbed.rs).
    heard: bool,
    mods: ModMask,
    /// The key that types it now, where another client holds that one.
    refused: Option<Keycode>,
}

fn events_processor(thread_rx: wake::WakeReceiver<ThreadMessage>) -> Result<(), String> {
    let mut hotkeys = BTreeMap::<Keycode, Vec<HotKeyState>>::new();

    let (conn, screen) = RustConnection::connect(None)
        .map_err(|err| format!("Unable to open x11 connection, maybe you are not running under X11? Other window systems on Linux are not supported by `global-hotkey` crate: {err}"))?;

    xkb::ConnectionExt::xkb_use_extension(&conn, 1, 0)
        .map_err(|err| format!("Unable to send xkb_use_extension request to x11 server: {err}"))?
        .reply()
        .map_err(|err| format!("xkb_use_extension request to x11 server has failed: {err}"))?;

    xkb::ConnectionExt::xkb_per_client_flags(
        &conn,
        xkb::ID::USE_CORE_KBD.into(),
        xkb::PerClientFlag::DETECTABLE_AUTO_REPEAT,
        xkb::PerClientFlag::DETECTABLE_AUTO_REPEAT,
        Default::default(),
        Default::default(),
        Default::default(),
    )
    .map_err(|err| format!("Unable to send xkb_per_client_flags request to x11 server: {err}"))?
    .reply()
    .map_err(|err| format!("xkb_per_client_flags request to x11 server has failed: {err}"))?;

    // VOCO: layout.rs asks through XInput 2 which keyboard the person types on.
    // From 2.1 raw events come through another client's grab too (grabbed.rs).
    if let Ok(cookie) = xinput::ConnectionExt::xinput_xi_query_version(&conn, 2, 1) {
        let _ = cookie.reply();
    }

    let root = conn.setup().roots[screen].root;

    // VOCO: hear of windows that become children of the root or leave it, to
    // keep each hotkey grabbed on the top-level windows (grab_on). Without
    // these events the root grab and the windows of each registration remain.
    if let Ok(cookie) = conn.change_window_attributes(
        root,
        &ChangeWindowAttributesAux::new().event_mask(EventMask::SUBSTRUCTURE_NOTIFY),
    ) {
        cookie.ignore_error();
    }

    // VOCO: hear of another of the keymap's layouts coming into use, and of a new
    // or changed keymap, as when another keyboard is typed on. The server sends no
    // core MappingNotify to a client that uses XKB, as this one does.
    let events = xkb::SelectEventsAux::new()
        .state_notify(xkb::SelectEventsAuxStateNotify {
            affect_state: xkb::StatePart::GROUP_STATE,
            state_details: xkb::StatePart::GROUP_STATE,
        })
        .new_keyboard_notify(xkb::SelectEventsAuxNewKeyboardNotify {
            affect_new_keyboard: xkb::NKNDetail::KEYCODES,
            new_keyboard_details: xkb::NKNDetail::KEYCODES,
        });
    if let Ok(cookie) = xkb::ConnectionExt::xkb_select_events(
        &conn,
        xkb::ID::USE_CORE_KBD.into(),
        Default::default(),
        xkb::EventType::MAP_NOTIFY,
        xkb::MapPart::KEY_SYMS,
        xkb::MapPart::KEY_SYMS,
        &events,
    ) {
        cookie.ignore_error();
    }
    let mut layout_changed = false;
    let mut keyboard = None;
    // Set only while a hotkey waits for a key another client holds.
    let mut ask_again = None;
    let mut wait = ASK_AGAIN;
    // The modifiers held, while every key is heard (grabbed.rs).
    let mut held = None;

    // X11 sends masks for Lock keys as well, and we only care about the 4 below
    let full_mask = KeyButMask::CONTROL | KeyButMask::SHIFT | KeyButMask::MOD4 | KeyButMask::MOD1;

    loop {
        conn.flush()
            .map_err(|_| "X11 output connection failed".to_string())?;
        let mut events_drained = false;
        let mut grabs_moved = false;
        for _ in 0..512 {
            let Some(event) = conn
                .poll_for_event()
                .map_err(|_| "X11 event connection failed".to_string())?
            else {
                events_drained = true;
                break;
            };
            match event {
                Event::KeyPress(event) => {
                    let keycode = event.detail;

                    let event_mods = event.state & full_mask;
                    let event_mods = ModMask::from(event_mods.bits());

                    if let Some(entry) = hotkeys.get_mut(&keycode) {
                        for state in entry {
                            if event_mods == state.mods && !state.pressed {
                                GlobalHotKeyEvent::send(GlobalHotKeyEvent {
                                    id: state.id,
                                    state: crate::HotKeyState::Pressed,
                                });
                                state.pressed = true;
                            }
                        }
                    }
                }
                // VOCO: every key, whoever has the keyboard (grabbed.rs). What a
                // grab of the hotkey's own then says of the same press and its
                // release comes after each, and changes nothing.
                Event::XinputRawKeyPress(event) => {
                    let mods = held.map(|mods| ModMask::from(full_mask.bits()) & mods);
                    for state in hotkeys_on(&mut hotkeys, event.detail) {
                        if mods == Some(state.mods) && !state.pressed {
                            GlobalHotKeyEvent::send(GlobalHotKeyEvent {
                                id: state.id,
                                state: crate::HotKeyState::Pressed,
                            });
                            state.pressed = true;
                            state.heard = true;
                        }
                    }
                }
                Event::XinputRawKeyRelease(event) => {
                    release_heard(hotkeys_on(&mut hotkeys, event.detail));
                }
                Event::KeyRelease(event) => {
                    let keycode = event.detail;

                    if let Some(entry) = hotkeys.get_mut(&keycode) {
                        for state in entry {
                            if state.pressed {
                                GlobalHotKeyEvent::send(GlobalHotKeyEvent {
                                    id: state.id,
                                    state: crate::HotKeyState::Released,
                                });
                                state.pressed = false;
                            }
                        }
                    }
                }
                Event::CreateNotify(event) if event.parent == root => {
                    follow_top_level_window(&conn, &hotkeys, event.window, true);
                    grabs_moved = true;
                }
                Event::ReparentNotify(event) if event.event == root => {
                    follow_top_level_window(&conn, &hotkeys, event.window, event.parent == root);
                    grabs_moved = true;
                }
                Event::XkbStateNotify(event) => {
                    held = held.map(|_| event.mods);
                    if u16::from(event.changed & xkb::StatePart::GROUP_STATE) != 0 {
                        layout_changed = true;
                        wait = ASK_AGAIN;
                    }
                }
                Event::XkbNewKeyboardNotify(_) | Event::XkbMapNotify(_) => {
                    layout_changed = true;
                    wait = ASK_AGAIN;
                }
                _ => {}
            }
        }

        // One change of layout is many events: follow it once they are all in.
        if events_drained && std::mem::take(&mut layout_changed) {
            let refused = follow_layout(&conn, root, &mut hotkeys, &mut keyboard);
            ask_again = refused.then(|| Instant::now() + wait);
            grabs_moved = true;
        }

        // Recheck the queue after draining wake bytes. A sender queues first,
        // then signals: arriving between this check and poll still wakes us.
        thread_rx
            .drain_signal()
            .map_err(|_| "X11 command wake source failed".to_string())?;
        match thread_rx.queue.try_recv() {
            Ok(msg) => match msg {
                ThreadMessage::RegisterHotKey(hotkey, tx) => {
                    let result = register_hotkey(&conn, root, &mut hotkeys, &mut keyboard, hotkey);
                    let _ = tx.send(result);
                }
                ThreadMessage::RegisterHotKeys(keys, tx) => {
                    let result = keys.into_iter().try_for_each(|hotkey| {
                        register_hotkey(&conn, root, &mut hotkeys, &mut keyboard, hotkey)
                    });
                    let _ = tx.send(result);
                }
                ThreadMessage::UnRegisterHotKey(hotkey, tx) => {
                    let _ = tx.send(unregister_hotkey(&conn, root, &mut hotkeys, hotkey));
                }
                ThreadMessage::UnRegisterHotKeys(keys, tx) => {
                    let result = keys.into_iter().try_for_each(|hotkey| {
                        unregister_hotkey(&conn, root, &mut hotkeys, hotkey)
                    });
                    let _ = tx.send(result);
                }
                ThreadMessage::HearThroughGrabs(hear) => {
                    held = grabbed::hear(&conn, root, hear);
                    if !hear {
                        release_heard(hotkeys.values_mut().flatten());
                    }
                }
                ThreadMessage::DropThread => {
                    return Ok(());
                }
            },
            Err(crossbeam_channel::TryRecvError::Empty) => {
                // poll_for_event above drains x11rb's internal queue as well as
                // the socket. Do not block merely because the raw fd is empty
                // while an already-buffered X event remains unprocessed. Nor before
                // the grabs moved above are on their way: the flush at the top
                // of the loop sends them, and may buffer events as it writes.
                if events_drained && !grabs_moved {
                    let ready = thread_rx
                        .wait(conn.stream().as_fd(), ask_again)
                        .map_err(|_| "X11 event wait failed".to_string())?;
                    if ready == wake::Ready::Deadline {
                        layout_changed = true;
                        wait = (wait * 2).min(ASK_AGAIN_AT_MOST);
                    }
                }
            }
            Err(crossbeam_channel::TryRecvError::Disconnected) => return Ok(()),
        }
    }
}

fn keycode_to_x11_keysym(key: Code) -> Option<RawKeysym> {
    Some(match key {
        Code::KeyA => xkeysym::key::A,
        Code::KeyB => xkeysym::key::B,
        Code::KeyC => xkeysym::key::C,
        Code::KeyD => xkeysym::key::D,
        Code::KeyE => xkeysym::key::E,
        Code::KeyF => xkeysym::key::F,
        Code::KeyG => xkeysym::key::G,
        Code::KeyH => xkeysym::key::H,
        Code::KeyI => xkeysym::key::I,
        Code::KeyJ => xkeysym::key::J,
        Code::KeyK => xkeysym::key::K,
        Code::KeyL => xkeysym::key::L,
        Code::KeyM => xkeysym::key::M,
        Code::KeyN => xkeysym::key::N,
        Code::KeyO => xkeysym::key::O,
        Code::KeyP => xkeysym::key::P,
        Code::KeyQ => xkeysym::key::Q,
        Code::KeyR => xkeysym::key::R,
        Code::KeyS => xkeysym::key::S,
        Code::KeyT => xkeysym::key::T,
        Code::KeyU => xkeysym::key::U,
        Code::KeyV => xkeysym::key::V,
        Code::KeyW => xkeysym::key::W,
        Code::KeyX => xkeysym::key::X,
        Code::KeyY => xkeysym::key::Y,
        Code::KeyZ => xkeysym::key::Z,
        Code::Backslash => xkeysym::key::backslash,
        Code::BracketLeft => xkeysym::key::bracketleft,
        Code::BracketRight => xkeysym::key::bracketright,
        Code::Backquote => xkeysym::key::quoteleft,
        Code::Comma => xkeysym::key::comma,
        Code::Digit0 => xkeysym::key::_0,
        Code::Digit1 => xkeysym::key::_1,
        Code::Digit2 => xkeysym::key::_2,
        Code::Digit3 => xkeysym::key::_3,
        Code::Digit4 => xkeysym::key::_4,
        Code::Digit5 => xkeysym::key::_5,
        Code::Digit6 => xkeysym::key::_6,
        Code::Digit7 => xkeysym::key::_7,
        Code::Digit8 => xkeysym::key::_8,
        Code::Digit9 => xkeysym::key::_9,
        Code::Equal => xkeysym::key::equal,
        Code::Minus => xkeysym::key::minus,
        Code::Period => xkeysym::key::period,
        Code::Quote => xkeysym::key::apostrophe,
        Code::Semicolon => xkeysym::key::semicolon,
        Code::Slash => xkeysym::key::slash,
        Code::Backspace => xkeysym::key::BackSpace,
        Code::CapsLock => xkeysym::key::Caps_Lock,
        Code::Enter => xkeysym::key::Return,
        Code::Space => xkeysym::key::space,
        Code::Tab => xkeysym::key::Tab,
        Code::Delete => xkeysym::key::Delete,
        Code::End => xkeysym::key::End,
        Code::Home => xkeysym::key::Home,
        Code::Insert => xkeysym::key::Insert,
        Code::PageDown => xkeysym::key::Page_Down,
        Code::PageUp => xkeysym::key::Page_Up,
        Code::ArrowDown => xkeysym::key::Down,
        Code::ArrowLeft => xkeysym::key::Left,
        Code::ArrowRight => xkeysym::key::Right,
        Code::ArrowUp => xkeysym::key::Up,
        Code::Numpad0 => xkeysym::key::KP_0,
        Code::Numpad1 => xkeysym::key::KP_1,
        Code::Numpad2 => xkeysym::key::KP_2,
        Code::Numpad3 => xkeysym::key::KP_3,
        Code::Numpad4 => xkeysym::key::KP_4,
        Code::Numpad5 => xkeysym::key::KP_5,
        Code::Numpad6 => xkeysym::key::KP_6,
        Code::Numpad7 => xkeysym::key::KP_7,
        Code::Numpad8 => xkeysym::key::KP_8,
        Code::Numpad9 => xkeysym::key::KP_9,
        Code::NumpadAdd => xkeysym::key::KP_Add,
        Code::NumpadDecimal => xkeysym::key::KP_Decimal,
        Code::NumpadDivide => xkeysym::key::KP_Divide,
        Code::NumpadMultiply => xkeysym::key::KP_Multiply,
        Code::NumpadSubtract => xkeysym::key::KP_Subtract,
        Code::Escape => xkeysym::key::Escape,
        Code::PrintScreen => xkeysym::key::Print,
        Code::ScrollLock => xkeysym::key::Scroll_Lock,
        Code::NumLock => xkeysym::key::Num_Lock,
        Code::F1 => xkeysym::key::F1,
        Code::F2 => xkeysym::key::F2,
        Code::F3 => xkeysym::key::F3,
        Code::F4 => xkeysym::key::F4,
        Code::F5 => xkeysym::key::F5,
        Code::F6 => xkeysym::key::F6,
        Code::F7 => xkeysym::key::F7,
        Code::F8 => xkeysym::key::F8,
        Code::F9 => xkeysym::key::F9,
        Code::F10 => xkeysym::key::F10,
        Code::F11 => xkeysym::key::F11,
        Code::F12 => xkeysym::key::F12,
        Code::F13 => xkeysym::key::F13,
        Code::F14 => xkeysym::key::F14,
        Code::F15 => xkeysym::key::F15,
        Code::F16 => xkeysym::key::F16,
        Code::F17 => xkeysym::key::F17,
        Code::F18 => xkeysym::key::F18,
        Code::F19 => xkeysym::key::F19,
        Code::F20 => xkeysym::key::F20,
        Code::F21 => xkeysym::key::F21,
        Code::F22 => xkeysym::key::F22,
        Code::F23 => xkeysym::key::F23,
        Code::F24 => xkeysym::key::F24,
        Code::AudioVolumeDown => xkeysym::key::XF86_AudioLowerVolume,
        Code::AudioVolumeMute => xkeysym::key::XF86_AudioMute,
        Code::AudioVolumeUp => xkeysym::key::XF86_AudioRaiseVolume,
        Code::MediaPlay => xkeysym::key::XF86_AudioPlay,
        Code::MediaPause => xkeysym::key::XF86_AudioPause,
        Code::MediaStop => xkeysym::key::XF86_AudioStop,
        Code::MediaTrackNext => xkeysym::key::XF86_AudioNext,
        Code::MediaTrackPrevious => xkeysym::key::XF86_AudioPrev,
        Code::Pause => xkeysym::key::Pause,
        _ => return None,
    })
}

fn modifiers_to_x11_mods(modifiers: Modifiers) -> ModMask {
    let mut x11mods = ModMask::default();
    if modifiers.contains(Modifiers::SHIFT) {
        x11mods |= ModMask::SHIFT;
    }
    if modifiers.intersects(Modifiers::SUPER | Modifiers::META) {
        x11mods |= ModMask::M4;
    }
    if modifiers.contains(Modifiers::ALT) {
        x11mods |= ModMask::M1;
    }
    if modifiers.contains(Modifiers::CONTROL) {
        x11mods |= ModMask::CONTROL;
    }
    x11mods
}

#[cfg(test)]
mod actor_shutdown_tests {
    use super::*;
    #[test]
    fn a_forgotten_hotkey_leaves_no_empty_key() {
        let state = |id| HotKeyState {
            id,
            keysym: xkeysym::key::D,
            pressed: false,
            heard: false,
            mods: ModMask::M1,
            refused: None,
        };
        let mut hotkeys = BTreeMap::from([(40, vec![state(1), state(2)])]);
        assert!(forget(&mut hotkeys, 40, 3).is_none());
        assert_eq!(forget(&mut hotkeys, 40, 1).map(|state| state.id), Some(1));
        assert_eq!(hotkeys[&40].len(), 1);
        assert_eq!(forget(&mut hotkeys, 40, 2).map(|state| state.id), Some(2));
        assert!(hotkeys.is_empty());
    }
    fn mock_manager() -> (
        GlobalHotKeyManager,
        crossbeam_channel::Receiver<ThreadMessage>,
    ) {
        let (tx, rx) = crossbeam_channel::unbounded();
        (
            GlobalHotKeyManager {
                thread_tx: tx.into(),
            },
            rx,
        )
    }
    #[test]
    fn dead_actor_never_reports_registration_or_unregistration_success() {
        let (manager, rx) = mock_manager();
        drop(rx);
        let key = "Alt+D".parse().unwrap();
        assert!(manager.register(key).is_err());
        assert!(manager.unregister(key).is_err());
        assert!(manager.register_all(&[key]).is_err());
        assert!(manager.unregister_all(&[key]).is_err());
    }
    #[test]
    fn actor_exit_after_accepting_request_is_not_a_successful_acknowledgement() {
        let (manager, rx) = mock_manager();
        let worker = std::thread::spawn(move || {
            drop(rx.recv().unwrap());
        });
        assert!(manager.register("Alt+D".parse().unwrap()).is_err());
        worker.join().unwrap();
    }
}
