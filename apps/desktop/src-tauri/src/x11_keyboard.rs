//! X11 paste keys through the XTEST extension, on VOCO's own connection to the
//! X server.
//!
//! One connection per process: its first use opens it, and an error drops it so
//! the next use opens another. The connection that sends the keys also reads
//! which modifiers are down, so a paste reads them once more just before its
//! keys. A helper program that sends the keys in one run can't, and costs a
//! program start for each paste.
//!
//! XTEST keys are the server's own input: they reach whichever window has the
//! keyboard focus, and VOCO's passive grab while the shortcut is held, exactly
//! as a helper's XTEST keys did. They also outlive the program that pressed
//! them: a Shift left down types capitals and holds back every later paste, and
//! an Insert left down pastes over and over. So a VOCO that ends lets its paste
//! finish first (`end`), and one that starts lets go of the keys that a
//! killed VOCO left down (`release_left_keys`).
//!
//! The connection also answers whether anything shows X11 tray icons, which
//! VOCO's texts about its tray depend on.

use std::sync::{Mutex, MutexGuard, TryLockError};
use std::time::{Duration, Instant};

use x11rb::connection::Connection;
use x11rb::errors::ReplyError;
use x11rb::protocol::xinput::{self, ConnectionExt as _};
use x11rb::protocol::xkb::{self, ConnectionExt as _};
use x11rb::protocol::xproto::{
    Atom, AtomEnum, ConnectionExt as _, CreateWindowAux, EventMask, GetWindowAttributesReply,
    GrabMode, GrabStatus, InputFocus, KeyButMask, MapState, ModMask, PropMode, Window, WindowClass,
    KEY_PRESS_EVENT, KEY_RELEASE_EVENT,
};
use x11rb::protocol::xtest::ConnectionExt as _;
use x11rb::rust_connection::RustConnection;
use x11rb::wrapper::ConnectionExt as _;

use crate::key_filters::KeyFilters;
use crate::virtual_keyboard::{LOCKED, NO_SHIFT, WENT_DOWN};

/// The keysyms of the keys of a paste.
const SHIFT_L: u32 = 0xffe1;
const SHIFT_R: u32 = 0xffe2;
const INSERT: u32 = 0xff63;

/// How the server names the keyboard whose keys XTEST's are, after its master's
/// name.
const XTEST: &[u8] = b" XTEST keyboard";

pub const NO_SERVER: &str = "VOCO can't reach the X server, so it can't send the paste keys.";
pub(crate) const WENT_UNDER: &str = "A modifier key went down with VOCO's paste keys, so the app may not have taken the words. Automatic typing stopped.";
const NOT_SHIFT: &str = "The Shift key VOCO pressed didn't work as Shift, so the app may not have taken the words. Automatic typing stopped.";
pub const NO_XTEST: &str =
    "This X server has no XTEST extension or no Insert key, so VOCO can't send the paste keys.";

/// Why a paste gesture typed nothing, or may have typed something.
#[derive(Debug, PartialEq, Eq)]
pub enum PasteError {
    /// No key was sent: the X server doesn't answer, or can't take the keys.
    NoMutation(String),
    /// No key was sent: a modifier had gone down just before. The text goes
    /// again once it is up.
    HeldBack(String),
    /// A key may have gone out.
    Uncertain(String),
}

/// Who gets the keys the server is sent.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Keyboard {
    /// VOCO's own window.
    Own,
    /// No window of any app. With none to give the keyboard to, a window
    /// manager gives it to a window of its own that nobody sees, to the
    /// desktop's, which shows its icons, or to the empty screen, and the keys
    /// are lost there.
    Nobody,
    Another,
}

/// The root window's note of the keycodes a paste has down.
const KEYS_DOWN: &[u8] = b"_VOCO_PASTE_KEYS_DOWN";
/// How a window says what it is, and the types that menus have: Chromium's has
/// the first, those of GTK 3 and Qt the others. GTK 4 gives the first to every
/// popover, one with a text field for a new name too. Such a popover takes the
/// keyboard for itself and a menu of Chromium's doesn't, so the first says
/// something only while nobody has the keyboard.
const WINDOW_TYPE: &str = "_NET_WM_WINDOW_TYPE";
const MENU_TYPES: &[&str] = &[
    "_NET_WM_WINDOW_TYPE_MENU",
    "_NET_WM_WINDOW_TYPE_DROPDOWN_MENU",
    "_NET_WM_WINDOW_TYPE_POPUP_MENU",
    "_NET_WM_WINDOW_TYPE_COMBO",
];
/// EWMH's types for the window that shows the desktop and its icons, and for
/// others that show something without taking text.
const DESKTOP: &str = "_NET_WM_WINDOW_TYPE_DESKTOP";
const NO_APPS: &[&str] = &[
    DESKTOP,
    "_NET_WM_WINDOW_TYPE_DOCK",
    "_NET_WM_WINDOW_TYPE_NOTIFICATION",
    "_NET_WM_WINDOW_TYPE_TOOLTIP",
];
/// The longest VOCO's exit waits for the keys of a paste, which take about a
/// millisecond: an X server that no longer answers must not keep VOCO from
/// quitting.
const EXIT_WAIT: Duration = Duration::from_millis(500);

struct Server {
    connection: RustConnection,
    screen: usize,
    root: Window,
    keys_down: Atom,
    clipboard: Atom,
    /// A window VOCO never shows, for asking who has the keyboard.
    unseen: Window,
}

static SERVER: Mutex<Option<Server>> = Mutex::new(None);

fn slot() -> MutexGuard<'static, Option<Server>> {
    SERVER
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

fn connect() -> Option<Server> {
    let (connection, screen) = x11rb::connect(None).ok()?;
    let root = connection.setup().roots.get(screen)?.root;
    // Asked once before any other XKB request. A server without it answers
    // none of them, so VOCO finds no keys to paste with there. It also keeps
    // the server from telling this connection of each change of the keyboard
    // in use, unasked, which nothing here would ever read.
    let _ = connection.xkb_use_extension(1, 0).ok()?.reply();
    if let Ok(cookie) = connection.xinput_xi_query_version(2, 0) {
        let _ = cookie.reply();
    }
    let keys_down = connection
        .intern_atom(false, KEYS_DOWN)
        .ok()?
        .reply()
        .ok()?;
    let clipboard = connection.intern_atom(false, b"CLIPBOARD").ok()?;
    let clipboard = clipboard.reply().ok()?.atom;
    let unseen = connection.generate_id().ok()?;
    let (shape, class) = (CreateWindowAux::new(), WindowClass::INPUT_ONLY);
    connection
        .create_window(0, unseen, root, 0, 0, 1, 1, 0, class, 0, &shape)
        .ok()?;
    Some(Server {
        connection,
        screen,
        root,
        keys_down: keys_down.atom,
        clipboard,
        unseen,
    })
}

/// Control, Alt (Mod1), Super (Mod4) and AltGr (Mod5): with one of them down,
/// Shift+Insert is another chord. Caps Lock and Num Lock are states, not held
/// keys.
fn breaks_the_chord(mask: KeyButMask) -> bool {
    let others = KeyButMask::CONTROL | KeyButMask::MOD1 | KeyButMask::MOD4 | KeyButMask::MOD5;
    u16::from(mask & others) != 0
}

fn has_shift(mask: KeyButMask) -> bool {
    u16::from(mask & KeyButMask::SHIFT) != 0
}

/// Those and Shift: the modifiers evdev's wait covers. Before the gesture a
/// held Shift is someone's key; under it, Shift is VOCO's own.
fn holds_modifier(mask: KeyButMask) -> bool {
    breaks_the_chord(mask) || has_shift(mask)
}

/// Whether a window ends left of the screen or above it, where a window
/// manager keeps its own.
fn before_the_screen(x: i16, width: u16, y: i16, height: u16) -> bool {
    i32::from(x) + i32::from(width) <= 0 || i32::from(y) + i32::from(height) <= 0
}

fn reads_keys(window: &GetWindowAttributesReply) -> bool {
    window.all_event_masks.contains(EventMask::KEY_PRESS)
}

/// The X server's keymap: what each key does in the layout in use.
struct Keymap {
    first: u8,
    layout: usize,
    types: Vec<xkb::KeyType>,
    keys: Vec<xkb::KeySymMap>,
    /// How many of `actions` each key has, in the keys' order.
    counts: Vec<u8>,
    actions: Vec<xkb::Action>,
}

impl Keymap {
    /// The symbol the key types when pressed with `mods` down or locked, 0 for
    /// none, and the action it has then. A keyboard's key with fewer layouts
    /// than the keymap goes through its own again.
    fn press(&self, key: usize, mods: ModMask) -> Option<(u32, Option<xkb::Action>)> {
        let symbols = self.keys.get(key)?;
        let layout = self
            .layout
            .checked_rem(usize::from(symbols.group_info & 0x0f))?;
        let kind = symbols.kt_index.get(layout)?;
        let kind = self.types.get(usize::from(*kind))?;
        let level = kind
            .map
            .iter()
            .find(|entry| entry.active && entry.mods_mask == mods & kind.mods_mask)
            .map_or(0, |entry| entry.level);
        let place = layout * usize::from(symbols.width) + usize::from(level);
        let before: usize = self.counts.iter().take(key).copied().map(usize::from).sum();
        let action = (place < usize::from(*self.counts.get(key)?))
            .then(|| self.actions.get(before + place).copied())
            .flatten();
        let symbol = symbols.syms.get(place).copied().unwrap_or(0);
        Some((symbol, action))
    }

    fn first_key(&self, does: impl Fn(usize) -> bool) -> Option<u8> {
        let key = (0..self.keys.len()).find(|key| does(*key))?;
        u8::try_from(key).ok()?.checked_add(self.first)
    }

    /// The key that holds Shift, and nothing else, with `locked` on: the left
    /// one wherever it does. A key called Shift can switch layouts, or turn
    /// Caps Lock off while it is on (paste_keymap.rs asks the same on Wayland).
    fn shift(&self, locked: ModMask) -> Option<u8> {
        self.first_key(|key| {
            let Some((0 | SHIFT_L | SHIFT_R, Some(action))) = self.press(key, locked) else {
                return false;
            };
            let held = action.as_setmods().mask;
            action.as_type() == xkb::SAType::SET_MODS
                && held.contains(ModMask::SHIFT)
                && held | locked == ModMask::SHIFT | locked
        })
    }

    /// The key that types Insert under Shift with `locked` on: the one that is
    /// Insert by itself goes first, since a letter key can type it too, as Neo's
    /// V does with Num Lock on.
    fn insert(&self, locked: ModMask) -> Option<u8> {
        let types_it = |key, mods| matches!(self.press(key, mods), Some((INSERT, _)));
        let pastes = |key| types_it(key, locked | ModMask::SHIFT);
        self.first_key(|key| pastes(key) && types_it(key, ModMask::default()))
            .or_else(|| self.first_key(pastes))
    }

    /// The keycodes of Shift and Insert with the modifiers `locked` on, or why
    /// there are none to paste with.
    fn paste_keys(&self, locked: ModMask) -> Result<[u8; 2], &'static str> {
        let insert = self.insert(locked).ok_or(NO_XTEST)?;
        match self.shift(locked) {
            Some(shift) => Ok([shift, insert]),
            None if self.shift(ModMask::default()).is_some() => Err(LOCKED),
            None => Err(NO_SHIFT),
        }
    }
}

impl Server {
    fn atom(&self, name: &str) -> Option<Atom> {
        let atom = self.connection.intern_atom(false, name.as_bytes()).ok()?;
        Some(atom.reply().ok()?.atom)
    }

    /// The modifiers and buttons the server holds, from its pointer state.
    fn mask(&self) -> Option<KeyButMask> {
        let reply = self
            .connection
            .query_pointer(self.root)
            .ok()?
            .reply()
            .ok()?;
        Some(reply.mask)
    }

    /// The windows that own CLIPBOARD and PRIMARY, asked for in one round trip.
    fn selection_owners(&self) -> Option<[Window; 2]> {
        let ask = |selection| self.connection.get_selection_owner(selection).ok();
        let (clipboard, primary) = (ask(self.clipboard)?, ask(AtomEnum::PRIMARY.into())?);
        Some([clipboard.reply().ok()?.owner, primary.reply().ok()?.owner])
    }

    /// The window of the window manager's own that EWMH has it name.
    fn managers_window(&self) -> Option<Window> {
        let named = self.atom("_NET_SUPPORTING_WM_CHECK")?;
        let named = self
            .connection
            .get_property(false, self.root, named, AtomEnum::WINDOW, 0, 1);
        let window = named.ok()?.reply().ok()?.value32()?.next();
        window
    }

    /// What the window manager calls itself.
    fn window_manager(&self) -> Option<String> {
        let (window, name) = (self.managers_window()?, self.atom("_NET_WM_NAME")?);
        let name = self
            .connection
            .get_property(false, window, name, AtomEnum::ANY, 0, 64);
        let name = name.ok()?.reply().ok()?.value;
        Some(String::from_utf8_lossy(&name).into_owned())
    }

    /// Whether another program has grabbed the keyboard. X has no request that
    /// only asks, so VOCO asks to grab it for a window that isn't on the
    /// screen: the server answers first that another program has it, and else
    /// refuses because nobody can see the window, so nothing ever changes.
    fn keyboard_taken(&self) -> Option<bool> {
        let (window, mode) = (self.unseen, GrabMode::ASYNC);
        let reply = self
            .connection
            .grab_keyboard(false, window, x11rb::CURRENT_TIME, mode, mode)
            .ok()?
            .reply()
            .ok()?;
        Some(reply.status == GrabStatus::ALREADY_GRABBED)
    }

    /// Who gets keys sent now; `own` is VOCO's window. A window can go away
    /// between two of the questions, so a failure asks once more.
    fn keyboard(&self, own: Window) -> Option<Keyboard> {
        self.look(own).or_else(|| self.look(own))
    }

    /// GTK can keep the keyboard in a window of its own inside the toplevel, so
    /// a child of VOCO's counts too.
    fn look(&self, own: Window) -> Option<Keyboard> {
        let x = &self.connection;
        let focus = x.get_input_focus().ok()?.reply().ok()?.focus;
        let inside = x.query_tree(own).ok()?.reply().ok()?;
        if focus == own || inside.children.contains(&focus) {
            return Some(Keyboard::Own);
        }
        if focus == x11rb::NONE {
            return Some(Keyboard::Nobody);
        }
        if focus == u32::from(InputFocus::POINTER_ROOT) || focus == self.root {
            // The keys then go to the window under the pointer, if there is one.
            let under = x.query_pointer(self.root).ok()?.reply().ok()?.child;
            return Some(if under != x11rb::NONE && self.is_an_app(under)? {
                Keyboard::Another
            } else {
                Keyboard::Nobody
            });
        }
        let stand_in = x.query_tree(focus).ok()?.reply().ok()?.parent == self.root
            && self.is_a_stand_in(focus)?;
        Some(if stand_in || self.has_type(focus, &[DESKTOP])? {
            Keyboard::Nobody
        } else {
            Keyboard::Another
        })
    }

    /// Whether a window straight on the screen that has the keyboard is one a
    /// window manager keeps for when no app has it: Mutter's, KWin's and
    /// Openbox's lie off the screen, Blackbox's and ratpoison's are a single
    /// pixel, and spectrwm's covers the screen, shows nothing and reads no keys.
    /// Deskflow does read those of such a window, for another computer.
    fn is_a_stand_in(&self, window: Window) -> Option<bool> {
        let x = &self.connection;
        let attributes = x.get_window_attributes(window).ok()?.reply().ok()?;
        let place = x.get_geometry(window).ok()?.reply().ok()?;
        Some(
            (place.width, place.height) == (1, 1)
                || attributes.class == WindowClass::INPUT_ONLY && !reads_keys(&attributes)
                || attributes.override_redirect
                    && before_the_screen(place.x, place.width, place.y, place.height),
        )
    }

    /// Whether an app gets the keys that go to this window straight on the
    /// screen, and not a bar, the desktop's icons, a notification or a menu. A
    /// window the window manager made is its own, unless an app's lies in it. Of
    /// the windows it doesn't look after, an app's is one that shows something
    /// without asking to be left alone, or that reads its keys, as rofi's.
    fn is_an_app(&self, window: Window) -> Option<bool> {
        let client = self.client_in(window)?;
        let whose = client.unwrap_or(window);
        if self.is_the_managers(whose) || self.has_type(whose, NO_APPS)? {
            return Some(false);
        }
        let attributes = self.connection.get_window_attributes(window).ok()?;
        let attributes = attributes.reply().ok()?;
        let plain = !attributes.override_redirect && attributes.class != WindowClass::INPUT_ONLY;
        Some(client.is_some() || plain || reads_keys(&attributes))
    }

    /// The app's window that is or lies in `window`: a window manager marks each
    /// it looks after with ICCCM's WM_STATE, and frames it two or three deep.
    fn client_in(&self, window: Window) -> Option<Option<Window>> {
        let x = &self.connection;
        let state = self.atom("WM_STATE")?;
        let mut level = vec![window];
        for _ in 0..4 {
            let mut inside = Vec::new();
            for window in level {
                let property = x.get_property(false, window, state, AtomEnum::ANY, 0, 0);
                if property.ok()?.reply().ok()?.type_ != x11rb::NONE {
                    return Some(Some(window));
                }
                inside.extend(x.query_tree(window).ok()?.reply().ok()?.children);
            }
            level = inside;
        }
        Some(None)
    }

    /// Whether the window manager made this window, as its bar: the server
    /// numbers each program's windows in a range of its own.
    fn is_the_managers(&self, window: Window) -> bool {
        let program = |window: Window| window & !self.connection.setup().resource_id_mask;
        self.managers_window()
            .is_some_and(|named| program(named) == program(window))
    }

    /// Whether a window has one of EWMH's types `kinds` or lies in one that
    /// does: GTK keeps the keyboard in a child that has no type.
    fn has_type(&self, window: Window, kinds: &[&str]) -> Option<bool> {
        let x = &self.connection;
        let types = self.atom(WINDOW_TYPE)?;
        let kinds = kinds
            .iter()
            .map(|kind| self.atom(kind))
            .collect::<Option<Vec<_>>>()?;
        let mut window = window;
        while window != self.root && window != x11rb::NONE {
            let property = x.get_property(false, window, types, AtomEnum::ATOM, 0, 16);
            let property = property.ok()?.reply().ok()?;
            if property
                .value32()
                .is_some_and(|mut types| types.any(|kind| kinds.contains(&kind)))
            {
                return Some(true);
            }
            window = x.query_tree(window).ok()?.reply().ok()?.parent;
        }
        Some(false)
    }

    /// Whether a tray for X11 icons runs on this screen: it owns the screen's
    /// tray selection, by freedesktop.org's system tray protocol.
    fn has_tray(&self) -> Option<bool> {
        let selection = self.atom(&format!("_NET_SYSTEM_TRAY_S{}", self.screen))?;
        let owner = self.connection.get_selection_owner(selection).ok()?;
        Some(owner.reply().ok()?.owner != x11rb::NONE)
    }

    /// Whether a menu is on the screen: a window that no window manager manages,
    /// of a type that toolkits give a menu or a combo box's list. `taken` is
    /// whether another program has the keyboard (MENU_TYPES).
    fn menu_shows(&self, taken: bool) -> Option<bool> {
        let server = &self.connection;
        let windows = server.query_tree(self.root).ok()?.reply().ok()?.children;
        // All asked at once, as each paste asks. A window can go at any time,
        // and is then no menu.
        let asked: Vec<_> = windows
            .into_iter()
            .filter_map(|window| Some((window, server.get_window_attributes(window).ok()?)))
            .collect();
        let unmanaged: Vec<Window> = asked
            .into_iter()
            .filter_map(|(window, asked)| Some((window, asked.reply().ok()?)))
            .filter(|(_, is)| is.override_redirect && is.map_state == MapState::VIEWABLE)
            .map(|(window, _)| window)
            .collect();
        if unmanaged.is_empty() {
            return Some(false);
        }
        let kind = self.atom(WINDOW_TYPE)?;
        let menus = MENU_TYPES.iter().skip(usize::from(taken));
        let menus: Vec<Atom> = menus.map(|name| self.atom(name)).collect::<Option<_>>()?;
        let is_menu = |window| {
            let kinds = server.get_property(false, window, kind, AtomEnum::ATOM, 0, 8);
            let kinds = kinds.ok()?.reply().ok()?;
            let is_one = kinds.value32()?.any(|kind| menus.contains(&kind));
            Some(is_one)
        };
        Some(unmanaged.into_iter().any(|one| is_menu(one) == Some(true)))
    }

    fn has_xtest(&self) -> bool {
        self.connection
            .xtest_get_version(2, 2)
            .ok()
            .and_then(|cookie| cookie.reply().ok())
            .is_some()
    }

    /// The keyboard of the core keyboard `core` that XTEST's keys come from.
    fn xtest_keyboard(&self, core: u8) -> Option<u16> {
        let devices = self.connection.xinput_xi_query_device(xinput::Device::ALL);
        let devices = devices.ok()?.reply().ok()?.infos;
        let device = devices.iter().find(|device| {
            device.type_ == xinput::DeviceType::SLAVE_KEYBOARD
                && device.attachment == u16::from(core)
                && device.name.ends_with(XTEST)
        })?;
        Some(device.deviceid)
    }

    /// The core keyboard's state, and the keyboard whose keymap and settings the
    /// paste keys go by: XTEST's, whose own the core keyboard takes on as VOCO's
    /// Shift goes down. Until then that one has those of the keyboard last typed
    /// on, which can have layout options of its own.
    fn paste_keyboard(&self) -> Option<(xkb::GetStateReply, u16)> {
        let core = xkb::ID::USE_CORE_KBD.into();
        let state = self.connection.xkb_get_state(core).ok()?;
        let state = state.reply().ok()?;
        let keyboard = self.xtest_keyboard(state.device_id).unwrap_or(core);
        Some((state, keyboard))
    }

    /// The keymap the paste keys go through, and the modifiers locked.
    fn keymap(&self) -> Option<(Keymap, ModMask)> {
        let (state, keyboard) = self.paste_keyboard()?;
        let parts = xkb::MapPart::KEY_TYPES | xkb::MapPart::KEY_SYMS | xkb::MapPart::KEY_ACTIONS;
        let (no_part, no_modifier) = (xkb::MapPart::default(), xkb::VMod::default());
        let map = self
            .connection
            .xkb_get_map(
                keyboard,
                parts,
                no_part,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                0,
                no_modifier,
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
        let actions = map.map.key_actions?;
        let keymap = Keymap {
            first: map.first_key_sym,
            layout: u8::from(state.group).into(),
            types: map.map.types_rtrn?,
            keys: map.map.syms_rtrn?,
            counts: actions.acts_rtrn_count,
            actions: actions.acts_rtrn_acts,
        };
        Some((keymap, state.locked_mods))
    }

    /// This server's keycodes for Shift and Insert, read from its keymap each
    /// time: a layout or a lock may have changed which keys they are.
    fn paste_keys(&self) -> Result<[u8; 2], &'static str> {
        if !self.has_xtest() {
            return Err(NO_XTEST);
        }
        let (keymap, locked) = self.keymap().ok_or(NO_XTEST)?;
        keymap.paste_keys(locked)
    }

    /// What the server's own Slow Keys and Bounce Keys ask of a key press.
    fn key_filters(&self) -> Option<KeyFilters> {
        use xkb::BoolCtrl;
        let (_, keyboard) = self.paste_keyboard()?;
        let controls = self.connection.xkb_get_controls(keyboard).ok()?;
        let controls = controls.reply().ok()?;
        let on = |control: BoolCtrl, delay: u16| {
            (u32::from(controls.enabled_controls & control) != 0)
                .then(|| Duration::from_millis(delay.into()))
        };
        Some(KeyFilters {
            slow: on(BoolCtrl::SLOW_KEYS, controls.slow_keys_delay),
            bounce: on(BoolCtrl::BOUNCE_KEYS, controls.debounce_delay),
            again: None,
        })
    }

    /// Note on the server which keys go down next, or that none is.
    fn note_keys_down(&self, keys: &[u8]) {
        let (window, note) = (self.root, self.keys_down);
        let _ = self.connection.change_property8(
            PropMode::REPLACE,
            window,
            note,
            AtomEnum::CARDINAL,
            keys,
        );
        let _ = self.connection.flush();
    }

    /// The four keys of a paste in one write, which the server works through at
    /// once: what the person types meanwhile comes before them or after them.
    /// Returns what the server had down as Insert went down. With a pause after
    /// each key, as the other keyboards need, a key pressed in those 37 ms
    /// arrived under VOCO's Shift, and GNOME Shell and Cinnamon froze the keyboard
    /// at a Super pressed there with Num Lock or Caps Lock on, so the rest of a
    /// shortcut reached nobody. Each event has its modifiers in it, so no app needs
    /// the pauses; Chromium needs something after the keys (wake_apps).
    fn press_paste_keys(&self, [shift, insert]: [u8; 2]) -> Result<KeyButMask, ReplyError> {
        let key = |kind, keycode| {
            self.connection.xtest_fake_input(
                kind,
                keycode,
                x11rb::CURRENT_TIME,
                x11rb::NONE,
                0,
                0,
                0,
            )
        };
        let pressed = [key(KEY_PRESS_EVENT, shift)?, key(KEY_PRESS_EVENT, insert)?];
        let under = self.connection.query_pointer(self.root)?;
        let released = [
            key(KEY_RELEASE_EVENT, insert)?,
            key(KEY_RELEASE_EVENT, shift)?,
        ];
        self.connection.flush()?;
        for key in pressed.into_iter().chain(released) {
            key.check()?;
        }
        Ok(under.reply()?.mask)
    }

    /// One key event, answered by the server before this returns.
    fn key(&self, keycode: u8, pressed: bool) -> Result<(), String> {
        let kind = if pressed {
            KEY_PRESS_EVENT
        } else {
            KEY_RELEASE_EVENT
        };
        self.connection
            .xtest_fake_input(kind, keycode, x11rb::CURRENT_TIME, x11rb::NONE, 0, 0, 0)
            .map_err(|error| error.to_string())?
            .check()
            .map_err(|error| error.to_string())
    }
}

/// One question to the server. A connection that doesn't answer is dropped, and
/// the next use opens another.
fn ask<T>(question: impl FnOnce(&Server) -> Option<T>) -> Option<T> {
    let mut server = slot();
    if server.is_none() {
        *server = connect();
    }
    let answer = question(server.as_ref()?);
    if answer.is_none() {
        *server = None;
    }
    answer
}

/// Whether Shift, Control, Alt, Super or AltGr is down on the X server. Unknown
/// without a server to ask, which never blocks delivery.
pub fn modifiers_held() -> Option<bool> {
    ask(Server::mask).map(holds_modifier)
}

/// The windows that own CLIPBOARD and PRIMARY on the X server. Unknown without
/// a server to ask.
pub fn selection_owners() -> Option<[Window; 2]> {
    ask(Server::selection_owners)
}

/// Whether the window manager reads each new CLIPBOARD once, to keep it for when
/// its owner goes: GNOME Shell's and Cinnamon's do, like the others made from
/// Mutter.
pub fn window_manager_reads_copies() -> bool {
    let name = ask(Server::window_manager).unwrap_or_default();
    name == "GNOME Shell" || name.starts_with("Mutter")
}

/// Whether another program has the keyboard to itself, so that VOCO's keys
/// would go to it and not to the window with the focus: the window manager
/// while it switches windows, or an open menu. Unknown as above.
pub fn keyboard_taken() -> Option<bool> {
    ask(Server::keyboard_taken)
}

/// Whose window has the focus, and with it the paste keys; `own` is VOCO's
/// window. Unknown as above.
pub fn keyboard(own: Window) -> Option<Keyboard> {
    ask(|server| server.keyboard(own))
}

/// The X server's Slow Keys and Bounce Keys. None on where it doesn't say.
pub fn key_filters() -> KeyFilters {
    let mut server = slot();
    if server.is_none() {
        *server = connect();
    }
    let filters = server.as_ref().and_then(Server::key_filters);
    filters.unwrap_or_default()
}

/// Whether something shows X11 tray icons, such as i3's bar. Unknown as above.
pub fn shows_tray_icons() -> Option<bool> {
    ask(Server::has_tray)
}

/// Whether an open menu is to be seen, which is what gets the keys then. It has
/// the keyboard to itself (`taken`), or the app whose window has the focus hands
/// it the keys, as Chromium does. Cinnamon and GNOME draw theirs
/// without a window, and nothing tells of them here. Unknown as above.
pub fn menu_shows(taken: bool) -> Option<bool> {
    slot().as_ref()?.menu_shows(taken)
}

/// Whether this X server can take VOCO's paste keys. It opens the connection
/// and reads; it sends no key.
pub fn check() -> Result<(), String> {
    let mut server = slot();
    if server.is_none() {
        *server = connect();
    }
    let Some(connected) = server.as_ref() else {
        return Err(NO_SERVER.into());
    };
    let keys = connected.paste_keys();
    if keys.is_err() {
        *server = None;
    }
    keys.map(|_| ()).map_err(String::from)
}

/// Let go of the keys a VOCO killed in its paste left down. Only for the app as
/// it starts, when no other VOCO can be pasting. VOCO can be told to end by now:
/// the note is gone once read, so `end` waits for the keys it named, and an
/// exit that comes first leaves both for the next start.
pub fn release_left_keys() {
    let mut server = slot();
    *server = connect();
    let Some(connected) = server.as_ref() else {
        return;
    };
    let note = connected.connection.get_property(
        true,
        connected.root,
        connected.keys_down,
        AtomEnum::CARDINAL,
        0,
        1,
    );
    let Some(Ok(note)) = note.ok().map(|note| note.reply()) else {
        return;
    };
    for keycode in note.value {
        let _ = connected.key(keycode, false);
    }
}

/// Has the server send something to each program that watches the root window,
/// by clearing the note there once more. Chromium can leave a key, or the text it
/// asked for, unread on its connection until the server sends it more. The
/// keys of a paste came apart before, and each woke it for the one before; all at
/// once, one paste in forty stayed empty in Chrome or came seconds late. On
/// Wayland no paste of VOCO's goes through the X server, so VOCO connects for
/// this alone, and only for an app that runs through XWayland.
pub fn wake_apps() {
    if let Some(connected) = slot().as_ref() {
        connected.note_keys_down(&[]);
        return;
    }
    if let Some(connected) = has_apps().then(connect).flatten() {
        connected.note_keys_down(&[]);
        // The server has taken it before the connection ends.
        let _ = connected.connection.sync();
    }
}

/// Whether any app is connected to the X server, by the kernel's list of
/// sockets: Sway and KWin start XWayland for the first who connects, VOCO
/// included. Yes where the list can't be read.
pub fn has_apps() -> bool {
    let Ok(display) = std::env::var("DISPLAY") else {
        return false;
    };
    std::fs::read("/proc/net/unix").map_or(true, |sockets| {
        serves_apps(&String::from_utf8_lossy(&sockets), &display)
    })
}

/// Whether /proc/net/unix has a connection to the server `display` names: a
/// socket of its path in the kernel's connected state, 03.
fn serves_apps(sockets: &str, display: &str) -> bool {
    let display = display.rsplit(':').next().unwrap_or_default();
    let number = display.split('.').next().unwrap_or_default();
    let server = format!("/tmp/.X11-unix/X{number}");
    sockets.lines().any(|socket| {
        let mut fields = socket.split_whitespace().skip(5);
        fields.next() == Some("03")
            && fields
                .nth(1)
                .is_some_and(|path| path.trim_start_matches('@') == server)
    })
}

/// For VOCO's exit: waits for a gesture in flight, at most EXIT_WAIT, and lets
/// no other begin. The X server keeps a key down after the client that pressed
/// it has gone: a VOCO that quit between Shift's press and its release left the
/// person typing and clicking under Shift, and under Insert's the paste
/// repeated.
pub fn end() {
    // Kept until the process ends, so nothing sends a key any more.
    std::mem::forget(lock_within(&SERVER, EXIT_WAIT));
}

/// The lock, unless another thread keeps it for longer than `wait`.
fn lock_within<T>(mutex: &Mutex<T>, wait: Duration) -> Option<MutexGuard<'_, T>> {
    let deadline = Instant::now() + wait;
    loop {
        match mutex.try_lock() {
            Ok(guard) => return Some(guard),
            Err(TryLockError::Poisoned(poisoned)) => return Some(poisoned.into_inner()),
            Err(TryLockError::WouldBlock) if Instant::now() >= deadline => return None,
            Err(TryLockError::WouldBlock) => std::thread::sleep(Duration::from_millis(2)),
        }
    }
}

/// Send one paste gesture, Shift+Insert and their releases, all at once. The
/// caller has already copied the text and waited for the modifiers to be
/// released; `also_held` is its other source for them, the shortcut's grab, read
/// once more with the server's just before the keys. Returns when they went out.
pub fn paste(also_held: impl Fn() -> Option<bool>) -> Result<Instant, PasteError> {
    let mut server = slot();
    if server.is_none() {
        *server = connect();
    }
    let Some(connected) = server.as_ref() else {
        return Err(PasteError::NoMutation(NO_SERVER.into()));
    };
    let keys = match connected.paste_keys() {
        Ok(keys) => keys,
        Err(message) => {
            *server = None;
            return Err(PasteError::NoMutation(message.into()));
        }
    };
    connected.note_keys_down(&keys);
    if crate::insertion::any_held(also_held(), connected.mask().map(holds_modifier)) == Some(true) {
        connected.note_keys_down(&[]);
        return Err(PasteError::HeldBack(WENT_DOWN.into()));
    }
    let sent = Instant::now();
    match connected.press_paste_keys(keys) {
        Ok(under) => {
            connected.note_keys_down(&[]);
            if breaks_the_chord(under) {
                return Err(PasteError::Uncertain(WENT_UNDER.into()));
            }
            // A Shift that another program left down takes no press, and can
            // count as up. The release has ended that.
            if !has_shift(under) {
                return Err(PasteError::Uncertain(NOT_SHIFT.into()));
            }
            Ok(sent)
        }
        Err(error) => {
            // The next paste opens another connection.
            *server = None;
            Err(PasteError::Uncertain(format!(
                "The X server didn't take VOCO's paste keys: {error}. Automatic typing stopped."
            )))
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::virtual_keyboard::KEY_GAP;

    #[test]
    fn a_held_modifier_holds_a_paste_but_lock_states_never_do() {
        use KeyButMask as Mask;
        for held in [
            Mask::SHIFT,
            Mask::CONTROL,
            Mask::MOD1,
            Mask::MOD4,
            Mask::MOD5,
        ] {
            assert!(holds_modifier(held), "{held:?}");
            assert!(holds_modifier(held | Mask::MOD2 | Mask::LOCK), "{held:?}");
        }
        for free in [Mask::LOCK, Mask::MOD2, Mask::MOD3, Mask::BUTTON1] {
            assert!(!holds_modifier(free), "{free:?}");
            assert!(!breaks_the_chord(free), "{free:?}");
        }
        assert!(!holds_modifier(Mask::from(0u16)));
    }

    #[test]
    fn under_vocos_own_shift_only_another_modifier_breaks_the_chord() {
        use KeyButMask as Mask;
        // VOCO's Shift is down by then, with or without the lock states.
        assert!(!breaks_the_chord(Mask::SHIFT));
        assert!(!breaks_the_chord(Mask::SHIFT | Mask::MOD2 | Mask::LOCK));
        for other in [Mask::CONTROL, Mask::MOD1, Mask::MOD4, Mask::MOD5] {
            assert!(breaks_the_chord(Mask::SHIFT | other), "{other:?}");
        }
        // Without it Insert is no paste, whatever lock is on.
        assert!(has_shift(Mask::SHIFT | Mask::LOCK));
        assert!(!has_shift(Mask::LOCK | Mask::MOD2));
    }

    #[test]
    fn a_window_managers_own_window_lies_before_the_screen() {
        // Mutter's, and one that ends where the screen begins.
        assert!(before_the_screen(-100, 1, -100, 1));
        assert!(before_the_screen(-1, 1, -1, 1));
        // Two that reach the screen.
        assert!(!before_the_screen(0, 1, 0, 1));
        assert!(!before_the_screen(-100, 800, -30, 600));
    }

    #[test]
    fn an_exit_waits_for_the_paste_in_flight_and_never_for_a_stuck_one() {
        let keys = Mutex::new(());
        let (began, in_flight) = std::sync::mpsc::channel();
        std::thread::scope(|scope| {
            let paste = scope.spawn(|| {
                let sending = keys.lock().unwrap();
                began.send(()).unwrap();
                std::thread::sleep(KEY_GAP * 3);
                let released = Instant::now();
                drop(sending);
                released
            });
            in_flight.recv().unwrap();
            let kept = lock_within(&keys, Duration::from_secs(5)).expect("the paste ended");
            assert!(Instant::now() >= paste.join().unwrap());
            // Kept by a paste that never ends, it is given up in time.
            let asked = Instant::now();
            assert!(lock_within(&keys, KEY_GAP).is_none());
            assert!(asked.elapsed() >= KEY_GAP);
            drop(kept);
        });
    }

    /// The real server. A second connection plays the person: its Super goes
    /// down just before VOCO's keys, as the shortcut's does when it is pressed
    /// to stop just as words go out. Run by the X11 application delivery suite,
    /// with a field focused that must receive nothing.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_modifier_that_goes_down_before_the_keys_gets_none_from_a_real_server() {
        const SUPER_L: u8 = 133;
        let person = private_server();
        check().unwrap();
        assert_eq!(modifiers_held(), Some(false));
        let result = paste(|| {
            person.key(SUPER_L, true).unwrap();
            Some(false)
        });
        assert!(matches!(result, Err(PasteError::HeldBack(_))), "{result:?}");
        let down = person.mask().unwrap();
        assert!(breaks_the_chord(down));
        assert_eq!(u16::from(down & KeyButMask::SHIFT), 0, "VOCO pressed Shift");
        // One that goes down after VOCO's look shows in the answer to the keys.
        let server = slot();
        let connected = server.as_ref().unwrap();
        let under = connected.press_paste_keys(connected.paste_keys().unwrap());
        assert!(breaks_the_chord(under.unwrap()));
        drop(server);
        person.key(SUPER_L, false).unwrap();
        assert_eq!(modifiers_held(), Some(false));
    }

    /// The real server, while the person types as fast as it takes keys: none of
    /// them may arrive under VOCO's Shift, which types & for 7, and under which
    /// GNOME Shell and Cinnamon could lose a Super+X. Run by the X11 application
    /// delivery suite.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn what_the_person_types_during_a_paste_stays_as_typed_on_a_real_server() {
        const SEVEN: u8 = 16;
        let person = private_server();
        focused_window(&person);
        keys_received(&person);
        std::thread::scope(|scope| {
            let pastes = scope.spawn(|| {
                for _ in 0..50 {
                    paste(|| Some(false)).expect("a whole paste");
                    std::thread::sleep(KEY_GAP);
                }
            });
            while !pastes.is_finished() {
                person.key(SEVEN, true).unwrap();
                person.key(SEVEN, false).unwrap();
            }
        });
        let mut typed = keys_received(&person);
        typed.retain(|&(key, pressed, _)| key == SEVEN && pressed);
        let shifted = typed.iter().filter(|(_, _, shift)| *shift).count();
        // The server can still turn to the other connection between two keys.
        assert!(
            typed.len() > 200 && shifted * 100 < typed.len(),
            "{shifted} of {}",
            typed.len()
        );
    }

    /// The real server, which tells a connection that doesn't use XKB of each
    /// change of the keyboard, unasked: also when VOCO's own keys follow the
    /// person's. Kept unread, each stayed until VOCO quit. Run by the X11
    /// application delivery suite.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn what_a_real_server_tells_unasked_does_not_pile_up() {
        let person = private_server();
        check().unwrap();
        let uses: [(&str, fn()); 5] = [
            ("the check", || check().unwrap()),
            ("the tray", || assert_eq!(shows_tray_icons(), Some(false))),
            ("the modifiers", || {
                assert_eq!(modifiers_held(), Some(false))
            }),
            ("who has the keyboard", || {
                assert_eq!(keyboard_taken(), Some(false))
            }),
            ("a paste", || {
                let held = paste(|| Some(true));
                assert!(matches!(held, Err(PasteError::HeldBack(_))), "{held:?}");
            }),
        ];
        for (name, uses_the_connection) in uses {
            // One key keeps its symbols, which the server tells all the same.
            let key = person.connection.setup().max_keycode;
            let row = person.connection.get_keyboard_mapping(key, 1).unwrap();
            let row = row.reply().unwrap();
            person
                .connection
                .change_keyboard_mapping(1, key, row.keysyms_per_keycode, &row.keysyms)
                .unwrap()
                .check()
                .unwrap();
            uses_the_connection();
            let server = slot();
            let kept = server.as_ref().unwrap().connection.poll_for_event();
            assert!(kept.unwrap().is_none(), "{name} left an event unread");
        }
    }

    /// The real server, with the keyboard at the screen itself: dwm, bspwm,
    /// xmonad, Fluxbox and JWM leave it there while no window is open. Run by
    /// the X11 application delivery suite, whose field gets the keyboard back.
    #[test]
    #[ignore = "Needs a private X server; it moves the focus and the pointer"]
    fn only_a_window_under_the_pointer_gets_the_screens_keys_from_a_real_server() {
        let person = private_server();
        let x = &person.connection;
        let before = x.get_input_focus().unwrap().reply().unwrap();
        let focus = |window: Window| {
            x.set_input_focus(InputFocus::POINTER_ROOT, window, x11rb::CURRENT_TIME)
                .unwrap()
                .check()
                .unwrap();
        };
        // The suite's own field lies over part of the screen.
        let size = x.get_geometry(person.root).unwrap().reply().unwrap();
        let (right, bottom) = (size.width as i16 - 9, size.height as i16 - 9);
        let corners = [(0, 0), (right, 0), (0, bottom), (right, bottom)];
        let free = corners.into_iter().find(|(left, top)| {
            x.warp_pointer(x11rb::NONE, person.root, 0, 0, 0, 0, left + 4, top + 4)
                .unwrap()
                .check()
                .unwrap();
            let pointer = x.query_pointer(person.root).unwrap().reply().unwrap();
            pointer.child == x11rb::NONE
        });
        let (left, top) = free.expect("a corner of the screen without a window");
        // No window manager runs here, so each window lies where it is put.
        let window = |by: &Server, parent, class, size, look: CreateWindowAux| {
            let (x, window) = (&by.connection, by.connection.generate_id().unwrap());
            let at = if parent == by.root {
                (left, top)
            } else {
                (0, 0)
            };
            x.create_window(
                0, window, parent, at.0, at.1, size, size, 0, class, 0, &look,
            )
            .unwrap()
            .check()
            .unwrap();
            window
        };
        let mark = |window, property: &str, kind: AtomEnum, value: u32| {
            let property = person.atom(property).unwrap();
            x.change_property32(PropMode::REPLACE, window, property, kind, &[value])
                .unwrap()
                .check()
                .unwrap();
        };
        let looked_after = |window| mark(window, "WM_STATE", AtomEnum::CARDINAL, 1);
        let typed = |window, kind: &str| {
            let kind = person.atom(kind).unwrap();
            mark(window, "_NET_WM_WINDOW_TYPE", AtomEnum::ATOM, kind);
            window
        };
        let plain = CreateWindowAux::new;
        let unmanaged = || plain().override_redirect(1);
        let reading = |look: CreateWindowAux| look.event_mask(EventMask::KEY_PRESS);
        let shown = |look| window(&person, person.root, WindowClass::INPUT_OUTPUT, 9, look);
        let unseen = |look| window(&person, person.root, WindowClass::INPUT_ONLY, 9, look);
        // A window manager's frame, with an app's window two deep in it.
        let framed = || {
            let frame = shown(unmanaged());
            let inner = window(&person, frame, WindowClass::INPUT_OUTPUT, 9, plain());
            let app = window(&person, inner, WindowClass::INPUT_OUTPUT, 9, plain());
            looked_after(app);
            (frame, app)
        };
        let (frame, _) = framed();
        let (bar_frame, bar) = framed();
        typed(bar, "_NET_WM_WINDOW_TYPE_DOCK");
        // The window manager is a program of its own, and looks after its bar.
        let manager = connect().expect("the window manager's connection");
        let of_the_manager =
            |look| window(&manager, manager.root, WindowClass::INPUT_OUTPUT, 9, look);
        let (own_bar, kept_bar) = (
            of_the_manager(reading(unmanaged())),
            of_the_manager(plain()),
        );
        looked_after(kept_bar);
        mark(
            person.root,
            "_NET_SUPPORTING_WM_CHECK",
            AtomEnum::WINDOW,
            own_bar,
        );

        let own = shown(unmanaged());
        let (deaf, forwarding) = (unseen(plain()), unseen(reading(plain())));
        let notification = typed(
            shown(reading(unmanaged())),
            "_NET_WM_WINDOW_TYPE_NOTIFICATION",
        );
        // All there, none shown yet.
        let cases = [
            ("an app's window", shown(plain()), Keyboard::Another),
            ("an app's window in a frame", frame, Keyboard::Another),
            ("a launcher", shown(reading(unmanaged())), Keyboard::Another),
            (
                "a window that forwards its keys",
                forwarding,
                Keyboard::Another,
            ),
            (
                "a bar",
                typed(shown(plain()), "_NET_WM_WINDOW_TYPE_DOCK"),
                Keyboard::Nobody,
            ),
            ("a bar in a frame", bar_frame, Keyboard::Nobody),
            ("the window manager's bar", own_bar, Keyboard::Nobody),
            ("one it looks after", kept_bar, Keyboard::Nobody),
            (
                "the desktop",
                typed(shown(plain()), DESKTOP),
                Keyboard::Nobody,
            ),
            ("a menu", shown(unmanaged()), Keyboard::Nobody),
            ("a notification", notification, Keyboard::Nobody),
            ("a window nobody sees or reads", deaf, Keyboard::Nobody),
        ];
        for at in [u32::from(InputFocus::POINTER_ROOT), person.root] {
            focus(at);
            assert_eq!(keyboard(own), Some(Keyboard::Nobody), "focus {at:#x}");
            for (name, window, who) in cases {
                x.map_window(window).unwrap().check().unwrap();
                x.map_subwindows(window).unwrap().check().unwrap();
                assert_eq!(keyboard(own), Some(who), "{name}, focus {at:#x}");
                x.unmap_window(window).unwrap().check().unwrap();
            }
        }
        let pixel = window(&person, person.root, WindowClass::INPUT_OUTPUT, 1, plain());
        for (name, window, who) in [
            ("a window of one pixel", pixel, Keyboard::Nobody),
            ("a window nobody sees or reads", deaf, Keyboard::Nobody),
            (
                "a window that forwards its keys",
                forwarding,
                Keyboard::Another,
            ),
            ("a launcher", cases[2].1, Keyboard::Another),
        ] {
            x.map_window(window).unwrap().check().unwrap();
            focus(window);
            assert_eq!(keyboard(own), Some(who), "{name} with the focus");
            x.unmap_window(window).unwrap().check().unwrap();
        }
        let named = person.atom("_NET_SUPPORTING_WM_CHECK").unwrap();
        x.delete_property(person.root, named)
            .unwrap()
            .check()
            .unwrap();
        focus(before.focus);
    }

    fn private_server() -> Server {
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        connect().expect("the private X server")
    }

    /// A keyboard layout of the private server, by setxkbmap's arguments, and
    /// which of its layouts is in use.
    fn choose_layout(person: &Server, arguments: &str, in_use: u8) {
        setxkbmap(&format!("-layout {arguments}"));
        use_layout(person, in_use, ModMask::default());
        // Time for the programs that follow it.
        std::thread::sleep(FOLLOWED);
    }

    const FOLLOWED: Duration = Duration::from_millis(200);

    fn setxkbmap(arguments: &str) {
        let status = std::process::Command::new("setxkbmap")
            .args(["-option", ""])
            .args(arguments.split(' '))
            .status();
        assert!(status.expect("setxkbmap").success(), "{arguments}");
    }

    /// The server's own keyboard, the person's, where XTEST's is another. Each
    /// can have a layout of its own.
    fn persons_keyboard(person: &Server) -> u8 {
        let devices = person
            .connection
            .xinput_xi_query_device(xinput::Device::ALL);
        let devices = devices.unwrap().reply().unwrap().infos;
        let its_own = devices.iter().find(|device| {
            device.type_ == xinput::DeviceType::SLAVE_KEYBOARD && !device.name.ends_with(XTEST)
        });
        its_own.unwrap().deviceid.try_into().unwrap()
    }

    /// A key of that keyboard, which the core keyboard takes its keymap from.
    fn type_on(person: &Server, keyboard: u8, key: u8) {
        let extension = x11rb::connection::RequestConnection::extension_information(
            &person.connection,
            xinput::X11_EXTENSION_NAME,
        );
        let first = extension.unwrap().unwrap().first_event;
        for event in [
            xinput::DEVICE_KEY_PRESS_EVENT,
            xinput::DEVICE_KEY_RELEASE_EVENT,
        ] {
            person
                .connection
                .xtest_fake_input(
                    first + event,
                    key,
                    x11rb::CURRENT_TIME,
                    x11rb::NONE,
                    0,
                    0,
                    keyboard,
                )
                .unwrap()
                .check()
                .unwrap();
        }
        std::thread::sleep(FOLLOWED);
    }

    /// Whether another program holds Super with `key`, as VOCO does its shortcut.
    fn is_held(person: &Server, key: u8) -> bool {
        is_held_on(person, person.root, key)
    }

    fn is_held_on(person: &Server, window: Window, key: u8) -> bool {
        let refused = hold(person, window, key).is_err();
        if !refused {
            let connection = &person.connection;
            connection
                .ungrab_key(key, window, ModMask::M4)
                .unwrap()
                .check()
                .unwrap();
        }
        refused
    }

    fn hold(person: &Server, window: Window, key: u8) -> Result<(), x11rb::errors::ReplyError> {
        let mode = x11rb::protocol::xproto::GrabMode::ASYNC;
        let connection = &person.connection;
        connection
            .grab_key(false, window, ModMask::M4, key, mode, mode)?
            .check()
    }

    /// Put the keyboard in one of its layouts, with the modifiers `locked` on.
    fn use_layout(person: &Server, layout: u8, locked: ModMask) {
        let (every, none) = (ModMask::from(0xffu16), ModMask::default());
        person
            .connection
            .xkb_latch_lock_state(
                xkb::ID::USE_CORE_KBD.into(),
                every,
                locked,
                true,
                xkb::Group::from(layout),
                none,
                false,
                0,
            )
            .unwrap()
            .check()
            .unwrap();
    }

    /// Whether the shortcut VOCO holds takes `key` pressed with `modifier`.
    fn takes(person: &Server, modifier: u8, key: u8) -> bool {
        for (key, pressed) in [
            (modifier, true),
            (key, true),
            (key, false),
            (modifier, false),
        ] {
            person.key(key, pressed).unwrap();
            std::thread::sleep(KEY_GAP);
        }
        shortcut_heard().len() == 2
    }

    /// Each press and release of the shortcut since the last look.
    fn shortcut_heard() -> Vec<global_hotkey::HotKeyState> {
        let quiet = Duration::from_millis(150);
        let events = global_hotkey::GlobalHotKeyEvent::receiver();
        std::iter::from_fn(|| events.recv_timeout(quiet).ok())
            .map(|event| event.state)
            .collect()
    }

    /// A child of the root window that hears of every key it gets.
    fn new_window(person: &Server) -> Window {
        use x11rb::protocol::xproto::{CreateWindowAux, EventMask, WindowClass};
        let connection = &person.connection;
        let window = connection.generate_id().unwrap();
        let keys = EventMask::KEY_PRESS | EventMask::KEY_RELEASE;
        let aux = CreateWindowAux::new().override_redirect(1).event_mask(keys);
        connection
            .create_window(
                0,
                window,
                person.root,
                0,
                0,
                9,
                9,
                0,
                WindowClass::INPUT_OUTPUT,
                0,
                &aux,
            )
            .unwrap()
            .check()
            .unwrap();
        window
    }

    /// The same with the keyboard focus.
    fn focused_window(person: &Server) {
        use x11rb::protocol::xproto::InputFocus;
        let (connection, window) = (&person.connection, new_window(person));
        connection.map_window(window).unwrap();
        connection
            .set_input_focus(InputFocus::PARENT, window, x11rb::CURRENT_TIME)
            .unwrap()
            .check()
            .unwrap();
    }

    /// The keys the focused window has got since the last look: each one's
    /// keycode, whether it went down, and whether Shift was down before it.
    fn keys_received(person: &Server) -> Vec<(u8, bool, bool)> {
        use x11rb::protocol::Event;
        // An answer from the server comes after every key it has sent.
        person.mask().unwrap();
        std::iter::from_fn(|| person.connection.poll_for_event().unwrap())
            .filter_map(|event| match event {
                Event::KeyPress(key) => Some((key, true)),
                Event::KeyRelease(key) => Some((key, false)),
                _ => None,
            })
            .map(|(key, pressed)| {
                let shift = u16::from(key.state & KeyButMask::SHIFT) != 0;
                (key.detail, pressed, shift)
            })
            .collect()
    }

    /// The layout in use and the locks that are on.
    fn at_rest(person: &Server) -> (u8, ModMask) {
        let keyboard = xkb::ID::USE_CORE_KBD.into();
        let state = person.connection.xkb_get_state(keyboard);
        let state = state.unwrap().reply().unwrap();
        (state.group.into(), state.mods)
    }

    /// Options that give a Shift key another job. A paste must be Shift+Insert
    /// and leave the layout and the locks alone, or send no key and say why.
    #[test]
    #[ignore = "Needs a private X server; it changes its keyboard layout"]
    fn a_paste_is_shift_insert_whatever_a_shift_key_does_on_a_real_server() {
        const LEFT: u8 = 50;
        const RIGHT: u8 = 62;
        const INSERT: u8 = 118;
        let none = ModMask::default();
        let (caps, num) = (ModMask::LOCK, ModMask::M2);
        let person = private_server();
        focused_window(&person);
        for (layout, in_use, locked, expected) in [
            ("us", 0, none, Ok(LEFT)),
            ("us", 0, caps, Ok(LEFT)),
            ("ru", 0, none, Ok(LEFT)),
            // The left Shift switches the layout, and then both do.
            ("us,ru -option grp:lshift_toggle", 0, none, Ok(RIGHT)),
            ("us,ru -option grp:lshift_toggle", 1, none, Ok(RIGHT)),
            ("us,ru -option grp:shifts_toggle", 1, none, Ok(LEFT)),
            (
                "us,ru -option grp:lshift_toggle -option grp:rshift_toggle",
                0,
                none,
                Err(NO_SHIFT),
            ),
            // Shift turns Caps Lock off, for good or only pressed alone.
            ("us -option shift:both_capslock_cancel", 0, none, Ok(LEFT)),
            (
                "us -option shift:both_capslock_cancel",
                0,
                caps,
                Err(LOCKED),
            ),
            ("us -option shift:breaks_caps", 0, caps, Ok(LEFT)),
            // Insert only with Shift down, which pastes in half the programs
            // (paste_keymap.rs), and a V that types it too.
            ("us -option compose:ins", 0, none, Ok(LEFT)),
            ("de -variant neo", 0, num, Ok(LEFT)),
        ] {
            choose_layout(&person, layout, in_use);
            use_layout(&person, in_use, locked);
            let case = format!("{layout}, layout {in_use}, {locked:?}");
            let before = at_rest(&person);
            assert_eq!(before, (in_use, locked), "{case}");
            keys_received(&person);
            assert_eq!(
                check(),
                expected.map(|_| ()).map_err(String::from),
                "{case}"
            );
            let pasted = paste(|| Some(false)).map(|_| ());
            let received = keys_received(&person);
            match expected {
                Ok(shift) => {
                    assert_eq!(pasted, Ok(()), "{case}");
                    let gesture = [
                        (shift, true, false),
                        (INSERT, true, true),
                        (INSERT, false, true),
                        (shift, false, true),
                    ];
                    assert_eq!(received, gesture, "{case}");
                }
                Err(message) => {
                    let refused = Err(PasteError::NoMutation(message.into()));
                    assert_eq!(pasted, refused, "{case}");
                    assert_eq!(received, [], "{case}");
                }
            }
            assert_eq!(at_rest(&person), before, "{case}: something stayed changed");
        }
        choose_layout(&person, "us", 0);
    }

    /// The server gives the core keyboard the keymap of the one last typed on. A
    /// layout option on the person's keyboard alone changes nothing about the
    /// keys VOCO sends, which are the XTEST keyboard's.
    #[test]
    #[ignore = "Needs a private X server; it changes its keyboard layout"]
    fn an_option_on_the_persons_keyboard_alone_leaves_the_paste_on_a_real_server() {
        const LEFT: u8 = 50;
        const INSERT: u8 = 118;
        const SPACE: u8 = 65;
        let person = private_server();
        focused_window(&person);
        let keyboard = persons_keyboard(&person);
        let gesture = [
            (LEFT, true, false),
            (INSERT, true, true),
            (INSERT, false, true),
            (LEFT, false, true),
        ];
        for (option, locked) in [
            ("shift:both_capslock_cancel", ModMask::LOCK),
            ("grp:shifts_toggle", ModMask::default()),
            ("grp:lshift_toggle", ModMask::default()),
        ] {
            choose_layout(&person, "us,ru", 0);
            setxkbmap(&format!(
                "-device {keyboard} -layout us,ru -option {option}"
            ));
            type_on(&person, keyboard, SPACE);
            use_layout(&person, 0, locked);
            keys_received(&person);
            assert_eq!(paste(|| Some(false)).map(|_| ()), Ok(()), "{option}");
            assert_eq!(keys_received(&person), gesture, "{option}");
            assert_eq!(at_rest(&person), (0, locked), "{option}");
        }
        choose_layout(&person, "us", 0);
    }

    /// Turns on the server's Slow Keys or Bounce Keys, with this delay in ms, as
    /// a desktop's accessibility settings do, or with none both off.
    fn filter_keys(person: &Server, keyboard: u16, on: xkb::BoolCtrl, delay: u16) {
        use x11rb::connection::RequestConnection;
        use xkb::{BoolCtrl, Control};
        person
            .connection
            .send_trait_request_without_reply(xkb::SetControlsRequest {
                device_spec: keyboard,
                affect_enabled_controls: BoolCtrl::SLOW_KEYS | BoolCtrl::BOUNCE_KEYS,
                enabled_controls: on,
                change_controls: Control::CONTROLS_ENABLED | Control::from(u32::from(on)),
                slow_keys_delay: delay,
                debounce_delay: delay,
                ..Default::default()
            })
            .unwrap()
            .check()
            .unwrap();
    }

    /// VOCO's whole paste, clipboard helper included. One close behind the
    /// person's own Shift or behind another paste waits out Bounce Keys, also
    /// when it copies again, and one under Slow Keys changes nothing and names
    /// it. The server takes each key without an error, also one it
    /// ignores.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_whole_paste_outwaits_bounce_keys_and_names_slow_keys_on_a_real_server() {
        use crate::insertion::{desktop_paste, DeliveryOutcome};
        const SHIFT: u8 = 50;
        const INSERT: u8 = 118;
        const SPACE: u8 = 65;
        const TAP: Duration = Duration::from_millis(30);
        // Longer than a copy waits for an app that reads nothing.
        const DELAY: u16 = 900;
        let every = xkb::ID::USE_CORE_KBD.into();
        let person = private_server();
        focused_window(&person);
        assert_eq!(key_filters(), KeyFilters::default());
        // The person's Shift, as in a shortcut, comes up as the paste waits.
        person.key(SHIFT, true).unwrap();
        filter_keys(&person, every, xkb::BoolCtrl::BOUNCE_KEYS, DELAY);
        let first = std::thread::scope(|scope| {
            scope.spawn(|| {
                std::thread::sleep(Duration::from_millis(700));
                person.key(SHIFT, false).unwrap();
            });
            desktop_paste("one")
        });
        let second = desktop_paste(" two");
        // And once just before the paste, as for a capital: nothing tells VOCO.
        std::thread::sleep(Duration::from_millis(DELAY.into()));
        person.key(SHIFT, true).unwrap();
        std::thread::sleep(TAP);
        person.key(SHIFT, false).unwrap();
        let third = desktop_paste(" three");
        // Another program copies while the paste waits, so VOCO copies again.
        let fourth = std::thread::scope(|scope| {
            scope.spawn(|| {
                let other = private_server();
                let window = new_window(&other);
                let before = other.selection_owners().unwrap();
                let started = Instant::now();
                while other.selection_owners().unwrap()[0] == before[0] {
                    assert!(started.elapsed() < Duration::from_secs(5));
                }
                let (selection, now) = (other.clipboard, x11rb::CURRENT_TIME);
                let copy = other.connection.set_selection_owner(window, selection, now);
                copy.unwrap().check().unwrap();
            });
            desktop_paste(" four")
        });
        let pressed = |person: &Server| -> Vec<_> {
            let keys = keys_received(person).into_iter();
            keys.filter(|key| key.0 == INSERT && key.1).collect()
        };
        for pasted in [first, second, third, fourth] {
            assert!(pasted.is_ok(), "{pasted:?}");
        }
        assert_eq!(pressed(&person), [(INSERT, true, true); 4]);

        filter_keys(&person, every, xkb::BoolCtrl::SLOW_KEYS, 300);
        let refused = desktop_paste(" five").unwrap_err();
        assert_eq!(refused.outcome, DeliveryOutcome::NoMutation);
        assert!(!refused.clipboard_changed, "{refused:?}");
        assert!(refused.message.contains("Slow Keys"), "{refused:?}");
        assert_eq!(pressed(&person), []);

        // VOCO's keys go by the XTEST keyboard's settings, also after a key of a
        // keyboard with others, as one has that came since they were changed.
        filter_keys(&person, every, xkb::BoolCtrl::default(), 300);
        let own = persons_keyboard(&person);
        let xtest = person.paste_keyboard().unwrap().1;
        for (keyboard, drops) in [(own.into(), false), (xtest, true)] {
            filter_keys(&person, keyboard, xkb::BoolCtrl::SLOW_KEYS, 300);
            type_on(&person, own, SPACE);
            assert_eq!(key_filters().slow.is_some(), drops);
            // Its keys alone don't ask for Slow Keys, and say that Shift didn't work.
            let pasted = paste(|| Some(false));
            assert_eq!(matches!(pasted, Err(PasteError::Uncertain(_))), drops);
            assert_eq!(pressed(&person).is_empty(), drops);
            // Off for the core keyboard too, which took them on with the keys.
            filter_keys(&person, every, xkb::BoolCtrl::default(), 300);
        }
    }

    fn is_down(person: &Server, key: u8) -> bool {
        let keys = person.connection.query_keymap().unwrap().reply().unwrap();
        keys.keys[usize::from(key / 8)] & (1 << (key % 8)) != 0
    }

    /// As another process: a VOCO in a paste slow enough to end in, as when the
    /// server stops between two of its keys.
    #[test]
    #[ignore = "Needs a private X server; the next test runs it and ends it"]
    fn a_voco_in_a_slow_paste() {
        if std::env::var_os("VOCO_TEST_SLOW_PASTE").is_none() {
            return;
        }
        crate::install_socket_cleanup_signal_handler();
        let mut server = slot();
        let voco = server.insert(private_server());
        let [shift, insert] = voco.paste_keys().unwrap();
        voco.note_keys_down(&[shift, insert]);
        for (key, pressed) in [
            (shift, true),
            (insert, true),
            (insert, false),
            (shift, false),
        ] {
            voco.key(key, pressed).unwrap();
            std::thread::sleep(KEY_GAP * 10);
        }
        voco.note_keys_down(&[]);
    }

    /// VOCO ends in each part of a paste, by its own exit and killed. No key may
    /// stay down once it has ended, or once the next VOCO has started, and the
    /// paste it exits in lands whole.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_voco_that_ends_in_a_paste_leaves_no_key_down_on_a_real_server() {
        const SHIFT: u8 = 50;
        const INSERT: u8 = 118;
        let person = private_server();
        focused_window(&person);
        for (signal, key) in [
            (libc::SIGTERM, SHIFT),
            (libc::SIGTERM, INSERT),
            (libc::SIGKILL, SHIFT),
            (libc::SIGKILL, INSERT),
        ] {
            let case = format!("signal {signal} with key {key} down");
            keys_received(&person);
            let slow = "x11_keyboard::tests::a_voco_in_a_slow_paste";
            let mut voco = std::process::Command::new(std::env::current_exe().unwrap());
            voco.args(["--ignored", "--exact", slow])
                .env("VOCO_TEST_SLOW_PASTE", "1")
                .stdout(std::process::Stdio::null());
            let mut voco = voco.spawn().unwrap();
            let started = Instant::now();
            while !is_down(&person, key) && started.elapsed() < Duration::from_secs(10) {
                std::thread::sleep(Duration::from_millis(1));
            }
            assert!(is_down(&person, key), "{case}: the paste never got there");
            // SAFETY: this process's own child, not yet waited for.
            assert_eq!(unsafe { libc::kill(voco.id() as i32, signal) }, 0);
            voco.wait().unwrap();
            if signal == libc::SIGKILL {
                assert!(is_down(&person, key), "{case}: the server let it go");
                release_left_keys();
            } else {
                let gesture = [
                    (SHIFT, true, false),
                    (INSERT, true, true),
                    (INSERT, false, true),
                    (SHIFT, false, true),
                ];
                assert_eq!(keys_received(&person), gesture, "{case}");
            }
            for key in [SHIFT, INSERT] {
                assert!(!is_down(&person, key), "{case}: key {key} stayed down");
            }
            assert_eq!(modifiers_held(), Some(false), "{case}");
            assert_eq!(paste(|| Some(false)).map(|_| ()), Ok(()), "{case}");
        }
    }

    /// As another process: a VOCO that pastes without a pause, so that its end
    /// comes anywhere in a paste. It exits while it does, or waits to be killed.
    #[test]
    #[ignore = "Needs a private X server; the next test runs it and ends it"]
    fn a_voco_that_pastes_without_a_pause() {
        let Some(exits) = std::env::var_os("VOCO_TEST_PASTES_UNTIL") else {
            return;
        };
        let (pasted, first) = std::sync::mpsc::channel();
        let pastes = std::thread::spawn(move || {
            while paste(|| Some(false)).is_ok() {
                let _ = pasted.send(());
            }
        });
        first.recv().unwrap();
        if exits == "exit" {
            end();
            std::process::exit(0);
        }
        pastes.join().unwrap();
    }

    /// VOCO exits, or is killed, among pastes at full speed, each time at another
    /// moment. No key may stay down or repeat once the next VOCO has started.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_voco_that_ends_among_pastes_repeats_none_on_a_real_server() {
        const SHIFT: u8 = 50;
        const INSERT: u8 = 118;
        let person = private_server();
        focused_window(&person);
        for run in 0..16 {
            let until = if run % 4 == 0 { "exit" } else { "killed" };
            keys_received(&person);
            let pasting = "x11_keyboard::tests::a_voco_that_pastes_without_a_pause";
            let mut voco = std::process::Command::new(std::env::current_exe().unwrap())
                .args(["--ignored", "--exact", pasting])
                .env("VOCO_TEST_PASTES_UNTIL", until)
                .stdout(std::process::Stdio::null())
                .spawn()
                .unwrap();
            let (mut keys, started) = (Vec::new(), Instant::now());
            while keys.is_empty() && started.elapsed() < Duration::from_secs(10) {
                keys = keys_received(&person);
            }
            if until == "killed" {
                std::thread::sleep(Duration::from_micros(700 * run));
                voco.kill().unwrap();
            }
            voco.wait().unwrap();
            release_left_keys();
            let down = [SHIFT, INSERT].map(|key| is_down(&person, key));
            assert_eq!(down, [false, false], "run {run}, {until}");
            keys.extend(keys_received(&person));
            let whole = [
                (SHIFT, true, false),
                (INSERT, true, true),
                (INSERT, false, true),
                (SHIFT, false, true),
            ];
            assert!(!keys.is_empty(), "run {run}, {until}: no paste");
            assert!(
                keys.chunks(4).all(|paste| paste == whole),
                "run {run}, {until}"
            );
        }
    }

    /// Another program that was killed can leave its Shift down, and the person
    /// ends the capitals with their own: the server then counts Shift as up, and
    /// takes no press of it on the keyboard that still has it down. Insert goes
    /// out alone, which pastes nothing and never counts as typed.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn an_insert_without_shift_never_counts_as_typed_on_a_real_server() {
        const SHIFT: u8 = 50;
        let person = private_server();
        focused_window(&person);
        person.key(SHIFT, true).unwrap();
        type_on(&person, persons_keyboard(&person), SHIFT);
        assert_eq!(modifiers_held(), Some(false));
        assert_eq!(
            paste(|| Some(false)).map(|_| ()),
            Err(PasteError::Uncertain(NOT_SHIFT.into()))
        );
        // Its Shift's release ended that.
        assert_eq!(paste(|| Some(false)).map(|_| ()), Ok(()));
        assert_eq!(modifiers_held(), Some(false));
    }

    /// The keys by their place, as keycodes: what they type is the layout's.
    const US_X: u8 = 53;
    const DVORAK_X: u8 = 56;
    /// A shortcut, and the keycode of its modifier.
    const SUPER_X: (&str, u8) = ("Super+X", 133);

    /// VOCO's X11 shortcut, which global-hotkey grabs, in one layout after
    /// another. Run by the X11 application delivery suite.
    #[test]
    #[ignore = "Needs a private X server; it changes its keyboard layout"]
    fn the_shortcut_is_the_key_that_types_it_on_a_real_server() {
        let person = private_server();
        let manager = global_hotkey::GlobalHotKeyManager::new().unwrap();
        for (layout, in_use, (shortcut, modifier), its_key, another) in [
            ("us", 0, SUPER_X, US_X, DVORAK_X),
            ("us -variant dvorak", 0, SUPER_X, DVORAK_X, US_X),
            // Two layouts, and the one in use has the X elsewhere.
            ("us,us -variant ,dvorak", 0, SUPER_X, US_X, DVORAK_X),
            ("us,us -variant ,dvorak", 1, SUPER_X, DVORAK_X, US_X),
            ("us,fr", 0, ("Super+A", 133), 38, 24),
            // No X in the layout in use, and none in the whole keymap.
            ("us,ru", 1, SUPER_X, US_X, DVORAK_X),
            ("ru", 0, SUPER_X, US_X, DVORAK_X),
            // Mongolian types an X with AltGr, on the key of the minus sign.
            ("mn", 0, SUPER_X, US_X, 20),
            ("us,mn", 1, SUPER_X, US_X, 20),
            ("gr", 0, ("Alt+D", 64), 40, 43),
            ("ara", 0, ("Ctrl+1", 37), 10, 11),
            // Turkish types a capital I on its ı key, not on its i key.
            ("tr", 0, ("Ctrl+I", 37), 48, 31),
            // British types [ with AltGr+8 too, and German ] only with AltGr+9.
            ("gb", 0, ("Ctrl+[", 37), 34, 17),
            ("de", 0, ("Ctrl+]", 37), 18, 35),
            // Two keys upstream's global-hotkey takes for others.
            ("us", 0, ("Ctrl+'", 37), 48, 49),
            ("us", 0, ("Ctrl+NumLock", 37), 77, 67),
            // The German number pad has a comma there, and Brazil's the point
            // on another key. Russian types / alone on the 102nd key.
            ("de", 0, ("Ctrl+NumpadDecimal", 37), 91, 129),
            ("ru", 0, ("Ctrl+/", 37), 94, 51),
            // Digits that a layout has on AltGr in their US place, or elsewhere.
            ("cz -variant rus", 0, ("Ctrl+4", 37), 13, 16),
            (
                "hu -variant 101_qwertz_comma_dead",
                0,
                ("Ctrl+0", 37),
                19,
                49,
            ),
        ] {
            choose_layout(&person, layout, in_use);
            let hotkey = shortcut.parse().unwrap();
            let case = format!("{shortcut} in {layout}, layout {in_use}");
            if let Err(error) = manager.register(hotkey) {
                panic!("{case}: {error}");
            }
            assert!(takes(&person, modifier, its_key), "{case}: not its key");
            assert!(!takes(&person, modifier, another), "{case}: another key");
            manager.unregister(hotkey).unwrap();
            assert!(!takes(&person, modifier, its_key), "{case}: still held");
        }
        choose_layout(&person, "us", 0);
    }

    /// On the root and on its children alike, since GNOME delivers it through
    /// those alone. They are asked first: a key would wake the actor to send what
    /// it still had to.
    #[test]
    #[ignore = "Needs a private X server; it changes its keyboard layout"]
    fn the_shortcut_follows_a_change_of_layout_on_a_real_server() {
        let person = private_server();
        choose_layout(&person, "us", 0);
        let manager = global_hotkey::GlobalHotKeyManager::new().unwrap();
        manager.register(SUPER_X.0.parse().unwrap()).unwrap();
        let window = new_window(&person);
        std::thread::sleep(FOLLOWED);
        assert!(is_held_on(&person, window, US_X), "not on a new window");
        for (layout, in_use, its_key, another) in [
            ("us,us -variant ,dvorak", 1, DVORAK_X, US_X),
            ("us,us -variant ,dvorak", 0, US_X, DVORAK_X),
            ("us -variant dvorak", 0, DVORAK_X, US_X),
            ("ru", 0, US_X, DVORAK_X),
        ] {
            choose_layout(&person, layout, in_use);
            let case = format!("{layout}, layout {in_use}");
            assert!(is_held_on(&person, window, its_key), "{case}: a window");
            assert!(!is_held_on(&person, window, another), "{case}: a window");
            assert!(takes(&person, SUPER_X.1, its_key), "{case}: not its key");
            assert!(!takes(&person, SUPER_X.1, another), "{case}: another key");
        }
        // Held down as it moves, it is one press, and the next one counts.
        use global_hotkey::HotKeyState::{Pressed, Released};
        for key in [SUPER_X.1, US_X] {
            person.key(key, true).unwrap();
        }
        choose_layout(&person, "us -variant dvorak", 0);
        for key in [US_X, SUPER_X.1] {
            person.key(key, false).unwrap();
        }
        assert_eq!(shortcut_heard(), [Pressed, Released], "held as it moved");
        assert!(takes(&person, SUPER_X.1, DVORAK_X), "after it was held");
        choose_layout(&person, "us", 0);
    }

    /// Another program can hold the key that types it now, for good or until it
    /// has followed the change too. The shortcut stays where it works until then.
    #[test]
    #[ignore = "Needs a private X server; it changes its keyboard layout"]
    fn the_shortcut_keeps_its_key_until_it_gets_the_new_one_on_a_real_server() {
        let person = private_server();
        choose_layout(&person, "us", 0);
        let manager = global_hotkey::GlobalHotKeyManager::new().unwrap();
        manager.register(SUPER_X.0.parse().unwrap()).unwrap();
        let another = private_server();
        hold(&another, another.root, DVORAK_X).unwrap();
        choose_layout(&person, "us -variant dvorak", 0);
        assert!(takes(&person, SUPER_X.1, US_X), "no key is left to it");
        assert!(
            !takes(&person, SUPER_X.1, DVORAK_X),
            "it took another's key"
        );
        drop(another);
        // No key and no change of layout from here on.
        let started = Instant::now();
        while is_held(&person, US_X) && started.elapsed() < Duration::from_secs(10) {
            std::thread::sleep(FOLLOWED);
        }
        assert!(takes(&person, SUPER_X.1, DVORAK_X), "it never moved");
        assert!(!takes(&person, SUPER_X.1, US_X), "it kept the old key too");
        choose_layout(&person, "us", 0);
    }

    /// An open menu, a window manager's overview or a remote desktop viewer keeps
    /// every key from VOCO's grab. While a press could stop a dictation it counts
    /// all the same, and once, also when the window manager keeps Super and hands
    /// the press on late.
    #[test]
    #[ignore = "Needs a private X server; it changes its keyboard layout"]
    fn the_shortcut_is_heard_while_another_program_has_the_keyboard_of_a_real_server() {
        use x11rb::protocol::xproto::Allow;
        let person = private_server();
        choose_layout(&person, "us", 0);
        let manager = global_hotkey::GlobalHotKeyManager::new().unwrap();
        manager.register(SUPER_X.0.parse().unwrap()).unwrap();
        let pressed = || takes(&person, SUPER_X.1, US_X);
        let another = private_server();
        let (root, now, mode) = (another.root, x11rb::CURRENT_TIME, GrabMode::ASYNC);
        let menu = |open: bool| {
            let server = &another.connection;
            if open {
                let taken = server.grab_keyboard(true, root, now, mode, mode).unwrap();
                assert_eq!(taken.reply().unwrap().status, GrabStatus::SUCCESS);
            } else {
                server.ungrab_keyboard(now).unwrap().check().unwrap();
            }
        };
        let hear = |hear| {
            global_hotkey::hear_through_grabs(hear);
            std::thread::sleep(FOLLOWED);
        };
        for heard in [false, true, false] {
            hear(heard);
            assert!(pressed(), "with no menu, heard {heard}");
            menu(true);
            assert_eq!(pressed(), heard, "with a menu, heard {heard}");
            assert!(!takes(&person, SUPER_X.1, DVORAK_X), "another key");
            menu(false);
            assert!(pressed(), "after a menu, heard {heard}");
        }
        hear(true);
        // Mutter's way with Super, slower than the whole press.
        let keeper = connect().unwrap();
        let wait = GrabMode::SYNC;
        let kept = keeper
            .connection
            .grab_key(true, root, ModMask::ANY, SUPER_X.1, mode, wait);
        kept.unwrap().check().unwrap();
        let hands_on = std::thread::spawn(move || {
            for allow in [Allow::SYNC_KEYBOARD, Allow::REPLAY_KEYBOARD] {
                while !matches!(
                    keeper.connection.wait_for_event().unwrap(),
                    x11rb::protocol::Event::KeyPress(_)
                ) {}
                std::thread::sleep(KEY_GAP * 8);
                keeper
                    .connection
                    .allow_events(allow, now)
                    .unwrap()
                    .check()
                    .unwrap();
            }
        });
        assert!(pressed(), "once, however late it is handed on");
        hands_on.join().unwrap();
        std::thread::sleep(FOLLOWED);
        let events = global_hotkey::GlobalHotKeyEvent::receiver();
        assert!(events.is_empty(), "the same press came again");
        hear(false);
    }

    /// The XTEST keyboard, VOCO's paste keys among its keys, can have a keymap of
    /// its own: the shortcut is a key of the person's.
    #[test]
    #[ignore = "Needs a private X server; it changes its keyboard layout"]
    fn the_shortcut_stays_where_the_person_types_it_as_words_go_out_on_a_real_server() {
        const SPACE: u8 = 65;
        let person = private_server();
        let hotkey = SUPER_X.0.parse().unwrap();
        let on_the_persons_x = || is_held(&person, DVORAK_X) && !is_held(&person, US_X);
        choose_layout(&person, "us", 0);
        let keyboard = persons_keyboard(&person);
        setxkbmap(&format!("-device {keyboard} -layout us -variant dvorak"));
        type_on(&person, keyboard, SPACE);

        let manager = global_hotkey::GlobalHotKeyManager::new().unwrap();
        manager.register(hotkey).unwrap();
        assert!(on_the_persons_x(), "as VOCO starts");
        paste(|| Some(false)).unwrap();
        std::thread::sleep(FOLLOWED);
        assert!(on_the_persons_x(), "after a paste");
        type_on(&person, keyboard, SPACE);
        assert!(on_the_persons_x(), "after a key of the person's");

        // As VOCO registers it for a dictation, or starts, with its keys the last.
        paste(|| Some(false)).unwrap();
        manager.unregister(hotkey).unwrap();
        manager.register(hotkey).unwrap();
        assert!(on_the_persons_x(), "registered after a paste");
        drop(manager);
        std::thread::sleep(FOLLOWED);
        let manager = global_hotkey::GlobalHotKeyManager::new().unwrap();
        manager.register(hotkey).unwrap();
        assert!(on_the_persons_x(), "as another VOCO starts after a paste");

        // The person's own change still counts after VOCO's keys.
        choose_layout(&person, "us", 0);
        assert!(is_held(&person, US_X) && !is_held(&person, DVORAK_X), "us");
    }

    /// A key still held for a shortcut the person has changed would reach no app.
    #[test]
    #[ignore = "Needs a private X server; it changes its keyboard layout"]
    fn a_shortcut_given_up_in_another_layout_leaves_no_key_held_on_a_real_server() {
        let person = private_server();
        let manager = global_hotkey::GlobalHotKeyManager::new().unwrap();
        let hotkey = SUPER_X.0.parse().unwrap();
        for layout in ["us -variant dvorak", "ru"] {
            choose_layout(&person, "us", 0);
            manager.register(hotkey).unwrap();
            choose_layout(&person, layout, 0);
            manager.unregister(hotkey).unwrap();
            for key in [US_X, DVORAK_X] {
                assert!(!takes(&person, SUPER_X.1, key), "{layout}: {key} held");
            }
        }
        choose_layout(&person, "us", 0);
    }

    /// The real server. A second connection plays the person, who holds
    /// Control and copies just as words go out. Run as above, with a field
    /// focused that must receive the words once and nothing else.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_copy_under_a_held_control_never_lands_from_a_real_server() {
        const CONTROL_L: u8 = 37;
        let person = private_server();
        let clipboard = |shell: &str| {
            let mut command = std::process::Command::new("/bin/sh");
            command
                .args(["-c", shell])
                .stderr(std::process::Stdio::null());
            String::from_utf8(command.output().unwrap().stdout).unwrap()
        };
        clipboard("printf 'copied before' | xclip -selection clipboard >/dev/null");
        check().unwrap();
        person.key(CONTROL_L, true).unwrap();
        let copies = std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(400));
            let found = clipboard("xclip -selection clipboard -o");
            clipboard("printf 'copied since' | xclip -selection clipboard >/dev/null");
            person.key(CONTROL_L, false).unwrap();
            found
        });
        crate::insertion::desktop_paste("Typed after the copy.").unwrap();
        // VOCO copies nothing until the person's copy is done.
        assert_eq!(copies.join().unwrap(), "copied before");
    }

    /// The real server. A second connection plays the window manager, which
    /// keeps the keyboard for a moment after Alt+Tab with no modifier down. Run
    /// as above, with a field focused that must receive the text once.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_paste_waits_while_another_program_has_the_keyboard_of_a_real_server() {
        const SWITCH: Duration = Duration::from_millis(300);
        let manager = private_server();
        check().unwrap();
        let focus = || {
            let server = connect().unwrap();
            let reply = server.connection.get_input_focus().unwrap().reply();
            reply.unwrap().focus
        };
        let focused = focus();
        let (root, now, mode) = (manager.root, x11rb::CURRENT_TIME, GrabMode::ASYNC);
        let grab = || {
            let reply = manager
                .connection
                .grab_keyboard(true, root, now, mode, mode);
            reply.unwrap().reply().unwrap().status
        };
        // Asking takes nothing: another program can still have the keyboard.
        assert_eq!(keyboard_taken(), Some(false));
        assert_eq!(grab(), GrabStatus::SUCCESS);
        assert_eq!(keyboard_taken(), Some(true));
        assert_eq!(modifiers_held(), Some(false));
        assert_eq!(focus(), focused);
        let manager_lets_go = std::thread::spawn(move || {
            std::thread::sleep(SWITCH);
            let request = manager.connection.ungrab_keyboard(now).unwrap();
            request.check().unwrap();
        });
        let pasted = crate::insertion::desktop_paste("Typed after the switch.").unwrap();
        let waited = u128::from(pasted.paste_metrics.modifier_wait_ms);
        assert!(waited >= SWITCH.as_millis() / 2, "{waited}");
        manager_lets_go.join().unwrap();
        assert_eq!(keyboard_taken(), Some(false));
    }

    /// The real server and VOCO's whole paste: after its keys the server sends
    /// whoever watches the root window two more events, each on its own, so
    /// Chromium sees the text it asked for. Run by the X11 application delivery
    /// suite.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_paste_wakes_the_apps_after_its_keys_on_a_real_server() {
        use x11rb::protocol::xproto::{ChangeWindowAttributesAux, EventMask};
        use x11rb::protocol::Event;
        let app = private_server();
        focused_window(&app);
        let watched = ChangeWindowAttributesAux::new().event_mask(EventMask::PROPERTY_CHANGE);
        app.connection
            .change_window_attributes(app.root, &watched)
            .unwrap()
            .check()
            .unwrap();
        crate::insertion::desktop_paste("one").unwrap();
        app.mask().unwrap();
        let events = std::iter::from_fn(|| app.connection.poll_for_event().unwrap());
        let (mut keys_up, mut woken) = (0, Vec::new());
        for event in events {
            match event {
                Event::KeyRelease(key) => keys_up = key.time,
                Event::PropertyNotify(note) if keys_up != 0 => woken.push(note.time - keys_up),
                _ => {}
            }
        }
        let apart = KEY_GAP.as_millis() as u32 - 2;
        woken.retain(|&after| after >= apart);
        assert!(
            woken.len() == 2 && woken[1] - woken[0] >= apart,
            "{woken:?}"
        );
    }

    #[test]
    fn only_a_server_with_an_app_connected_counts_as_serving_apps() {
        // As Linux 6.8 lists them.
        let listening =
            "0000000000000000: 00000002 00000000 00010000 0001 01 20717 @/tmp/.X11-unix/X1\n\
             0000000000000000: 00000003 00000000 00000000 0001 03 20963\n\
             0000000000000000: 00000003 00000000 00000000 0001 03 20964 /run/user/1000/bus\n";
        let connected = |path| {
            format!(
                "{listening}0000000000000000: 00000003 00000000 00000000 0001 03 21045 {path}\n"
            )
        };
        assert!(!serves_apps(listening, ":1"));
        for path in ["@/tmp/.X11-unix/X1", "/tmp/.X11-unix/X1"] {
            for display in [":1", ":1.0", "unix:1"] {
                assert!(serves_apps(&connected(path), display), "{path} {display}");
            }
            // Another server's.
            assert!(!serves_apps(&connected(path), ":0"));
            assert!(!serves_apps(&connected(path), ":11"));
        }
    }

    /// On Wayland no paste connects VOCO to the X server, so it does so to wake
    /// the apps. Run by the X11 application delivery suite.
    #[test]
    #[ignore = "Needs a private X server"]
    fn an_app_is_woken_without_a_paste_through_a_real_server() {
        use x11rb::protocol::xproto::{ChangeWindowAttributesAux, EventMask};
        use x11rb::protocol::Event;
        let app = private_server();
        let watched = ChangeWindowAttributesAux::new().event_mask(EventMask::PROPERTY_CHANGE);
        app.connection
            .change_window_attributes(app.root, &watched)
            .unwrap()
            .check()
            .unwrap();
        assert!(slot().is_none(), "no paste has connected VOCO");
        wake_apps();
        app.mask().unwrap();
        assert!(matches!(
            app.connection.poll_for_event().unwrap(),
            Some(Event::PropertyNotify(note)) if note.atom == app.keys_down
        ));
        assert!(slot().is_none());
    }

    /// The real server and VOCO's whole paste, with an xclip that reports
    /// owning its selection 50 ms before it asks the server for it, as one
    /// stopped there on a busy computer does: Insert reaches the app only once
    /// both selections have their new owners, or it would paste the last copy.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_late_clipboard_helper_holds_the_keys_back_on_a_real_server() {
        use crate::insertion::desktop_paste;
        use std::os::unix::fs::PermissionsExt;
        use x11rb::protocol::Event;
        let app = private_server();
        let [_, insert] = app.paste_keys().expect("the paste keys");
        focused_window(&app);
        let path = std::env::var("PATH").unwrap();
        let xclip = std::env::split_paths(&path)
            .map(|directory| directory.join("xclip"))
            .find(|program| program.is_file())
            .expect("xclip");
        let folder = std::env::temp_dir().join(format!("voco-late-xclip-{}", std::process::id()));
        std::fs::create_dir(&folder).unwrap();
        let late = folder.join("xclip");
        let script = format!(
            "#!/bin/sh\necho 'Waiting for selection requests, Control-C to quit' >&2\nsleep 0.05\nexec {} \"$@\"\n",
            xclip.display()
        );
        std::fs::write(&late, script).unwrap();
        std::fs::set_permissions(&late, std::fs::Permissions::from_mode(0o755)).unwrap();
        std::env::set_var("PATH", format!("{}:{path}", folder.display()));
        let owners_at_insert = || {
            let deadline = Instant::now() + Duration::from_secs(5);
            while Instant::now() < deadline {
                match app.connection.poll_for_event().unwrap() {
                    Some(Event::KeyPress(key)) if key.detail == insert => {
                        return app.selection_owners();
                    }
                    Some(_) => {}
                    None => std::thread::sleep(Duration::from_millis(1)),
                }
            }
            None
        };
        let pastes: Vec<_> = ["one", " two"]
            .into_iter()
            .map(|text| {
                let (pasted, at_insert) = std::thread::scope(|scope| {
                    let at_insert = scope.spawn(owners_at_insert);
                    (desktop_paste(text), at_insert.join().unwrap())
                });
                std::thread::sleep(Duration::from_millis(100));
                (pasted, at_insert, app.selection_owners())
            })
            .collect();
        std::fs::remove_dir_all(&folder).unwrap();
        for (pasted, at_insert, copied) in pastes {
            assert!(pasted.is_ok(), "{pasted:?}");
            assert!(copied.is_some_and(|owners| !owners.contains(&x11rb::NONE)));
            assert_eq!(at_insert, copied, "Insert came before the copy");
        }
    }
}
