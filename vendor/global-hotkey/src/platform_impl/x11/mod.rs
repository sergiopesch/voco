// Copyright 2022-2022 Tauri Programme within The Commons Conservancy
// SPDX-License-Identifier: Apache-2.0
// SPDX-License-Identifier: MIT

use std::collections::BTreeMap;
use std::os::fd::AsFd;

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
    DropThread,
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

/// VOCO: moves each hotkey to the key that has its symbol now, once the
/// keyboard mapping changed. A grab names a key code, looked up when the hotkey
/// is registered: after a change to Dvorak Super+X stayed on the key that types
/// Q there, and the key marked X did nothing. A hotkey stays on its key where
/// the new layout doesn't have its symbol, as a Greek or Russian one alone
/// doesn't, or where another client holds the new key.
fn follow_keyboard_mapping(
    conn: &RustConnection,
    root: Window,
    hotkeys: &mut BTreeMap<Keycode, Vec<HotKeyState>>,
) {
    let mut moved = Vec::new();
    for (&from, states) in hotkeys.iter_mut() {
        states.retain(|state| match keysym_to_keycode(conn, state.keysym) {
            Ok(Some(to)) if to != from => {
                moved.push((from, to, *state));
                false
            }
            _ => true,
        });
    }
    if moved.is_empty() {
        return;
    }
    // All of them are released first: two hotkeys can trade keys.
    let mut windows = top_level_windows(conn, root);
    windows.push(root);
    for (from, _, state) in &moved {
        for window in &windows {
            ungrab_on(conn, *window, *from, state.mods);
        }
    }
    for (from, to, state) in moved {
        let free = ignored_mods().into_iter().all(|m| {
            conn.grab_key(
                false,
                root,
                state.mods | m,
                to,
                GrabMode::ASYNC,
                GrabMode::ASYNC,
            )
            .is_ok_and(|cookie| cookie.check().is_ok())
        });
        if !free {
            ungrab_on(conn, root, to, state.mods);
        }
        let keycode = if free { to } else { from };
        for window in &windows {
            grab_on(conn, *window, keycode, state.mods);
        }
        hotkeys.entry(keycode).or_default().push(state);
    }
}

#[inline]
fn register_hotkey(
    conn: &RustConnection,
    root: Window,
    hotkeys: &mut BTreeMap<Keycode, Vec<HotKeyState>>,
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

    let keycode = keysym_to_keycode(conn, key).map_err(Error::FailedToRegister)?;

    let Some(keycode) = keycode else {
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
                id: hotkey.id(),
                keysym: key,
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
    let (modifiers, key) = (
        modifiers_to_x11_mods(hotkey.mods),
        keycode_to_x11_keysym(hotkey.key),
    );

    let Some(key) = key else {
        return Err(Error::FailedToUnRegister(hotkey));
    };

    // VOCO: the key code it is grabbed on. The layout may have changed since, and
    // looking the symbol up again would leave the grab behind on that key.
    let grabbed = hotkeys
        .iter()
        .find(|(_, states)| states.iter().any(|state| state.id == hotkey.id()))
        .map(|(keycode, _)| *keycode);
    let keycode = match grabbed {
        Some(keycode) => Some(keycode),
        None => keysym_to_keycode(conn, key).map_err(|_err| Error::FailedToUnRegister(hotkey))?,
    };

    let Some(keycode) = keycode else {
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

#[derive(Clone, Copy)]
struct HotKeyState {
    id: u32,
    keysym: RawKeysym,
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

    // VOCO: hear of a changed keyboard mapping, to keep each hotkey on the key
    // that has its symbol (follow_keyboard_mapping). A client that uses XKB gets
    // no core MappingNotify when a whole layout is loaded, so it asks for these.
    let mapping_events = xkb::EventType::NEW_KEYBOARD_NOTIFY | xkb::EventType::MAP_NOTIFY;
    if let Ok(cookie) = xkb::ConnectionExt::xkb_select_events(
        &conn,
        xkb::ID::USE_CORE_KBD.into(),
        xkb::EventType::default(),
        mapping_events,
        xkb::MapPart::KEY_SYMS,
        xkb::MapPart::KEY_SYMS,
        &xkb::SelectEventsAux::new(),
    ) {
        cookie.ignore_error();
    }
    let mut mapping_changed = false;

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

    // X11 sends masks for Lock keys as well, and we only care about the 4 below
    let full_mask = KeyButMask::CONTROL | KeyButMask::SHIFT | KeyButMask::MOD4 | KeyButMask::MOD1;

    loop {
        conn.flush()
            .map_err(|_| "X11 output connection failed".to_string())?;
        let mut events_drained = false;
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
                Event::XkbNewKeyboardNotify(_) | Event::XkbMapNotify(_) => {
                    mapping_changed = true;
                }
                _ => {}
            }
        }

        // Not while a hotkey is held: its release comes from the key it is on.
        if mapping_changed && !hotkeys.values().flatten().any(|state| state.pressed) {
            mapping_changed = false;
            follow_keyboard_mapping(&conn, root, &mut hotkeys);
            // Its replies can have brought events into x11rb's queue.
            events_drained = false;
        }

        // Recheck the queue after draining wake bytes. A sender queues first,
        // then signals: arriving between this check and poll still wakes us.
        thread_rx
            .drain_signal()
            .map_err(|_| "X11 command wake source failed".to_string())?;
        match thread_rx.queue.try_recv() {
            Ok(msg) => match msg {
                ThreadMessage::RegisterHotKey(hotkey, tx) => {
                    let _ = tx.send(register_hotkey(&conn, root, &mut hotkeys, hotkey));
                }
                ThreadMessage::RegisterHotKeys(keys, tx) => {
                    let result = keys
                        .into_iter()
                        .try_for_each(|hotkey| register_hotkey(&conn, root, &mut hotkeys, hotkey));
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
        // VOCO: upstream has the typographic quotation mark here, which many
        // layouts put under AltGr on a letter or a digit.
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
        // VOCO: upstream has F1 here.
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

fn keysym_to_keycode(conn: &RustConnection, keysym: RawKeysym) -> Result<Option<Keycode>, String> {
    let setup = conn.setup();
    let min_keycode = setup.min_keycode;
    let max_keycode = setup.max_keycode;
    let count = max_keycode - min_keycode + 1;

    let mapping = conn
        .get_keyboard_mapping(min_keycode, count)
        .map_err(|err| err.to_string())?
        .reply()
        .map_err(|err| err.to_string())?;

    let keysyms_per_keycode = mapping.keysyms_per_keycode as usize;

    Ok(row_of(&mapping.keysyms, keysyms_per_keycode, keysym).map(|row| min_keycode + row as u8))
}

// VOCO: a shortcut never has AltGr, so a key that has the symbol only under it
// is not the key the shortcut names while another types it plainly or with
// Shift: UK has ] on a key of its own and under AltGr and 9, and upstream took
// the 9. The first four symbols of a key code are the plain and Shift ones of
// two layouts; AltGr's follow. A letter is under AltGr on no layout, only in a
// third one, and stays with the first key that has it.
fn row_of(keysyms: &[RawKeysym], per_keycode: usize, keysym: RawKeysym) -> Option<usize> {
    let letter = (xkeysym::key::A..=xkeysym::key::Z).contains(&keysym);
    let rows = || keysyms.chunks(per_keycode);
    rows()
        .position(|row| !letter && row.iter().take(4).any(|symbol| *symbol == keysym))
        .or_else(|| rows().position(|row| row.contains(&keysym)))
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

#[cfg(test)]
mod key_lookup_tests {
    use super::*;

    #[test]
    fn num_lock_and_the_apostrophe_are_looked_up_by_their_own_symbols() {
        assert_eq!(
            keycode_to_x11_keysym(Code::NumLock),
            Some(xkeysym::key::Num_Lock)
        );
        assert_eq!(
            keycode_to_x11_keysym(Code::Quote),
            Some(xkeysym::key::apostrophe)
        );
    }
    #[test]
    fn a_symbol_is_taken_from_the_key_that_types_it_without_altgr() {
        use xkeysym::key;
        // A row as a server maps a key code: two layouts' plain and Shift
        // symbols, here the same, then the ones under AltGr.
        let row = |plain, shift, altgr| [plain, shift, plain, shift, altgr, 0, 0];
        let nine = row(key::_9, key::parenleft, key::bracketright);
        let brackets = row(key::bracketright, key::braceright, 0);
        let section = row(key::section, key::apostrophe, 0);
        let j = row(key::j, key::J, key::apostrophe);
        // UK: ] has a key of its own and is also under AltGr and 9.
        let uk = [nine, brackets].concat();
        assert_eq!(row_of(&uk, 7, key::bracketright), Some(1));
        assert_eq!(row_of(&uk, 7, key::_9), Some(0));
        // Czech types the apostrophe with Shift, and with AltGr and J.
        let czech = [j, section].concat();
        assert_eq!(row_of(&czech, 7, key::apostrophe), Some(1));
        // German has ] nowhere but under AltGr.
        assert_eq!(row_of(&nine, 7, key::bracketright), Some(0));
        assert_eq!(row_of(&uk, 7, key::F1), None);
        // Three layouts, the third's symbols after the first two's: a letter
        // stays with the first key that has it in any of them.
        let us_ru_fr_q = [key::q, key::Q, 0x6ca, 0x6ea, key::a, key::A, 0];
        let us_ru_fr_a = [key::a, key::A, 0x6c6, 0x6e6, key::q, key::Q, 0];
        let three = [us_ru_fr_q, us_ru_fr_a].concat();
        assert_eq!(row_of(&three, 7, key::A), Some(0));
    }
}
