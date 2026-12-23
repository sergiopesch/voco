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
    AtomEnum, ConnectionExt as _, KeyButMask, Window, KEY_PRESS_EVENT, KEY_RELEASE_EVENT,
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

impl Server {
    /// The keys of one burst, sent as one piece: the server takes them together,
    /// and no other client's in between, which now and then came where it was the
    /// next one's turn.
    fn burst(&self, burst: &[crate::chord_keys::Press], codes: &[u8; 8]) -> Result<(), String> {
        let mut keys = Vec::new();
        for (key, value) in burst {
            let index = crate::chord_keys::KEYS.iter().position(|own| own == key);
            let code = index.map(|index| codes[index]).ok_or("no such key")?;
            let kind = match value {
                1 => KEY_PRESS_EVENT,
                _ => KEY_RELEASE_EVENT,
            };
            keys.push((kind, code));
        }
        self.together(&keys).map_err(|error| error.to_string())
    }

    fn together(&self, keys: &[(u8, u8)]) -> Result<(), x11rb::errors::ReplyError> {
        let connection = &self.connection;
        connection.grab_server()?.ignore_error();
        let mut sent = Vec::new();
        for (kind, code) in keys {
            sent.push(connection.xtest_fake_input(
                *kind,
                *code,
                x11rb::CURRENT_TIME,
                x11rb::NONE,
                0,
                0,
                0,
            )?);
        }
        // Its answer says the server has handled them all.
        connection.ungrab_server()?.check()?;
        sent.into_iter().try_for_each(|key| key.check())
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
    // A shortcut pressed while VOCO's Shift is down is another chord to the
    // server, whose letter would reach the app instead of VOCO.
    #[cfg(target_os = "linux")]
    global_hotkey::under_shift(true);
    let result = gesture(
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
        gap,
    );
    #[cfg(target_os = "linux")]
    global_hotkey::under_shift(false);
    match result {
        Ok(inserted) => Ok(inserted),
        Err(GestureError::HeldBack(message)) => Err(PasteError::HeldBack(message)),
        Err(GestureError::Uncertain(message)) => {
            // The next paste opens another connection.
            *server = None;
            Err(PasteError::Uncertain(message))
        }
    }
}

/// Sends the chords of a fix by keys. True when all went out.
pub(crate) fn chords(
    chords: &[crate::fix_keys::Chord],
    also_held: impl Fn() -> Option<bool>,
) -> bool {
    const KEYSYMS: [u32; 8] = [
        SHIFT_L, 0xffe3, INSERT, 0xff55, 0xff56, 0xff50, 0xff51, 0xff53,
    ];
    let mut server = slot();
    if server.is_none() {
        *server = connect();
    }
    let Some(connected) = server.as_ref().filter(|server| server.has_xtest()) else {
        return false;
    };
    let Some(codes) = connected.keycodes(KEYSYMS) else {
        return false;
    };
    let held = |own: &[KeyCode]| {
        connected.mask().map(|mask| {
            let extra = [
                (KeyCode::KEY_LEFTSHIFT, KeyButMask::SHIFT),
                (KeyCode::KEY_LEFTCTRL, KeyButMask::CONTROL),
            ]
            .iter()
            .any(|(key, bit)| !own.contains(key) && u16::from(mask & *bit) != 0);
            let others = KeyButMask::MOD1 | KeyButMask::MOD4 | KeyButMask::MOD5;
            extra || u16::from(mask & others) != 0
        })
    };
    crate::chord_keys::send(
        chords,
        |burst| connected.burst(burst, &codes),
        |own| crate::insertion::any_held(also_held(), held(own)),
        || std::thread::sleep(crate::chord_keys::GAP),
    )
}

/// The window the window manager calls active, for a fix by keys.
pub(crate) fn focused_window() -> Option<crate::focused_window::Window> {
    let mut server = slot();
    if server.is_none() {
        *server = connect();
    }
    let connected = server.as_ref()?;
    let connection = &connected.connection;
    let atom = |name: &[u8]| Some(connection.intern_atom(true, name).ok()?.reply().ok()?.atom);
    let property = |window: Window, name: u32| {
        connection
            .get_property(false, window, name, AtomEnum::ANY, 0, 256)
            .ok()?
            .reply()
            .ok()
    };
    let window = property(connected.root, atom(b"_NET_ACTIVE_WINDOW")?)?
        .value32()?
        .next()
        .filter(|window| *window != x11rb::NONE)?;
    // Its instance and its class, each with an end of its own.
    let class = property(window, AtomEnum::WM_CLASS.into())?.value;
    let class = class.split(|byte| *byte == 0).nth(1)?;
    let process = property(window, atom(b"_NET_WM_PID")?).and_then(|pid| pid.value32()?.next());
    Some(crate::focused_window::Window {
        id: window.to_string(),
        class: String::from_utf8_lossy(class).into_owned(),
        process,
    })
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

    /// By hand, on a private X server (Xvfb): another client presses F9 over and
    /// over while VOCO sends the runs of a fix, and a window counts how often
    /// one came within a run, where it would replace what the run had selected.
    /// Prints both counts, for keys in one piece and sent one by one.
    #[test]
    #[ignore = "needs a private X server"]
    fn no_key_comes_within_a_run() {
        use x11rb::protocol::xproto::{
            CreateWindowAux, EventMask, InputFocus, WindowClass, KEY_PRESS_EVENT,
        };
        use x11rb::protocol::Event;
        const F9: u8 = 75;
        const RUNS: usize = 3000;
        let (window_side, screen) = x11rb::connect(None).unwrap();
        let screen = &window_side.setup().roots[screen];
        let window = window_side.generate_id().unwrap();
        window_side
            .create_window(
                x11rb::COPY_FROM_PARENT as u8,
                window,
                screen.root,
                0,
                0,
                9,
                9,
                0,
                WindowClass::INPUT_OUTPUT,
                0,
                &CreateWindowAux::new()
                    .event_mask(EventMask::KEY_PRESS | EventMask::KEY_RELEASE)
                    .override_redirect(1),
            )
            .unwrap();
        window_side.map_window(window).unwrap().check().unwrap();
        window_side
            .set_input_focus(InputFocus::PARENT, window, x11rb::CURRENT_TIME)
            .unwrap()
            .check()
            .unwrap();
        let run = [
            crate::fix_keys::Chord::Up(1),
            crate::fix_keys::Chord::Copy,
            crate::fix_keys::Chord::Down(1),
        ];
        let mut within = Vec::new();
        for whole in [false, true] {
            let over = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
            let done = std::sync::Arc::clone(&over);
            let person = std::thread::spawn(move || {
                let other = connect().unwrap();
                while !done.load(std::sync::atomic::Ordering::Relaxed) {
                    other.key(F9, true).unwrap();
                    other.key(F9, false).unwrap();
                    std::thread::sleep(std::time::Duration::from_micros(200));
                }
            });
            let sender = std::thread::spawn(move || {
                let server = connect().unwrap();
                let codes = server
                    .keycodes([
                        SHIFT_L, 0xffe3, INSERT, 0xff55, 0xff56, 0xff50, 0xff51, 0xff53,
                    ])
                    .unwrap();
                for _ in 0..RUNS {
                    let send = |burst: &[crate::chord_keys::Press]| match whole {
                        true => server.burst(burst, &codes),
                        false => burst
                            .iter()
                            .try_for_each(|press| server.burst(&[*press], &codes)),
                    };
                    assert!(crate::chord_keys::send(
                        &run,
                        send,
                        |_| None,
                        || { std::thread::sleep(crate::chord_keys::GAP) }
                    ));
                }
            });
            // The run is six keys down: Shift, Page Up, Control, Insert, Shift,
            // Page Down.
            let (mut place, mut pressed, mut inside, mut runs) = (0, 0, 0, 0);
            while runs < RUNS {
                if let Event::KeyPress(key) = window_side.wait_for_event().unwrap() {
                    assert_eq!(key.response_type & 0x7f, KEY_PRESS_EVENT);
                    if key.detail == F9 {
                        pressed += 1;
                        inside += usize::from(place > 0);
                    } else {
                        place = (place + 1) % 6;
                        runs += usize::from(place == 0);
                    }
                }
            }
            sender.join().unwrap();
            over.store(true, std::sync::atomic::Ordering::Relaxed);
            person.join().unwrap();
            println!(
                "in one piece: {whole}, keys pressed {pressed}, within one of {RUNS} runs {inside}"
            );
            within.push(inside);
            while window_side.poll_for_event().unwrap().is_some() {}
        }
        assert!(within[0] > 0 && within[1] == 0, "{within:?}");
    }
}
