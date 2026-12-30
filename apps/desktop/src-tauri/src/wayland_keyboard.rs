//! Paste keys on Sway, from a keyboard VOCO makes inside the compositor.
//!
//! Sway puts VOCO's uinput keyboard in one group with the person's own, and a
//! group has one set of modifiers. So a modifier held on the person's
//! keyboard while VOCO types makes its Shift+Insert another chord, which
//! pastes nothing while VOCO counts the words as typed, and where VOCO can
//! read no keyboard it can't see that coming (#390). A keyboard made through
//! the `zwp_virtual_keyboard_v1` protocol is never grouped, and Sway tells
//! the focused window the modifiers of the keyboard whose key it delivers:
//! this keyboard's Shift and nothing else, whatever the person holds.
//!
//! The keyboard lives on a connection to the compositor that VOCO opens for
//! it (wayland_wire.rs), one for each process, made at the first paste and
//! dropped after an error. It takes the seat's own keymap, as `wl_keyboard`
//! sends it, so the focused window sees no other layout when its keys
//! arrive, and VOCO then gives that `wl_keyboard` back: Sway sends each one
//! the keymap again whenever the keyboard in use changes, which every paste
//! does, and VOCO reads its connection only when it pastes. The seat's
//! keymap is that of the keyboard used last, which may be another program's
//! with a keymap of a few keys, as wtype's is. So VOCO takes it only where
//! it has Shift and Insert at a keyboard's own key codes, and otherwise
//! makes no keyboard for that paste. The protocol leaves the modifiers to
//! its client, so each Shift key goes out with the modifiers that follow
//! from it.
//!
//! Only Sway is asked, which VOCO tells by `SWAYSOCK`: other compositors that
//! offer the protocol add every keyboard's modifiers together, as Hyprland
//! does, and there it would change nothing. A Sway that doesn't offer it, or
//! refuses it, is asked no more by this process, whose pastes go through
//! VOCO's uinput keyboard, as before.
//!
//! On Cinnamon VOCO asks only for the seat's keymap, to learn which key is
//! Shift there (`shift_key`), and its uinput keyboard types.

use std::io;
use std::os::fd::AsRawFd;
use std::os::unix::fs::FileExt;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Mutex, MutexGuard};
use std::time::Instant;

use evdev::KeyCode;

use crate::virtual_keyboard::{self, gesture, KEY_GAP};
use crate::wayland_wire::{invalid, Arg, Wire, FIRST_OBJECT};

/// `wl_keyboard`'s only keymap format, xkb's text.
const XKB_V1: u32 = 1;
/// Shift in an xkb keymap's modifier mask: the first of the eight real ones.
const SHIFT_MASK: u32 = 1;
/// The highest `wl_seat` version whose requests and events are used here.
const SEAT_VERSION: u32 = 7;
/// The first `wl_seat` version whose `wl_keyboard` can be given back.
const RELEASE_VERSION: u32 = 3;
/// `wl_seat`'s capability bit for a keyboard.
const KEYBOARD_CAPABILITY: u32 = 2;
/// A keymap's text is some tens of kilobytes; no more than this is read.
const KEYMAP_LIMIT: u32 = 4 << 20;
/// The xkb key codes of the two keys, evdev's and the 8 a keymap adds.
const SHIFT_KEYCODE: u32 = 42 + 8;
const RIGHT_SHIFT_KEYCODE: u32 = 54 + 8;
/// The keysyms of Shift_L and Insert, for a keymap that writes them as numbers.
const SHIFT_L_KEYSYM: u32 = 0xffe1;
const INSERT_KEYSYM: u32 = 0xff63;
const INSERT_KEYCODE: u32 = 110 + 8;
const MANAGER_INTERFACE: &str = "zwp_virtual_keyboard_manager_v1";

// The objects VOCO makes, in the order it makes them.
const SEAT: u32 = FIRST_OBJECT;
const SEAT_KEYBOARD: u32 = FIRST_OBJECT + 1;
const MANAGER: u32 = FIRST_OBJECT + 2;
const KEYBOARD: u32 = FIRST_OBJECT + 3;

/// Set once this compositor has no keyboard to give, for the rest of the process.
static UNSUPPORTED: AtomicBool = AtomicBool::new(false);

/// Why a paste typed nothing, or may have typed something.
#[derive(Debug, PartialEq, Eq)]
pub enum PasteError {
    /// VOCO has no keyboard in Sway yet: no key went out.
    NoMutation(String),
    /// A key may have gone out.
    Uncertain(String),
}

struct Keyboard {
    wire: Wire,
    made: Instant,
}

fn slot() -> MutexGuard<'static, Option<Keyboard>> {
    static SLOT: Mutex<Option<Keyboard>> = Mutex::new(None);
    SLOT.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// What the compositor had for VOCO when it asked for a keyboard.
#[derive(Debug, PartialEq, Eq)]
enum Offer {
    Made,
    /// The seat has no keyboard to take a keymap from, or the keymap it
    /// gives isn't a keyboard's own: another time it may.
    NotNow,
    /// The compositor doesn't offer the protocol.
    Never,
}

/// The number `name` stands for in the keymap's key codes, as in
/// `<INS> = 118;`.
fn keycode(keymap: &str, name: &str) -> Option<u32> {
    keymap.match_indices(name).find_map(|(at, _)| {
        let value = keymap[at + name.len()..].trim_start().strip_prefix('=')?;
        value.split(';').next()?.trim().parse().ok()
    })
}

/// Whether the keymap gives the key `name` the symbol `symbol`, as in
/// `key <INS> { [ Insert ] };`, in one layout or in each of several. A
/// keymap may name the symbol by its number, `[ 0xff63 ]`, as the
/// xkbcommon of Debian 13's Sway writes it.
fn key_has_symbol(keymap: &str, name: &str, symbol: &str, keysym: u32) -> bool {
    keymap.match_indices(name).any(|(at, _)| {
        let (before, after) = (&keymap[..at], &keymap[at + name.len()..]);
        before.trim_end().ends_with("key")
            && after.trim_start().starts_with('{')
            && after.split("};").next().is_some_and(|block| {
                block
                    .split(|letter: char| !(letter.is_alphanumeric() || letter == '_'))
                    .any(|word| {
                        word == symbol
                            || word
                                .strip_prefix("0x")
                                .or_else(|| word.strip_prefix("0X"))
                                .and_then(|hex| u32::from_str_radix(hex, 16).ok())
                                == Some(keysym)
                    })
            })
    })
}

/// Whether a keymap has Shift and Insert where VOCO's keys are, as every
/// keyboard's own keymap does.
fn has_paste_keys(keymap: &str) -> bool {
    keycode(keymap, "<LFSH>") == Some(SHIFT_KEYCODE)
        && keycode(keymap, "<INS>") == Some(INSERT_KEYCODE)
        && key_has_symbol(keymap, "<LFSH>", "Shift_L", SHIFT_L_KEYSYM)
        && key_has_symbol(keymap, "<INS>", "Insert", INSERT_KEYSYM)
}

/// The keymap of the compositor's first seat, once its globals are listed: the
/// file it came in, its size and its text. `None` where the seat has no
/// keyboard, or gives no keymap VOCO reads.
fn seat_keymap(
    wire: &mut Wire,
    seat: u32,
    seat_version: u32,
) -> io::Result<Option<(std::fs::File, u32, String)>> {
    wire.bind(seat, "wl_seat", seat_version, SEAT)?;
    // wl_seat.capabilities, the last of them
    let capabilities = wire
        .settle()?
        .iter()
        .rev()
        .find(|event| (event.object, event.opcode) == (SEAT, 0))
        .and_then(|event| event.uint(0))
        .unwrap_or(0);
    // Asking a seat that never had a keyboard for one is an error.
    if capabilities & KEYBOARD_CAPABILITY == 0 {
        return Ok(None);
    }
    // wl_seat.get_keyboard
    wire.send(SEAT, 1, &[Arg::Uint(SEAT_KEYBOARD)])?;
    let mut keymap = None;
    for event in wire.settle()? {
        // wl_keyboard.keymap: each comes with its file.
        if (event.object, event.opcode) == (SEAT_KEYBOARD, 0) {
            let file = wire
                .take_file()
                .ok_or_else(|| invalid("a keymap without its file"))?;
            if event.uint(0) == Some(XKB_V1) {
                keymap = event.uint(1).map(|size| (std::fs::File::from(file), size));
            }
        }
    }
    let Some((keymap, size)) = keymap.filter(|(_, size)| *size <= KEYMAP_LIMIT) else {
        return Ok(None);
    };
    let mut text = vec![0; size as usize];
    keymap.read_exact_at(&mut text, 0)?;
    let text = String::from_utf8_lossy(&text).into_owned();
    Ok(Some((keymap, size, text)))
}

/// Whether the key `name` is a Shift key in every layout of the keymap: a
/// layout's first symbol is what the key does when pressed alone, as in
/// `key <LFSH> { [ Shift_L ] };` or
/// `key <LFSH> { symbols[1]= [ Shift_L, ISO_Next_Group ] };`. `None` where
/// the keymap doesn't say.
fn is_shift(keymap: &str, name: &str) -> Option<bool> {
    let block = keymap.match_indices(name).find_map(|(at, _)| {
        let after = keymap[at + name.len()..].trim_start();
        (keymap[..at].trim_end().ends_with("key") && after.starts_with('{'))
            .then(|| after.split("};").next())
            .flatten()
    })?;
    let layouts: Vec<&str> = if block.contains("symbols[") {
        block
            .split("symbols[")
            .skip(1)
            .filter_map(|layout| layout.split_once('=').map(|(_, symbols)| symbols))
            .collect()
    } else {
        vec![&block[1..]]
    };
    let mut every = None;
    for layout in layouts {
        let symbols = layout.trim_start().strip_prefix('[')?;
        let first = symbols.split([',', ']']).next()?.trim();
        let shift = matches!(first, "Shift_L" | "Shift_R" | "0xffe1" | "0xffe2");
        every = Some(every.unwrap_or(true) && shift);
    }
    every
}

/// The Shift key a keymap calls for: the right one only where the left one is
/// something else and the right one is Shift, as with the desktop's option to
/// switch layouts with the left Shift. Anything the keymap leaves unsaid keeps
/// the left one.
fn shift_key_in(keymap: &str) -> KeyCode {
    let at = |name, code| keycode(keymap, name) == Some(code);
    if at("<LFSH>", SHIFT_KEYCODE)
        && at("<RTSH>", RIGHT_SHIFT_KEYCODE)
        && is_shift(keymap, "<LFSH>") == Some(false)
        && is_shift(keymap, "<RTSH>") == Some(true)
    {
        KeyCode::KEY_RIGHTSHIFT
    } else {
        KeyCode::KEY_LEFTSHIFT
    }
}

fn read_shift_key(wire: &mut Wire) -> io::Result<KeyCode> {
    wire.list_globals()?;
    let Some((seat, version)) = wire.global("wl_seat") else {
        return Ok(KeyCode::KEY_LEFTSHIFT);
    };
    let keymap = seat_keymap(wire, seat, version.min(SEAT_VERSION))?;
    Ok(keymap.map_or(KeyCode::KEY_LEFTSHIFT, |(_, _, text)| shift_key_in(&text)))
}

/// The key that is Shift in this session's layouts now, asked of the
/// compositor on a connection of its own. The left one where it can't say.
pub fn shift_key() -> KeyCode {
    Wire::connect()
        .and_then(|mut wire| read_shift_key(&mut wire))
        .unwrap_or_else(|error| {
            log::warn!("The compositor gave VOCO no keymap: {error}");
            KeyCode::KEY_LEFTSHIFT
        })
}

/// Makes VOCO's keyboard on the compositor's first seat, with that seat's
/// keymap.
fn make_keyboard(wire: &mut Wire) -> io::Result<Offer> {
    wire.list_globals()?;
    let (Some((seat, seat_version)), Some((manager, _))) =
        (wire.global("wl_seat"), wire.global(MANAGER_INTERFACE))
    else {
        return Ok(Offer::Never);
    };
    let seat_version = seat_version.min(SEAT_VERSION);
    let Some((keymap, size, _)) =
        seat_keymap(wire, seat, seat_version)?.filter(|(_, _, text)| has_paste_keys(text))
    else {
        return Ok(Offer::NotNow);
    };
    if seat_version >= RELEASE_VERSION {
        // wl_keyboard.release
        wire.send(SEAT_KEYBOARD, 0, &[])?;
    }
    wire.bind(manager, MANAGER_INTERFACE, 1, MANAGER)?;
    // zwp_virtual_keyboard_manager_v1.create_virtual_keyboard, then
    // zwp_virtual_keyboard_v1.keymap
    wire.send(MANAGER, 0, &[Arg::Uint(SEAT), Arg::Uint(KEYBOARD)])?;
    wire.send_with_file(
        KEYBOARD,
        0,
        &[Arg::Uint(XKB_V1), Arg::Uint(size)],
        keymap.as_raw_fd(),
    )?;
    wire.settle()?;
    // A keymap sent again before the release arrived is not kept.
    wire.drop_files();
    Ok(Offer::Made)
}

/// One key of the gesture: zwp_virtual_keyboard_v1.key, and after a Shift key
/// the modifiers that follow from it, which the protocol leaves to its
/// client.
fn key(wire: &mut Wire, key: KeyCode, value: i32, time: u32) -> io::Result<()> {
    wire.send(
        KEYBOARD,
        1,
        &[
            Arg::Uint(time),
            Arg::Uint(u32::from(key.code())),
            Arg::Uint(value as u32),
        ],
    )?;
    if key == KeyCode::KEY_LEFTSHIFT {
        let depressed = if value == 1 { SHIFT_MASK } else { 0 };
        // zwp_virtual_keyboard_v1.modifiers: depressed, latched, locked, group
        wire.send(
            KEYBOARD,
            2,
            &[
                Arg::Uint(depressed),
                Arg::Uint(0),
                Arg::Uint(0),
                Arg::Uint(0),
            ],
        )?;
    }
    Ok(())
}

/// Makes the keyboard if this process has none. A compositor without the
/// protocol, or one that refuses VOCO the keyboard, is asked no more.
fn ensure(keyboard: &mut Option<Keyboard>) -> io::Result<bool> {
    if keyboard.is_some() {
        return Ok(true);
    }
    let made = Wire::connect().and_then(|mut wire| Ok((make_keyboard(&mut wire)?, wire)));
    match made {
        Ok((Offer::Made, wire)) => {
            *keyboard = Some(Keyboard {
                wire,
                made: Instant::now(),
            });
            Ok(true)
        }
        Ok((Offer::NotNow, _)) => Ok(false),
        Ok((Offer::Never, _)) => {
            UNSUPPORTED.store(true, Ordering::Relaxed);
            Ok(false)
        }
        Err(error) => {
            if error.kind() == io::ErrorKind::PermissionDenied {
                UNSUPPORTED.store(true, Ordering::Relaxed);
            }
            Err(error)
        }
    }
}

/// Whether this route types this process's pastes: VOCO runs in Sway, and
/// Sway gave it a keyboard, which this asks for the first time it is called.
pub fn available() -> bool {
    if UNSUPPORTED.load(Ordering::Relaxed) || std::env::var_os("SWAYSOCK").is_none() {
        return false;
    }
    match ensure(&mut slot()) {
        Ok(made) => made,
        Err(error) => {
            log::warn!("Sway gave VOCO no keyboard: {error}");
            false
        }
    }
}

/// Send one paste gesture. Returns when the Insert press went out.
pub fn paste() -> Result<Instant, PasteError> {
    let mut keyboard = slot();
    match ensure(&mut keyboard) {
        Ok(true) => {}
        Ok(false) => {
            return Err(PasteError::NoMutation(
                "Sway has no keyboard for VOCO now, so it sent no paste keys.".into(),
            ))
        }
        Err(error) => {
            return Err(PasteError::NoMutation(format!(
                "VOCO's keyboard in Sway is unavailable: {error}."
            )))
        }
    }
    let Some(Keyboard { wire, made }) = keyboard.as_mut() else {
        return Err(PasteError::Uncertain(
            "VOCO's keyboard in Sway is gone.".into(),
        ));
    };
    let made = *made;
    let result = gesture(
        KeyCode::KEY_LEFTSHIFT,
        |code, value| {
            key(wire, code, value, made.elapsed().as_millis() as u32)
                .map_err(|error| error.to_string())
        },
        // This keyboard has only its own modifiers: none to read, so the
        // gesture holds nothing back.
        || None,
        |_| std::thread::sleep(KEY_GAP),
    )
    .map_err(|failure| match failure {
        virtual_keyboard::PasteError::HeldBack(message) => PasteError::NoMutation(message),
        virtual_keyboard::PasteError::Uncertain(message) => PasteError::Uncertain(message),
    })
    // A key the compositor refused shows as an error of the connection.
    .and_then(|inserted| match wire.settle() {
        Ok(_) => {
            wire.drop_files();
            Ok(inserted)
        }
        Err(error) => Err(PasteError::Uncertain(format!(
            "Sway didn't confirm the paste keys: {error}. Automatic typing stopped."
        ))),
    });
    if matches!(result, Err(PasteError::Uncertain(_))) {
        // The next paste makes another keyboard.
        *keyboard = None;
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::wayland_wire::stand_in::{self, Served};
    use std::io::Write;

    /// What a stand-in compositor saw of VOCO's keyboards.
    #[derive(Debug, PartialEq, Eq)]
    enum Seen {
        /// The seat's `wl_keyboard` was given back.
        Released,
        Keymap {
            format: u32,
            size: u32,
            text: String,
        },
        Key {
            key: u32,
            state: u32,
        },
        Modifiers(u32, u32, u32, u32),
    }

    /// A stand-in compositor's kind.
    #[derive(Clone, Copy)]
    struct Stand {
        keymap: &'static str,
        /// Whether it offers the virtual keyboard protocol.
        protocol: bool,
        /// Whether it answers the keyboard's creation with an error.
        refuses: bool,
        /// Whether its seat has a keyboard.
        keyboard: bool,
    }

    /// A keyboard's keymap as xkbcommon writes it, cut to the two keys, with
    /// Insert in two layouts.
    const KEYMAP: &str = "xkb_keymap {\nxkb_keycodes \"(unnamed)\" {\n\tminimum = 8;\n\t<LFSH>               = 50;\n\t<INS>                = 118;\n};\nxkb_symbols \"(unnamed)\" {\n\tkey <LFSH>               {\t[         Shift_L ] };\n\tkey <INS>                {\n\t\tsymbols[1]= [          Insert ],\n\t\tsymbols[2]= [          Insert ]\n\t};\n\tmodifier_map Shift { <LFSH>, <RTSH> };\n};\n};\n";

    const SWAY: Stand = Stand {
        keymap: KEYMAP,
        protocol: true,
        refuses: false,
        keyboard: true,
    };

    fn tempfile() -> std::fs::File {
        static NEXT: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
        let path = std::env::temp_dir().join(format!(
            "voco-keymap-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        let file = std::fs::OpenOptions::new()
            .read(true)
            .write(true)
            .create_new(true)
            .open(&path)
            .unwrap();
        std::fs::remove_file(path).unwrap();
        file
    }

    /// Serves the seat with its capabilities and its keyboard's keymap, and
    /// notes what VOCO's keyboards are sent.
    fn serve(stand: Stand, mut served: Served) -> Vec<Seen> {
        let mut seen = Vec::new();
        while let Some(request) = served.next_request() {
            let uint = |word| request.uint(word).unwrap();
            if let Some((name, interface, version, id)) = Served::bound(&request) {
                match interface.as_str() {
                    "wl_seat" => {
                        assert_eq!((name, version, id), (11, SEAT_VERSION, SEAT));
                        let has = if stand.keyboard {
                            1 | KEYBOARD_CAPABILITY
                        } else {
                            1
                        };
                        served.event(SEAT, 0, &[Arg::Uint(has)]);
                    }
                    other => {
                        assert_eq!(other, MANAGER_INTERFACE);
                        assert_eq!((name, version, id), (12, 1, MANAGER));
                    }
                }
                continue;
            }
            match (request.object, request.opcode) {
                (SEAT, 1) => {
                    assert!(
                        stand.keyboard,
                        "a seat without a keyboard was asked for one"
                    );
                    assert_eq!(uint(0), SEAT_KEYBOARD);
                    let mut file = tempfile();
                    file.write_all(stand.keymap.as_bytes()).unwrap();
                    let size = stand.keymap.len() as u32;
                    served
                        .wire
                        .send_with_file(
                            SEAT_KEYBOARD,
                            0,
                            &[Arg::Uint(XKB_V1), Arg::Uint(size)],
                            file.as_raw_fd(),
                        )
                        .unwrap();
                }
                (SEAT_KEYBOARD, 0) => seen.push(Seen::Released),
                (MANAGER, 0) => {
                    assert_eq!((uint(0), uint(1)), (SEAT, KEYBOARD));
                    if stand.refuses {
                        served.refuse(MANAGER, "not for you");
                        return seen;
                    }
                }
                (KEYBOARD, 0) => {
                    let file = std::fs::File::from(served.wire.take_file().unwrap());
                    let mut text = vec![0; uint(1) as usize];
                    file.read_exact_at(&mut text, 0).unwrap();
                    seen.push(Seen::Keymap {
                        format: uint(0),
                        size: uint(1),
                        text: String::from_utf8(text).unwrap(),
                    });
                }
                (KEYBOARD, 1) => seen.push(Seen::Key {
                    key: uint(1),
                    state: uint(2),
                }),
                (KEYBOARD, 2) => seen.push(Seen::Modifiers(uint(0), uint(1), uint(2), uint(3))),
                other => panic!("an unexpected request: {other:?}"),
            }
        }
        seen
    }

    fn compositor(stand: Stand) -> (Wire, std::thread::JoinHandle<Vec<Seen>>) {
        let mut globals = vec![(11, "wl_seat", 9)];
        if stand.protocol {
            globals.push((12, MANAGER_INTERFACE, 1));
        }
        stand_in::compositor(globals, move |served| serve(stand, served))
    }

    #[test]
    fn the_keyboard_takes_the_seats_keymap_and_a_paste_is_shift_insert_and_nothing_else() {
        let (mut wire, served) = compositor(SWAY);
        assert_eq!(make_keyboard(&mut wire).unwrap(), Offer::Made);
        let inserted = gesture(
            KeyCode::KEY_LEFTSHIFT,
            |code, value| key(&mut wire, code, value, 1).map_err(|error| error.to_string()),
            || None,
            |_| {},
        );
        assert!(inserted.is_ok());
        wire.settle().unwrap();
        drop(wire);
        let (shift, insert) = (
            u32::from(KeyCode::KEY_LEFTSHIFT.code()),
            u32::from(KeyCode::KEY_INSERT.code()),
        );
        assert_eq!((shift, insert), (42, 110));
        assert_eq!(
            served.join().unwrap(),
            [
                Seen::Released,
                Seen::Keymap {
                    format: XKB_V1,
                    size: KEYMAP.len() as u32,
                    text: KEYMAP.into()
                },
                Seen::Key {
                    key: shift,
                    state: 1
                },
                Seen::Modifiers(SHIFT_MASK, 0, 0, 0),
                Seen::Key {
                    key: insert,
                    state: 1
                },
                Seen::Key {
                    key: insert,
                    state: 0
                },
                Seen::Key {
                    key: shift,
                    state: 0
                },
                Seen::Modifiers(0, 0, 0, 0),
            ]
        );
    }

    /// Against the compositor `WAYLAND_DISPLAY` names, run by hand where one
    /// offers the protocol (scripts/test-sway-keyboard.sh): another keyboard
    /// with the keymap in the file `VOCO_TEST_KEYMAP` holds Super while
    /// VOCO's sends its gesture three times. A client with the keyboard
    /// focus must then see Shift+Insert under Shift alone.
    #[test]
    #[ignore = "needs a running compositor with the virtual keyboard protocol"]
    fn a_real_compositor_gives_the_keyboard_and_takes_the_gesture() {
        const LEFT_META: u32 = 125;
        const MOD4_MASK: u32 = 0x40;
        // The other keyboard's objects: a compositor takes new ids only in order.
        const ITS_SEAT: u32 = FIRST_OBJECT;
        const ITS_MANAGER: u32 = FIRST_OBJECT + 1;
        const ITS_KEYBOARD: u32 = FIRST_OBJECT + 2;
        let path = std::env::var_os("VOCO_TEST_KEYMAP").expect("VOCO_TEST_KEYMAP");
        let keymap = std::fs::File::open(path).unwrap();
        let size = keymap.metadata().unwrap().len() as u32;
        let mut other = Wire::connect().unwrap();
        other.list_globals().unwrap();
        let (seat, seat_version) = other.global("wl_seat").unwrap();
        let (manager, _) = other.global(MANAGER_INTERFACE).unwrap();
        let seat_version = seat_version.min(SEAT_VERSION);
        other.bind(seat, "wl_seat", seat_version, ITS_SEAT).unwrap();
        other
            .bind(manager, MANAGER_INTERFACE, 1, ITS_MANAGER)
            .unwrap();
        let made = [Arg::Uint(ITS_SEAT), Arg::Uint(ITS_KEYBOARD)];
        other.send(ITS_MANAGER, 0, &made).unwrap();
        let format = [Arg::Uint(XKB_V1), Arg::Uint(size)];
        other
            .send_with_file(ITS_KEYBOARD, 0, &format, keymap.as_raw_fd())
            .unwrap();
        let held = [Arg::Uint(1), Arg::Uint(LEFT_META), Arg::Uint(1)];
        other.send(ITS_KEYBOARD, 1, &held).unwrap();
        let modifiers = [MOD4_MASK, 0, 0, 0].map(Arg::Uint);
        other.send(ITS_KEYBOARD, 2, &modifiers).unwrap();
        other.settle().unwrap();

        let mut wire = Wire::connect().unwrap();
        assert_eq!(make_keyboard(&mut wire).unwrap(), Offer::Made);
        for _ in 0..3 {
            gesture(
                KeyCode::KEY_LEFTSHIFT,
                |code, value| key(&mut wire, code, value, 1).map_err(|error| error.to_string()),
                || None,
                |_| std::thread::sleep(KEY_GAP),
            )
            .unwrap();
            assert!(wire.settle().unwrap().is_empty());
            std::thread::sleep(std::time::Duration::from_millis(100));
        }
    }

    #[test]
    fn a_compositor_without_the_protocol_never_gives_a_keyboard() {
        let (mut wire, served) = compositor(Stand {
            protocol: false,
            ..SWAY
        });
        assert_eq!(make_keyboard(&mut wire).unwrap(), Offer::Never);
        drop(wire);
        assert_eq!(served.join().unwrap(), []);
    }

    #[test]
    fn a_seat_without_a_keyboard_is_not_asked_for_one_and_gives_none_yet() {
        let (mut wire, served) = compositor(Stand {
            keyboard: false,
            ..SWAY
        });
        assert_eq!(make_keyboard(&mut wire).unwrap(), Offer::NotNow);
        drop(wire);
        assert_eq!(served.join().unwrap(), []);
    }

    #[test]
    fn a_keymap_that_is_not_a_keyboards_own_is_not_taken() {
        // wtype's keymap names its own few keys, and Insert isn't at 118.
        let wtypes = "xkb_keymap {\nxkb_keycodes \"(unnamed)\" {\n\tminimum = 8;\n\t<K1> = 9;\n};\nxkb_symbols \"(unnamed)\" {\n\tkey <K1> {[Insert]};\n};\n};\n";
        let (mut wire, served) = compositor(Stand {
            keymap: wtypes,
            ..SWAY
        });
        assert_eq!(make_keyboard(&mut wire).unwrap(), Offer::NotNow);
        drop(wire);
        assert_eq!(served.join().unwrap(), []);
    }

    #[test]
    fn a_keyboards_own_keymap_has_shift_and_insert_at_their_key_codes() {
        assert!(has_paste_keys(KEYMAP));
        assert_eq!(keycode(KEYMAP, "<INS>"), Some(118));
        assert_eq!(keycode(KEYMAP, "<LFSH>"), Some(50));
        assert_eq!(keycode(KEYMAP, "<RTSH>"), None);
        // Insert moved to another code, or another symbol on its key.
        assert!(!has_paste_keys(&KEYMAP.replace("= 118;", "= 119;")));
        assert!(!has_paste_keys(&KEYMAP.replace("Insert", "KP_Insert")));
        assert!(!has_paste_keys(&KEYMAP.replace("Shift_L", "Control_L")));
        // One layout on one line, as most keymaps have it.
        let one_layout = KEYMAP.replace(
            "{\n\t\tsymbols[1]= [          Insert ],\n\t\tsymbols[2]= [          Insert ]\n\t};",
            "{\t[          Insert ] };",
        );
        assert_ne!(one_layout, KEYMAP);
        assert!(has_paste_keys(&one_layout));
        assert!(!has_paste_keys(""));
        // The same keys with their symbols as numbers, as Debian 13's Sway
        // writes them.
        let numbers = "xkb_keymap {\nxkb_keycodes \"evdev_aliases(qwerty)\" {\n\tminimum = 8;\n\t<LFSH> = 50;\n\t<INS> = 118;\n};\nxkb_symbols \"pc+us\" {\n\tkey <LFSH> {\t[ 0xffe1 ] };\n\tkey <INS> {\t[ 0xff63 ] };\n};\n};\n";
        assert!(has_paste_keys(numbers));
        assert!(!has_paste_keys(&numbers.replace("0xff63", "0xff64")));
        assert!(!has_paste_keys(&numbers.replace("0xffe1", "0xffe3")));
    }

    /// A keymap with the two Shift keys as given, each the text between the
    /// key's braces.
    fn shifts(left: &str, right: &str) -> String {
        format!("xkb_keymap {{\nxkb_keycodes \"(unnamed)\" {{\n\t<LFSH>               = 50;\n\t<RTSH>               = 62;\n}};\nxkb_symbols \"(unnamed)\" {{\n\tkey <LFSH>               {{{left}}};\n\tkey <RTSH>               {{{right}}};\n\tmodifier_map Shift {{ <LFSH>, <RTSH> }};\n}};\n}};\n")
    }

    #[test]
    fn the_right_shift_is_used_only_where_the_left_one_is_not_shift() {
        const LEFT: KeyCode = KeyCode::KEY_LEFTSHIFT;
        const RIGHT: KeyCode = KeyCode::KEY_RIGHTSHIFT;
        let (left, right) = ("\t[         Shift_L ] ", "\t[         Shift_R ] ");
        // The desktop's "Left Shift" option to switch layouts, and a key
        // remapped to a letter: a plain Insert, after a "t" in the second.
        let switches = "\t[  ISO_Next_Group ] ";
        let letter =
            "\n\t\ttype= \"ALPHABETIC\",\n\t\tsymbols[1]= [               t,               T ]\n\t";
        // The options that switch with both Shifts, or Ctrl and Shift, or
        // lock with both: pressed alone, each is still Shift.
        let chord = "\n\t\ttype= \"PC_CONTROL_LEVEL2\",\n\t\tsymbols[1]= [         Shift_L,  ISO_Next_Group ],\n\t\tsymbols[2]= [         Shift_L,  ISO_Next_Group ]\n\t";
        let second_layout =
            "\n\t\tsymbols[1]= [         Shift_L ],\n\t\tsymbols[2]= [               t ]\n\t";
        for (keymap, key) in [
            (shifts(left, right), LEFT),
            (shifts("\t[ 0xffe1 ] ", "\t[ 0xffe2 ] "), LEFT),
            (shifts(chord, right), LEFT),
            (shifts(left, switches), LEFT),
            (shifts(switches, right), RIGHT),
            (shifts(letter, right), RIGHT),
            (shifts("\t[ 0x74 ] ", "\t[ 0xffe2 ] "), RIGHT),
            (shifts(second_layout, right), RIGHT),
            // No better key, or a keymap that doesn't say: as ever.
            (shifts(switches, switches), LEFT),
            (shifts("repeat= No", right), LEFT),
            (KEYMAP.into(), LEFT),
            (KEYMAP.replace("Shift_L", "t"), LEFT),
            (shifts(switches, right).replace("= 62;", "= 63;"), LEFT),
            (String::new(), LEFT),
        ] {
            assert_eq!(shift_key_in(&keymap), key, "{keymap}");
        }
    }

    #[test]
    fn the_shift_key_comes_from_the_seats_keymap_and_types_nothing() {
        const SWITCHES: &str = "xkb_keymap {\nxkb_keycodes \"(unnamed)\" {\n\t<LFSH> = 50;\n\t<RTSH> = 62;\n};\nxkb_symbols \"(unnamed)\" {\n\tkey <LFSH> {[ ISO_Next_Group ]};\n\tkey <RTSH> {[ Shift_R ]};\n};\n};\n";
        for (keymap, keyboard, key) in [
            (SWITCHES, true, KeyCode::KEY_RIGHTSHIFT),
            (KEYMAP, true, KeyCode::KEY_LEFTSHIFT),
            (SWITCHES, false, KeyCode::KEY_LEFTSHIFT),
        ] {
            // Cinnamon offers no virtual keyboard protocol.
            let (mut wire, served) = compositor(Stand {
                keymap,
                keyboard,
                protocol: false,
                ..SWAY
            });
            assert_eq!(read_shift_key(&mut wire).unwrap(), key);
            drop(wire);
            let seen = served.join().unwrap();
            assert!(!seen.iter().any(|seen| matches!(
                seen,
                Seen::Key { .. } | Seen::Modifiers(..) | Seen::Keymap { .. }
            )));
        }
    }

    #[test]
    fn a_compositor_that_refuses_the_keyboard_ends_the_connection_with_its_reason() {
        let (mut wire, served) = compositor(Stand {
            refuses: true,
            ..SWAY
        });
        let refused = make_keyboard(&mut wire).unwrap_err();
        assert_eq!(refused.kind(), io::ErrorKind::PermissionDenied);
        assert!(refused.to_string().contains("not for you"), "{refused}");
        drop(wire);
        assert_eq!(served.join().unwrap(), [Seen::Released]);
    }
}
