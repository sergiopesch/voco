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

use std::cell::Cell;
use std::sync::{Mutex, MutexGuard};
use std::time::{Duration, Instant};

use evdev::KeyCode;
use x11rb::connection::Connection;
use x11rb::protocol::xkb::{self, ConnectionExt as _};
use x11rb::protocol::xproto::{
    ConnectionExt as _, KeyButMask, Window, KEY_PRESS_EVENT, KEY_RELEASE_EVENT,
};
use x11rb::protocol::xtest::ConnectionExt as _;
use x11rb::rust_connection::RustConnection;

use crate::key_filters::KeyFilters;
use crate::virtual_keyboard::{gesture, PasteError as GestureError, KEY_GAP, NO_SHIFT};

/// The keysyms of the two keys of a paste, and of the other Shift key.
const SHIFT_L: u32 = 0xffe1;
const SHIFT_R: u32 = 0xffe2;
const INSERT: u32 = 0xff63;

pub const NO_SERVER: &str = "VOCO can't reach the X server, so it can't send the paste keys.";
pub const NO_XTEST: &str =
    "This X server has no XTEST extension, so VOCO can't send the paste keys.";
const NO_SHIFT_DOWN: &str = "The X server ignored VOCO's Shift key, so VOCO sent no paste keys.";

/// Why a paste gesture typed nothing, or may have typed something.
#[derive(Debug, PartialEq, Eq)]
pub enum PasteError {
    /// No key was sent: the X server doesn't answer, or can't take the keys.
    NoMutation(String),
    /// No Insert was sent: a modifier went down under VOCO's Shift, or the
    /// server ignored that Shift. It came back up alone, and the text goes
    /// again.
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

    /// What the server's own Slow Keys and Bounce Keys ask of a key press.
    fn key_filters(&self) -> Option<KeyFilters> {
        use xkb::BoolCtrl;
        // The server answers nothing of this extension before it is asked for.
        self.connection.xkb_use_extension(1, 0).ok()?.reply().ok()?;
        let controls = self
            .connection
            .xkb_get_controls(xkb::ID::USE_CORE_KBD.into())
            .ok()?
            .reply()
            .ok()?;
        let on = |control: BoolCtrl, delay: u16| {
            (u32::from(controls.enabled_controls & control) != 0)
                .then(|| Duration::from_millis(delay.into()))
        };
        Some(KeyFilters {
            slow: on(BoolCtrl::SLOW_KEYS, controls.slow_keys_delay),
            bounce: on(BoolCtrl::BOUNCE_KEYS, controls.debounce_delay),
        })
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

/// The X server's Slow Keys and Bounce Keys. None on where it doesn't say.
pub fn key_filters() -> KeyFilters {
    let mut server = slot();
    if server.is_none() {
        *server = connect();
    }
    server
        .as_ref()
        .and_then(Server::key_filters)
        .unwrap_or_default()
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
    let no_shift = Cell::new(false);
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
        // Read after VOCO's own Shift went down. The server takes each key
        // without an error, also one that Slow Keys or Bounce Keys ignores:
        // without that Shift the app would get a plain Insert, or nothing.
        || {
            let mask = connected.mask();
            no_shift.set(mask.is_some_and(|mask| u16::from(mask & KeyButMask::SHIFT) == 0));
            let held = mask.map(|mask| no_shift.get() || breaks_the_chord(mask));
            crate::insertion::any_held(also_held(), held)
        },
        |_| gap(),
    );
    match result {
        Ok(inserted) => Ok(inserted),
        Err(GestureError::HeldBack(_)) if no_shift.get() => {
            Err(PasteError::HeldBack(NO_SHIFT_DOWN.into()))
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
    fn keys_seen(app: &Server, wait: Duration) -> Vec<(bool, u8, bool)> {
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
        let seen = keys_seen(&app, Duration::from_millis(100));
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

    /// Turns on the server's Slow Keys or Bounce Keys, with this delay in ms, as
    /// a desktop's accessibility settings do, or with none both off.
    fn filter_keys(app: &Server, on: xkb::BoolCtrl, delay: u16) {
        use x11rb::connection::RequestConnection;
        use xkb::{BoolCtrl, Control};
        let xkb = &app.connection;
        xkb.xkb_use_extension(1, 0).unwrap().reply().unwrap();
        xkb.send_trait_request_without_reply(xkb::SetControlsRequest {
            device_spec: xkb::ID::USE_CORE_KBD.into(),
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

    /// The real server with Slow Keys on, which takes each key without an
    /// error and lets none through.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_paste_that_slow_keys_drops_is_not_counted_as_typed_by_a_real_server() {
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        let app = connect().expect("a second connection to the X server");
        focused_window(&app);
        assert_eq!(key_filters(), KeyFilters::default());
        filter_keys(&app, xkb::BoolCtrl::SLOW_KEYS, 300);
        let filters = key_filters();
        let pasted = paste_with(|| Some(false), || std::thread::sleep(KEY_GAP));
        let seen = keys_seen(&app, Duration::from_millis(500));
        filter_keys(&app, xkb::BoolCtrl::default(), 300);
        assert_eq!(seen, []);
        assert_eq!(pasted, Err(PasteError::HeldBack(NO_SHIFT_DOWN.into())));
        // So the check before a paste, and before a dictation, names it.
        assert_eq!(filters.slow, Some(Duration::from_millis(300)));
        assert_eq!(filters.bounce, None);
        assert!(filters.check().is_err());
    }

    /// The real server with Bounce Keys on, which ignores the Shift of a paste
    /// that comes soon after another.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_shift_that_bounce_keys_ignores_gets_no_insert_from_a_real_server() {
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        let app = connect().expect("a second connection to the X server");
        let [insert] = app.keycodes([INSERT]).expect("an Insert key");
        focused_window(&app);
        filter_keys(&app, xkb::BoolCtrl::BOUNCE_KEYS, 300);
        let filters = key_filters();
        let paste = || paste_with(|| Some(false), || std::thread::sleep(KEY_GAP));
        let first = paste();
        let whole = keys_seen(&app, Duration::from_millis(160));
        let second = paste();
        let rest = keys_seen(&app, Duration::from_millis(100));
        // After the delay, as the next copy waits, a paste is whole again.
        let bounce = filters.bounce.expect("Bounce Keys is on");
        std::thread::sleep(bounce);
        let third = paste();
        let again = keys_seen(&app, Duration::from_millis(100));
        filter_keys(&app, xkb::BoolCtrl::default(), 300);
        assert!(first.is_ok(), "{first:?}");
        assert!(whole.contains(&(true, insert, true)), "{whole:?}");
        assert!(!rest.iter().any(|key| key.1 == insert), "{rest:?}");
        assert_eq!(second, Err(PasteError::HeldBack(NO_SHIFT_DOWN.into())));
        assert_eq!(bounce, Duration::from_millis(300));
        assert_eq!(filters.check(), Ok(()));
        assert!(third.is_ok(), "{third:?}");
        assert!(again.contains(&(true, insert, true)), "{again:?}");
    }

    /// The real server and VOCO's whole paste, clipboard helper included: one
    /// close behind the person's own Shift, or behind another paste, waits out
    /// Bounce Keys, and one under Slow Keys changes nothing and names it.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_whole_paste_outwaits_bounce_keys_and_names_slow_keys_on_a_real_server() {
        use crate::insertion::{desktop_paste, DeliveryOutcome};
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        let app = connect().expect("a second connection to the X server");
        let [shift, insert] = app
            .keycodes([SHIFT_L, INSERT])
            .expect("a Shift and an Insert key");
        focused_window(&app);
        // The person's Shift, as in a shortcut, comes up as the paste waits. It
        // goes down first, so that no earlier test's Bounce Keys ignores it.
        app.key(shift, true).unwrap();
        // Longer than the next copy waits for an app that reads nothing.
        filter_keys(&app, xkb::BoolCtrl::BOUNCE_KEYS, 900);
        let first = std::thread::scope(|scope| {
            scope.spawn(|| {
                std::thread::sleep(Duration::from_millis(700));
                app.key(shift, false).unwrap();
            });
            desktop_paste("one")
        });
        let pasted = [first, desktop_paste(" two")];
        let seen = keys_seen(&app, Duration::from_millis(100));
        filter_keys(&app, xkb::BoolCtrl::SLOW_KEYS, 300);
        let refused = desktop_paste(" three");
        filter_keys(&app, xkb::BoolCtrl::default(), 300);
        assert!(pasted.iter().all(Result::is_ok), "{pasted:?}");
        let inserts: Vec<_> = seen
            .into_iter()
            .filter(|key| key.0 && key.1 == insert)
            .collect();
        assert_eq!(inserts, [(true, insert, true); 2]);
        let refused = refused.unwrap_err();
        assert_eq!(refused.outcome, DeliveryOutcome::NoMutation);
        assert!(!refused.clipboard_changed, "{refused:?}");
        assert!(refused.message.contains("Slow Keys"), "{refused:?}");
    }
    /// Gives the X server this layout, as a desktop's settings do.
    fn set_layout(layout: &str, variant: &str) {
        let set = std::process::Command::new("setxkbmap")
            .args(["-layout", layout, "-variant", variant])
            .status()
            .expect("setxkbmap");
        assert!(set.success(), "setxkbmap {layout} {variant}");
        // The shortcut's own connection hears of it a moment later.
        std::thread::sleep(Duration::from_millis(100));
    }

    /// Whether a shortcut answers this key, pressed and released under
    /// `modifier`: once, with its press and its release.
    fn shortcut_answers(person: &Server, modifier: u8, key: u8) -> bool {
        use global_hotkey::{GlobalHotKeyEvent, HotKeyState};
        for (keycode, pressed) in [
            (modifier, true),
            (key, true),
            (key, false),
            (modifier, false),
        ] {
            person.key(keycode, pressed).unwrap();
        }
        let mut heard = Vec::new();
        while let Ok(event) = GlobalHotKeyEvent::receiver().recv_timeout(Duration::from_millis(150))
        {
            heard.push(event.state);
        }
        assert!(
            heard.is_empty() || heard == [HotKeyState::Pressed, HotKeyState::Released],
            "{heard:?}"
        );
        !heard.is_empty()
    }

    /// The real server and VOCO's own grab: the key a shortcut names starts it
    /// on each layout, and no other key of that layout is taken for it.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_shortcut_takes_the_key_it_names_on_a_real_server() {
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        const CONTROL: u8 = 37;
        let person = connect().expect("a second connection to the X server");
        let manager = global_hotkey::GlobalHotKeyManager::new().unwrap();
        // Each layout's key code for the shortcut's key, and for the key that
        // was taken in its place.
        for (layout, shortcut, key, other) in [
            ("us", "Ctrl+NumLock", 77, 67), // F1
            ("us", "Ctrl+'", 48, 56),
            ("gb", "Ctrl+'", 48, 56), // B
            ("pl", "Ctrl+'", 48, 55), // V
            ("hr", "Ctrl+'", 20, 18), // 9, which types it with AltGr
            ("gb", "Ctrl+]", 35, 18), // 9, which types it with AltGr
            ("de", "Ctrl+]", 18, 35), // only 9 with AltGr types it
        ] {
            set_layout(layout, "");
            let hotkey = shortcut.parse().unwrap();
            manager.register(hotkey).unwrap();
            let answers = [key, other].map(|key| shortcut_answers(&person, CONTROL, key));
            manager.unregister(hotkey).unwrap();
            assert_eq!(answers, [true, false], "{shortcut} on {layout}");
        }
        set_layout("us", "");
    }
    /// The real server and VOCO's own grab, as the layout changes under it:
    /// the shortcut moves to the key that has its letter, and back.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_shortcut_follows_its_letter_to_another_layout_on_a_real_server() {
        use x11rb::protocol::xproto::{GrabMode, ModMask};
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        const SUPER: u8 = 133;
        // The keys marked X on QWERTY and on Dvorak.
        const QWERTY: u8 = 53;
        const DVORAK: u8 = 56;
        let person = connect().expect("a second connection to the X server");
        let window = focused_window(&person);
        let grab = |window, key| {
            let (mods, mode) = (ModMask::M4, GrabMode::ASYNC);
            let grab = person
                .connection
                .grab_key(false, window, mods, key, mode, mode);
            grab.unwrap().check().is_ok()
        };
        let release = |window, key| {
            let ungrab = person.connection.ungrab_key(key, window, ModMask::M4);
            ungrab.unwrap().check().unwrap();
        };
        let keys = [QWERTY, DVORAK];
        let answers = || keys.map(|key| shortcut_answers(&person, SUPER, key));
        // Where another client can't grab the shortcut, VOCO holds it.
        let held_on_the_window = || {
            keys.map(|key| {
                let free = grab(window, key);
                release(window, key);
                !free
            })
        };
        let manager = global_hotkey::GlobalHotKeyManager::new().unwrap();
        let shortcut = "Super+X".parse().unwrap();

        set_layout("us", "");
        manager.register(shortcut).unwrap();
        assert_eq!(answers(), [true, false], "QWERTY");
        assert_eq!(held_on_the_window(), [true, false], "QWERTY");
        set_layout("us", "dvorak");
        assert_eq!(answers(), [false, true], "Dvorak");
        assert_eq!(held_on_the_window(), [false, true], "Dvorak");
        // French, German and Russian beside English have X where QWERTY does,
        // and Greek alone has none: the shortcut stays on the key it had.
        for layout in ["fr", "de", "ru,us", "gr"] {
            set_layout(layout, "");
            assert_eq!(answers(), [true, false], "{layout}");
        }

        // Another program holds the new key: the shortcut stays where it was.
        set_layout("us", "");
        assert!(grab(person.root, DVORAK));
        set_layout("us", "dvorak");
        release(person.root, DVORAK);
        assert_eq!(answers(), [true, false], "a new key that is taken");
        set_layout("us", "");

        // A change while the shortcut is held waits for its release.
        person.key(SUPER, true).unwrap();
        person.key(QWERTY, true).unwrap();
        set_layout("us", "dvorak");
        person.key(QWERTY, false).unwrap();
        person.key(SUPER, false).unwrap();
        let events = global_hotkey::GlobalHotKeyEvent::receiver();
        let heard = [(); 2].map(|()| events.recv_timeout(Duration::from_secs(1)).unwrap().state);
        use global_hotkey::HotKeyState::{Pressed, Released};
        assert_eq!(heard, [Pressed, Released], "held through the change");
        assert_eq!(answers(), [false, true], "Dvorak after the release");

        // Given back, it is held on neither layout's key.
        manager.unregister(shortcut).unwrap();
        assert_eq!(answers(), [false, false], "given back on Dvorak");
        manager.register(shortcut).unwrap();
        assert_eq!(answers(), [false, true], "taken on Dvorak");
        set_layout("us", "");
        manager.unregister(shortcut).unwrap();
        assert_eq!(answers(), [false, false], "given back on QWERTY");
    }
}
