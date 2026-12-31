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

use crate::virtual_keyboard::{gesture, PasteError as GestureError, KEY_GAP, NO_SHIFT};

/// The keysyms of the two keys of a paste, and of the other Shift key.
const SHIFT_L: u32 = 0xffe1;
const SHIFT_R: u32 = 0xffe2;
const INSERT: u32 = 0xff63;

pub const NO_SERVER: &str = "VOCO can't reach the X server, so it can't send the paste keys.";
pub const NO_XTEST: &str =
    "This X server has no XTEST extension, so VOCO can't send the paste keys.";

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
/// whose rows start at keycode `first`. A layout can give the left Shift
/// another job, such as switching layouts: with no key that is the left one,
/// the right one stands in. Nothing stands in for Insert: under Shift, the
/// Compose key that some layouts put there can be Insert, but xterm pastes
/// nothing with it.
fn keycode_of(first: u8, per_keycode: usize, keysyms: &[u32], keysym: u32) -> Option<u8> {
    if per_keycode == 0 {
        return None;
    }
    let find = |keysym| {
        keysyms
            .chunks(per_keycode)
            .position(|symbols| symbols.first() == Some(&keysym))
    };
    let row = match (find(keysym), keysym) {
        (None, SHIFT_L) => find(SHIFT_R),
        (row, _) => row,
    }?;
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
    let refusal = if !connected.has_xtest() {
        NO_XTEST
    } else if connected.keycodes([SHIFT_L, INSERT]).is_none() {
        NO_SHIFT
    } else {
        return Ok(());
    };
    *server = None;
    Err(refusal.into())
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
    if !connected.has_xtest() {
        *server = None;
        return Err(PasteError::NoMutation(NO_XTEST.into()));
    }
    let Some([shift, insert]) = connected.keycodes([SHIFT_L, INSERT]) else {
        *server = None;
        return Err(PasteError::NoMutation(NO_SHIFT.into()));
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

    #[test]
    fn the_right_shift_stands_in_where_the_left_one_has_another_job() {
        const ISO_NEXT_GROUP: u32 = 0xfe08;
        const MULTI_KEY: u32 = 0xff20;
        // Four keycodes from 50, two symbols each, as a server maps them with
        // the layout option grp:lshift_toggle.
        let left_switches = [ISO_NEXT_GROUP, 0, 0x0020, 0, SHIFT_R, 0, INSERT, 0];
        assert_eq!(keycode_of(50, 2, &left_switches, SHIFT_L), Some(52));
        assert_eq!(keycode_of(50, 2, &left_switches, INSERT), Some(53));
        // The left one wherever it is there, and nothing for another key:
        // with compose:ins Insert is there only under Shift.
        let insert_composes = [SHIFT_R, 0, SHIFT_L, 0, 0x0020, 0, MULTI_KEY, INSERT];
        assert_eq!(keycode_of(50, 2, &insert_composes, SHIFT_L), Some(51));
        assert_eq!(keycode_of(50, 2, &insert_composes, INSERT), None);
        // A layout with neither Shift key has none for VOCO.
        let neither = [ISO_NEXT_GROUP, 0, 0x0020, 0, 0xffe3, 0, INSERT, 0];
        assert_eq!(keycode_of(50, 2, &neither, SHIFT_L), None);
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

    /// A window of `app`'s that has the keyboard focus and reports its keys.
    fn focused_window(app: &Server) -> Window {
        use x11rb::protocol::xproto::{CreateWindowAux, EventMask, InputFocus, WindowClass};
        let window = app.connection.generate_id().unwrap();
        let reports =
            CreateWindowAux::new().event_mask(EventMask::KEY_PRESS | EventMask::KEY_RELEASE);
        app.connection
            .create_window(
                x11rb::COPY_DEPTH_FROM_PARENT,
                window,
                app.root,
                0,
                0,
                10,
                10,
                0,
                WindowClass::INPUT_OUTPUT,
                x11rb::COPY_FROM_PARENT,
                &reports,
            )
            .unwrap();
        app.connection.map_window(window).unwrap();
        app.connection
            .set_input_focus(InputFocus::POINTER_ROOT, window, x11rb::CURRENT_TIME)
            .unwrap()
            .check()
            .unwrap();
        window
    }

    /// The keys `app`'s window got within `wait`: whether each is a press,
    /// its keycode, and whether Shift was down before it.
    fn keys_seen(app: &Server, wait: std::time::Duration) -> Vec<(bool, u8, bool)> {
        use x11rb::protocol::Event;
        std::thread::sleep(wait);
        app.connection.get_input_focus().unwrap().reply().unwrap();
        let mut seen = Vec::new();
        while let Some(event) = app.connection.poll_for_event().unwrap() {
            let (pressed, key) = match event {
                Event::KeyPress(key) => (true, key),
                Event::KeyRelease(key) => (false, key),
                _ => continue,
            };
            let shifted = u16::from(key.state & KeyButMask::SHIFT) != 0;
            seen.push((pressed, key.detail, shifted));
        }
        seen
    }

    /// The real server, with the left Shift key made the one that switches
    /// layouts, as the layout option grp:lshift_toggle makes it.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_left_shift_that_switches_layouts_gives_way_to_the_right_one_on_a_real_server() {
        const ISO_NEXT_GROUP: u32 = 0xfe08;
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        let app = connect().expect("a second connection to the X server");
        let [left, right, insert] = app
            .keycodes([SHIFT_L, SHIFT_R, INSERT])
            .expect("both Shift keys and Insert");
        let remap = |symbol| {
            app.connection
                .change_keyboard_mapping(1, left, 1, &[symbol])
                .unwrap()
                .check()
                .unwrap();
        };
        remap(ISO_NEXT_GROUP);
        focused_window(&app);
        let checked = check();
        let pasted = paste_with(|| Some(false), || std::thread::sleep(KEY_GAP));
        let seen = keys_seen(&app, std::time::Duration::from_millis(100));
        remap(SHIFT_L);
        assert_eq!(checked, Ok(()));
        assert!(pasted.is_ok(), "{pasted:?}");
        // Shift+Insert with the right Shift, and the left key never pressed.
        assert_eq!(
            seen,
            [
                (true, right, false),
                (true, insert, true),
                (false, insert, true),
                (false, right, true),
            ]
        );
    }
}
