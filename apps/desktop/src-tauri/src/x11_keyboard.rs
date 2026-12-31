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
    ConnectionExt as _, CreateWindowAux, GrabMode, GrabStatus, KeyButMask, Window, WindowClass,
    KEY_PRESS_EVENT, KEY_RELEASE_EVENT,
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
    let unseen = connection.generate_id().ok()?;
    let (shape, class) = (CreateWindowAux::new(), WindowClass::INPUT_ONLY);
    connection
        .create_window(0, unseen, root, 0, 0, 1, 1, 0, class, 0, &shape)
        .ok()?;
    Some(Server {
        connection,
        root,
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

/// Whether another program has the keyboard to itself, so that VOCO's keys
/// would go to it and not to the window with the focus: the window manager
/// while it switches windows, or an open menu. Unknown as above.
pub fn keyboard_taken() -> Option<bool> {
    let mut server = slot();
    if server.is_none() {
        *server = connect();
    }
    let taken = server.as_ref()?.keyboard_taken();
    if taken.is_none() {
        *server = None;
    }
    taken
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

    /// The real server. A second connection plays the person, who holds
    /// Control and copies just as words go out. Run as above, with a field
    /// focused that must receive the words once and nothing else.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_copy_under_a_held_control_never_lands_from_a_real_server() {
        const CONTROL_L: u32 = 0xffe3;
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        let clipboard = |shell: &str| {
            let mut command = std::process::Command::new("/bin/sh");
            command
                .args(["-c", shell])
                .stderr(std::process::Stdio::null());
            String::from_utf8(command.output().unwrap().stdout).unwrap()
        };
        clipboard("printf 'copied before' | xclip -selection clipboard >/dev/null");
        check().unwrap();
        let person = connect().expect("a second connection to the X server");
        let [control] = person.keycodes([CONTROL_L]).expect("a Control key");
        person.key(control, true).unwrap();
        let copies = std::thread::spawn(move || {
            std::thread::sleep(std::time::Duration::from_millis(400));
            let found = clipboard("xclip -selection clipboard -o");
            clipboard("printf 'copied since' | xclip -selection clipboard >/dev/null");
            person.key(control, false).unwrap();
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
        const SWITCH: std::time::Duration = std::time::Duration::from_millis(300);
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        check().unwrap();
        let manager = connect().expect("a second connection to the X server");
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
}
