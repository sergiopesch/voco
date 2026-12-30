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
/// How long Shift stays down after Insert comes up on Cinnamon. From 6.8 its
/// compositor passes each key through IBus and waits for the answer before the
/// app gets it, but tells the app the modifiers held at that later moment. On
/// a busy computer Shift was already up by then: the app got a plain Insert,
/// which a terminal prints as `^[[2~` and a text field ignores.
const CINNAMON_SHIFT_HOLD: Duration = Duration::from_millis(60);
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

/// The keys the keyboard declares: Shift and Insert only, and on Cinnamon the
/// right Shift too, for a layout whose left one isn't Shift.
fn declared(cinnamon: bool) -> &'static [KeyCode] {
    if cinnamon {
        &[
            KeyCode::KEY_LEFTSHIFT,
            KeyCode::KEY_INSERT,
            KeyCode::KEY_RIGHTSHIFT,
        ]
    } else {
        &[KeyCode::KEY_LEFTSHIFT, KeyCode::KEY_INSERT]
    }
}

fn on_cinnamon() -> bool {
    crate::is_cinnamon_desktop(&crate::current_desktop())
}

fn create() -> std::io::Result<VirtualDevice> {
    let mut keys = AttributeSet::<KeyCode>::new();
    // The kernel drops any key a device didn't declare, so this keyboard can't
    // press Enter, Space or anything else that acts.
    for key in declared(on_cinnamon()) {
        keys.insert(*key);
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

/// The ordered key steps of one paste: Shift+Insert, with the Shift key that
/// `shift` names. Every space travels inside the pasted text, never as a key.
const fn paste_steps(shift: KeyCode) -> [(KeyCode, i32); 4] {
    [
        (shift, 1),
        (KeyCode::KEY_INSERT, 1),
        (KeyCode::KEY_INSERT, 0),
        (shift, 0),
    ]
}

/// The pause before `step`, any but the first.
fn gap_before(step: (KeyCode, i32), cinnamon: bool) -> Duration {
    if cinnamon && step.0 != KeyCode::KEY_INSERT && step.1 == 0 {
        CINNAMON_SHIFT_HOLD
    } else {
        KEY_GAP
    }
}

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

/// The gesture's keys through `emit`, Shift being the key `shift`, with `gap` before each but the first,
/// told which key comes next. `modifier_held` is read once more where it
/// decides, just before Insert: a modifier that went down since the caller's
/// wait, as the shortcut's does when it is pressed to stop just as words go
/// out, would make Shift+Insert another chord, which types nothing while VOCO
/// counts the words as typed. Unknown state doesn't hold a paste back. The X11
/// keyboard sends the same gesture through its own `emit` (x11_keyboard.rs).
pub(crate) fn gesture(
    shift: KeyCode,
    mut emit: impl FnMut(KeyCode, i32) -> Result<(), String>,
    modifier_held: impl Fn() -> Option<bool>,
    gap: impl Fn((KeyCode, i32)),
) -> Result<Instant, PasteError> {
    let mut inserted = None;
    for (index, (key, value)) in paste_steps(shift).into_iter().enumerate() {
        if index > 0 {
            gap((key, value));
        }
        let insert = (key, value) == (KeyCode::KEY_INSERT, 1);
        if insert && modifier_held() == Some(true) {
            return Err(match emit(shift, 0) {
                Ok(()) => PasteError::HeldBack(WENT_DOWN.into()),
                Err(error) => PasteError::Uncertain(format!(
                    "VOCO's Shift may still be down: {error}. Automatic typing stopped."
                )),
            });
        }
        if let Err(error) = emit(key, value) {
            // Never leave Shift held for the focused app.
            let _ = emit(shift, 0);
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
    let cinnamon = on_cinnamon();
    // Cinnamon offers "Left Shift" as the key that switches layouts, among
    // others. It is no Shift then: each paste would switch the layout and
    // press a plain Insert.
    let shift = if cinnamon {
        crate::wayland_keyboard::shift_key()
    } else {
        KeyCode::KEY_LEFTSHIFT
    };
    // Checked again after the copy and the modifier wait: the session may
    // have switched since the caller's check.
    require_active_session().map_err(PasteError::Uncertain)?;
    let result = gesture(
        shift,
        |key, value| {
            device
                .emit(&[InputEvent::new(EventType::KEY.0, key.0, value)])
                .map_err(|error| error.to_string())
        },
        modifier_held,
        |next| std::thread::sleep(gap_before(next, cinnamon)),
    );
    if matches!(result, Err(PasteError::Uncertain(_))) {
        // The next paste recreates the device.
        *keyboard = None;
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn paste_is_shift_insert_and_nothing_else() {
        for shift in [KeyCode::KEY_LEFTSHIFT, KeyCode::KEY_RIGHTSHIFT] {
            assert_eq!(
                paste_steps(shift),
                [
                    (shift, 1),
                    (KeyCode::KEY_INSERT, 1),
                    (KeyCode::KEY_INSERT, 0),
                    (shift, 0),
                ]
            );
        }
        // The kernel drops a key the device doesn't declare.
        let declares = |cinnamon, shift| {
            paste_steps(shift)
                .iter()
                .all(|(key, _)| declared(cinnamon).contains(key))
        };
        assert!(declares(false, KeyCode::KEY_LEFTSHIFT));
        assert!(declares(true, KeyCode::KEY_LEFTSHIFT));
        assert!(declares(true, KeyCode::KEY_RIGHTSHIFT));
        // Only Cinnamon's keyboard is any different.
        assert_eq!(
            declared(false),
            [KeyCode::KEY_LEFTSHIFT, KeyCode::KEY_INSERT]
        );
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
        run_with(KeyCode::KEY_LEFTSHIFT, held, failing)
    }

    fn run_with(shift: KeyCode, held: Option<bool>, failing: Option<usize>) -> Run {
        let sent = std::cell::RefCell::new(Vec::new());
        let (reads, gaps) = (std::cell::Cell::new(0), std::cell::Cell::new(0));
        let result = gesture(
            shift,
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
                assert_eq!(*sent.borrow(), [(shift, 1)]);
                assert_eq!(gaps.get(), 1);
                reads.set(reads.get() + 1);
                held
            },
            |_| gaps.set(gaps.get() + 1),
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
            assert_eq!(clear.sent, paste_steps(KeyCode::KEY_LEFTSHIFT));
            assert_eq!((clear.reads, clear.gaps), (1, 3));
            assert_eq!(clear.result, Ok(()));
        }
    }

    #[test]
    fn the_right_shift_is_let_up_too_when_a_paste_stops_early() {
        let shift = KeyCode::KEY_RIGHTSHIFT;
        let held = run_with(shift, Some(true), None);
        assert_eq!(held.sent, [(shift, 1), (shift, 0)]);
        assert_eq!(held.result, Err(PasteError::HeldBack(WENT_DOWN.into())));
        let failed = run_with(shift, Some(false), Some(1));
        assert_eq!(failed.sent.last(), Some(&(shift, 0)));
        assert_eq!(run_with(shift, None, None).sent, paste_steps(shift));
    }

    #[test]
    fn cinnamon_gets_shift_held_past_insert_and_other_desktops_the_same_gaps() {
        let gaps = |cinnamon, shift| {
            let taken = std::cell::RefCell::new(Vec::new());
            gesture(
                shift,
                |_, _| Ok(()),
                || None,
                |next| taken.borrow_mut().push(gap_before(next, cinnamon)),
            )
            .unwrap();
            taken.into_inner()
        };
        assert_eq!(gaps(false, KeyCode::KEY_LEFTSHIFT), [KEY_GAP; 3]);
        for shift in [KeyCode::KEY_LEFTSHIFT, KeyCode::KEY_RIGHTSHIFT] {
            assert_eq!(gaps(true, shift), [KEY_GAP, KEY_GAP, CINNAMON_SHIFT_HOLD]);
        }
        for (desktop, cinnamon) in [
            ("X-Cinnamon", true),
            ("cinnamon", true),
            ("ubuntu:GNOME", false),
            ("KDE", false),
            ("", false),
        ] {
            assert_eq!(crate::is_cinnamon_desktop(desktop), cinnamon, "{desktop}");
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
        let cinnamon = on_cinnamon();
        let supported = reader.supported_keys().unwrap();
        assert_eq!(supported.iter().count(), declared(cinnamon).len());
        assert!(declared(cinnamon)
            .iter()
            .all(|key| supported.contains(*key)));
        let shift = if cinnamon {
            crate::wayland_keyboard::shift_key()
        } else {
            KeyCode::KEY_LEFTSHIFT
        };
        reader.grab().unwrap();
        std::thread::sleep(ADD_SETTLE);
        for _ in 0..2 {
            let sent = Instant::now();
            let inserted = paste(|| None).unwrap();
            let elapsed = sent.elapsed();
            // Insert is pressed one gap after Shift, and the paste goes on after it.
            assert!(inserted >= sent + KEY_GAP && inserted - sent < elapsed);
            let expected = paste_steps(shift).to_vec();
            let mut received = Vec::new();
            while received.len() < expected.len() {
                for event in reader.fetch_events().unwrap() {
                    if event.event_type() == EventType::KEY {
                        received.push((KeyCode(event.code()), event.value()));
                    }
                }
            }
            assert_eq!(received, expected);
            let gaps: Duration = paste_steps(shift)[1..]
                .iter()
                .map(|step| gap_before(*step, cinnamon))
                .sum();
            assert!(
                elapsed >= gaps && elapsed < gaps + Duration::from_millis(50),
                "{elapsed:?}"
            );
        }
    }
}
