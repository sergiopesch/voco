// Copyright 2022-2022 Tauri Programme within The Commons Conservancy
// SPDX-License-Identifier: Apache-2.0
// SPDX-License-Identifier: MIT

use std::collections::BTreeMap;
use std::os::fd::AsFd;
use std::sync::{Mutex, MutexGuard};
use std::time::Duration;

mod wake;

use crossbeam_channel::Sender;
use keyboard_types::{Code, Modifiers};
use x11rb::connection::Connection;
use x11rb::errors::ReplyError;
use x11rb::protocol::xproto::{
    ChangeWindowAttributesAux, ConnectionExt, EventMask, GrabMode, KeyButMask, Keycode, ModMask,
    Window,
};
use x11rb::protocol::{xkb, ErrorKind, Event};
use x11rb::rust_connection::RustConnection;
use xkeysym::RawKeysym;

use crate::{hotkey::HotKey, Error, GlobalHotKeyEvent};

enum ThreadMessage {
    RegisterHotKey(HotKey, Sender<crate::Result<()>>),
    RegisterHotKeys(Vec<HotKey>, Sender<crate::Result<()>>),
    UnRegisterHotKey(HotKey, Sender<crate::Result<()>>),
    UnRegisterHotKeys(Vec<HotKey>, Sender<crate::Result<()>>),
    UnderShift(bool, Sender<()>),
    DropThread,
}

// VOCO: the actor of the process's one manager, for `under_shift`.
static ACTOR: Mutex<Option<wake::WakeSender<ThreadMessage>>> = Mutex::new(None);

fn actor() -> MutexGuard<'static, Option<wake::WakeSender<ThreadMessage>>> {
    ACTOR
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// VOCO: tells the actor that this process is about to hold Shift down with keys
/// of its own, and later that it no longer does. A shortcut pressed meanwhile
/// reaches the server as another chord, with Shift, which no grab names: its
/// letter goes to the focused window. So until the end each hotkey is also
/// grabbed with Shift, and that chord counts as the hotkey. Returns once the
/// server has the grabs; does nothing without a manager.
pub fn under_shift(held: bool) {
    let (tx, rx) = crossbeam_channel::bounded(1);
    let sent = actor()
        .as_ref()
        .is_some_and(|actor| actor.send(ThreadMessage::UnderShift(held, tx)).is_ok());
    // The end needs no answer: events the server sent before it still count.
    if sent && held {
        let _ = rx.recv_timeout(Duration::from_millis(200));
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
        *actor() = Some(thread_tx.clone());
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
        *actor() = None;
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

#[inline]
fn register_hotkey(
    conn: &RustConnection,
    root: Window,
    hotkeys: &mut BTreeMap<Keycode, Vec<HotKeyState>>,
    layout: &Layout,
    hotkey: HotKey,
) -> crate::Result<()> {
    let mods = modifiers_to_x11_mods(hotkey.mods);

    let Some(key) = keycode_to_x11_keysym(hotkey.key) else {
        return Err(Error::FailedToRegister(format!(
            "Unknown scancode for key: {}",
            hotkey.key
        )));
    };

    let Some(keycode) = layout.keycode(key, hotkey.key) else {
        return Err(Error::FailedToRegister(format!(
            "Unable to find keycode for key: {}",
            hotkey.key
        )));
    };

    for m in ignored_mods() {
        let result = conn
            .grab_key(
                false,
                root,
                mods | m,
                keycode,
                GrabMode::ASYNC,
                GrabMode::ASYNC,
            )
            .map_err(|err| Error::FailedToRegister(err.to_string()))?;

        if let Err(err) = result.check() {
            return match err {
                ReplyError::ConnectionError(err) => Err(Error::FailedToRegister(err.to_string())),
                ReplyError::X11Error(err) => {
                    if let ErrorKind::Access = err.error_kind {
                        for m in ignored_mods() {
                            if let Ok(result) = conn.ungrab_key(keycode, root, mods | m) {
                                result.ignore_error();
                            }
                        }

                        Err(Error::AlreadyRegistered(hotkey))
                    } else {
                        Err(Error::FailedToRegister(format!("{err:?}")))
                    }
                }
            };
        }
    }

    let entry = hotkeys.entry(keycode).or_default();
    match entry.iter().find(|e| e.mods == mods) {
        None => {
            let state = HotKeyState {
                hotkey,
                id: hotkey.id(),
                mods,
                pressed: false,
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
    let modifiers = modifiers_to_x11_mods(hotkey.mods);
    // Where it was grabbed, whatever the keyboard's layout is now.
    let Some(keycode) = hotkeys
        .iter()
        .find(|(_, states)| states.iter().any(|state| state.id == hotkey.id()))
        .map(|(keycode, _)| *keycode)
    else {
        return Err(Error::FailedToUnRegister(hotkey));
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

    let entry = hotkeys.entry(keycode).or_default();
    entry.retain(|k| k.mods != modifiers);
    Ok(())
}

/// Grabs each hotkey with Shift too, or gives those grabs back (`under_shift`).
/// One whose chord with Shift is a hotkey of its own keeps it.
fn follow_shift(
    conn: &RustConnection,
    root: Window,
    hotkeys: &BTreeMap<Keycode, Vec<HotKeyState>>,
    held: bool,
) {
    let windows = top_level_windows(conn, root);
    for (keycode, states) in hotkeys {
        for state in states {
            let shifted = state.mods | ModMask::SHIFT;
            if states.iter().any(|other| other.mods == shifted) {
                continue;
            }
            for window in std::iter::once(&root).chain(&windows) {
                if held {
                    grab_on(conn, *window, *keycode, shifted);
                } else {
                    ungrab_on(conn, *window, *keycode, shifted);
                }
            }
        }
    }
    // Any reply says the server has done all of that.
    let _ = conn.get_input_focus().map(|cookie| cookie.reply());
}

/// VOCO: moves each hotkey to the key that types its letter now: the person
/// changed the layout, or switched between those they have.
fn follow_layout(
    conn: &RustConnection,
    root: Window,
    hotkeys: &mut BTreeMap<Keycode, Vec<HotKeyState>>,
    layout: &Layout,
) {
    let windows = top_level_windows(conn, root);
    let mut moved = Vec::new();
    for (keycode, states) in hotkeys.iter_mut() {
        let mut index = 0;
        while index < states.len() {
            let key = states[index].hotkey.key;
            let now = keycode_to_x11_keysym(key).and_then(|keysym| layout.keycode(keysym, key));
            match now.filter(|now| now != keycode) {
                Some(now) => moved.push((*keycode, now, states.remove(index))),
                None => index += 1,
            }
        }
    }
    // All go before any arrives: two hotkeys may have changed places.
    for (old, _, state) in &moved {
        for window in std::iter::once(&root).chain(&windows) {
            ungrab_on(conn, *window, *old, state.mods);
        }
    }
    for (_, now, mut state) in moved {
        for window in std::iter::once(&root).chain(&windows) {
            grab_on(conn, *window, now, state.mods);
        }
        if std::mem::take(&mut state.pressed) {
            GlobalHotKeyEvent::send(GlobalHotKeyEvent {
                id: state.id,
                state: crate::HotKeyState::Released,
            });
        }
        hotkeys.entry(now).or_default().push(state);
    }
}

struct HotKeyState {
    hotkey: HotKey,
    id: u32,
    pressed: bool,
    mods: ModMask,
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

    // VOCO: hear of another keymap, or another of its layouts, to keep each
    // hotkey on the key that types its letter. Not of every modifier's press.
    let layouts = xkb::SelectEventsAux::new().state_notify(xkb::SelectEventsAuxStateNotify {
        affect_state: xkb::StatePart::GROUP_STATE,
        state_details: xkb::StatePart::GROUP_STATE,
    });
    let maps = xkb::MapPart::KEY_SYMS | xkb::MapPart::KEY_TYPES;
    if let Ok(cookie) = xkb::ConnectionExt::xkb_select_events(
        &conn,
        xkb::ID::USE_CORE_KBD.into(),
        xkb::EventType::from(0u16),
        xkb::EventType::MAP_NOTIFY | xkb::EventType::NEW_KEYBOARD_NOTIFY,
        maps,
        maps,
        &layouts,
    ) {
        cookie.ignore_error();
    }
    let mut layout = Layout::read(&conn)?;
    // Whether this process may hold Shift itself, and whether that has ended.
    let (mut shifted, mut unshifted) = (false, false);

    // X11 sends masks for Lock keys as well, and we only care about the 4 below
    let full_mask = KeyButMask::CONTROL | KeyButMask::SHIFT | KeyButMask::MOD4 | KeyButMask::MOD1;

    loop {
        conn.flush()
            .map_err(|_| "X11 output connection failed".to_string())?;
        let mut events_drained = false;
        let mut layout_changed = false;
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
                        // Under this process's own Shift, unless another hotkey is that chord.
                        let shifted = shifted && !entry.iter().any(|state| state.mods == event_mods);
                        for state in entry {
                            let chord = event_mods == state.mods
                                || (shifted && event_mods == state.mods | ModMask::SHIFT);
                            if chord && !state.pressed {
                                GlobalHotKeyEvent::send(GlobalHotKeyEvent {
                                    id: state.id,
                                    state: crate::HotKeyState::Pressed,
                                });
                                state.pressed = true;
                            }
                        }
                    }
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
                }
                Event::ReparentNotify(event) if event.event == root => {
                    follow_top_level_window(&conn, &hotkeys, event.window, event.parent == root);
                }
                Event::MappingNotify(_)
                | Event::XkbMapNotify(_)
                | Event::XkbNewKeyboardNotify(_)
                | Event::XkbStateNotify(_) => layout_changed = true,
                _ => {}
            }
        }
        if layout_changed {
            layout = Layout::read(&conn)?;
            follow_layout(&conn, root, &mut hotkeys, &layout);
            // Reading it may have buffered the press that came with it, where the
            // wait below would not see it.
            events_drained = false;
        }
        // Every press the server sent under that Shift has been seen now.
        if unshifted && events_drained {
            (shifted, unshifted) = (false, false);
        }

        // Recheck the queue after draining wake bytes. A sender queues first,
        // then signals: arriving between this check and poll still wakes us.
        thread_rx
            .drain_signal()
            .map_err(|_| "X11 command wake source failed".to_string())?;
        match thread_rx.queue.try_recv() {
            Ok(msg) => match msg {
                ThreadMessage::RegisterHotKey(hotkey, tx) => {
                    let _ = tx.send(register_hotkey(
                        &conn,
                        root,
                        &mut hotkeys,
                        &layout,
                        hotkey,
                    ));
                }
                ThreadMessage::RegisterHotKeys(keys, tx) => {
                    let result = keys
                        .into_iter()
                        .try_for_each(|hotkey| {
                            register_hotkey(&conn, root, &mut hotkeys, &layout, hotkey)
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
                ThreadMessage::UnderShift(held, tx) => {
                    follow_shift(&conn, root, &hotkeys, held);
                    (shifted, unshifted) = (true, !held);
                    let _ = tx.send(());
                }
                ThreadMessage::DropThread => {
                    return Ok(());
                }
            },
            Err(crossbeam_channel::TryRecvError::Empty) => {
                // poll_for_event above drains x11rb's internal queue as well as
                // the socket. Do not block merely because the raw fd is empty
                // while an already-buffered X event remains unprocessed.
                if events_drained {
                    thread_rx
                        .wait(conn.stream().as_fd(), None)
                        .map_err(|_| "X11 event wait failed".to_string())?;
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
        Code::Quote => xkeysym::key::leftsinglequotemark,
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
        Code::NumLock => xkeysym::key::F1,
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

/// VOCO: which key types which letter now. Upstream takes the first key that
/// has the letter in any layout, once: with a German layout beside the active
/// English one Super+Z was then Super+Y, and with a Russian one alone no key.
struct Layout {
    first: Keycode,
    per_keycode: usize,
    keysyms: Vec<RawKeysym>,
    group: usize,
}

impl Layout {
    fn read(conn: &RustConnection) -> Result<Self, String> {
        let setup = conn.setup();
        let first = setup.min_keycode;
        let mapping = conn
            .get_keyboard_mapping(first, setup.max_keycode - first + 1)
            .map_err(|err| err.to_string())?
            .reply()
            .map_err(|err| err.to_string())?;
        let group = xkb::ConnectionExt::xkb_get_state(conn, xkb::ID::USE_CORE_KBD.into())
            .ok()
            .and_then(|cookie| cookie.reply().ok())
            .map_or(0, |state| usize::from(u8::from(state.group)));
        Ok(Self {
            first,
            per_keycode: mapping.keysyms_per_keycode.into(),
            keysyms: mapping.keysyms,
            group,
        })
    }

    /// The key that types `keysym`, a letter's capital: in the layout in use,
    /// else in another one, else where a keyboard has that key, as for a layout
    /// without Latin letters. The core mapping holds the first two layouts'
    /// plain and shifted symbols in its first four columns.
    fn keycode(&self, keysym: RawKeysym, key: Code) -> Option<Keycode> {
        let in_layout = |group: usize| {
            self.keysyms
                .chunks(self.per_keycode.max(1))
                .position(|symbols| symbols.iter().skip(group * 2).take(2).any(|s| *s == keysym))
        };
        let other = 1 - self.group.min(1);
        // A third or fourth layout's symbols have no fixed column.
        let layouts = if self.group > 1 {
            [0, 1]
        } else {
            [self.group, other]
        };
        layouts
            .into_iter()
            .find_map(in_layout)
            .or_else(|| {
                self.keysyms
                    .chunks(self.per_keycode.max(1))
                    .position(|symbols| symbols.contains(&keysym))
            })
            .and_then(|row| u8::try_from(row).ok()?.checked_add(self.first))
            .or_else(|| physical_keycode(key))
    }
}

/// Where every keyboard has a letter's key, evdev's code and the 8 X adds.
fn physical_keycode(key: Code) -> Option<Keycode> {
    let evdev = match key {
        Code::KeyQ => 16,
        Code::KeyW => 17,
        Code::KeyE => 18,
        Code::KeyR => 19,
        Code::KeyT => 20,
        Code::KeyY => 21,
        Code::KeyU => 22,
        Code::KeyI => 23,
        Code::KeyO => 24,
        Code::KeyP => 25,
        Code::KeyA => 30,
        Code::KeyS => 31,
        Code::KeyD => 32,
        Code::KeyF => 33,
        Code::KeyG => 34,
        Code::KeyH => 35,
        Code::KeyJ => 36,
        Code::KeyK => 37,
        Code::KeyL => 38,
        Code::KeyZ => 44,
        Code::KeyX => 45,
        Code::KeyC => 46,
        Code::KeyV => 47,
        Code::KeyB => 48,
        Code::KeyN => 49,
        Code::KeyM => 50,
        _ => return None,
    };
    Some(evdev + 8)
}

#[cfg(test)]
mod layout_tests {
    use super::*;
    use xkeysym::key;

    /// Keycodes 29 (evdev's Y) and 52 (its Z), four columns, as X lists two layouts.
    fn layout(y: [RawKeysym; 4], z: [RawKeysym; 4], group: usize) -> Layout {
        let mut keysyms = vec![0; 4 * 60];
        keysyms[4 * 21..4 * 22].copy_from_slice(&y);
        keysyms[4 * 44..4 * 45].copy_from_slice(&z);
        Layout {
            first: 8,
            per_keycode: 4,
            keysyms,
            group,
        }
    }

    #[test]
    fn a_letter_is_the_key_that_types_it_in_the_layout_in_use() {
        let (y, z) = ([key::y, key::Y], [key::z, key::Z]);
        let two = |a: [RawKeysym; 2], b: [RawKeysym; 2]| [a[0], a[1], b[0], b[1]];
        let z_key = |layout: Layout| layout.keycode(key::Z, Code::KeyZ);
        // English, German, and both with either in use.
        assert_eq!(z_key(layout(two(y, y), two(z, z), 0)), Some(52));
        assert_eq!(z_key(layout(two(z, z), two(y, y), 0)), Some(29));
        assert_eq!(z_key(layout(two(y, z), two(z, y), 0)), Some(52));
        assert_eq!(z_key(layout(two(y, z), two(z, y), 1)), Some(29));
        // Russian beside English, in use, and Russian alone.
        let cyrillic = [key::Cyrillic_ya, key::Cyrillic_YA];
        assert_eq!(
            z_key(layout(two(y, cyrillic), two(z, cyrillic), 1)),
            Some(52)
        );
        assert_eq!(
            z_key(layout(two(cyrillic, cyrillic), two(cyrillic, cyrillic), 0)),
            Some(52)
        );
    }
}

#[cfg(test)]
mod actor_shutdown_tests {
    use super::*;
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
