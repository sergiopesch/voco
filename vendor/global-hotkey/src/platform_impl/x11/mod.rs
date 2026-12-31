// Copyright 2022-2022 Tauri Programme within The Commons Conservancy
// SPDX-License-Identifier: Apache-2.0
// SPDX-License-Identifier: MIT

use std::collections::BTreeMap;
use std::os::fd::AsFd;
use std::time::{Duration, Instant};

mod wake;

use crossbeam_channel::Sender;
use keyboard_types::{Code, Modifiers};
use x11rb::connection::Connection;
use x11rb::errors::ReplyError;
use x11rb::protocol::xproto::{
    ChangeWindowAttributesAux, ConnectionExt, EventMask, Grab, GrabMode, KeyButMask, Keycode,
    ModMask, Window,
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

/// Every registered hotkey, on a window that has just become a child of the root.
fn grab_all_on(
    conn: &RustConnection,
    hotkeys: &BTreeMap<Keycode, Vec<HotKeyState>>,
    window: Window,
) {
    for (keycode, states) in hotkeys {
        for state in states {
            grab_on(conn, window, *keycode, state.mods);
        }
    }
}

/// Every grab this client has on a window that has just left the root for a
/// frame, whose own grab covers it. Whatever the key: the hotkey may have
/// moved or gone since the window left, when it was no longer found below the
/// root.
fn ungrab_all_on(conn: &RustConnection, window: Window) {
    let any_key = Keycode::from(Grab::ANY);
    if let Ok(cookie) = conn.ungrab_key(any_key, window, ModMask::ANY) {
        cookie.ignore_error();
    }
}

/// Why a hotkey's grab on the root was refused.
enum RootGrab {
    /// Another program holds the same key with the same modifiers.
    Taken,
    Failed(String),
}

/// Grabs a hotkey on the root window, which alone decides whether it is
/// held. A refusal leaves none of its grabs behind.
fn grab_on_root(
    conn: &RustConnection,
    root: Window,
    keycode: Keycode,
    mods: ModMask,
) -> Result<(), RootGrab> {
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
            .map_err(|err| RootGrab::Failed(err.to_string()))?;

        if let Err(err) = result.check() {
            return match err {
                ReplyError::ConnectionError(err) => Err(RootGrab::Failed(err.to_string())),
                ReplyError::X11Error(err) => {
                    if let ErrorKind::Access = err.error_kind {
                        for m in ignored_mods() {
                            if let Ok(result) = conn.ungrab_key(keycode, root, mods | m) {
                                result.ignore_error();
                            }
                        }

                        Err(RootGrab::Taken)
                    } else {
                        Err(RootGrab::Failed(format!("{err:?}")))
                    }
                }
            };
        }
    }
    Ok(())
}

/// What a hotkey's key types with the hotkey's own Shift. A hotkey names a
/// letter by its capital, which its key types only with Shift: on a Turkish
/// keyboard i is on one key, and I, with Shift, on another, the ı key.
///
/// A hotkey beside the same one without Shift is that one's key: VOCO adds it
/// for a press that lands while VOCO itself holds Shift for a paste.
///
/// With the symbol goes whether the key types it alone, for a hotkey without
/// Shift of its own.
fn typed_keysym(
    hotkeys: &BTreeMap<Keycode, Vec<HotKeyState>>,
    hotkey: HotKey,
) -> Option<(RawKeysym, bool)> {
    let keysym = keycode_to_x11_keysym(hotkey.key)?;
    let mods = modifiers_to_x11_mods(hotkey.mods);
    let small = match keysym {
        xkeysym::key::A..=xkeysym::key::Z => keysym - xkeysym::key::A + xkeysym::key::a,
        _ => keysym,
    };
    let plain = |state: &HotKeyState| state.keysym == small && state.mods | ModMask::SHIFT == mods;
    let with_shift = hotkey.mods.contains(Modifiers::SHIFT);
    if with_shift && !hotkeys.values().flatten().any(plain) {
        Some((keysym, false))
    } else {
        Some((small, true))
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
        typed_keysym(hotkeys, hotkey),
    );

    let Some((keysym, alone)) = key else {
        return Err(Error::FailedToRegister(format!(
            "Unknown scancode for key: {}",
            hotkey.key
        )));
    };

    let keycode = keysym_to_keycode(conn, keysym, alone).map_err(Error::FailedToRegister)?;

    let Some(keycode) = keycode else {
        return Err(Error::FailedToRegister(format!(
            "Unable to find keycode for key: {}",
            hotkey.key
        )));
    };

    // VOCO: a hotkey is one entry wherever its key is now, so one registered
    // before the layout changed is found too.
    if hotkeys.values().flatten().any(|e| e.id == hotkey.id()) {
        return Err(Error::AlreadyRegistered(hotkey));
    }

    grab_on_root(conn, root, keycode, mods).map_err(|refusal| match refusal {
        RootGrab::Taken => Error::AlreadyRegistered(hotkey),
        RootGrab::Failed(reason) => Error::FailedToRegister(reason),
    })?;

    let entry = hotkeys.entry(keycode).or_default();
    match entry.iter().find(|e| e.mods == mods) {
        None => {
            let state = HotKeyState {
                id: hotkey.id(),
                mods,
                keysym,
                alone,
                held: Held::No,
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

    // VOCO: the key the hotkey is grabbed on, which is no longer the key that
    // types it once the layout has changed and the grab could not follow.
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

    forget(hotkeys, keycode, hotkey.id());
    Ok(())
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

// VOCO: a grab names a key by its number, and the key that types a hotkey's
// symbol is another one after the layout changes, or when another of the
// keyboard's layouts comes into use. Left where it was registered, the hotkey
// stayed on the key that typed its letter before: with Dvorak set after VOCO
// started, the shortcut's own key did nothing and its letter reached the
// app, while the key marked with the old letter toggled. So after each such
// change every hotkey moves to the key that types it now (keycode_of). One
// that has no such key, or whose new key another program holds, stays where
// it is.
// A hotkey held down through the move is reported released: its release
// would come from a key that is no longer its own.
/// Returns whether another program held a hotkey's new key.
fn follow_keyboard(
    conn: &RustConnection,
    root: Window,
    hotkeys: &mut BTreeMap<Keycode, Vec<HotKeyState>>,
) -> bool {
    let mut taken = false;
    let Some(layout) = Layout::read(conn) else {
        return taken;
    };
    for (from, id, to) in moves(hotkeys, &layout) {
        let Some(mods) = hotkeys
            .get(&from)
            .and_then(|states| states.iter().find(|state| state.id == id))
            .map(|state| state.mods)
        else {
            continue;
        };
        let occupied = hotkeys
            .get(&to)
            .is_some_and(|states| states.iter().any(|state| state.mods == mods));
        if occupied {
            continue;
        }
        if let Err(refusal) = grab_on_root(conn, root, to, mods) {
            taken |= matches!(refusal, RootGrab::Taken);
            continue;
        }
        for m in ignored_mods() {
            if let Ok(cookie) = conn.ungrab_key(from, root, mods | m) {
                cookie.ignore_error();
            }
        }
        for window in top_level_windows(conn, root) {
            ungrab_on(conn, window, from, mods);
            grab_on(conn, window, to, mods);
        }
        let Some(mut state) = forget(hotkeys, from, id) else {
            continue;
        };
        state.release();
        hotkeys.entry(to).or_default().push(state);
    }
    taken
}

/// Each hotkey whose key is another one in `layout`: the key it is on, its id
/// and the key it moves to.
fn moves(
    hotkeys: &BTreeMap<Keycode, Vec<HotKeyState>>,
    layout: &Layout,
) -> Vec<(Keycode, u32, Keycode)> {
    hotkeys
        .iter()
        .flat_map(|(from, states)| {
            states.iter().filter_map(move |state| {
                let to = layout.keycode_of(state.keysym, state.alone)?;
                (to != *from).then_some((*from, state.id, to))
            })
        })
        .collect()
}

/// When to try a taken key again, each time after the one before. A desktop
/// moves its own shortcuts on the same events as this actor, and one of them
/// can still be on the hotkey's new key a moment longer.
const TRY_AGAIN: [Duration; 4] = [
    Duration::from_millis(50),
    Duration::from_millis(250),
    Duration::from_secs(1),
    Duration::from_secs(3),
];

/// How often to ask whether a key is up whose release nobody will report.
const ASK_FOR_RELEASE: Duration = Duration::from_millis(20);

/// Reports the release of each hotkey the server no longer reports itself.
/// Returns whether one of them is still down.
fn find_releases(conn: &RustConnection, hotkeys: &mut BTreeMap<Keycode, Vec<HotKeyState>>) -> bool {
    let unheard = |state: &HotKeyState| state.held == Held::Unheard;
    if !hotkeys.values().flatten().any(unheard) {
        return false;
    }
    let keymap = conn.query_keymap().ok().and_then(|it| it.reply().ok());
    let is_down = |key: Keycode| {
        let bits = keymap
            .as_ref()
            .map_or(0, |map| map.keys[usize::from(key / 8)]);
        bits & (1 << (key % 8)) != 0
    };
    let mut still_down = false;
    for (keycode, states) in hotkeys {
        for state in states.iter_mut().filter(|state| unheard(state)) {
            if is_down(*keycode) {
                still_down = true;
            } else {
                state.release();
            }
        }
    }
    still_down
}

/// The keyboard's symbols as XKB holds them, and which of its layouts is in use.
struct Layout {
    first: Keycode,
    keys: Vec<xkb::KeySymMap>,
    group: u8,
}

impl Layout {
    fn read(conn: &RustConnection) -> Option<Self> {
        let device = xkb::ID::USE_CORE_KBD.into();
        let state = xkb::ConnectionExt::xkb_get_state(conn, device)
            .ok()?
            .reply()
            .ok()?;
        let nothing = xkb::MapPart::from(0u8);
        let map = xkb::ConnectionExt::xkb_get_map(
            conn,
            device,
            xkb::MapPart::KEY_SYMS,
            nothing,
            0,
            0,
            0,
            0,
            0,
            0,
            0,
            0,
            xkb::VMod::from(0u8),
            0,
            0,
            0,
            0,
            0,
            0,
        )
        .ok()?
        .reply()
        .ok()?;
        Some(Self {
            first: map.first_key_sym,
            keys: map.map.syms_rtrn?,
            group: state.group.into(),
        })
    }

    /// The key that types `keysym` in the layout in use, else in any layout:
    /// under a layout without the letter, the hotkey is the key of a layout
    /// that has it. The lowest such key, as the core mapping gave before.
    /// Where no layout has it, a letter or a digit is its key on a US
    /// keyboard (us_position).
    ///
    /// A small letter is the key that types it alone, and a capital the key
    /// that types it with Shift (typed_keysym), never one that has it on
    /// another level: Mongolian has an X on the third level of its minus key.
    /// Any other symbol is the key that types it alone or with Shift, before
    /// one that has it only on another level: a UK keyboard has [ on its 8 key
    /// too, with AltGr. For a hotkey without Shift of its own (`alone`), the
    /// key that types it alone comes first: Russian has / alone on the key
    /// beside the left Shift, and with Shift on its backslash key, which is
    /// the lower one. A digit is its lowest key on any level: Settings names a
    /// key of the number row that types something else by its digit. A number
    /// pad key is that key (number_pad_key).
    fn keycode_of(&self, keysym: RawKeysym, alone: bool) -> Option<Keycode> {
        if let Some(keycode) = number_pad_key(keysym) {
            return Some(keycode);
        }
        let letter = matches!(
            keysym,
            xkeysym::key::a..=xkeysym::key::z | xkeysym::key::A..=xkeysym::key::Z
        );
        let has = |levels: &[RawKeysym]| !letter && levels.contains(&keysym);
        let types = |levels: &[RawKeysym]| match keysym {
            xkeysym::key::a..=xkeysym::key::z => levels.first() == Some(&keysym),
            xkeysym::key::A..=xkeysym::key::Z => levels.get(1) == Some(&keysym),
            xkeysym::key::_0..=xkeysym::key::_9 => has(levels),
            _ => levels.iter().take(2).any(|level| *level == keysym),
        };
        let alone = alone && !matches!(keysym, xkeysym::key::_0..=xkeysym::key::_9);
        let types_alone = |levels: &[RawKeysym]| alone && levels.first() == Some(&keysym);
        // A key without symbols has a width of 0, which `chunks` refuses.
        let width = |key: &xkb::KeySymMap| usize::from(key.width).max(1);
        let in_use = |wanted: &dyn Fn(&[RawKeysym]) -> bool| {
            self.keys.iter().position(|key| {
                key_layout(key.group_info, self.group)
                    .and_then(|layout| key.syms.chunks(width(key)).nth(usize::from(layout)))
                    .is_some_and(wanted)
            })
        };
        let in_any = |wanted: &dyn Fn(&[RawKeysym]) -> bool| {
            self.keys
                .iter()
                .position(|key| key.syms.chunks(width(key)).any(wanted))
        };
        let index = in_use(&types_alone)
            .or_else(|| in_use(&types))
            .or_else(|| in_use(&has))
            .or_else(|| in_any(&types_alone))
            .or_else(|| in_any(&types))
            .or_else(|| in_any(&has));
        match index {
            Some(index) => u8::try_from(index).ok()?.checked_add(self.first),
            None => us_position(keysym),
        }
    }
}

/// The key that types a letter or a digit on a US keyboard. With Russian
/// alone no key types a Latin letter, and no shortcut with one could be
/// registered, though a browser engine, and so VOCO's recorder, names each
/// key by the letter it has there.
fn us_position(keysym: RawKeysym) -> Option<Keycode> {
    const ROWS: [(Keycode, &[u8]); 4] = [
        (10, b"1234567890"),
        (24, b"QWERTYUIOP"),
        (38, b"ASDFGHJKL"),
        (52, b"ZXCVBNM"),
    ];
    key_in(&ROWS, u8::try_from(keysym).ok()?.to_ascii_uppercase())
}

/// The number pad's key of that name. Settings names those keys by where they
/// are, since what they type changes with Num Lock and the layout: a German
/// decimal key types a comma, and Arabic has its own digits there.
fn number_pad_key(keysym: RawKeysym) -> Option<Keycode> {
    const ROWS: [(Keycode, &[u8]); 5] = [
        (63, b"*"),
        (79, b"789-456+1230."),
        (104, b"\r"),
        (106, b"/"),
        (125, b"="),
    ];
    // Such a keysym is its character's code plus this.
    let name = keysym.checked_sub(0xff80)?;
    key_in(&ROWS, u8::try_from(name).ok()?)
}

/// The key called `name`, in rows of keys that each start at a key's number.
fn key_in(rows: &[(Keycode, &[u8])], name: u8) -> Option<Keycode> {
    rows.iter().find_map(|(first, row)| {
        let index = row.iter().position(|key| *key == name)?;
        first.checked_add(u8::try_from(index).ok()?)
    })
}

/// Which of a key's own layouts answers while the keyboard's layout `group`
/// is in use. A key with fewer layouts wraps, clamps or redirects, as XKB's
/// group info for it says (XkbNumGroups, XkbOutOfRangeGroupInfo).
fn key_layout(group_info: u8, group: u8) -> Option<u8> {
    let layouts = group_info & 0x0f;
    if layouts == 0 {
        return None;
    }
    if group < layouts {
        return Some(group);
    }
    Some(match group_info & 0xc0 {
        // XkbClampIntoRange
        0x40 => layouts - 1,
        // XkbRedirectIntoRange
        0x80 => Some((group_info & 0x30) >> 4)
            .filter(|to| *to < layouts)
            .unwrap_or(0),
        // XkbWrapIntoRange
        _ => group % layouts,
    })
}

/// Whether a hotkey's key is down, and who will say that it is up again.
#[derive(Clone, Copy, PartialEq)]
enum Held {
    No,
    /// The server, through the grab on this window.
    On(Window),
    /// Nobody: the server ends a grab with the window it is on, when that is
    /// unmapped or destroyed. find_releases asks for the key instead.
    Unheard,
}

struct HotKeyState {
    id: u32,
    held: Held,
    mods: ModMask,
    /// What the hotkey's key types (typed_keysym), to find that key again in
    /// another layout.
    keysym: RawKeysym,
    /// It types that alone, for a hotkey without Shift of its own.
    alone: bool,
}

impl HotKeyState {
    /// `window` is the one whose grab reported the press. A key held down
    /// repeats, and may do so through another window's grab.
    fn press(&mut self, window: Window) {
        if self.held == Held::No {
            GlobalHotKeyEvent::send(GlobalHotKeyEvent {
                id: self.id,
                state: crate::HotKeyState::Pressed,
            });
        }
        self.held = Held::On(window);
    }

    fn release(&mut self) {
        if self.held != Held::No {
            GlobalHotKeyEvent::send(GlobalHotKeyEvent {
                id: self.id,
                state: crate::HotKeyState::Released,
            });
        }
        self.held = Held::No;
    }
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

    // VOCO: hear when the keyboard gets another layout or another of its
    // layouts comes into use, to move each hotkey to the key that types it
    // then (follow_keyboard). A client that uses XKB gets no core
    // MappingNotify for a new keyboard, so these are asked for by name; of
    // the state, only the layout in use, never each modifier. Without them
    // the hotkeys stay on the keys they were registered on.
    if let Ok(cookie) = xkb::ConnectionExt::xkb_select_events(
        &conn,
        xkb::ID::USE_CORE_KBD.into(),
        xkb::EventType::from(0u8),
        xkb::EventType::NEW_KEYBOARD_NOTIFY | xkb::EventType::MAP_NOTIFY,
        xkb::MapPart::KEY_SYMS,
        xkb::MapPart::KEY_SYMS,
        &xkb::SelectEventsAux::new().state_notify(xkb::SelectEventsAuxStateNotify {
            affect_state: xkb::StatePart::GROUP_STATE,
            state_details: xkb::StatePart::GROUP_STATE,
        }),
    ) {
        cookie.ignore_error();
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

    // X11 sends masks for Lock keys as well, and we only care about the 4 below
    let full_mask = KeyButMask::CONTROL | KeyButMask::SHIFT | KeyButMask::MOD4 | KeyButMask::MOD1;

    // A hotkey whose key another program held (TRY_AGAIN): when to try it
    // next, and how often that was done.
    let mut try_again: Option<(Instant, usize)> = None;

    loop {
        conn.flush()
            .map_err(|_| "X11 output connection failed".to_string())?;
        let mut events_drained = false;
        let mut keyboard_changed = false;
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
                            if event_mods == state.mods {
                                state.press(event.event);
                            }
                        }
                    }
                }
                Event::KeyRelease(event) => {
                    let keycode = event.detail;

                    if let Some(entry) = hotkeys.get_mut(&keycode) {
                        for state in entry {
                            state.release();
                        }
                    }
                }
                Event::CreateNotify(event) if event.parent == root => {
                    grab_all_on(&conn, &hotkeys, event.window);
                    grabs_moved = true;
                }
                Event::ReparentNotify(event) if event.event == root => {
                    if event.parent == root {
                        grab_all_on(&conn, &hotkeys, event.window);
                    } else {
                        ungrab_all_on(&conn, event.window);
                    }
                    grabs_moved = true;
                }
                // A window that is destroyed or taken into a frame while it
                // is mapped is unmapped first.
                Event::UnmapNotify(event) => {
                    for state in hotkeys.values_mut().flatten() {
                        if state.held == Held::On(event.window) {
                            state.held = Held::Unheard;
                        }
                    }
                }
                Event::XkbNewKeyboardNotify(_)
                | Event::XkbMapNotify(_)
                | Event::XkbStateNotify(_)
                | Event::MappingNotify(_) => keyboard_changed = true,
                _ => {}
            }
        }
        // Once for a burst: a new layout arrives as several events.
        let now = Instant::now();
        let tries = match try_again {
            _ if keyboard_changed => Some(0),
            Some((at, tries)) if at <= now => Some(tries),
            _ => None,
        };
        if let Some(tries) = tries {
            let taken = follow_keyboard(&conn, root, &mut hotkeys);
            let next = TRY_AGAIN.get(tries).filter(|_| taken);
            try_again = next.map(|after| (now + *after, tries + 1));
            grabs_moved = true;
        }
        let still_down = find_releases(&conn, &mut hotkeys);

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
                // while an already-buffered X event remains unprocessed. Nor before
                // the grabs moved above are on their way: the flush at the top
                // of the loop sends them, and may buffer events as it writes.
                if events_drained && !grabs_moved {
                    let ask = still_down.then(|| Instant::now() + ASK_FOR_RELEASE);
                    let deadline = ask.into_iter().chain(try_again.map(|(at, _)| at)).min();
                    thread_rx
                        .wait(conn.stream().as_fd(), deadline)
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
        Code::NumpadEnter => xkeysym::key::KP_Enter,
        Code::NumpadEqual => xkeysym::key::KP_Equal,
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

/// The key to grab for `keysym` by the keyboard's layouts (Layout::keycode_of),
/// or by the core mapping when XKB gives no map.
fn keysym_to_keycode(
    conn: &RustConnection,
    keysym: RawKeysym,
    alone: bool,
) -> Result<Option<Keycode>, String> {
    if let Some(layout) = Layout::read(conn) {
        return Ok(layout.keycode_of(keysym, alone));
    }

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

    for (i, keysyms) in mapping.keysyms.chunks(keysyms_per_keycode).enumerate() {
        if keysyms.contains(&keysym) {
            return Ok(Some(min_keycode + i as u8));
        }
    }

    Ok(None)
}

#[cfg(test)]
mod layout_tests {
    use super::*;

    const D: RawKeysym = xkeysym::key::D;
    const E: RawKeysym = xkeysym::key::E;
    const H: RawKeysym = xkeysym::key::H;
    const CHE: RawKeysym = 0x6de; // Cyrillic_che, where a Russian layout has no Latin letter

    // Whether a hotkey has no Shift of its own (typed_keysym).
    const ALONE: bool = true;
    const WITH_SHIFT: bool = false;

    fn key<const WIDTH: usize>(
        layouts: u8,
        out_of_range: u8,
        levels: &[[RawKeysym; WIDTH]],
    ) -> xkb::KeySymMap {
        xkb::KeySymMap {
            kt_index: [0; 4],
            group_info: layouts | out_of_range,
            width: WIDTH as u8,
            syms: levels.iter().flatten().copied().collect(),
        }
    }

    /// Keys 40 and 43 of a keyboard whose first layout is US and second Dvorak:
    /// the key marked D types d, then e; the key marked H types h, then d.
    fn us_then_dvorak(group: u8) -> Layout {
        Layout {
            first: 40,
            keys: vec![
                key(2, 0, &[[xkeysym::key::d, D], [xkeysym::key::e, E]]),
                key(1, 0, &[[CHE, CHE]]),
                key::<2>(0, 0, &[]),
                key(2, 0, &[[xkeysym::key::h, H], [xkeysym::key::d, D]]),
            ],
            group,
        }
    }

    #[test]
    fn a_hotkey_is_the_key_that_types_it_in_the_layout_in_use() {
        assert_eq!(us_then_dvorak(0).keycode_of(D, WITH_SHIFT), Some(40));
        assert_eq!(us_then_dvorak(1).keycode_of(D, WITH_SHIFT), Some(43));
        assert_eq!(us_then_dvorak(0).keycode_of(H, WITH_SHIFT), Some(43));
        assert_eq!(us_then_dvorak(1).keycode_of(E, WITH_SHIFT), Some(40));
    }

    #[test]
    fn a_layout_without_the_letter_keeps_the_key_of_one_that_has_it() {
        assert_eq!(us_then_dvorak(1).keycode_of(H, WITH_SHIFT), Some(43));
        assert_eq!(us_then_dvorak(0).keycode_of(E, WITH_SHIFT), Some(40));
    }

    #[test]
    fn a_letter_is_the_key_that_types_it_with_the_hotkeys_own_shift() {
        use xkeysym::key::{ccircumflex, i, idotless, minus, slash, x};
        use xkeysym::key::{Ccircumflex, Iabovedot, _7, I, X};
        // Turkish: the ı key, which types I with Shift, comes before the i key.
        let turkish = Layout {
            first: 47,
            keys: vec![key(1, 0, &[[idotless, I]]), key(1, 0, &[[i, Iabovedot]])],
            group: 0,
        };
        assert_eq!(turkish.keycode_of(i, ALONE), Some(48));
        assert_eq!(turkish.keycode_of(I, WITH_SHIFT), Some(47));
        // US, then Mongolian, whose minus key has X on its third level.
        let us_then_mongolian = |group| Layout {
            first: 52,
            keys: vec![
                key(2, 0, &[[minus, 0, 0, 0], [CHE, CHE, X, 0]]),
                key(2, 0, &[[x, X], [CHE, CHE]]),
            ],
            group,
        };
        for group in [0, 1] {
            assert_eq!(us_then_mongolian(group).keycode_of(x, ALONE), Some(53));
            assert_eq!(us_then_mongolian(group).keycode_of(X, WITH_SHIFT), Some(53));
        }
        // Portuguese Esperanto has x only on the third level of its ĉ key.
        let esperanto = Layout {
            first: 28,
            keys: vec![key(1, 0, &[[ccircumflex, Ccircumflex, x, X]])],
            group: 0,
        };
        assert_eq!(esperanto.keycode_of(x, ALONE), Some(53));
        // Any other symbol is the key that types it with Shift too: / is
        // Shift+7 in German.
        let german = Layout {
            first: 16,
            keys: vec![key(1, 0, &[[_7, slash]])],
            group: 0,
        };
        assert_eq!(german.keycode_of(slash, WITH_SHIFT), Some(16));
        assert_eq!(german.keycode_of(slash, ALONE), Some(16));
    }

    #[test]
    fn a_symbol_without_shift_is_the_key_that_types_it_alone() {
        use xkeysym::key::{backslash, bar, slash, XF86_AudioPause, XF86_AudioPlay};
        // Russian has / with Shift on its backslash key, and alone on the key
        // beside the left Shift. Armenian has none.
        let russian_and_armenian = |group| Layout {
            first: 93,
            keys: vec![
                key(2, 0, &[[backslash, slash], [CHE, CHE]]),
                key(2, 0, &[[slash, bar], [CHE, CHE]]),
            ],
            group,
        };
        for group in [0, 1] {
            let layout = russian_and_armenian(group);
            assert_eq!(layout.keycode_of(slash, ALONE), Some(94));
            assert_eq!(layout.keycode_of(slash, WITH_SHIFT), Some(93));
        }
        // Some keyboards have a Pause key beside a Play key that is Pause
        // with Shift.
        let media = Layout {
            first: 172,
            keys: vec![
                key(1, 0, &[[XF86_AudioPlay, XF86_AudioPause]]),
                key(1, 0, &[[XF86_AudioPause, 0]]),
            ],
            group: 0,
        };
        assert_eq!(media.keycode_of(XF86_AudioPause, ALONE), Some(173));
        assert_eq!(media.keycode_of(XF86_AudioPause, WITH_SHIFT), Some(172));
    }

    #[test]
    fn a_symbol_is_the_key_that_types_it_without_altgr() {
        use xkeysym::key::{asterisk, backslash, braceleft, bracketleft, comma, l, period};
        use xkeysym::key::{plus, slash, Left, _4, _8, L};
        // UK: [ is on its own key, and with AltGr on the 8 key too.
        let uk = Layout {
            first: 17,
            keys: vec![
                key(1, 0, &[[_8, asterisk, bracketleft]]),
                key(1, 0, &[[bracketleft, braceleft, 0]]),
            ],
            group: 0,
        };
        assert_eq!(uk.keycode_of(bracketleft, WITH_SHIFT), Some(18));
        // Neo has the arrows on letter keys.
        let neo = Layout {
            first: 46,
            keys: vec![key(1, 0, &[[l, L, 0, Left]]), key(1, 0, &[[Left, 0]])],
            group: 0,
        };
        assert_eq!(neo.keycode_of(Left, WITH_SHIFT), Some(47));
        // US, then Russian, which has / with Shift on its backslash key, then
        // a layout that has it with AltGr alone. The one in use still decides.
        let us_and_more = |group| Layout {
            first: 51,
            keys: vec![
                key(
                    3,
                    0,
                    &[[backslash, 0, 0], [backslash, slash, 0], [plus, 0, 0]],
                ),
                key(3, 0, &[[slash, 0, 0], [period, comma, 0], [CHE, CHE, 0]]),
                key(3, 0, &[[comma, 0, 0], [CHE, CHE, 0], [CHE, CHE, slash]]),
            ],
            group,
        };
        for shift in [ALONE, WITH_SHIFT] {
            assert_eq!(us_and_more(0).keycode_of(slash, shift), Some(52));
            assert_eq!(us_and_more(1).keycode_of(slash, shift), Some(51));
            assert_eq!(us_and_more(2).keycode_of(slash, shift), Some(53));
        }
        // Russian in use beside German, whose [ is on AltGr alone.
        let german_and_russian = Layout {
            first: 17,
            keys: vec![key(2, 0, &[[_8, 0, bracketleft], [_8, asterisk, 0]])],
            group: 1,
        };
        assert_eq!(
            german_and_russian.keycode_of(bracketleft, WITH_SHIFT),
            Some(17)
        );
        // Czech's Russian layout has 4 with AltGr on the 4 key, which Settings
        // records by that name, and with Shift on another key.
        let czech_russian = Layout {
            first: 13,
            keys: vec![key(1, 0, &[[CHE, CHE, _4]]), key(1, 0, &[[plus, _4, 0]])],
            group: 0,
        };
        assert_eq!(czech_russian.keycode_of(_4, WITH_SHIFT), Some(13));
        assert_eq!(czech_russian.keycode_of(_4, ALONE), Some(13));
    }

    #[test]
    fn a_hotkey_beside_the_same_one_without_shift_shares_its_key() {
        use xkeysym::key::{d, slash};
        let typed = |hotkeys: &_, name: &str| typed_keysym(hotkeys, name.parse().unwrap());
        let beside = |name: &str| {
            let hotkey: HotKey = name.parse().unwrap();
            let (keysym, alone) = typed_keysym(&BTreeMap::new(), hotkey).unwrap();
            let state = HotKeyState {
                id: hotkey.id(),
                held: Held::No,
                mods: modifiers_to_x11_mods(hotkey.mods),
                keysym,
                alone,
            };
            BTreeMap::from([(40, vec![state])])
        };
        let alone = BTreeMap::new();
        assert_eq!(typed(&alone, "Alt+D"), Some((d, ALONE)));
        assert_eq!(typed(&alone, "Alt+Shift+D"), Some((D, WITH_SHIFT)));
        assert_eq!(typed(&alone, "Alt+Slash"), Some((slash, ALONE)));
        assert_eq!(typed(&alone, "Alt+Shift+Slash"), Some((slash, WITH_SHIFT)));
        // VOCO's own Shift: the same key, whichever one types D or / with Shift.
        assert_eq!(typed(&beside("Alt+D"), "Shift+Alt+D"), Some((d, ALONE)));
        assert_eq!(
            typed(&beside("Alt+Slash"), "Shift+Alt+Slash"),
            Some((slash, ALONE))
        );
        // Another letter or other modifiers say nothing about this one.
        assert_eq!(
            typed(&beside("Alt+E"), "Alt+Shift+D"),
            Some((D, WITH_SHIFT))
        );
        assert_eq!(
            typed(&beside("Super+D"), "Alt+Shift+D"),
            Some((D, WITH_SHIFT))
        );
    }

    #[test]
    fn a_hotkey_moves_to_its_key_in_the_new_layout_by_its_own_shift() {
        use xkeysym::key::{backslash, bar, slash};
        // On the US / key: a hotkey, the one VOCO adds for its own Shift, and
        // one whose Shift is the person's.
        let mut hotkeys = BTreeMap::from([(61, vec![])]);
        let mut add = |name: &str| {
            let hotkey: HotKey = name.parse().unwrap();
            let (keysym, alone) = typed_keysym(&hotkeys, hotkey).unwrap();
            hotkeys.get_mut(&61).unwrap().push(HotKeyState {
                id: hotkey.id(),
                held: Held::No,
                mods: modifiers_to_x11_mods(hotkey.mods),
                keysym,
                alone,
            });
            hotkey.id()
        };
        let (plain, added) = (add("Ctrl+Slash"), add("Shift+Ctrl+Slash"));
        let own = add("Alt+Shift+Slash");
        let us_then_russian = |group| Layout {
            first: 51,
            keys: (51..=94)
                .map(|keycode| match keycode {
                    51 => key(2, 0, &[[backslash, bar], [backslash, slash]]),
                    61 => key(2, 0, &[[slash, 0], [CHE, CHE]]),
                    94 => key(2, 0, &[[0, 0], [slash, bar]]),
                    _ => key::<2>(0, 0, &[]),
                })
                .collect(),
            group,
        };
        assert_eq!(moves(&hotkeys, &us_then_russian(0)), []);
        assert_eq!(
            moves(&hotkeys, &us_then_russian(1)),
            [(61, plain, 94), (61, added, 94), (61, own, 51)]
        );
    }

    #[test]
    fn a_letter_or_digit_no_layout_has_is_its_key_on_a_us_keyboard() {
        let russian = Layout {
            first: 40,
            keys: vec![key(1, 0, &[[CHE, CHE]])],
            group: 0,
        };
        assert_eq!(russian.keycode_of(D, WITH_SHIFT), Some(40));
        assert_eq!(russian.keycode_of(xkeysym::key::x, ALONE), Some(53));
        assert_eq!(russian.keycode_of(xkeysym::key::P, WITH_SHIFT), Some(33));
        assert_eq!(russian.keycode_of(xkeysym::key::_1, WITH_SHIFT), Some(10));
        assert_eq!(russian.keycode_of(xkeysym::key::_0, WITH_SHIFT), Some(19));
        // Another key's name says nothing about where it is.
        assert_eq!(
            russian.keycode_of(xkeysym::key::semicolon, WITH_SHIFT),
            None
        );
    }

    /// Every key VOCO's Settings can record, by the name it records, on the
    /// US keyboard of xkeyboard-config, but for those whose name is another
    /// key's: a second Play, Pause or Print key.
    /// The symbols are numbers here: written as this file's table names them,
    /// a wrong name would agree with itself.
    #[test]
    fn every_key_settings_can_record_is_its_own_on_a_us_keyboard() {
        const TYPED: [(Keycode, &str, &str); 5] = [
            (10, "1234567890-=", "!@#$%^&*()_+"),
            (24, "qwertyuiop[]", "QWERTYUIOP{}"),
            (38, "asdfghjkl;'`", "ASDFGHJKL:\"~"),
            (51, "\\zxcvbnm,./", "|ZXCVBNM<>?"),
            (65, " ", " "),
        ];
        const NAMED: [(Keycode, &str, RawKeysym); 53] = [
            (22, "Backspace", 0xff08),
            (36, "Enter", 0xff0d),
            (63, "NumpadMultiply", 0xffaa),
            (66, "CapsLock", 0xffe5),
            (67, "F1", 0xffbe),
            (68, "F2", 0xffbf),
            (69, "F3", 0xffc0),
            (70, "F4", 0xffc1),
            (71, "F5", 0xffc2),
            (72, "F6", 0xffc3),
            (73, "F7", 0xffc4),
            (74, "F8", 0xffc5),
            (75, "F9", 0xffc6),
            (76, "F10", 0xffc7),
            (77, "NumLock", 0xff7f),
            (78, "ScrollLock", 0xff14),
            (79, "Numpad7", 0xff95),
            (80, "Numpad8", 0xff97),
            (81, "Numpad9", 0xff9a),
            (82, "NumpadSubtract", 0xffad),
            (83, "Numpad4", 0xff96),
            (84, "Numpad5", 0xff9d),
            (85, "Numpad6", 0xff98),
            (86, "NumpadAdd", 0xffab),
            (87, "Numpad1", 0xff9c),
            (88, "Numpad2", 0xff99),
            (89, "Numpad3", 0xff9b),
            (90, "Numpad0", 0xff9e),
            (91, "NumpadDecimal", 0xff9f),
            (95, "F11", 0xffc8),
            (96, "F12", 0xffc9),
            (104, "NumpadEnter", 0xff8d),
            (106, "NumpadDivide", 0xffaf),
            (107, "PrintScreen", 0xff61),
            (110, "Home", 0xff50),
            (111, "ArrowUp", 0xff52),
            (112, "PageUp", 0xff55),
            (113, "ArrowLeft", 0xff51),
            (114, "ArrowRight", 0xff53),
            (115, "End", 0xff57),
            (116, "ArrowDown", 0xff54),
            (117, "PageDown", 0xff56),
            (118, "Insert", 0xff63),
            (119, "Delete", 0xffff),
            (121, "AudioVolumeMute", 0x1008_ff12),
            (122, "AudioVolumeDown", 0x1008_ff11),
            (123, "AudioVolumeUp", 0x1008_ff13),
            (125, "NumpadEqual", 0xffbd),
            (127, "Pause", 0xff13),
            (171, "MediaTrackNext", 0x1008_ff17),
            (172, "MediaPlay", 0x1008_ff14),
            (173, "MediaTrackPrevious", 0x1008_ff16),
            (174, "MediaStop", 0x1008_ff15),
        ];
        // What some of them have on a second level: with Num Lock on, the
        // number pad has digits, and with Shift, the Play key is MediaPause.
        const SECOND_LEVEL: [(Keycode, RawKeysym); 15] = [
            (79, 0xffb7),
            (80, 0xffb8),
            (81, 0xffb9),
            (83, 0xffb4),
            (84, 0xffb5),
            (85, 0xffb6),
            (87, 0xffb1),
            (88, 0xffb2),
            (89, 0xffb3),
            (90, 0xffb0),
            (91, 0xffae),
            (107, 0xff15),
            (127, 0xff6b),
            (172, 0x1008_ff31),
            (174, 0x1008_ff2c),
        ];
        let mut keys: BTreeMap<Keycode, (String, [RawKeysym; 2])> = NAMED
            .iter()
            .map(|(keycode, name, keysym)| (*keycode, ((*name).to_owned(), [*keysym, 0])))
            .collect();
        for (keycode, keysym) in SECOND_LEVEL {
            keys.get_mut(&keycode).unwrap().1[1] = keysym;
        }
        for (first, plain, shifted) in TYPED {
            for ((keycode, plain), shifted) in (first..).zip(plain.chars()).zip(shifted.chars()) {
                let name = if plain == ' ' {
                    "Space".to_owned()
                } else {
                    plain.to_string()
                };
                keys.insert(keycode, (name, [plain.into(), shifted.into()]));
            }
        }
        let us = Layout {
            first: 0,
            keys: (0..=Keycode::MAX)
                .map(|keycode| match keys.get(&keycode) {
                    Some((_, levels)) => key(1, 0, &[*levels]),
                    None => key::<2>(0, 0, &[]),
                })
                .collect(),
            group: 0,
        };
        let wrong: Vec<_> = keys
            .iter()
            .flat_map(|(keycode, (name, _))| {
                [format!("Ctrl+{name}"), format!("Ctrl+Shift+{name}")]
                    .map(|hotkey| (*keycode, hotkey))
            })
            .filter_map(|(keycode, hotkey)| {
                let typed = typed_keysym(&BTreeMap::new(), hotkey.parse().unwrap());
                let found = typed.and_then(|(keysym, alone)| us.keycode_of(keysym, alone));
                (found != Some(keycode)).then_some((hotkey, keycode, found))
            })
            .collect();
        assert_eq!(wrong, []);
        assert_eq!(
            us.keycode_of(xkeysym::key::XF86_AudioPause, WITH_SHIFT),
            Some(172)
        );
    }

    #[test]
    fn a_number_pad_key_is_that_key_whatever_it_types() {
        use xkeysym::key::{KP_Decimal, KP_Delete, KP_End, KP_Separator, KP_1};
        // Armenian has KP_1 on its 1 key too.
        let armenian = Layout {
            first: 10,
            keys: vec![key(1, 0, &[[KP_1, 0]])],
            group: 0,
        };
        assert_eq!(armenian.keycode_of(KP_1, ALONE), Some(87));
        // A German keyboard's decimal key types a comma, and only a key few
        // keyboards have is KP_Decimal.
        let german = Layout {
            first: 91,
            keys: (91..=129)
                .map(|keycode| match keycode {
                    91 => key(1, 0, &[[KP_Delete, KP_Separator]]),
                    129 => key(1, 0, &[[KP_Decimal, KP_Decimal]]),
                    _ => key::<2>(0, 0, &[]),
                })
                .collect(),
            group: 0,
        };
        assert_eq!(german.keycode_of(KP_Decimal, WITH_SHIFT), Some(91));
        // Arabic has its own digits there.
        let arabic = Layout {
            first: 87,
            keys: vec![key(1, 0, &[[KP_End, 0x0100_0661]])],
            group: 0,
        };
        assert_eq!(arabic.keycode_of(KP_1, ALONE), Some(87));
    }

    #[test]
    fn a_key_with_fewer_layouts_answers_as_xkb_says() {
        // One layout answers for every layout of the keyboard.
        assert_eq!(us_then_dvorak(1).keycode_of(CHE, WITH_SHIFT), Some(41));
        assert_eq!(key_layout(0, 0), None);
        assert_eq!(key_layout(2, 0), Some(0));
        assert_eq!(key_layout(2, 1), Some(1));
        // Wraps, clamps to its last, or redirects to the layout it names.
        assert_eq!(key_layout(2, 2), Some(0));
        assert_eq!(key_layout(3, 3), Some(0));
        assert_eq!(key_layout(2 | 0x40, 3), Some(1));
        assert_eq!(key_layout(3 | 0x80 | 0x10, 3), Some(1));
        // A redirect to a layout the key lacks falls to its first.
        assert_eq!(key_layout(2 | 0x80 | 0x30, 3), Some(0));
    }

    #[test]
    fn a_forgotten_hotkey_leaves_no_empty_key() {
        let state = |id| HotKeyState {
            id,
            held: Held::No,
            mods: ModMask::M1,
            keysym: D,
            alone: WITH_SHIFT,
        };
        let mut hotkeys = BTreeMap::from([(40, vec![state(1), state(2)])]);
        assert!(forget(&mut hotkeys, 40, 3).is_none());
        assert_eq!(forget(&mut hotkeys, 40, 1).map(|state| state.id), Some(1));
        assert_eq!(hotkeys[&40].len(), 1);
        assert_eq!(forget(&mut hotkeys, 40, 2).map(|state| state.id), Some(2));
        assert!(hotkeys.is_empty());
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
