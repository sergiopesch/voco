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

use std::cell::Cell;
use std::sync::{Mutex, MutexGuard};
use std::time::{Duration, Instant};

use evdev::uinput::VirtualDevice;
use evdev::{AttributeSet, BusType, EventType, InputEvent, InputId, KeyCode};

use crate::paste_keymap::PasteShift;
use crate::wayland_keyboard::{session_keys, session_paste_shift};

pub const DEVICE_NAME: &str = "VOCO virtual keyboard";
/// Each event gets its own report this far apart, so every toolkit sees the
/// chord in order while a paste still takes under 100 ms.
pub(crate) const KEY_GAP: Duration = Duration::from_millis(12);
/// How long Shift stays down after Insert comes up on Cinnamon, where VOCO
/// can't tell that the app has the paste already. From 6.8 its
/// compositor passes each key through IBus and waits for the answer before the
/// app gets it, but tells the app the modifiers held at that later moment. On
/// a busy computer Shift was already up by then: the app got a plain Insert,
/// which a terminal prints as `^[[2~` and a text field ignores.
const CINNAMON_SHIFT_HOLD: Duration = Duration::from_millis(60);
/// The longest VOCO's Shift stays down after Insert on Cinnamon for the app to
/// read the paste, which proves the app got both keys. A slow input method or
/// a busy computer takes longer than CINNAMON_SHIFT_HOLD. Only a paste that no
/// app reads, as with a button focused, waits this long.
const CINNAMON_READ_WAIT: Duration = Duration::from_secs(1);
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

/// The keys the keyboard declares: Shift and Insert only, with the right
/// Shift for a layout whose left one isn't Shift.
const DECLARED: [KeyCode; 3] = [
    KeyCode::KEY_LEFTSHIFT,
    KeyCode::KEY_INSERT,
    KeyCode::KEY_RIGHTSHIFT,
];

fn on_cinnamon() -> bool {
    crate::is_cinnamon_desktop(&crate::current_desktop())
}

fn create() -> std::io::Result<VirtualDevice> {
    let mut keys = AttributeSet::<KeyCode>::new();
    // The kernel drops any key a device didn't declare, so this keyboard can't
    // press Enter, Space or anything else that acts.
    for key in DECLARED {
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

/// Who has the compositor keep the first of two Inserts from the app, if
/// anybody (screen_reader.rs).
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum FirstInsert {
    /// Nobody: an app gets every Insert.
    Typed,
    /// A screen reader on Plasma.
    KeptByKwin,
    /// A screen reader on GNOME.
    KeptByMutter,
}

impl FirstInsert {
    fn in_this_session() -> Self {
        if !crate::screen_reader::keeps_insert() {
            Self::Typed
        } else if crate::is_plasma_desktop(&crate::current_desktop()) {
            Self::KeptByKwin
        } else {
            Self::KeptByMutter
        }
    }
}

/// KDE Plasma's repeat delay where it can't be read: the one it comes with.
const KWIN_REPEAT_DELAY: Duration = Duration::from_millis(600);
/// Added to a compositor's delay before a key that must come after it.
const DELAY_MARGIN: Duration = Duration::from_millis(20);

/// When the last Insert that KWin kept from the apps came up again.
static KEPT: Mutex<Option<Instant>> = Mutex::new(None);

fn kept() -> MutexGuard<'static, Option<Instant>> {
    KEPT.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// How long the next paste beside a screen reader on Plasma waits for its keys,
/// the last one's first Insert having come up at `kept`. KWin gives the app each
/// Insert that comes within the repeat delay after one it kept, whatever came
/// between. A paste that soon would type a plain Insert before its words, and
/// one a little later only that.
fn wait_after_kept(kept: Option<Instant>, now: Instant, repeat_delay: Duration) -> Duration {
    kept.map_or(Duration::ZERO, |kept| {
        (kept + repeat_delay + DELAY_MARGIN).saturating_duration_since(now)
    })
}

const NO_KEY_REPEAT: &str = "With key repeat off, KDE Plasma gives every Insert to your screen reader, so VOCO can't paste. Turn key repeat on in System Settings, under Keyboard, and try again.";

/// The ordered key steps of one paste: Shift+Insert, with the Shift key that
/// `shift` names. Every space travels inside the pasted text, never as a key.
///
/// Beside a screen reader that keeps Insert, the app gets only the second of two.
/// Orca answers two in a row with one it types itself, through the X server,
/// which asks the user's permission for that in a dialog. So another key always
/// comes before the second one's press, or on GNOME, where the two presses must
/// follow each other, before its release. KWin would then keep that release, and
/// the app would repeat the key.
fn paste_steps(shift: KeyCode, first: FirstInsert) -> Vec<(KeyCode, i32)> {
    const INSERT: KeyCode = KeyCode::KEY_INSERT;
    match first {
        FirstInsert::Typed => vec![(shift, 1), (INSERT, 1), (INSERT, 0), (shift, 0)],
        FirstInsert::KeptByKwin => vec![
            (INSERT, 1),
            (INSERT, 0),
            (shift, 1),
            (INSERT, 1),
            (INSERT, 0),
            (shift, 0),
        ],
        FirstInsert::KeptByMutter => vec![
            (shift, 1),
            (INSERT, 1),
            (INSERT, 0),
            (INSERT, 1),
            (shift, 0),
            (INSERT, 0),
        ],
    }
}

/// Takes the pause before `step`, any but the first, given when Insert was
/// pressed. On Cinnamon Shift comes up once the app has read the paste, but not
/// before CINNAMON_SHIFT_HOLD: the read can be a clipboard history's, while the
/// app hasn't got the keys yet. It stays down no longer than that needs, since a
/// shortcut pressed under it is another chord that toggles nothing.
fn pause_before(
    step: (KeyCode, i32),
    cinnamon: bool,
    inserted: Option<Instant>,
    wait_app_read: impl Fn(Instant, Duration),
    sleep: impl Fn(Duration),
) {
    let started = Instant::now();
    sleep(KEY_GAP);
    let shift_up = step.0 != KeyCode::KEY_INSERT && step.1 == 0;
    if !cinnamon || !shift_up {
        return;
    }
    if let Some(inserted) = inserted {
        wait_app_read(inserted, CINNAMON_READ_WAIT);
    }
    sleep(CINNAMON_SHIFT_HOLD.saturating_sub(started.elapsed()));
}

/// Why a paste gesture typed nothing, or may have typed something.
#[derive(Debug, PartialEq, Eq)]
pub enum PasteError {
    /// No Insert was sent: a modifier went down under VOCO's Shift, which
    /// came back up alone. The text goes again once the modifier is up.
    HeldBack(String),
    /// No key was sent: the keyboard can't be used, the session isn't in
    /// front, or with this layout the paste keys would be some other command.
    NoMutation(String),
    /// A key may have gone out.
    Uncertain(String),
}

pub(crate) const WENT_DOWN: &str =
    "A modifier key went down as VOCO typed, so it sent no paste keys.";

pub(crate) const NO_SHIFT: &str = "Your keyboard layout gives VOCO's paste keys another job, so VOCO can't paste. Choose another layout or layout option in your desktop's keyboard settings.";

pub(crate) const LOCKED: &str = "With Caps Lock or Num Lock on, your keyboard layout gives VOCO's paste keys another job, so VOCO can't paste. Turn it off and try again.";

/// The Shift key to paste with. The session's keymap decides, since desktops
/// offer the left Shift, among other keys, as the one that switches layouts:
/// each paste would then switch the layout and press a plain Insert. A keymap
/// that can't be read keeps the left one. Only Cinnamon refuses where neither
/// Shift key makes Shift+Insert. Other compositors may keep a keymap for each
/// keyboard and give the one of the keyboard used last, which can be another
/// program's with a few keys: there such a keymap proves nothing of VOCO's
/// keyboard, which keeps the left Shift.
fn shift_for(
    cinnamon: bool,
    session: impl FnOnce() -> Option<PasteShift>,
) -> Result<KeyCode, PasteError> {
    match session() {
        Some(PasteShift::Key(shift)) => Ok(shift),
        Some(PasteShift::Locked) if cinnamon => Err(PasteError::NoMutation(LOCKED.into())),
        Some(PasteShift::Neither) if cinnamon => Err(PasteError::NoMutation(NO_SHIFT.into())),
        _ => Ok(KeyCode::KEY_LEFTSHIFT),
    }
}

/// The same for the keys the snap has GNOME send (portal_keys.rs).
pub(crate) fn session_shift() -> KeyCode {
    shift_for(false, session_paste_shift).unwrap_or(KeyCode::KEY_LEFTSHIFT)
}

/// Whether this session's keyboard layout lets VOCO paste, asked with every
/// check of desktop input, so before the clipboard changes. `paste` asks again
/// just before its keys. Only Cinnamon refuses a layout, so no other desktop's
/// keymap is read here.
pub fn check_layout() -> Result<(), String> {
    if !on_cinnamon() {
        return Ok(());
    }
    match shift_for(true, session_paste_shift) {
        Err(PasteError::NoMutation(message)) => Err(message),
        _ => Ok(()),
    }
}

/// The gesture's keys through `emit`, Shift being the key `shift`, with `gap`
/// before each but the first, told which key comes next. `modifier_held` is
/// read once more where it decides, just before each Insert: a modifier that went
/// down since the caller's wait, as the shortcut's does when it is pressed to
/// stop just as words go out, would make Shift+Insert another chord, which
/// types nothing while VOCO counts the words as typed. Unknown state doesn't
/// hold a paste back. Returns when the Insert that pastes went out, the last one
/// pressed. The X11 keyboard sends the same keys at once
/// (x11_keyboard.rs).
pub(crate) fn gesture(
    shift: KeyCode,
    first: FirstInsert,
    mut emit: impl FnMut(KeyCode, i32) -> Result<(), String>,
    modifier_held: impl Fn() -> Option<bool>,
    gap: impl Fn((KeyCode, i32)),
) -> Result<Instant, PasteError> {
    let mut inserted = None;
    for (index, (key, value)) in paste_steps(shift, first).into_iter().enumerate() {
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
/// device or the gap after Shift. `wait_app_read` waits until the app has read
/// the selection since the Insert press it is given, at most the time it is
/// given; only Cinnamon needs it.
pub fn paste(
    modifier_held: impl Fn() -> Option<bool>,
    wait_app_read: impl Fn(Instant, Duration),
) -> Result<Instant, PasteError> {
    let mut keyboard = slot();
    if keyboard.is_none() {
        drop(keyboard);
        ensure().map_err(PasteError::NoMutation)?;
        keyboard = slot();
    }
    let Some(Keyboard { device, created }) = keyboard.as_mut() else {
        return Err(PasteError::NoMutation(ACCESS_HELP.into()));
    };
    let young = ADD_SETTLE.saturating_sub(created.elapsed());
    if !young.is_zero() {
        std::thread::sleep(young);
    }
    let cinnamon = on_cinnamon();
    let session = session_keys();
    let shift = shift_for(cinnamon, || session.shift)?;
    let first = FirstInsert::in_this_session();
    if first == FirstInsert::KeptByKwin {
        let repeat_delay = session.repeat_delay.unwrap_or(KWIN_REPEAT_DELAY);
        // The second Insert comes two gaps after the first one.
        if repeat_delay < 2 * KEY_GAP + DELAY_MARGIN {
            return Err(PasteError::NoMutation(NO_KEY_REPEAT.into()));
        }
        std::thread::sleep(wait_after_kept(*kept(), Instant::now(), repeat_delay));
    }
    // GNOME's Bounce Keys ignores the second Insert if it comes sooner.
    let again_after = match first {
        FirstInsert::KeptByMutter => crate::key_filters::gnome().bounce,
        _ => None,
    }
    .map_or(KEY_GAP, |bounce| {
        KEY_GAP.max(bounce + crate::key_filters::BOUNCE_MARGIN)
    });
    // Checked again after the copy and the modifier wait: the session may
    // have switched since the caller's check.
    require_active_session().map_err(PasteError::NoMutation)?;
    let (inserted, first_up) = (Cell::new(None), Cell::new(false));
    let result = gesture(
        shift,
        first,
        |key, value| {
            device
                .emit(&[InputEvent::new(EventType::KEY.0, key.0, value)])
                .map_err(|error| error.to_string())?;
            if (key, value) == (KeyCode::KEY_INSERT, 1) {
                inserted.set(Some(Instant::now()));
            } else if first == FirstInsert::KeptByKwin
                && (key, value) == (KeyCode::KEY_INSERT, 0)
                && !first_up.replace(true)
            {
                *kept() = Some(Instant::now());
            }
            Ok(())
        },
        modifier_held,
        |next| {
            if first == FirstInsert::KeptByMutter
                && next == (KeyCode::KEY_INSERT, 1)
                && inserted.get().is_some()
            {
                return std::thread::sleep(again_after);
            }
            pause_before(
                next,
                cinnamon,
                inserted.get(),
                &wait_app_read,
                std::thread::sleep,
            )
        },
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
                paste_steps(shift, FirstInsert::Typed),
                [
                    (shift, 1),
                    (KeyCode::KEY_INSERT, 1),
                    (KeyCode::KEY_INSERT, 0),
                    (shift, 0),
                ]
            );
        }
        // The kernel drops a key the device doesn't declare.
        let declares = |shift| {
            paste_steps(shift, FirstInsert::Typed)
                .iter()
                .all(|(key, _)| DECLARED.contains(key))
        };
        assert!(declares(KeyCode::KEY_LEFTSHIFT));
        assert!(declares(KeyCode::KEY_RIGHTSHIFT));
        // Every desktop's keyboard has the same three keys.
        assert_eq!(
            DECLARED,
            [
                KeyCode::KEY_LEFTSHIFT,
                KeyCode::KEY_INSERT,
                KeyCode::KEY_RIGHTSHIFT
            ]
        );
    }

    #[test]
    fn a_keyboard_that_cannot_be_made_typed_nothing() {
        // Where VOCO could make one, this would press its keys.
        if check_access().is_ok() {
            return;
        }
        let pressed = paste(|| None, |_, _| panic!("no Insert went out"));
        assert_eq!(pressed, Err(PasteError::NoMutation(ACCESS_HELP.into())));
    }

    /// What one gesture did: the keys that went out, how often the modifiers
    /// were read, the gaps taken, and how it ended.
    struct Run {
        sent: Vec<(KeyCode, i32)>,
        reads: usize,
        gaps: usize,
        result: Result<(), PasteError>,
    }

    /// What a compositor and Orca make of one paste's keys, each by its own rule.
    #[derive(Debug, Default, PartialEq, Eq)]
    struct Beside {
        /// The Inserts the app gets, each with whether Shift was down.
        app: Vec<bool>,
        /// Whether the app still has Insert down after the last key.
        stuck: bool,
        /// Inserts Orca answers with one of its own.
        answered: usize,
    }

    /// Mutter's rule (meta-seat-impl.c) where `mutter`, or KWin's
    /// (a11ykeyboardmonitor.cpp), while Orca keeps Insert; and Orca's
    /// (input_event_manager.py): a press straight after the same key's release is
    /// a second one, and so is the release straight after that press.
    fn beside_orca(mutter: bool, steps: &[(KeyCode, i32)]) -> Beside {
        let gap = KEY_GAP.as_millis() as u64;
        beside_orca_at(
            mutter,
            &(0..).step_by(gap as usize).zip(steps).collect::<Vec<_>>(),
        )
    }

    const REPEAT_MS: u64 = 600;

    /// The same with the time of each key, in milliseconds.
    fn beside_orca_at(mutter: bool, steps: &[(u64, &(KeyCode, i32))]) -> Beside {
        const INSERT: KeyCode = KeyCode::KEY_INSERT;
        let mut seen = Beside::default();
        let (mut shift, mut pressed_for_app, mut insert_kept) = (false, false, None);
        let (mut before, mut orca_count): (Option<(KeyCode, i32)>, usize) = (None, 1);
        for &(at, &(key, value)) in steps {
            let same = before.is_some_and(|(last, _)| last == key);
            orca_count = match before {
                Some((_, 0)) if same && value == 1 => orca_count + 1,
                _ if same => orca_count,
                _ => 1,
            };
            if key == INSERT && value == 0 && orca_count == 2 {
                seen.answered += 1;
            }
            // KWin gives the app the next release of any key after it gave it the
            // second press. Mutter remembers which key it was.
            if value == 0 && pressed_for_app && (key == INSERT || !mutter) {
                pressed_for_app = false;
                seen.stuck &= key != INSERT;
            } else if key == INSERT && value == 1 {
                let soon = insert_kept.is_some_and(|kept| at < kept + REPEAT_MS);
                if soon && (same || !mutter) {
                    seen.app.push(shift);
                    (pressed_for_app, seen.stuck) = (true, true);
                } else {
                    insert_kept = Some(at);
                }
            } else if key == INSERT {
                insert_kept = Some(at);
            }
            if key != INSERT {
                shift = value == 1;
            }
            before = Some((key, value));
        }
        seen
    }

    #[test]
    fn beside_a_screen_reader_the_app_gets_one_insert_and_orca_types_none() {
        const SHIFT: KeyCode = KeyCode::KEY_RIGHTSHIFT;
        let once = Beside {
            app: vec![true],
            stuck: false,
            answered: 0,
        };
        let steps = |first| paste_steps(SHIFT, first);
        let (kwin, mutter) = (
            steps(FirstInsert::KeptByKwin),
            steps(FirstInsert::KeptByMutter),
        );
        assert_eq!(beside_orca(false, &kwin), once);
        assert_eq!(beside_orca(true, &mutter), once);
        // Neither order does for the other one, and a single Insert for none.
        assert!(beside_orca(true, &kwin).app.is_empty());
        assert!(beside_orca(false, &mutter).stuck);
        for is_mutter in [true, false] {
            assert!(beside_orca(is_mutter, &steps(FirstInsert::Typed))
                .app
                .is_empty());
        }
        // Two in a row under one Shift would have Orca type the next.
        let plain = [
            (SHIFT, 1),
            (KeyCode::KEY_INSERT, 1),
            (KeyCode::KEY_INSERT, 0),
        ];
        let twice = [&plain[..], &plain[1..], &[(SHIFT, 0)]].concat();
        assert_eq!(beside_orca(true, &twice).answered, 1);
        assert_eq!(beside_orca(false, &twice).answered, 1);
    }

    #[test]
    fn beside_a_screen_reader_on_plasma_each_of_several_pastes_lands_once() {
        let steps = paste_steps(KeyCode::KEY_LEFTSHIFT, FirstInsert::KeptByKwin);
        let (gap, delay) = (KEY_GAP.as_millis() as u64, Duration::from_millis(REPEAT_MS));
        let start = Instant::now();
        // Words come about 560 ms apart, and a space on its own right before some.
        let pastes = |apart: u64, waits: bool| {
            let (mut keys, mut now, mut kept) = (Vec::new(), 0, None);
            for paste in 0..8 {
                now = now.max(paste * apart);
                if waits {
                    let at = start + Duration::from_millis(now);
                    now += wait_after_kept(kept, at, delay).as_millis() as u64;
                }
                kept = Some(start + Duration::from_millis(now + gap));
                for step in &steps {
                    keys.push((now, step));
                    now += gap;
                }
            }
            beside_orca_at(false, &keys)
        };
        for apart in (0..=1300).step_by(10) {
            let seen = pastes(apart, true);
            assert_eq!(seen.app, [true; 8], "{apart} ms apart");
            assert!(!seen.stuck && seen.answered == 0, "{apart} ms apart");
        }
        // Without the wait: plain Inserts, and pastes that type nothing.
        assert!(pastes(560, false).app.contains(&false));
        assert!(
            pastes(590, false)
                .app
                .iter()
                .filter(|shift| **shift)
                .count()
                < 8
        );
    }

    #[test]
    fn beside_a_screen_reader_the_modifiers_are_read_before_each_insert() {
        for (first, before_second) in [(FirstInsert::KeptByKwin, 3), (FirstInsert::KeptByMutter, 3)]
        {
            let steps = paste_steps(KeyCode::KEY_LEFTSHIFT, first);
            for held_at in [0, 1] {
                let (sent, reads) = (std::cell::RefCell::new(Vec::new()), Cell::new(0));
                let result = gesture(
                    KeyCode::KEY_LEFTSHIFT,
                    first,
                    |key, value| {
                        sent.borrow_mut().push((key, value));
                        Ok(())
                    },
                    || {
                        reads.set(reads.get() + 1);
                        Some(reads.get() > held_at)
                    },
                    |_| (),
                );
                assert_eq!(result, Err(PasteError::HeldBack(WENT_DOWN.into())));
                let sent = sent.into_inner();
                let (last, typed) = sent.split_last().unwrap();
                assert_eq!(*last, (KeyCode::KEY_LEFTSHIFT, 0));
                let first_insert = steps.iter().position(|step| step.0 == KeyCode::KEY_INSERT);
                let until = [first_insert.unwrap(), before_second][held_at];
                assert_eq!(typed, &steps[..until]);
            }
        }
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
            FirstInsert::Typed,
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
            assert_eq!(
                clear.sent,
                paste_steps(KeyCode::KEY_LEFTSHIFT, FirstInsert::Typed)
            );
            assert_eq!((clear.reads, clear.gaps), (1, 3));
            assert_eq!(clear.result, Ok(()));
        }
    }

    #[test]
    fn every_desktop_asks_the_keymap_and_only_cinnamon_refuses_where_neither_shift_pastes() {
        const LEFT: KeyCode = KeyCode::KEY_LEFTSHIFT;
        const RIGHT: KeyCode = KeyCode::KEY_RIGHTSHIFT;
        for cinnamon in [true, false] {
            assert_eq!(
                shift_for(cinnamon, || Some(PasteShift::Key(LEFT))),
                Ok(LEFT)
            );
            assert_eq!(
                shift_for(cinnamon, || Some(PasteShift::Key(RIGHT))),
                Ok(RIGHT)
            );
            assert_eq!(shift_for(cinnamon, || None), Ok(LEFT));
        }
        assert_eq!(
            shift_for(true, || Some(PasteShift::Neither)),
            Err(PasteError::NoMutation(NO_SHIFT.into()))
        );
        assert_eq!(
            shift_for(true, || Some(PasteShift::Locked)),
            Err(PasteError::NoMutation(LOCKED.into()))
        );
        // Elsewhere the seat's keymap may be another keyboard's, so it takes
        // no paste away: the left key, as before.
        for unsure in [PasteShift::Neither, PasteShift::Locked] {
            assert_eq!(shift_for(false, || Some(unsure)), Ok(LEFT));
        }
    }

    /// A session's keymap whose left Shift switches layouts, as the layout
    /// option grp:lshift_toggle makes it, and whose right one is Shift.
    const LEFT_SWITCHES: &str = r#"xkb_keymap {
xkb_keycodes "voco" { minimum = 8; maximum = 255; <LFSH> = 50; <RTSH> = 62; <INS> = 118; };
xkb_types "voco" { type "ONE_LEVEL" { modifiers = none; level_name[1] = "Any"; }; };
xkb_compatibility "voco" {
  interpret ISO_Next_Group+AnyOfOrNone(all) { action = LockGroup(group = +1); };
  interpret Any+AnyOf(all) { action = SetMods(modifiers = modMapMods, clearLocks); };
};
xkb_symbols "voco" {
  key <LFSH> { [ ISO_Next_Group ] };
  key <RTSH> { [ Shift_R ] };
  key <INS> { [ Insert ] };
  modifier_map Shift { <RTSH> };
};
};
"#;

    #[test]
    fn a_left_shift_that_switches_layouts_gives_way_to_the_right_one_on_every_desktop() {
        use crate::paste_keymap::{paste_shift, Locks};
        const RIGHT: KeyCode = KeyCode::KEY_RIGHTSHIFT;
        let session = || paste_shift(LEFT_SWITCHES, Locks::default());
        assert_eq!(session(), Some(PasteShift::Key(RIGHT)));
        // KDE Plasma, GNOME without the companion and the others that type
        // through this keyboard pressed the left key all the same: each
        // paste switched the layout and pressed a plain Insert.
        for cinnamon in [true, false] {
            assert_eq!(shift_for(cinnamon, session), Ok(RIGHT), "{cinnamon}");
        }
        // The kernel drops a key the device doesn't declare.
        assert!(DECLARED.contains(&RIGHT));
    }

    #[test]
    fn the_right_shift_is_let_up_too_when_a_paste_stops_early() {
        let shift = KeyCode::KEY_RIGHTSHIFT;
        let held = run_with(shift, Some(true), None);
        assert_eq!(held.sent, [(shift, 1), (shift, 0)]);
        assert_eq!(held.result, Err(PasteError::HeldBack(WENT_DOWN.into())));
        let failed = run_with(shift, Some(false), Some(1));
        assert_eq!(failed.sent.last(), Some(&(shift, 0)));
        assert_eq!(
            run_with(shift, None, None).sent,
            paste_steps(shift, FirstInsert::Typed)
        );
    }

    /// The sleeps of one gesture's pauses, where each wait for the app's read
    /// answers `read`, and how many waits there were.
    fn sleeps(cinnamon: bool, shift: KeyCode, read: Duration) -> (Vec<Duration>, usize) {
        let (sleeps, waits) = (std::cell::RefCell::new(Vec::new()), Cell::new(0));
        let inserted = Instant::now();
        gesture(
            shift,
            FirstInsert::Typed,
            |_, _| Ok(()),
            || None,
            |next| {
                pause_before(
                    next,
                    cinnamon,
                    Some(inserted),
                    |since, wait| {
                        assert_eq!((since, wait), (inserted, CINNAMON_READ_WAIT));
                        assert_eq!(next, (shift, 0));
                        waits.set(waits.get() + 1);
                        std::thread::sleep(read);
                    },
                    |time| sleeps.borrow_mut().push(time),
                )
            },
        )
        .unwrap();
        (sleeps.into_inner(), waits.get())
    }

    #[test]
    fn cinnamon_holds_shift_until_the_app_has_the_paste_and_other_desktops_never_ask() {
        for shift in [KeyCode::KEY_LEFTSHIFT, KeyCode::KEY_RIGHTSHIFT] {
            // A read that comes early may be another program's: Shift stays.
            let (early, waits) = sleeps(true, shift, Duration::ZERO);
            assert_eq!((early.len(), waits), (4, 1));
            assert_eq!(early[..3], [KEY_GAP; 3]);
            assert!(early[3] > KEY_GAP && early[3] <= CINNAMON_SHIFT_HOLD);
            // One after that lets it up at once.
            let (late, waits) = sleeps(true, shift, CINNAMON_SHIFT_HOLD);
            assert_eq!(
                (late, waits),
                (vec![KEY_GAP, KEY_GAP, KEY_GAP, Duration::ZERO], 1)
            );
            assert_eq!(sleeps(false, shift, Duration::ZERO), (vec![KEY_GAP; 3], 0));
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
        assert_eq!(supported.iter().count(), DECLARED.len());
        assert!(DECLARED.iter().all(|key| supported.contains(*key)));
        let shift = shift_for(cinnamon, session_paste_shift).unwrap();
        reader.grab().unwrap();
        std::thread::sleep(ADD_SETTLE);
        for _ in 0..2 {
            let sent = Instant::now();
            let inserted = paste(|| None, |_, _| ()).unwrap();
            let elapsed = sent.elapsed();
            // Insert is pressed one gap after Shift, and the paste goes on after it.
            assert!(inserted >= sent + KEY_GAP && inserted - sent < elapsed);
            let expected = paste_steps(shift, FirstInsert::Typed);
            let mut received = Vec::new();
            while received.len() < expected.len() {
                for event in reader.fetch_events().unwrap() {
                    if event.event_type() == EventType::KEY {
                        received.push((KeyCode(event.code()), event.value()));
                    }
                }
            }
            assert_eq!(received, expected);
            // With no read told, Cinnamon's Shift takes the fixed time.
            let last = if cinnamon {
                CINNAMON_SHIFT_HOLD
            } else {
                KEY_GAP
            };
            let gaps = KEY_GAP * 2 + last;
            assert!(
                elapsed >= gaps && elapsed < gaps + Duration::from_millis(50),
                "{elapsed:?}"
            );
        }
    }
}
