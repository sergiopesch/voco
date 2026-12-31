//! X11 paste keys through the XTEST extension, on VOCO's own connection to the
//! X server.
//!
//! One connection per process: the first paste, check or modifier read opens
//! it, and an error drops it so the next one opens another. The connection
//! that sends the keys also reads which modifiers are down, so the gesture
//! reads them once more just before Insert, as VOCO's other keyboards do. A
//! helper program that sends both keys in one run can't, and costs a program
//! start for each paste.
//!
//! XTEST keys are the server's own input: they reach whichever window has the
//! keyboard focus, and VOCO's passive grab while the shortcut is held, exactly
//! as a helper's XTEST keys did.

use std::sync::{Mutex, MutexGuard};
use std::time::Instant;

use evdev::KeyCode;
use x11rb::connection::Connection;
use x11rb::protocol::xproto::{
    ConnectionExt as _, KeyButMask, Window, KEY_PRESS_EVENT, KEY_RELEASE_EVENT,
};
use x11rb::protocol::xtest::ConnectionExt as _;
use x11rb::rust_connection::RustConnection;

use crate::virtual_keyboard::{gesture, PasteError as GestureError, KEY_GAP};

/// The keysyms of the two keys of a paste.
const SHIFT_L: u32 = 0xffe1;
const INSERT: u32 = 0xff63;

pub const NO_SERVER: &str = "VOCO can't reach the X server, so it can't send the paste keys.";
pub const NO_XTEST: &str =
    "This X server has no XTEST extension or no Insert key, so VOCO can't send the paste keys.";

/// Why a paste gesture typed nothing, or may have typed something.
#[derive(Debug, PartialEq, Eq)]
pub enum PasteError {
    /// No key was sent: the X server doesn't answer, or can't take the keys.
    NoMutation(String),
    /// No Insert was sent: a modifier went down under VOCO's Shift, which
    /// came back up alone. The text goes again once the modifier is up.
    HeldBack(String),
    /// A key may have gone out.
    Uncertain(String),
}

struct Server {
    connection: RustConnection,
    root: Window,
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
    Some(Server { connection, root })
}

/// Control, Alt (Mod1), Super (Mod4) and AltGr (Mod5): with one of them down,
/// Shift+Insert is another chord. Caps Lock and Num Lock are states, not held
/// keys.
fn breaks_the_chord(mask: KeyButMask) -> bool {
    let others = KeyButMask::CONTROL | KeyButMask::MOD1 | KeyButMask::MOD4 | KeyButMask::MOD5;
    u16::from(mask & others) != 0
}

/// Those and Shift: the modifiers evdev's wait covers. Before the gesture a
/// held Shift is someone's key; under it, Shift is VOCO's own.
fn holds_modifier(mask: KeyButMask) -> bool {
    breaks_the_chord(mask) || u16::from(mask & KeyButMask::SHIFT) != 0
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

/// Whether Shift, Control, Alt, Super or AltGr is down on the X server. Unknown
/// without a server to ask, which never blocks delivery.
pub fn modifiers_held() -> Option<bool> {
    let mut server = slot();
    if server.is_none() {
        *server = connect();
    }
    let mask = server.as_ref()?.mask();
    if mask.is_none() {
        *server = None;
    }
    mask.map(holds_modifier)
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
        return Ok(());
    }
    *server = None;
    Err(NO_XTEST.into())
}

/// Send one paste gesture: Shift+Insert, each event answered by the server,
/// 12 ms apart. The caller has already copied the text and waited for the
/// modifiers to be released; `also_held` is its other source for them, the
/// shortcut's grab. Returns when the Insert press went out.
pub fn paste(also_held: impl Fn() -> Option<bool>) -> Result<Instant, PasteError> {
    paste_with(also_held, || std::thread::sleep(KEY_GAP))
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
    let result = gesture(
        KeyCode::KEY_LEFTSHIFT,
        |key, value| {
            let keycode = if key == KeyCode::KEY_INSERT {
                insert
            } else {
                shift
            };
            connected.key(keycode, value == 1)
        },
        // Read after VOCO's own Shift went down, so Shift itself says nothing.
        || crate::insertion::any_held(also_held(), connected.mask().map(breaks_the_chord)),
        |_| gap(),
    );
    match result {
        Ok(inserted) => Ok(inserted),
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
        use x11rb::protocol::xkb::{ConnectionExt as _, Group, ID};
        use x11rb::protocol::xproto::ModMask;
        let status = std::process::Command::new("setxkbmap")
            .args(["-option", "", "-layout"])
            .args(arguments.split(' '))
            .status();
        assert!(status.expect("setxkbmap").success(), "{arguments}");
        let none = ModMask::default();
        let connection = &person.connection;
        connection.xkb_use_extension(1, 0).unwrap().reply().unwrap();
        connection
            .xkb_latch_lock_state(
                ID::USE_CORE_KBD.into(),
                none,
                none,
                true,
                Group::from(in_use),
                none,
                false,
                0,
            )
            .unwrap()
            .check()
            .unwrap();
        // Time for the programs that follow it.
        std::thread::sleep(std::time::Duration::from_millis(200));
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
        let quiet = std::time::Duration::from_millis(150);
        let events = global_hotkey::GlobalHotKeyEvent::receiver();
        std::iter::from_fn(|| events.recv_timeout(quiet).ok()).count() == 2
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
            ("gr", 0, ("Alt+D", 64), 40, 43),
            ("ara", 0, ("Ctrl+1", 37), 10, 11),
            // British types [ with AltGr+8 too.
            ("gb", 0, ("Ctrl+[", 37), 34, 17),
            // Two keys upstream's global-hotkey takes for others.
            ("us", 0, ("Ctrl+'", 37), 48, 49),
            ("us", 0, ("Ctrl+NumLock", 37), 77, 67),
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

    #[test]
    #[ignore = "Needs a private X server; it changes its keyboard layout"]
    fn the_shortcut_follows_a_change_of_layout_on_a_real_server() {
        let person = private_server();
        choose_layout(&person, "us", 0);
        let manager = global_hotkey::GlobalHotKeyManager::new().unwrap();
        manager.register(SUPER_X.0.parse().unwrap()).unwrap();
        for (layout, in_use, its_key, another) in [
            ("us,us -variant ,dvorak", 1, DVORAK_X, US_X),
            ("us,us -variant ,dvorak", 0, US_X, DVORAK_X),
            ("us -variant dvorak", 0, DVORAK_X, US_X),
            ("ru", 0, US_X, DVORAK_X),
        ] {
            choose_layout(&person, layout, in_use);
            let case = format!("{layout}, layout {in_use}");
            assert!(takes(&person, SUPER_X.1, its_key), "{case}: not its key");
            assert!(!takes(&person, SUPER_X.1, another), "{case}: another key");
        }
        choose_layout(&person, "us", 0);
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
}
