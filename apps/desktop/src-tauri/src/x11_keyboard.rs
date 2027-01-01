//! X11 paste keys through the XTEST extension, on VOCO's own connection to the
//! X server.
//!
//! One connection per process: its first use opens it, and an error drops it so
//! the next use opens another. The connection that sends the keys also reads
//! which modifiers are down, so the gesture reads them once more just before
//! Insert, as VOCO's other keyboards do. A helper program that sends both keys
//! in one run can't, and costs a program start for each paste.
//!
//! XTEST keys are the server's own input: they reach whichever window has the
//! keyboard focus, and VOCO's passive grab while the shortcut is held, exactly
//! as a helper's XTEST keys did.
//!
//! The connection also answers whether anything shows X11 tray icons, which
//! VOCO's texts about its tray depend on.

use std::cell::Cell;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Mutex, MutexGuard, TryLockError};
use std::time::{Duration, Instant};

use evdev::KeyCode;
use x11rb::connection::Connection;
use x11rb::cookie::VoidCookie;
use x11rb::protocol::xproto::{
    AtomEnum, ConnectionExt as _, EventMask, GetWindowAttributesReply, InputFocus, KeyButMask,
    Window, WindowClass, KEY_PRESS_EVENT, KEY_RELEASE_EVENT,
};
use x11rb::protocol::xtest::ConnectionExt as _;
use x11rb::rust_connection::RustConnection;

use crate::virtual_keyboard::{gesture, PasteError as GestureError, KEY_GAP};

/// The keysyms of the two keys of a paste.
const SHIFT_L: u32 = 0xffe1;
const INSERT: u32 = 0xff63;

/// EWMH's types for the window that shows the desktop and its icons, and for
/// others that show something without taking text.
const DESKTOP: &str = "_NET_WM_WINDOW_TYPE_DESKTOP";
const NO_APPS: [&str; 4] = [
    DESKTOP,
    "_NET_WM_WINDOW_TYPE_DOCK",
    "_NET_WM_WINDOW_TYPE_NOTIFICATION",
    "_NET_WM_WINDOW_TYPE_TOOLTIP",
];

/// The longest VOCO's exit waits for the keys of a paste, which take about
/// 40 ms: an X server that no longer answers must not keep VOCO from quitting.
const EXIT_WAIT: Duration = Duration::from_millis(250);

pub const NO_SERVER: &str = "VOCO can't reach the X server, so it can't send the paste keys.";
pub const NO_XTEST: &str =
    "This X server has no XTEST extension or no Insert key, so VOCO can't send the paste keys.";
const NOT_SHIFT: &str =
    "The left Shift key didn't work as Shift as VOCO typed, so it sent no paste keys.";

/// Why a paste gesture typed nothing, or may have typed something.
#[derive(Debug, PartialEq, Eq)]
pub enum PasteError {
    /// No key was sent: the X server doesn't answer, or can't take the keys.
    NoMutation(String),
    /// No Insert was sent: a modifier went down under VOCO's Shift, or the
    /// server took that key for no Shift. It came back up alone, and the text
    /// goes again.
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

struct Server {
    connection: RustConnection,
    screen: usize,
    root: Window,
}

static SERVER: Mutex<Option<Server>> = Mutex::new(None);

/// VOCO is quitting: a gesture that has sent no key yet sends none.
static ENDING: AtomicBool = AtomicBool::new(false);

fn slot() -> MutexGuard<'static, Option<Server>> {
    SERVER
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

fn connect() -> Option<Server> {
    let (connection, screen) = x11rb::connect(None).ok()?;
    let root = connection.setup().roots.get(screen)?.root;
    Some(Server {
        connection,
        screen,
        root,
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

/// The first keycode whose unshifted symbol is `keysym`, in a keyboard mapping
/// whose rows start at keycode `first`.
fn keycode_of(first: u8, per_keycode: usize, keysyms: &[u32], keysym: u32) -> Option<u8> {
    if per_keycode == 0 {
        return None;
    }
    let row = keysyms
        .chunks(per_keycode)
        .position(|symbols| symbols.first() == Some(&keysym))?;
    u8::try_from(row).ok()?.checked_add(first)
}

impl Server {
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

    /// Whether a tray for X11 icons runs on this screen: it owns the screen's
    /// tray selection, by freedesktop.org's system tray protocol.
    fn has_tray(&self) -> Option<bool> {
        let selection = self.atom(&format!("_NET_SYSTEM_TRAY_S{}", self.screen))?;
        let owner = self.connection.get_selection_owner(selection).ok()?;
        Some(owner.reply().ok()?.owner != x11rb::NONE)
    }

    fn has_xtest(&self) -> bool {
        self.connection
            .xtest_get_version(2, 2)
            .ok()
            .and_then(|cookie| cookie.reply().ok())
            .is_some()
    }

    /// This server's keycodes for `keysyms`, read from its keyboard mapping
    /// each time: a layout or xmodmap change may have moved them.
    fn keycodes<const N: usize>(&self, keysyms: [u32; N]) -> Option<[u8; N]> {
        let setup = self.connection.setup();
        let first = setup.min_keycode;
        let count = setup.max_keycode.checked_sub(first)?.checked_add(1)?;
        let mapping = self
            .connection
            .get_keyboard_mapping(first, count)
            .ok()?
            .reply()
            .ok()?;
        let per_keycode = usize::from(mapping.keysyms_per_keycode);
        let mut codes = [0; N];
        for (code, keysym) in codes.iter_mut().zip(keysyms) {
            *code = keycode_of(first, per_keycode, &mapping.keysyms, keysym)?;
        }
        Some(codes)
    }

    /// Drops what the server told this connection unasked. It says that the
    /// keyboard changed each time VOCO's keys follow another keyboard's, and
    /// the connection would keep every one of those for the life of the
    /// process: VOCO asks for the keyboard at each paste, so it needs none.
    /// Waits for nothing; a broken connection shows at its next request.
    fn forget_events(&self) {
        while let Ok(Some(_)) = self.connection.poll_for_event() {}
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
        if self.is_the_managers(whose)? || self.has_type(whose, &NO_APPS)? {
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
    /// numbers each program's windows in a range of its own, and EWMH has the
    /// window manager name one.
    fn is_the_managers(&self, window: Window) -> Option<bool> {
        let x = &self.connection;
        let named = self.atom("_NET_SUPPORTING_WM_CHECK")?;
        let named = x.get_property(false, self.root, named, AtomEnum::WINDOW, 0, 1);
        let named = named.ok()?.reply().ok()?;
        let named = named.value32().and_then(|mut windows| windows.next());
        let program = |window: Window| window & !x.setup().resource_id_mask;
        Some(named.is_some_and(|named| program(named) == program(window)))
    }

    fn atom(&self, name: &str) -> Option<u32> {
        let atom = self.connection.intern_atom(false, name.as_bytes()).ok()?;
        Some(atom.reply().ok()?.atom)
    }

    /// Whether a window has one of EWMH's types `kinds` or lies in one that
    /// does: GTK keeps the keyboard in a child that has no type.
    fn has_type(&self, window: Window, kinds: &[&str]) -> Option<bool> {
        let x = &self.connection;
        let types = self.atom("_NET_WM_WINDOW_TYPE")?;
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

    /// One key event, for the server to make as soon as it reads it.
    fn send(&self, keycode: u8, pressed: bool) -> Result<VoidCookie<'_, RustConnection>, String> {
        let kind = if pressed {
            KEY_PRESS_EVENT
        } else {
            KEY_RELEASE_EVENT
        };
        self.connection
            .xtest_fake_input(kind, keycode, x11rb::CURRENT_TIME, x11rb::NONE, 0, 0, 0)
            .map_err(|error| error.to_string())
    }

    /// One key event, answered by the server before this returns.
    fn key(&self, keycode: u8, pressed: bool) -> Result<(), String> {
        let sent = self.send(keycode, pressed)?;
        sent.check().map_err(|error| error.to_string())
    }

    /// Insert's press and release and Shift's release, in one message. A VOCO
    /// that is killed between two keys can release nothing: with Insert down
    /// the server repeats the paste, without end. Each key event carries the
    /// Shift it was made under, so the app needs no time between them.
    fn insert_and_let_go(&self, insert: u8, shift: u8) -> Result<(), String> {
        let sent = [(insert, true), (insert, false), (shift, false)]
            .map(|(keycode, pressed)| self.send(keycode, pressed));
        for key in sent {
            key?.check().map_err(|error| error.to_string())?;
        }
        Ok(())
    }

    /// Whether the key `keycode` is down on the server, whoever holds it.
    fn is_down(&self, keycode: u8) -> Option<bool> {
        let keys = self.connection.query_keymap().ok()?.reply().ok()?.keys;
        Some(keys[usize::from(keycode / 8)] & (1 << (keycode % 8)) != 0)
    }
}

/// For VOCO's start: lets go of Shift and Insert where a VOCO that was killed
/// during a paste left one down. Nothing else would: the server keeps a key
/// pressed for a client that has gone, so the person would type in capitals
/// and no shortcut without Shift would work until the session ended.
pub fn let_go_of_left_keys() {
    let mut server = slot();
    if server.is_none() {
        *server = connect();
    }
    let Some(connected) = server.as_ref() else {
        return;
    };
    for key in connected
        .keycodes([SHIFT_L, INSERT])
        .into_iter()
        .flatten()
        .filter(|key| connected.is_down(*key) == Some(true))
    {
        match connected.key(key, false) {
            Ok(()) => log::warn!("Let go of a paste key an earlier VOCO left down"),
            Err(error) => log::warn!("A paste key an earlier VOCO pressed may be down: {error}"),
        }
    }
    connected.forget_events();
}

/// One question to the server. A connection that doesn't answer is dropped, and
/// the next use opens another.
fn ask<T>(question: impl FnOnce(&Server) -> Option<T>) -> Option<T> {
    let mut server = slot();
    if server.is_none() {
        *server = connect();
    }
    let connected = server.as_ref()?;
    let answer = question(connected);
    connected.forget_events();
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

/// Who the paste keys would reach; `own` is VOCO's window. Unknown without a
/// server to ask, which never blocks delivery either.
pub fn keyboard(own: Window) -> Option<Keyboard> {
    ask(|server| server.keyboard(own))
}

/// Whether something shows X11 tray icons, such as i3's bar. Unknown without a
/// server to ask.
pub fn shows_tray_icons() -> Option<bool> {
    ask(Server::has_tray)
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
    if connected.has_xtest() && connected.keycodes([SHIFT_L, INSERT]).is_some() {
        connected.forget_events();
        return Ok(());
    }
    *server = None;
    Err(NO_XTEST.into())
}

/// Send one paste gesture: Shift+Insert, each event answered by the server,
/// Insert 12 ms after Shift, with both releases in the same message. The caller
/// has already copied the text and waited for the modifiers to be released;
/// `also_held` is its other source for them, the shortcut's grab. Returns when
/// the Insert press went out.
pub fn paste(also_held: impl Fn() -> Option<bool>) -> Result<Instant, PasteError> {
    paste_with(also_held, || std::thread::sleep(KEY_GAP))
}

/// For VOCO's exit: waits for a gesture in flight, at most EXIT_WAIT, and lets
/// no other begin. The X server keeps a key down after the client that pressed
/// it has gone: a VOCO that quit between Shift's press and its release left the
/// person typing and clicking under Shift.
pub fn end() {
    // Also for a paste that gets the lock after this has given up waiting.
    ENDING.store(true, Ordering::SeqCst);
    // Kept until the process ends, so no paste fails visibly on the way out.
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

fn paste_with(also_held: impl Fn() -> Option<bool>, gap: impl Fn()) -> Result<Instant, PasteError> {
    let mut server = slot();
    if server.is_none() {
        *server = connect();
    }
    let Some(connected) = server.as_ref() else {
        return Err(PasteError::NoMutation(NO_SERVER.into()));
    };
    let keys = connected
        .has_xtest()
        .then(|| connected.keycodes([SHIFT_L, INSERT]))
        .flatten();
    let Some([shift, insert]) = keys else {
        *server = None;
        return Err(PasteError::NoMutation(NO_XTEST.into()));
    };
    if ENDING.load(Ordering::SeqCst) {
        return Err(PasteError::NoMutation(
            "VOCO is quitting, so it sent no paste keys.".into(),
        ));
    }
    // Set once Insert's press took both releases with it.
    let let_go = Cell::new(false);
    // Set where VOCO pressed Shift and the server holds none: the keyboard
    // option that lets Shift cancel Caps Lock makes it another key while Caps
    // Lock is on, and a Shift that a killed VOCO left down on XTEST's own
    // keyboard takes no second press. Insert alone would paste nothing and
    // count as typed. The release ends either state, so the next try pastes.
    let not_shift = Cell::new(false);
    let result = gesture(
        KeyCode::KEY_LEFTSHIFT,
        |key, value| {
            if (key, value) == (KeyCode::KEY_INSERT, 1) {
                connected.insert_and_let_go(insert, shift)?;
                let_go.set(true);
            } else if !let_go.get() {
                connected.key(shift, value == 1)?;
            }
            Ok(())
        },
        // Read after VOCO's own Shift went down: only its absence says anything.
        || {
            let mask = connected.mask();
            not_shift.set(mask.is_some_and(|mask| !has_shift(mask)));
            if not_shift.get() {
                return Some(true);
            }
            crate::insertion::any_held(also_held(), mask.map(breaks_the_chord))
        },
        |_| gap(),
    );
    connected.forget_events();
    match result {
        Ok(inserted) => Ok(inserted),
        Err(GestureError::HeldBack(_)) if not_shift.get() => {
            Err(PasteError::HeldBack(NOT_SHIFT.into()))
        }
        Err(GestureError::HeldBack(message)) => Err(PasteError::HeldBack(message)),
        Err(GestureError::NoMutation(message)) => Err(PasteError::NoMutation(message)),
        Err(GestureError::Uncertain(message)) => {
            // The next paste opens another connection.
            *server = None;
            Err(PasteError::Uncertain(message))
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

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
    fn a_key_is_found_by_its_unshifted_symbol() {
        const KP_INSERT: u32 = 0xff9e;
        // Three keycodes from 8, two symbols each: the keypad's 0 key carries
        // KP_Insert, and a key with Insert only when shifted isn't Insert.
        let mapping = [
            0xffb0, KP_INSERT, //
            0x0069, INSERT, //
            INSERT, 0,
        ];
        assert_eq!(keycode_of(8, 2, &mapping, INSERT), Some(10));
        assert_eq!(keycode_of(8, 2, &mapping, 0xffb0), Some(8));
        assert_eq!(keycode_of(8, 2, &mapping, SHIFT_L), None);
        assert_eq!(keycode_of(8, 0, &mapping, INSERT), None);
        // A keycode past 255 doesn't exist.
        assert_eq!(keycode_of(254, 2, &mapping, INSERT), None);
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
    /// down in the gap after VOCO's Shift, as the shortcut's does when it is
    /// pressed to stop just as words go out. Run by the X11 application
    /// delivery suite, with a field focused that must receive nothing.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_modifier_pressed_under_shift_gets_no_insert_from_a_real_server() {
        const SUPER_L: u32 = 0xffeb;
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        check().unwrap();
        assert_eq!(modifiers_held(), Some(false));
        let person = connect().expect("a second connection to the X server");
        let [super_l] = person.keycodes([SUPER_L]).expect("a Super key");
        let gaps = std::cell::Cell::new(0);
        let result = paste_with(
            || Some(false),
            || {
                if gaps.replace(gaps.get() + 1) == 0 {
                    person.key(super_l, true).unwrap();
                }
                std::thread::sleep(KEY_GAP);
            },
        );
        // Only Super is down now: VOCO's Shift came back up alone.
        let down = person.mask().unwrap();
        person.key(super_l, false).unwrap();
        assert!(matches!(result, Err(PasteError::HeldBack(_))), "{result:?}");
        assert_eq!(gaps.get(), 1, "the gesture went on after the held modifier");
        assert_eq!(
            u16::from(down & KeyButMask::SHIFT),
            0,
            "VOCO's Shift stayed down"
        );
        assert!(breaks_the_chord(down));
        assert_eq!(modifiers_held(), Some(false));
    }

    /// The real server, whose keyboard has the option that makes one Shift key
    /// cancel Caps Lock: with it on, VOCO's Shift is no Shift. Run by the X11
    /// application delivery suite, which sets that option and expects one paste.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_shift_that_cancels_caps_lock_gets_no_insert_from_a_real_server() {
        const CAPS_LOCK: u32 = 0xffe5;
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        let person = connect().expect("a second connection to the X server");
        let [caps_lock] = person.keycodes([CAPS_LOCK]).expect("a Caps Lock key");
        for pressed in [true, false] {
            person.key(caps_lock, pressed).unwrap();
        }
        let locked = |mask: KeyButMask| u16::from(mask & KeyButMask::LOCK) != 0;
        assert!(locked(person.mask().unwrap()), "Caps Lock isn't on");
        let paste = || paste_with(|| Some(false), || std::thread::sleep(KEY_GAP));
        let first = paste();
        assert_eq!(first, Err(PasteError::HeldBack(NOT_SHIFT.into())));
        assert_eq!(modifiers_held(), Some(false), "VOCO's Shift stayed down");
        assert!(!locked(person.mask().unwrap()), "Shift left Caps Lock on");
        assert!(paste().is_ok(), "the text didn't go the second time");
    }

    /// The real server. A child process plays the VOCO that quits: it exits
    /// as soon as its gesture's Shift is down, with more to paste at once
    /// after it. The X server keeps a key pressed for a client that has gone,
    /// so the person would type and click under Shift from then on. Run by the
    /// X11 application delivery suite, which expects that one paste.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn an_exit_during_a_paste_leaves_no_key_down_on_a_real_server() {
        const QUITS: &str = "VOCO_TEST_QUITS_UNDER_SHIFT";
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        if std::env::var_os(QUITS).is_some() {
            let (went_down, shift_down) = std::sync::mpsc::channel();
            std::thread::spawn(move || {
                while paste_with(
                    || Some(false),
                    || {
                        let _ = went_down.send(());
                        // Until the exit has begun, however late it runs.
                        while !ENDING.load(Ordering::SeqCst) {
                            std::thread::sleep(Duration::from_millis(1));
                        }
                        std::thread::sleep(KEY_GAP);
                    },
                )
                .is_ok()
                {}
            });
            shift_down.recv().unwrap();
            end();
            std::process::exit(0);
        }
        assert_eq!(modifiers_held(), Some(false));
        let quit = std::process::Command::new(std::env::current_exe().unwrap())
            .args(["--ignored", "--exact"])
            .arg("x11_keyboard::tests::an_exit_during_a_paste_leaves_no_key_down_on_a_real_server")
            .env(QUITS, "1")
            .output()
            .unwrap();
        assert!(quit.status.success(), "{quit:?}");
        let held = modifiers_held();
        // Leave the server as it was, whatever the outcome.
        let person = connect().expect("a second connection to the X server");
        for key in person.keycodes([SHIFT_L, INSERT]).unwrap() {
            person.key(key, false).unwrap();
        }
        assert_eq!(held, Some(false), "Shift stayed down after VOCO quit");
    }

    /// The real server. A child process plays the VOCO that is killed, by the
    /// kernel when memory runs out or by its own fault: it can't end a paste
    /// first. Insert never goes down without its release, and a Shift left down
    /// alone goes with the next VOCO's start. Run by the X11 application
    /// delivery suite, which expects two pastes, each once.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_kill_during_a_paste_leaves_no_key_down_on_a_real_server() {
        const KILLED: &str = "VOCO_TEST_KILLED_IN_GAP";
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        if let Some(gap) = std::env::var_os(KILLED) {
            let gap: i32 = gap.to_str().unwrap().parse().unwrap();
            let gaps = std::cell::Cell::new(0);
            let _ = paste_with(
                || Some(false),
                || {
                    gaps.set(gaps.get() + 1);
                    if gaps.get() == gap {
                        unsafe { libc::kill(libc::getpid(), libc::SIGKILL) };
                    }
                    std::thread::sleep(KEY_GAP);
                },
            );
            unreachable!("the paste ended before gap {gap}");
        }
        let person = connect().expect("a second connection to the X server");
        let keys = person.keycodes([SHIFT_L, INSERT]).unwrap();
        let down = || keys.map(|key| person.is_down(key).unwrap());
        assert_eq!(down(), [false, false]);
        let mut left = Vec::new();
        for gap in 1..=3 {
            let killed = std::process::Command::new(std::env::current_exe().unwrap())
                .args(["--ignored", "--exact"])
                .arg("x11_keyboard::tests::a_kill_during_a_paste_leaves_no_key_down_on_a_real_server")
                .env(KILLED, gap.to_string())
                .output()
                .unwrap();
            assert!(killed.status.code().is_none(), "{killed:?}");
            std::thread::sleep(KEY_GAP * 6);
            let after_the_kill = down();
            let_go_of_left_keys();
            left.push((after_the_kill, down()));
        }
        // Leave the server as it was, whatever the outcome.
        for key in keys {
            person.key(key, false).unwrap();
        }
        let up = [false, false];
        // Killed under Shift alone, then with Insert down, then after it.
        assert_eq!(left, [([true, false], up), (up, up), (up, up)]);
    }

    /// The real server, with the keyboard at the screen itself: dwm, bspwm,
    /// xmonad, Fluxbox and JWM leave it there while no window is open. Run by
    /// the X11 application delivery suite, whose field gets the keyboard back.
    #[test]
    #[ignore = "Needs a private X server; it moves the focus and the pointer"]
    fn only_a_window_under_the_pointer_gets_the_screens_keys_from_a_real_server() {
        use x11rb::protocol::xproto::{CreateWindowAux, PropMode};
        use x11rb::wrapper::ConnectionExt as _;
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        let person = connect().expect("a second connection to the X server");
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

    /// The real server, which tells every connection of each change of the
    /// keyboard, unasked: also when VOCO's own keys follow the person's. Run by
    /// the X11 application delivery suite.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn what_a_real_server_tells_unasked_does_not_pile_up() {
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        check().unwrap();
        let person = connect().expect("a second connection to the X server");
        let uses: [(&str, fn()); 4] = [
            ("the check", || check().unwrap()),
            ("the tray", || assert_eq!(shows_tray_icons(), Some(false))),
            ("the modifiers", || {
                assert_eq!(modifiers_held(), Some(false))
            }),
            ("a paste", || {
                let held = paste_with(|| Some(true), || {});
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
}
