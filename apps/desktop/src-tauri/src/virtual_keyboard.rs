//! Wayland paste keys through VOCO's own uinput keyboard.
//!
//! One keyboard is created per process and kept open. The compositor sees a new
//! uinput device only after udev and libinput add it, so a device created for
//! each paste could lose its first keys. When VOCO exits the kernel removes the
//! device and releases any key it still held.
//!
//! The package's udev rule gives the user of the active local session write
//! access to `/dev/uinput`; nothing else is needed: no daemon, socket or group.
//! A uinput device types into whichever session is active on the seat, so keys
//! are sent only while this user's graphical session is the active one.

use std::sync::{Mutex, MutexGuard};
use std::time::{Duration, Instant};

use evdev::uinput::VirtualDevice;
use evdev::{AttributeSet, BusType, EventType, InputEvent, InputId, KeyCode};

pub const DEVICE_NAME: &str = "VOCO virtual keyboard";
/// Each event gets its own report this far apart, so every toolkit sees the
/// chord in order while a paste still takes under 100 ms.
pub(crate) const KEY_GAP: Duration = Duration::from_millis(12);
/// After creation, give the compositor time to add the device before its first
/// keys. A keyboard warmed at startup is long past this when dictation begins.
const ADD_SETTLE: Duration = Duration::from_millis(500);

pub const ACCESS_HELP: &str = "VOCO can't open /dev/uinput, so it can't send the paste keys. Sign out and back in once after installing VOCO; if that doesn't help, see Platform support: Access to /dev/uinput.";

struct Keyboard {
    device: VirtualDevice,
    created: Instant,
}

static KEYBOARD: Mutex<Option<Keyboard>> = Mutex::new(None);

fn slot() -> MutexGuard<'static, Option<Keyboard>> {
    // A panic while emitting cannot leave the device half-built: it is created
    // whole or not at all, so the guarded value stays usable.
    KEYBOARD
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

fn create() -> std::io::Result<VirtualDevice> {
    let mut keys = AttributeSet::<KeyCode>::new();
    // The paste's Shift and Insert, and what a fix by keys asks with
    // (chord_keys.rs): the kernel drops any key a device didn't declare, so
    // this keyboard can't press Enter, Space or anything else that acts.
    for key in crate::chord_keys::KEYS {
        keys.insert(key);
    }
    VirtualDevice::builder()?
        .name(DEVICE_NAME)
        .input_id(InputId::new(BusType::BUS_VIRTUAL, 0x564f, 0x434f, 1))
        .with_keys(&keys)?
        .build()
}

/// Create the keyboard now, if it doesn't exist yet. Sends no keys.
pub fn ensure() -> Result<(), String> {
    let mut keyboard = slot();
    if keyboard.is_none() {
        let device = create().map_err(|error| {
            log::warn!("Virtual keyboard unavailable: {error}");
            ACCESS_HELP.to_string()
        })?;
        *keyboard = Some(Keyboard {
            device,
            created: Instant::now(),
        });
    }
    Ok(())
}

/// Refuse keys when logind identifies an unsafe or inactive originating login.
pub fn require_active_session() -> Result<(), String> {
    crate::desktop_session::require_active()
}

/// Whether this login may create input devices, without creating one. For
/// processes that only check setup, such as `voco --check-desktop-input`.
pub fn check_access() -> Result<(), String> {
    std::fs::OpenOptions::new()
        .read(true)
        .write(true)
        .open("/dev/uinput")
        .map(|_| ())
        .map_err(|_| ACCESS_HELP.to_string())
}

/// The ordered key steps of one paste: Shift+Insert. Every space travels
/// inside the pasted text, never as a key.
const PASTE_STEPS: [(KeyCode, i32); 4] = [
    (KeyCode::KEY_LEFTSHIFT, 1),
    (KeyCode::KEY_INSERT, 1),
    (KeyCode::KEY_INSERT, 0),
    (KeyCode::KEY_LEFTSHIFT, 0),
];

/// Why a paste gesture typed nothing, or may have typed something.
#[derive(Debug, PartialEq, Eq)]
pub enum PasteError {
    /// No Insert was sent: a modifier went down under VOCO's Shift, which
    /// came back up alone. The text goes again once the modifier is up.
    HeldBack(String),
    /// A key may have gone out, or the keyboard can't be used.
    Uncertain(String),
}

const WENT_DOWN: &str = "A modifier key went down as VOCO typed, so it sent no paste keys.";

/// The gesture's keys through `emit`, with `gap` between them. `modifier_held`
/// is read once more where it decides, just before Insert: a modifier that
/// went down since the caller's wait, as the shortcut's does when it is
/// pressed to stop just as words go out, would make Shift+Insert another
/// chord, which types nothing while VOCO counts the words as typed. Unknown
/// state doesn't hold a paste back. The X11 keyboard sends the same gesture
/// through its own `emit` (x11_keyboard.rs).
pub(crate) fn gesture(
    mut emit: impl FnMut(KeyCode, i32) -> Result<(), String>,
    modifier_held: impl Fn() -> Option<bool>,
    gap: impl Fn(),
) -> Result<Instant, PasteError> {
    let mut inserted = None;
    for (index, (key, value)) in PASTE_STEPS.into_iter().enumerate() {
        if index > 0 {
            gap();
        }
        let insert = (key, value) == (KeyCode::KEY_INSERT, 1);
        if insert && modifier_held() == Some(true) {
            return Err(match emit(KeyCode::KEY_LEFTSHIFT, 0) {
                Ok(()) => PasteError::HeldBack(WENT_DOWN.into()),
                Err(error) => PasteError::Uncertain(format!(
                    "VOCO's Shift may still be down: {error}. Automatic typing stopped."
                )),
            });
        }
        if let Err(error) = emit(key, value) {
            // Never leave Shift held for the focused app.
            let _ = emit(KeyCode::KEY_LEFTSHIFT, 0);
            return Err(PasteError::Uncertain(format!(
                "The virtual keyboard stopped accepting keys: {error}."
            )));
        }
        if insert {
            inserted = Some(Instant::now());
        }
    }
    inserted.ok_or_else(|| PasteError::Uncertain("The paste keys never pressed Insert.".into()))
}

/// Send one paste gesture. The caller has already copied the text and waited
/// for the shortcut's modifiers to be released; `modifier_held` says whether
/// a physical one is down now. Returns when the Insert press went out: the
/// app reads the selection only after it, not during the wait for a young
/// device or the gap after Shift.
pub fn paste(modifier_held: impl Fn() -> Option<bool>) -> Result<Instant, PasteError> {
    let mut keyboard = slot();
    if keyboard.is_none() {
        drop(keyboard);
        ensure().map_err(PasteError::Uncertain)?;
        keyboard = slot();
    }
    let Some(Keyboard { device, created }) = keyboard.as_mut() else {
        return Err(PasteError::Uncertain(ACCESS_HELP.into()));
    };
    let young = ADD_SETTLE.saturating_sub(created.elapsed());
    if !young.is_zero() {
        std::thread::sleep(young);
    }
    // Checked again after the copy and the modifier wait: the session may
    // have switched since the caller's check.
    require_active_session().map_err(PasteError::Uncertain)?;
    let result = gesture(
        |key, value| {
            device
                .emit(&[InputEvent::new(EventType::KEY.0, key.0, value)])
                .map_err(|error| error.to_string())
        },
        modifier_held,
        || std::thread::sleep(KEY_GAP),
    );
    if matches!(result, Err(PasteError::Uncertain(_))) {
        // The next paste recreates the device.
        *keyboard = None;
    }
    result
}

/// How long a compositor may take to read a burst of so many keys down and up.
/// The kernel keeps 64 events for it, two for each, and drops them all when more
/// come. A millisecond lost up to 49 of 60 presses in a slow Plasma, and the fix
/// then ended with half the text still selected.
fn read_by_then(presses: usize) -> Duration {
    Duration::from_millis(16) * presses.div_ceil(16) as u32
}

/// Sends the chords of a fix by keys. True when all went out.
pub(crate) fn chords(
    chords: &[crate::fix_keys::Chord],
    other_held: impl Fn(&[KeyCode]) -> Option<bool>,
) -> bool {
    if ensure().is_err() || require_active_session().is_err() {
        return false;
    }
    let mut keyboard = slot();
    let Some(Keyboard { device, created }) = keyboard.as_mut() else {
        return false;
    };
    std::thread::sleep(ADD_SETTLE.saturating_sub(created.elapsed()));
    let sent = std::cell::Cell::new(0);
    let mut failed = false;
    let all = crate::chord_keys::send(
        chords,
        |burst| {
            sent.set(burst.len());
            // One write for all of it, with an end of its own for each key: the
            // kernel takes it whole, and a compositor reads one keyboard to its
            // end before it turns to the next.
            let events: Vec<InputEvent> = burst
                .iter()
                .flat_map(|(key, value)| {
                    [
                        InputEvent::new(EventType::KEY.0, key.0, *value),
                        InputEvent::new(EventType::SYNCHRONIZATION.0, 0, 0),
                    ]
                })
                .collect();
            let result = device.emit(&events);
            failed = result.is_err();
            result.map_err(|error| error.to_string())
        },
        other_held,
        || std::thread::sleep(read_by_then(sent.get())),
    );
    if failed {
        // Part of a burst may have gone out: the kernel lets go of what is down
        // on a keyboard that goes, and the next one is new.
        *keyboard = None;
    }
    all
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_burst_fits_in_what_the_kernel_keeps_and_long_ones_wait_longer() {
        // Each key down or up comes with the event that ends it.
        const { assert!(crate::chord_keys::BURST * 2 <= 64) };
        assert_eq!(read_by_then(1), Duration::from_millis(16));
        assert_eq!(read_by_then(16), Duration::from_millis(16));
        assert_eq!(read_by_then(30), Duration::from_millis(32));
    }

    #[test]
    fn paste_is_shift_insert_and_nothing_else() {
        assert_eq!(
            PASTE_STEPS,
            [
                (KeyCode::KEY_LEFTSHIFT, 1),
                (KeyCode::KEY_INSERT, 1),
                (KeyCode::KEY_INSERT, 0),
                (KeyCode::KEY_LEFTSHIFT, 0),
            ]
        );
        for (key, value) in &PASTE_STEPS {
            assert!(matches!(*key, KeyCode::KEY_LEFTSHIFT | KeyCode::KEY_INSERT));
            if *value == 1 {
                assert!(
                    PASTE_STEPS.contains(&(*key, 0)),
                    "{key:?} is never released"
                );
            }
        }
    }

    /// What one gesture did: the keys that went out, how often the modifiers
    /// were read, the gaps taken, and how it ended.
    struct Run {
        sent: Vec<(KeyCode, i32)>,
        reads: usize,
        gaps: usize,
        result: Result<(), PasteError>,
    }

    /// The gesture with `held` as the modifiers' answer and `failing` as the
    /// index of an emit that fails.
    fn run(held: Option<bool>, failing: Option<usize>) -> Run {
        let sent = std::cell::RefCell::new(Vec::new());
        let (reads, gaps) = (std::cell::Cell::new(0), std::cell::Cell::new(0));
        let result = gesture(
            |key, value| {
                if failing == Some(sent.borrow().len()) {
                    sent.borrow_mut().push((KeyCode::KEY_RESERVED, -1));
                    return Err("gone".into());
                }
                sent.borrow_mut().push((key, value));
                Ok(())
            },
            || {
                // Read after Shift went out and its gap passed, never before.
                assert_eq!(*sent.borrow(), [(KeyCode::KEY_LEFTSHIFT, 1)]);
                assert_eq!(gaps.get(), 1);
                reads.set(reads.get() + 1);
                held
            },
            || gaps.set(gaps.get() + 1),
        )
        .map(|_| ());
        Run {
            sent: sent.into_inner(),
            reads: reads.get(),
            gaps: gaps.get(),
            result,
        }
    }

    #[test]
    fn a_modifier_down_under_shift_gets_no_insert_and_shift_comes_back_up() {
        // The shortcut pressed to stop just as words go out: Super lands
        // between VOCO's Shift and its Insert.
        let held = run(Some(true), None);
        assert_eq!(
            held.sent,
            [(KeyCode::KEY_LEFTSHIFT, 1), (KeyCode::KEY_LEFTSHIFT, 0)]
        );
        assert_eq!(held.reads, 1);
        assert_eq!(held.result, Err(PasteError::HeldBack(WENT_DOWN.into())));
        // No modifier down, or no keyboard to ask: the whole gesture, with a
        // gap before each key but the first.
        for answer in [Some(false), None] {
            let clear = run(answer, None);
            assert_eq!(clear.sent, PASTE_STEPS);
            assert_eq!((clear.reads, clear.gaps), (1, 3));
            assert_eq!(clear.result, Ok(()));
        }
    }

    #[test]
    fn a_key_that_fails_leaves_no_shift_down_and_is_uncertain() {
        // Shift's release failing after a held-back Insert: uncertain.
        let stuck = run(Some(true), Some(1));
        assert_eq!(stuck.sent.len(), 2);
        assert!(matches!(
            stuck.result,
            Err(PasteError::Uncertain(message)) if message.contains("Shift may still be down")
        ));
        // Insert's own press failing: Shift is let up, and it is uncertain.
        let failed = run(Some(false), Some(1));
        assert_eq!(failed.sent.last(), Some(&(KeyCode::KEY_LEFTSHIFT, 0)));
        assert!(matches!(
            failed.result,
            Err(PasteError::Uncertain(message)) if message.contains("stopped accepting keys")
        ));
    }

    /// The real device, read back from the kernel. The test grabs the device
    /// before sending, so its keys never reach a compositor or an app.
    #[test]
    #[ignore = "Needs write access to /dev/uinput and read access to its event node"]
    fn paste_reaches_the_kernel_in_order_and_quickly() {
        ensure().unwrap();
        let node = slot()
            .as_mut()
            .unwrap()
            .device
            .enumerate_dev_nodes_blocking()
            .unwrap()
            .filter_map(Result::ok)
            .find(|path| {
                path.file_name()
                    .is_some_and(|name| name.to_string_lossy().starts_with("event"))
            })
            .expect("the kernel exposes an event node");
        let started = Instant::now();
        let mut reader = loop {
            // udev creates the node shortly after the device appears.
            match evdev::Device::open(&node) {
                Ok(device) => break device,
                Err(_) if started.elapsed() < Duration::from_secs(5) => {
                    std::thread::sleep(Duration::from_millis(20))
                }
                Err(error) => panic!("{node:?}: {error}"),
            }
        };
        assert_eq!(reader.name(), Some(DEVICE_NAME));
        let declared: Vec<KeyCode> = reader.supported_keys().unwrap().iter().collect();
        assert_eq!(declared, [KeyCode::KEY_LEFTSHIFT, KeyCode::KEY_INSERT]);
        reader.grab().unwrap();
        std::thread::sleep(ADD_SETTLE);
        for _ in 0..2 {
            let sent = Instant::now();
            let inserted = paste(|| None).unwrap();
            let elapsed = sent.elapsed();
            // Insert is pressed one gap after Shift, and the paste goes on after it.
            assert!(inserted >= sent + KEY_GAP && inserted - sent < elapsed);
            let expected = PASTE_STEPS.to_vec();
            let mut received = Vec::new();
            while received.len() < expected.len() {
                for event in reader.fetch_events().unwrap() {
                    if event.event_type() == EventType::KEY {
                        received.push((KeyCode(event.code()), event.value()));
                    }
                }
            }
            assert_eq!(received, expected);
            let gaps = KEY_GAP * (expected.len() as u32 - 1);
            assert!(
                elapsed >= gaps && elapsed < gaps + Duration::from_millis(50),
                "{elapsed:?}"
            );
        }
    }
}
