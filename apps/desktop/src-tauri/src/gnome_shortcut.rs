//! The snap's shortcut on GNOME Wayland without the companion (AGENTS.md,
//! Shortcut): VOCO's own GNOME custom shortcut (gnome_custom_shortcut.rs),
//! whose command calls the running VOCO's `Toggle` over D-Bus.
//!
//! GNOME's keyboard shortcuts ask nobody, so setup adds VOCO's by itself when
//! nothing else uses the keys, and Settings and the tray move it at once.
//! GNOME runs the command for the press and again for each repeat while the
//! chord is held, and reports no release of either key: a press is told from
//! a repeat by GNOME's repeat timing and, where that fits both, by what
//! follows it, and a paste waits by it wherever GNOME doesn't say which
//! modifiers are down.

use crate::gnome_custom_shortcut as custom;
use crate::shortcut_chord::{hotkey_from_accelerator, Chord};
use std::sync::{Mutex, MutexGuard, OnceLock};
use std::time::{Duration, Instant};
use webkit2gtk::gio::{self, prelude::SettingsExt};

/// VOCO 2026.0.70 to 2026.0.72 recorded here, beside the config, that GNOME
/// held the shortcut: through its GlobalShortcuts portal on GNOME 48 and
/// later, under the ID in the second file once Settings had changed its keys.
const PORTAL_RECORDS: [&str; 2] = ["global-shortcut", "global-shortcut-id"];
/// Beside the config, once VOCO has added its entry to GNOME's keyboard
/// shortcuts on this installation. A start adds the entry only where this is
/// missing, so one the person removed in GNOME Settings stays removed.
const ADDED_FILE: &str = "gnome-shortcut";
/// After the last sign of the chord, time for its modifier's own release.
/// People often let go of Super or Alt a moment after the letter, and keys
/// sent while it is down make another chord, which pastes nothing.
const MODIFIER_GRACE: Duration = Duration::from_millis(400);
/// How far a repeat may trail the time GNOME's keyboard repeat gives it.
const REPEAT_MARGIN: Duration = Duration::from_millis(100);
/// How much sooner or later than GNOME's repeat delay after a press a held
/// chord's first repeat can be heard. GNOME starts a program for each call,
/// so on a busy computer the press's can come late, and the repeat's too.
/// With GNOME 46's delay of 500 ms the first repeat came 481 to 516 ms after
/// the press in 70 holds on a computer at work, and 441 to 604 ms in 60 with
/// one more program taking each processor. With two or three more for each,
/// 10 of 96 came outside this window. A wide window costs little: a press
/// that falls in it toggles too, `hold_back` later.
const FIRST_REPEAT_EARLY: Duration = Duration::from_millis(150);
const FIRST_REPEAT_LATE: Duration = Duration::from_millis(250);
/// How much later than GNOME's repeat interval after a first repeat the next
/// one can be heard. In the same holds the longest wait was 57 ms, then
/// 141 ms, and 3 of the 96 waited longer than this allows. Too short a wait
/// takes a held chord for a second press, which can open the microphone by
/// itself; a longer one only holds a press back.
const NEXT_REPEAT_LATE: Duration = Duration::from_millis(250);
/// An ordinary press of the shortcut can last about this long, and a second
/// one hardly comes sooner. So with a shorter repeat delay a call that comes
/// when the first repeat is due is that repeat: left open, a press let go
/// right after it, 200 to 230 ms long with a delay of 200 ms, read as two and
/// stopped the dictation it had started. This is a choice, not a measurement
/// of how people press: GNOME's default of 500 ms lies above it, and the 200
/// to 300 ms that people who type fast set lie below.
const ORDINARY_PRESS: Duration = Duration::from_millis(400);

/// Where the `Toggle` calls of GNOME's shortcut stand, a held chord's
/// repeats included. `specs/tla/ShortcutPresses.tla` models these states and
/// checks that a held chord toggles once, however its press was delivered,
/// and that a second press toggles however soon after the first it comes.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
enum Presses {
    /// No call yet.
    #[default]
    Idle,
    /// The last call was a press, first heard at `at`. `seen` is when it was
    /// last heard: GNOME can deliver one press twice, at once.
    Pressed { at: Instant, seen: Instant },
    /// The last call, at `last`, was a held chord's repeat.
    Repeating { last: Instant },
    /// The last call, at `at`, is a new press or the first repeat of the one
    /// before it. Its timer or the next call says which.
    Unsettled { at: Instant },
}

/// What a `Toggle` call is.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Call {
    /// A press: it toggles.
    Press,
    /// The press before it, delivered again at once.
    SamePress,
    /// A held chord's repeat.
    Repeat,
    /// A press, or a held chord's first repeat: `settle` says which once
    /// `Repeat::hold_back` has passed.
    Unsettled,
}

impl Presses {
    /// The last call, a repeat or a press delivered again included.
    fn last(self) -> Option<Instant> {
        match self {
            Self::Idle => None,
            Self::Pressed { seen, .. } => Some(seen),
            Self::Repeating { last } => Some(last),
            Self::Unsettled { at } => Some(at),
        }
    }

    /// What a call at `now` is, by the time since the last press or repeat.
    /// After a press the first repeat comes about one repeat delay later; the
    /// rest follow each other at the repeat interval, and a gap as long as a
    /// first repeat's is no such train. A call at once after a press is the
    /// same press, and leaves the wait for its first repeat counted from the
    /// press itself. So is each call that follows the last one heard as
    /// closely: a held chord's repeat that came outside its window reads as a
    /// press, and the train behind it, counted from that press alone, would
    /// read as a new press every few calls and toggle for as long as the
    /// chord is held. Anything else is a new press: one soon after the last,
    /// well before a repeat could come, and one after the chord went silent
    /// past the repeat delay, when a chord still held would have repeated.
    ///
    /// The time alone can't tell a first repeat from a second press about as
    /// long after the first, as when a dictation is stopped half a second
    /// after it started. So it leaves that call open: a chord still held
    /// repeats again an interval later, and nothing follows a press. But a
    /// call within the margin of the first repeat's time is that repeat where
    /// GNOME says a modifier stayed down (`held`), and with a repeat delay as
    /// short as an ordinary press (`ORDINARY_PRESS`).
    fn classify(self, now: Instant, repeat: Repeat, held: bool) -> Call {
        let train = repeat.train();
        match self {
            Self::Idle => Call::Press,
            // Something followed it before its timer ran, and a chord that
            // repeats is held: both calls were its repeats.
            Self::Unsettled { .. } => Call::Repeat,
            Self::Pressed { at, seen } => {
                let gap = now.saturating_duration_since(at);
                if now.saturating_duration_since(seen) < train {
                    if gap + REPEAT_MARGIN >= repeat.delay {
                        Call::Repeat
                    } else {
                        Call::SamePress
                    }
                } else if (held || repeat.delay < ORDINARY_PRESS || !repeat.settles())
                    && repeat.first(gap, REPEAT_MARGIN, REPEAT_MARGIN)
                {
                    Call::Repeat
                } else if repeat.settles()
                    && repeat.first(gap, FIRST_REPEAT_EARLY, FIRST_REPEAT_LATE)
                {
                    Call::Unsettled
                } else {
                    Call::Press
                }
            }
            Self::Repeating { last } => {
                let gap = now.saturating_duration_since(last);
                if gap < repeat.delay.saturating_sub(REPEAT_MARGIN).max(train) {
                    Call::Repeat
                } else {
                    Call::Press
                }
            }
        }
    }

    /// The one transition for a `Toggle` call at `now`: the next state,
    /// whether the call before it, left open, was a press after all, and what
    /// this call is. `lifted` is GNOME's word on whether every modifier was
    /// up since the last call: a chord whose modifier came up in between is a
    /// new press whatever the timing says, and toggles at once; one that
    /// stayed down speaks for a held chord, as `classify` says. A keyboard
    /// that doesn't repeat sends no repeat to tell apart, and this route
    /// reports no release that would end a held press, so every call is then
    /// a press.
    fn call(
        self,
        now: Instant,
        repeat: Option<Repeat>,
        lifted: Option<bool>,
    ) -> (Self, bool, Call) {
        let repeat = repeat.filter(|_| lifted != Some(true));
        let (state, earlier) = match (self, repeat) {
            // A press behind it, so no repeat followed it.
            (Self::Unsettled { at }, None) => (Self::Pressed { at, seen: at }, true),
            (state, _) => (state, false),
        };
        let held = lifted == Some(false);
        let call = repeat.map_or(Call::Press, |repeat| state.classify(now, repeat, held));
        let next = match (call, state) {
            (Call::SamePress, Self::Pressed { at, .. }) => Self::Pressed { at, seen: now },
            (Call::Repeat, _) => Self::Repeating { last: now },
            (Call::Unsettled, _) => Self::Unsettled { at: now },
            _ => Self::Pressed { at: now, seen: now },
        };
        (next, earlier, call)
    }

    /// The one transition for the timer of the call left open at `at`: the
    /// next state, and whether that call was a press. A timer whose call a
    /// later one already settled changes nothing.
    fn settle(self, at: Instant) -> (Self, bool) {
        match self {
            Self::Unsettled { at: open } if open == at => (Self::Pressed { at, seen: at }, true),
            state => (state, false),
        }
    }
}

static PRESSES: Mutex<Presses> = Mutex::new(Presses::Idle);
static APP: OnceLock<tauri::AppHandle> = OnceLock::new();

fn presses() -> MutexGuard<'static, Presses> {
    PRESSES
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// GNOME's keyboard repeat: a held key repeats after `delay`, then every
/// `interval`.
#[derive(Clone, Copy, Debug, PartialEq)]
struct Repeat {
    delay: Duration,
    interval: Duration,
}

impl Repeat {
    /// Two calls closer than this are one press or one held chord.
    fn train(self) -> Duration {
        self.interval + REPEAT_MARGIN
    }

    /// How long after a call that could be a held chord's first repeat its
    /// next one can still come. With none by then, the call was a press. It
    /// ends before that press's own first repeat could come, which with a
    /// short repeat delay would read as the next one.
    fn hold_back(self) -> Duration {
        (self.interval + NEXT_REPEAT_LATE)
            .min(self.delay.saturating_sub(REPEAT_MARGIN))
            .max(self.train())
    }

    /// Whether what follows a call can tell what it was: with a repeat delay
    /// no longer than the hold-back, a second press's own first repeat would
    /// come first and make both calls repeats.
    fn settles(self) -> bool {
        self.hold_back() < self.delay
    }

    /// Whether a call `gap` after a press comes when a held chord's first
    /// repeat would, or up to `early` before or `late` after it.
    fn first(self, gap: Duration, early: Duration, late: Duration) -> bool {
        gap + early >= self.delay && gap < self.delay.max(self.interval) + late
    }
}

/// GNOME's defaults, for a desktop whose keyboard settings can't be read.
const DEFAULT_REPEAT: Repeat = Repeat {
    delay: Duration::from_millis(500),
    interval: Duration::from_millis(30),
};

/// GNOME's keyboard repeat as VOCO last read it, None inside when the
/// keyboard doesn't repeat, and None outside until it was read.
static REPEAT: Mutex<Option<Option<Repeat>>> = Mutex::new(None);

/// GNOME's keyboard settings, where this desktop has them.
fn keyboard() -> Option<gio::Settings> {
    let schema = gio::SettingsSchemaSource::default()
        .and_then(|source| source.lookup("org.gnome.desktop.peripherals.keyboard", true))
        .filter(|schema| {
            ["repeat", "delay", "repeat-interval"]
                .iter()
                .all(|key| schema.has_key(key))
        })?;
    Some(gio::Settings::new_full(
        &schema,
        None::<&gio::SettingsBackend>,
        None,
    ))
}

fn read_repeat(keyboard: &gio::Settings) -> Option<Repeat> {
    keyboard.boolean("repeat").then(|| Repeat {
        delay: Duration::from_millis(keyboard.uint("delay").into()),
        interval: Duration::from_millis(keyboard.uint("repeat-interval").into()),
    })
}

fn set_repeat(repeat: Option<Repeat>) {
    *REPEAT
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner()) = Some(repeat);
}

/// GNOME repeats a held shortcut's press about every 30 ms once the
/// keyboard's repeat delay has passed, so only a press toggles (AGENTS.md,
/// Shortcut). None when the keyboard doesn't repeat. `follow_repeat` keeps
/// it current; where nothing follows it, it is read at the first call.
fn repeat() -> Option<Repeat> {
    let known = *REPEAT
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    known.unwrap_or_else(|| {
        let read = keyboard().map_or(Some(DEFAULT_REPEAT), |keyboard| read_repeat(&keyboard));
        set_repeat(read);
        read
    })
}

/// Reads the keyboard's repeat from `keyboard` now and at each change, as
/// when the person moves the sliders in GNOME Settings. A repeat that comes
/// when the old delay said none could is taken for a second press: with the
/// delay shortened, an ordinary press started a dictation and stopped it
/// again. The signal arrives on the calling thread's main context for as
/// long as the returned settings live.
fn follow_repeat(keyboard: gio::Settings) -> gio::Settings {
    keyboard.connect_changed(None, |keyboard, _| set_repeat(read_repeat(keyboard)));
    // GSettings reports changes of a key only once it has been read.
    set_repeat(read_repeat(&keyboard));
    keyboard
}

fn repeat_delay() -> Option<Duration> {
    repeat().map(|repeat| repeat.delay)
}

/// When a held chord's first repeat after the last press is no longer due:
/// until then a typing session has to say whether its modifier stayed down
/// (portal_keys.rs). None after any other call, which needs no such word, and
/// where the keyboard doesn't repeat.
pub fn first_repeat_over() -> Option<Instant> {
    let Presses::Pressed { at, .. } = *presses() else {
        return None;
    };
    repeat().map(|repeat| at + repeat.delay.max(repeat.interval) + REPEAT_MARGIN)
}

/// The snap holds its shortcut this way on GNOME Wayland.
pub fn applies() -> bool {
    crate::portal_keys::applies()
}

/// VOCO can keep its shortcut in GNOME's keyboard shortcuts here.
pub fn available() -> bool {
    applies() && custom::available()
}

/// GNOME's shortcut called VOCO's Toggle over D-Bus (panel.rs), as it does
/// for the press and for each repeat while the chord is held. The call
/// arrives within a few milliseconds, so repeats come at GNOME's own timing.
/// `toggle` runs for each press, given the time the press came: at once, or,
/// for a call that could be a held chord's first repeat, once nothing has
/// followed it for `Repeat::hold_back`.
pub fn note_bus_call(toggle: impl Fn(Instant) + Send + 'static) -> Call {
    // While a dictation's typing session is open, GNOME 50 and later say
    // whether the chord's modifier came up since the last call.
    let last = presses().last();
    let lifted = last.and_then(crate::portal_keys::modifiers_lifted_since);
    let (now, repeat) = (Instant::now(), repeat());
    let (earlier, call) = {
        let mut state = presses();
        let (next, earlier, call) = state.call(now, repeat, lifted);
        *state = next;
        (earlier, call)
    };
    if let Some(press) = last.filter(|_| earlier) {
        toggle(press);
    }
    match (call, repeat) {
        (Call::Press, _) => toggle(now),
        (Call::Unsettled, Some(repeat)) => {
            // On the calls' own main context, after everything that waits
            // there: a repeat that has arrived by then is counted first.
            let timer = glib::timeout_source_new(
                repeat.hold_back(),
                None,
                glib::Priority::DEFAULT_IDLE,
                move || {
                    let press = {
                        let mut state = presses();
                        let (next, press) = state.settle(now);
                        *state = next;
                        press
                    };
                    if press {
                        toggle(now);
                    }
                    glib::ControlFlow::Break
                },
            );
            timer.attach(Some(&glib::MainContext::ref_thread_default()));
        }
        _ => {}
    }
    call
}

/// How long after the last Toggle call, a repeat included, a paste waits
/// where GNOME doesn't say which modifiers are down. Without a repeat the
/// letter came up within the repeat delay, and the modifier gets its grace
/// after that: people often let go of it a moment later.
fn bus_grace(delay: Option<Duration>) -> Duration {
    delay.map_or(MODIFIER_GRACE, |delay| delay + MODIFIER_GRACE)
}

/// Whether a press over D-Bus still counts as held: unknown once its grace
/// has passed, which holds back no paste.
fn bus_held(last: Option<Instant>, now: Instant, delay: Option<Duration>) -> Option<bool> {
    (now.saturating_duration_since(last?) < bus_grace(delay)).then_some(true)
}

/// Where the shortcut's command can't call VOCO it runs `voco --toggle`,
/// with no release to wait for either: a paste waits this long after it, or
/// after its last repeat, for the chord's keys to come up (AGENTS.md,
/// Delivery).
const COMMAND_GRACE: Duration = Duration::from_millis(400);
/// Each `voco --toggle` is a snap launch, about 150 ms on an idle machine and
/// longer while GNOME starts one per repeat, so repeats reach VOCO late and
/// unevenly: the gap between the press's and the first repeat's can exceed
/// the repeat delay by a few hundred milliseconds.
const COMMAND_LAUNCH_MARGIN: Duration = Duration::from_millis(400);
/// The last `voco --toggle`, a held chord's repeats included.
static COMMAND_PRESS: Mutex<Option<Instant>> = Mutex::new(None);

/// How long after one `voco --toggle` the next is a repeat, and a paste waits
/// for the keys to come up: the repeat delay and the launch margin.
fn command_window(delay: Option<Duration>) -> Option<Duration> {
    delay.map(|delay| delay + COMMAND_LAUNCH_MARGIN)
}

fn command_grace(delay: Option<Duration>) -> Duration {
    command_window(delay).map_or(COMMAND_GRACE, |window| COMMAND_GRACE.max(window))
}

/// Within `window` of the last press or repeat; never without a window.
fn within_repeat(last: Option<Instant>, now: Instant, window: Option<Duration>) -> bool {
    match (last, window) {
        (Some(last), Some(window)) => now.saturating_duration_since(last) < window,
        _ => false,
    }
}

/// A `voco --toggle` reached the snap. False for a held chord's repeat, which
/// GNOME's shortcut runs too: it doesn't toggle.
pub fn note_command_press() -> bool {
    let now = Instant::now();
    let mut last = COMMAND_PRESS
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    let repeat = within_repeat(*last, now, command_window(repeat_delay()));
    *last = Some(now);
    !repeat
}

/// This route reports no release, so where GNOME's keyboard connection
/// doesn't say which modifiers are down (portal_keys.rs), a press counts as
/// held for the keyboard's repeat delay and the modifier's grace after its
/// last call (AGENTS.md, Delivery). Keys sent while Super or Alt is down make
/// another chord, which pastes nothing, so a paste that outwaits its bound
/// sends none. Unknown without a press, or once its grace has passed.
pub fn keys_held() -> Option<bool> {
    let command = *COMMAND_PRESS
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner());
    if command.is_some_and(|at| at.elapsed() < command_grace(repeat_delay())) {
        return Some(true);
    }
    bus_held(presses().last(), Instant::now(), repeat_delay())
}

/// VOCO's GNOME shortcut exists for `hotkey`, with VOCO's command. It
/// toggles only the snap: beside a package it is one a snap left.
pub fn present(hotkey: &str) -> bool {
    crate::confinement::is_snap()
        && Chord::of(hotkey).is_some_and(|chord| custom::present(&chord.gtk_accelerator()))
}

/// VOCO's GNOME shortcut, added or moved to `hotkey`'s keys, or the reason
/// it wasn't: something else in GNOME uses them, or GNOME can't hold them.
/// GNOME's keyboard shortcuts ask nobody, so neither does this.
pub fn hold(hotkey: &str) -> Result<(), String> {
    if !available() {
        return Err(
            "VOCO keeps a GNOME keyboard shortcut only in the snap on GNOME Wayland.".into(),
        );
    }
    let chord = Chord::of(hotkey)
        .ok_or_else(|| {
            format!("GNOME's keyboard shortcuts can't hold {hotkey}. Choose another shortcut.")
        })?
        .gtk_accelerator();
    custom::add(&chord, hotkey)?;
    note_added();
    Ok(())
}

/// The chord `hold_shifted` last asked GNOME for.
static SHIFTED: Mutex<Option<String>> = Mutex::new(None);

/// Holds VOCO's GNOME shortcut with Shift too while `dictating`, where GNOME
/// lists it. A press that lands as words go out finds VOCO's own Shift down,
/// which made it a chord nothing held: the app got its letter, and the
/// microphone stayed on. The rest of the time that chord isn't VOCO's.
pub fn hold_shifted(dictating: bool) {
    if !available() {
        return;
    }
    let wanted = custom::binding()
        .filter(|_| dictating)
        .and_then(|binding| Chord::of(&hotkey_from_accelerator(&binding)?)?.shifted())
        .map(|chord| chord.gtk_accelerator());
    let mut shifted = SHIFTED.lock().unwrap_or_else(|error| error.into_inner());
    if *shifted == wanted {
        return;
    }
    // Something else uses those keys: the plain shortcut still works.
    if let Err(error) = custom::hold_shifted(wanted.as_deref()) {
        log::debug!("GNOME doesn't hold VOCO's shortcut with Shift: {error}");
    }
    *shifted = wanted;
}

/// VOCO ends, perhaps in the middle of a dictation, as Quit VOCO lets it: the
/// chord with Shift is given back. GNOME would keep it until VOCO's next start,
/// and each press of it would run `voco --toggle` with no VOCO to reach. The
/// process ends next, so this waits until GNOME's settings are written, but
/// never long for a settings service that doesn't answer.
pub fn end() {
    if !available() {
        return;
    }
    let (written, wait) = std::sync::mpsc::channel();
    std::thread::spawn(move || {
        let _ = custom::hold_shifted(None);
        gio::Settings::sync();
        let _ = written.send(());
    });
    let _ = wait.recv_timeout(Duration::from_secs(2));
}

fn config_file(name: &str) -> Option<std::path::PathBuf> {
    crate::config::AppConfig::config_dir_without_migration()
        .ok()
        .map(|dir| dir.join(name))
}

fn exists(name: &str) -> bool {
    config_file(name).is_some_and(|path| path.exists())
}

fn note_added() {
    if let Some(path) = config_file(ADDED_FILE).filter(|path| !path.exists()) {
        if let Err(error) = crate::config::atomic_write(&path, "") {
            log::warn!("Could not record that VOCO added its GNOME shortcut: {error}");
        }
    }
}

fn drop_portal_records() {
    for path in PORTAL_RECORDS.into_iter().filter_map(config_file) {
        let _ = std::fs::remove_file(path);
    }
}

/// For Reset: VOCO's GNOME shortcut goes with the settings, and setup adds
/// it again.
pub fn forget() {
    drop_portal_records();
    if let Some(path) = config_file(ADDED_FILE) {
        let _ = std::fs::remove_file(path);
    }
    // The entry outlives the session that added it.
    if crate::confinement::is_snap() && custom::listed() {
        custom::remove();
    }
}

/// After a change of shortcut was saved: where GNOME's keyboard shortcuts
/// don't hold it, as in an X11 session, VOCO's entry there still has the old
/// keys. GNOME would go on toggling VOCO with them, and the next start on
/// GNOME Wayland would take them for keys changed in GNOME Settings and save
/// them over the new ones. So the entry goes, and that start adds one for the
/// saved shortcut. One the person removed isn't listed, and stays removed.
pub fn drop_outdated(hotkey: &str) {
    if crate::confinement::is_snap() && !available() && custom::listed() && !present(hotkey) {
        forget();
    }
}

/// What a start does about VOCO's entry in GNOME's keyboard shortcuts.
#[derive(Debug, PartialEq, Eq)]
enum AtStart {
    /// Setup isn't complete and will add it, or VOCO added it on this
    /// installation before: one removed since, in GNOME Settings, stays removed.
    Nothing,
    /// It is there, or was and the person removed it, from a VOCO before
    /// this one kept a note: only the note is due.
    Note,
    /// Setup is complete and VOCO never added one here: an earlier VOCO's
    /// setup could finish without the shortcut, or held it through GNOME's
    /// portal.
    Add,
}

/// `removed_since` says an earlier VOCO recorded adding a custom shortcut, on
/// a GNOME without the shortcut portal, and GNOME lists none now.
fn at_start(setup_complete: bool, noted: bool, listed: bool, removed_since: bool) -> AtStart {
    if !setup_complete || noted {
        AtStart::Nothing
    } else if listed || removed_since {
        AtStart::Note
    } else {
        AtStart::Add
    }
}

/// VOCO before 2026.0.73 added the snap's shortcut only from a button its
/// setup didn't wait for, and from 2026.0.70 held it on GNOME 48 and later
/// through GNOME's GlobalShortcuts portal, whose dialog the person answered
/// for those keys. So an installation whose setup is complete and that never
/// had VOCO's GNOME shortcut gets it at a start, once: with the keys taken
/// meanwhile the start says so, and the next one tries again. GNOME 46 wrote
/// the portal's record beside its custom shortcut, and one removed there in
/// GNOME Settings stays removed.
fn add_once(hotkey: &str) {
    let setup_complete =
        crate::config::AppConfig::load().is_ok_and(|config| config.onboarding_completed);
    let listed = custom::listed();
    let removed_since = setup_complete
        && !listed
        && exists(PORTAL_RECORDS[0])
        && !crate::portal_keys::gnome_has_shortcut_portal();
    match at_start(setup_complete, exists(ADDED_FILE), listed, removed_since) {
        AtStart::Nothing => {}
        AtStart::Note => {
            note_added();
            drop_portal_records();
        }
        AtStart::Add => match hold(hotkey) {
            Ok(()) => {
                log::info!("VOCO added {hotkey} to GNOME's keyboard shortcuts");
                drop_portal_records();
            }
            Err(error) => {
                log::warn!("VOCO's shortcut isn't in GNOME's keyboard shortcuts: {error}");
                crate::send_notification("Your shortcut can't reach VOCO yet", &error);
            }
        },
    }
}

/// A saved change of shortcut: VOCO's GNOME shortcut takes the new keys
/// first, added if GNOME lists none, and GNOME refusing them, because
/// something else uses them, refuses the change. Nothing to do outside the
/// snap on GNOME Wayland, or when it already has them.
pub fn keep_in_step(hotkey: &str) -> Result<(), String> {
    if !available() || present(hotkey) {
        return Ok(());
    }
    hold(hotkey)
}

thread_local! {
    /// Kept for the process's life, so its change signal stays connected.
    static WATCHED: std::cell::RefCell<Option<gio::Settings>> = const { std::cell::RefCell::new(None) };
    /// GNOME's keyboard settings, kept for the same reason.
    static KEYBOARD: std::cell::RefCell<Option<gio::Settings>> = const { std::cell::RefCell::new(None) };
}

/// GNOME Settings, under Keyboard, changes the keys of VOCO's shortcut:
/// VOCO's config follows, so its labels name the keys GNOME listens for.
/// Keys VOCO can't take are left alone, and Settings then offers its own.
fn follow(binding: &str) {
    let Some(hotkey) = hotkey_from_accelerator(binding) else {
        return;
    };
    if let Some(app) = APP.get() {
        crate::follow_gnome_shortcut(app, hotkey);
    }
}

/// What a start does with VOCO's entries in GNOME's keyboard shortcuts.
/// `launchers` are where snapd puts the snap's `voco`.
fn start(hotkey: &str, launchers: &[&str]) {
    if crate::confinement::is_snap() {
        // GNOME runs both entries in its X11 session too. The one with Shift
        // is from a VOCO that ended in the middle of a dictation.
        custom::update_command();
        let _ = custom::hold_shifted(None);
    } else if !launchers
        .iter()
        .any(|path| std::path::Path::new(path).exists())
    {
        custom::remove_left_by_snap();
    }
    if available() {
        add_once(hotkey);
    }
}

/// At startup, on GTK's thread and once the tray state exists, which a
/// followed change of keys is saved through: give VOCO's GNOME shortcut this
/// VOCO's command, add it where an earlier VOCO's setup left none, and follow
/// its keys. A package takes away the one a removed snap left.
pub fn setup(app: &tauri::AppHandle, hotkey: &str) {
    let _ = APP.set(app.clone());
    start(hotkey, &["/snap/bin/voco", "/var/lib/snapd/snap/bin/voco"]);
    if !available() {
        return;
    }
    if let Some(keyboard) = keyboard() {
        KEYBOARD.with(|kept| *kept.borrow_mut() = Some(follow_repeat(keyboard)));
    }
    if let Some(binding) = custom::binding() {
        follow(&binding);
    }
    if let Some(settings) = custom::watch(follow) {
        WATCHED.with(|watched| *watched.borrow_mut() = Some(settings));
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// GNOME's default keyboard repeat, or with another delay.
    fn repeat_after(delay_ms: u64) -> Option<Repeat> {
        Some(Repeat {
            delay: Duration::from_millis(delay_ms),
            interval: Duration::from_millis(30),
        })
    }

    #[test]
    fn a_press_over_the_bus_holds_back_pastes_for_the_modifiers_grace() {
        let delay = Some(Duration::from_millis(500));
        let pressed = Instant::now();
        let at = |ms: u64| pressed + Duration::from_millis(ms);
        // No release ever comes: held through the repeat delay, when a held
        // chord would have repeated, and the modifier's 400 ms after it.
        assert_eq!(bus_held(Some(pressed), at(0), delay), Some(true));
        assert_eq!(bus_held(Some(pressed), at(899), delay), Some(true));
        assert_eq!(bus_held(Some(pressed), at(900), delay), None);
        // A repeat moves the wait on: the chord was still down then.
        assert_eq!(bus_held(Some(at(800)), at(1699), delay), Some(true));
        assert_eq!(bus_held(Some(at(800)), at(1700), delay), None);
        // A keyboard that doesn't repeat: the grace alone.
        assert_eq!(bus_held(Some(pressed), at(399), None), Some(true));
        assert_eq!(bus_held(Some(pressed), at(400), None), None);
        assert_eq!(bus_held(None, at(0), delay), None);
    }

    /// When the presses among GNOME's `Toggle` calls at these times, in
    /// milliseconds, toggle, with GNOME's word on the modifiers at each. The
    /// timer of a call left open runs on time, before a later call.
    fn toggles(calls: &[u64], repeat: Option<Repeat>, lifted: Option<bool>) -> Vec<u64> {
        let start = Instant::now();
        let at = |ms: u64| start + Duration::from_millis(ms);
        let hold_back = repeat.map_or(0, |repeat| repeat.hold_back().as_millis() as u64);
        let mut state = Presses::default();
        let mut open: Option<u64> = None;
        let mut toggled = Vec::new();
        for ms in calls.iter().copied().map(Some).chain([None]) {
            if let Some(left) = open.filter(|left| ms.is_none_or(|ms| left + hold_back <= ms)) {
                open = None;
                let (next, press) = state.settle(at(left));
                state = next;
                if press {
                    toggled.push(left + hold_back);
                }
            }
            let Some(ms) = ms else { break };
            let (next, _, call) = state.call(at(ms), repeat, lifted);
            state = next;
            match call {
                Call::Press => toggled.push(ms),
                Call::Unsettled => open = Some(ms),
                Call::SamePress | Call::Repeat => {}
            }
        }
        toggled
    }

    /// The calls of a chord pressed at `from` and held for `hold`.
    fn held(from: u64, delay: u64, interval: u64, hold: u64) -> Vec<u64> {
        std::iter::once(from)
            .chain((from + delay..=from + hold).step_by(interval as usize))
            .collect()
    }

    #[test]
    fn presses_over_the_bus_toggle_and_their_repeats_dont() {
        // A held press and GNOME's repeats, the next press once the chord
        // came up, and a quick one after it, well before a repeat could come.
        let mut calls = held(0, 500, 30, 600);
        calls.extend([1_800, 2_050]);
        assert_eq!(toggles(&calls, repeat_after(500), None), [0, 1_800, 2_050]);
    }

    #[test]
    fn a_chord_held_for_seconds_toggles_once_and_keeps_its_paste_waiting() {
        // What GNOME 50 did with Super+X held for 2 s: the press, a first
        // repeat 504 ms later, then one about every 30 ms.
        let repeat = repeat_after(500);
        let mut calls = held(0, 504, 30, 2_000);
        let last = *calls.last().unwrap();
        // GNOME reports the modifier down throughout, where it reports.
        for lifted in [None, Some(false)] {
            assert_eq!(toggles(&calls, repeat, lifted), [0]);
        }
        // A stall between two repeats, short of a first repeat's wait, is
        // still the train. Let go, the next press toggles.
        calls.extend([last + 300, last + 1_300]);
        assert_eq!(toggles(&calls, repeat, None), [0, last + 1_300]);

        let start = Instant::now();
        let at = |ms: u64| start + Duration::from_millis(ms);
        let delay = Some(Duration::from_millis(500));
        let repeating = Presses::Repeating { last: at(last) };
        assert_eq!(
            bus_held(repeating.last(), at(last + 899), delay),
            Some(true)
        );
        assert_eq!(bus_held(repeating.last(), at(last + 900), delay), None);
        // So does a call still open: the chord was down when it came.
        let open = Presses::Unsettled { at: at(last) };
        assert_eq!(bus_held(open.last(), at(last + 899), delay), Some(true));
    }

    #[test]
    fn a_second_press_counts_however_soon_it_follows() {
        // Start then stop, or stop then start, without GNOME's word on the
        // modifiers: every press toggles, and one that could be a first
        // repeat waits only for the hold-back. A press 400 to 600 ms after
        // the last did nothing, and a microphone stayed open.
        let repeat = repeat_after(500);
        for gap in (130..=3_000).step_by(10) {
            let second = if (350..750).contains(&gap) {
                gap + 280
            } else {
                gap
            };
            assert_eq!(toggles(&[0, gap], repeat, None), [0, second], "{gap} ms");
            // Pressed and held, each still counts once.
            let mut calls = vec![0];
            calls.extend(held(gap, 500, 30, 2_000));
            assert_eq!(toggles(&calls, repeat, None), [0, second], "{gap} ms, held");
        }
        // At any pace, none goes unanswered.
        for pace in (300..=1_200).step_by(50) {
            let calls: Vec<u64> = (0..6).map(|press| press * pace).collect();
            assert_eq!(toggles(&calls, repeat, None).len(), 6, "every {pace} ms");
        }
        // Once GNOME saw the modifier up in between, as GNOME 50 says during
        // a dictation, a press toggles at once.
        assert_eq!(
            toggles(&[0, 500, 1_000], repeat, Some(true)),
            [0, 500, 1_000]
        );
    }

    #[test]
    fn a_third_press_during_the_hold_back_is_read_as_a_repeat() {
        // Nothing tells two presses that close from a held chord's first two
        // repeats, and a repeat taken for a press opens the microphone by
        // itself. After the hold-back a third press counts like any other.
        let repeat = repeat_after(500);
        assert_eq!(toggles(&[0, 500, 779], repeat, None), [0]);
        assert_eq!(toggles(&[0, 500, 780], repeat, None), [0, 780, 780]);
        assert_eq!(toggles(&[0, 500, 900], repeat, None), [0, 780, 1_180]);
    }

    #[test]
    fn a_chord_let_go_right_after_its_first_repeat_reads_as_two_presses() {
        // The one hold that still toggles twice: let go within one repeat
        // interval of the repeat delay, 500 to 530 ms after the press. Its
        // calls are those of two presses half a second apart, and taking
        // those for one left a microphone open. The next repeat settles it.
        let repeat = repeat_after(500);
        assert_eq!(held(0, 500, 30, 529), [0, 500]);
        assert_eq!(toggles(&held(0, 500, 30, 529), repeat, None), [0, 780]);
        assert_eq!(toggles(&held(0, 500, 30, 530), repeat, None), [0]);
        // Where GNOME says the modifier stayed down, as GNOME 50 does while a
        // dictation's typing session is open, it was held: a long press to
        // stop starts no other dictation. A second letter under a modifier
        // kept down reads the same there, and is lost.
        for first in [400, 500, 599] {
            assert_eq!(toggles(&[0, first], repeat, Some(false)), [0], "{first} ms");
        }
        // Too far off a first repeat's time for that, what follows says.
        for (ms, toggled) in [(399, 679), (600, 880)] {
            assert_eq!(toggles(&[0, ms], repeat, Some(false)), [0, toggled]);
            assert_eq!(toggles(&[0, ms, ms + 30], repeat, Some(false)), [0]);
        }
    }

    #[test]
    fn a_press_of_any_length_toggles_once_with_a_short_repeat_delay() {
        // With the delay as short as an ordinary press, one let go right
        // after its first repeat is no rare case: with 200 ms, each press of
        // 200 to 230 ms started a dictation and stopped it again, or stopped
        // one and opened the microphone for another. GNOME Settings offers
        // delays from 100 ms and repeats up to 110 ms apart.
        for delay in [100, 130, 150, 200, 250, 300, 350, 399] {
            for interval in [10, 30, 110] {
                let repeat = Some(Repeat {
                    delay: Duration::from_millis(delay),
                    interval: Duration::from_millis(interval),
                });
                for hold in 20..=1_000 {
                    let calls = held(0, delay, interval, hold);
                    for lifted in [None, Some(false)] {
                        assert_eq!(
                            toggles(&calls, repeat, lifted),
                            [0],
                            "{delay} ms, then every {interval} ms, held {hold} ms"
                        );
                    }
                }
            }
            // The first repeat as early and as late as GNOME 46 sent one on
            // a computer at work, and a chord let go right after it.
            for first in [delay - 19, delay + 16] {
                assert_eq!(toggles(&[0, first], repeat_after(delay), None), [0]);
            }
        }
        // On a busy one it comes later than that, and the next still says.
        assert_eq!(toggles(&[0, 420, 450, 480], repeat_after(200), None), [0]);
    }

    #[test]
    fn a_held_chord_toggles_once_on_a_busy_computer() {
        // A repeat comes early or late by its window, and the next late by
        // the hold-back.
        let repeat = repeat_after(500);
        for first in [350, 400, 500, 600, 749] {
            for next in [30, 130, 279] {
                let mut calls = vec![0, first];
                calls.extend((first + next..first + next + 600).step_by(30));
                assert_eq!(
                    toggles(&calls, repeat, None),
                    [0],
                    "a first repeat at {first} ms, the next {next} ms later"
                );
            }
        }
        // As a D-Bus service heard them from GNOME 46, with three programs
        // taking each processor.
        for calls in [
            &[195, 655, 838, 864, 944, 1_041, 1_089, 1_180, 1_336, 1_368][..],
            &[86, 697, 719, 895, 946, 1_027, 1_040, 1_082, 1_172, 1_201],
            &[249, 633, 740, 752, 802, 830, 1_034, 1_140, 1_187, 1_230],
            &[150, 724, 895, 952, 977, 1_157, 1_260, 1_357, 1_420],
            &[166, 717, 973, 1_099, 1_310, 1_420, 1_581],
            &[277, 1_010, 1_125, 1_183, 1_500, 1_552, 1_553],
        ] {
            let from_the_press: Vec<u64> = calls.iter().map(|ms| ms - calls[0]).collect();
            assert_eq!(
                toggles(&from_the_press, repeat, None),
                [0],
                "{from_the_press:?}"
            );
        }
    }

    #[test]
    fn slow_and_fast_repeat_settings_keep_both_rules() {
        // The least and the most GNOME Settings offers, then what only
        // gsettings sets.
        for (delay, interval) in [
            (100, 10),
            (100, 110),
            (200, 30),
            (1_000, 30),
            (1_000, 110),
            (300, 1),
            (500, 600),
            (2_000, 500),
        ] {
            let repeat = Some(Repeat {
                delay: Duration::from_millis(delay),
                interval: Duration::from_millis(interval),
            });
            let name = format!("{delay} ms, then every {interval} ms");
            assert_eq!(
                toggles(&held(0, delay, interval, 6_000), repeat, None),
                [0],
                "{name}"
            );
            // A second press counts once it can't be the first one again,
            // held or not: its own first repeat is no sign that it was one.
            // At the first repeat's time only a repeat delay longer than an
            // ordinary press, and than the wait for what follows, tells it.
            let told = delay >= 400 && delay > interval + 100;
            for gap in (interval + 100..=4_000).step_by(50) {
                if !told && delay <= gap + 100 && gap < delay.max(interval) + 100 {
                    assert_eq!(toggles(&[0, gap], repeat, None), [0], "{name}, {gap} ms");
                    continue;
                }
                let mut calls = vec![0];
                calls.extend(held(gap, delay, interval, 6_000));
                for calls in [&[0, gap][..], &calls] {
                    assert_eq!(
                        toggles(calls, repeat, None).len(),
                        2,
                        "{name}, {gap} ms apart, {} calls",
                        calls.len()
                    );
                }
            }
        }
    }

    /// Every state against every kind of call, as
    /// `specs/tla/ShortcutPresses.tla` lists them, at GNOME's default repeat
    /// of 500 ms and 30 ms: the windows are [0, 130) for the same press or a
    /// train, [350, 750) for a first repeat and [0, 400) for the next.
    #[test]
    fn the_presses_decide_every_call_in_every_state() {
        use Call::{Press, Repeat as Held, SamePress, Unsettled as Open};
        let repeat = repeat_after(500);
        let start = Instant::now();
        let at = |ms: u64| start + Duration::from_millis(ms);
        let pressed = |ms| Presses::Pressed {
            at: at(ms),
            seen: at(ms),
        };
        let heard_again = |ms, seen| Presses::Pressed {
            at: at(ms),
            seen: at(seen),
        };
        let repeating = |ms| Presses::Repeating { last: at(ms) };
        let open = |ms| Presses::Unsettled { at: at(ms) };

        // No call yet: a press, whatever GNOME says of the modifiers.
        for lifted in [None, Some(false), Some(true)] {
            assert_eq!(
                Presses::Idle.call(at(0), repeat, lifted),
                (pressed(0), false, Press)
            );
        }

        // After a press at 1000 ms.
        for (ms, call, next) in [
            // At once: the same press, its first repeat still due from 1000.
            (1_000, SamePress, pressed(1_000)),
            (1_129, SamePress, heard_again(1_000, 1_129)),
            // Too late for that and too early for a repeat: another press.
            (1_130, Press, pressed(1_130)),
            (1_349, Press, pressed(1_349)),
            // Where the first repeat comes, and a second press can.
            (1_350, Open, open(1_350)),
            (1_749, Open, open(1_749)),
            // The chord went silent: a press.
            (1_750, Press, pressed(1_750)),
        ] {
            assert_eq!(
                pressed(1_000).call(at(ms), repeat, None),
                (next, false, call),
                "{ms} ms"
            );
        }
        // The same press heard again keeps counting from the press.
        let again = heard_again(1_000, 1_100);
        for (ms, call, next) in [
            // One more that follows it as closely is that press still.
            (1_229, SamePress, heard_again(1_000, 1_229)),
            (1_230, Press, pressed(1_230)),
            (1_500, Open, open(1_500)),
        ] {
            assert_eq!(
                again.call(at(ms), repeat, None),
                (next, false, call),
                "{ms} ms"
            );
        }
        // Heard again until the first repeat is due, a call that follows as
        // closely is a repeat.
        assert_eq!(
            heard_again(1_000, 1_350).call(at(1_400), repeat, None),
            (repeating(1_400), false, Held)
        );
        assert_eq!(again.last(), Some(at(1_100)));

        // After a repeat at 1000 ms: the train, a stall short of a first
        // repeat's wait included, then a press.
        for (ms, call, next) in [
            (1_000, Held, repeating(1_000)),
            (1_030, Held, repeating(1_030)),
            (1_399, Held, repeating(1_399)),
            (1_400, Press, pressed(1_400)),
            (9_000, Press, pressed(9_000)),
        ] {
            assert_eq!(
                repeating(1_000).call(at(ms), repeat, None),
                (next, false, call),
                "{ms} ms"
            );
        }

        // After a call left open at 1000 ms: whatever follows it before its
        // timer runs shows a held chord, also when the timer runs late.
        for ms in [1_000, 1_030, 1_279, 1_500] {
            assert_eq!(
                open(1_000).call(at(ms), repeat, None),
                (repeating(ms), false, Held),
                "{ms} ms"
            );
        }
        // Its timer makes it a press, whose own first repeat is due from it.
        assert_eq!(open(1_000).settle(at(1_000)), (pressed(1_000), true));
        // A timer whose call was settled before, or is another, does nothing.
        for state in [Presses::Idle, pressed(1_000), repeating(1_030), open(1_500)] {
            assert_eq!(state.settle(at(1_000)), (state, false));
        }

        // GNOME saw every modifier up since the last call, or the keyboard
        // doesn't repeat: a press from any state, at any time. One left open
        // before it was a press too, since no repeat followed it.
        for state in [pressed(1_000), again, repeating(1_000), open(1_000)] {
            let earlier = state == open(1_000);
            for ms in [1_000, 1_030, 1_500] {
                let press = (pressed(ms), earlier, Press);
                assert_eq!(state.call(at(ms), repeat, Some(true)), press);
                assert_eq!(state.call(at(ms), None, None), press);
            }
        }

        // The repeat delay is as short as an ordinary press: a call within
        // 100 ms of the first repeat's time is that repeat. The timing
        // decides every other.
        let short = repeat_after(200);
        for (ms, call, next) in [
            (1_129, Held, repeating(1_129)),
            (1_130, Held, repeating(1_130)),
            (1_299, Held, repeating(1_299)),
            (1_300, Open, open(1_300)),
            (1_449, Open, open(1_449)),
            (1_450, Press, pressed(1_450)),
        ] {
            assert_eq!(
                pressed(1_000).call(at(ms), short, None),
                (next, false, call),
                "{ms} ms"
            );
        }
        // So it is with any delay where GNOME says the modifier stayed down.
        for state in [pressed(1_000), again, repeating(1_000), open(1_000)] {
            for ms in [1_000, 1_130, 1_399, 1_400, 1_599, 1_600, 1_750] {
                let first_repeat =
                    matches!(state, Presses::Pressed { .. }) && (1_400..1_600).contains(&ms);
                let expected = if first_repeat {
                    (repeating(ms), false, Held)
                } else {
                    state.call(at(ms), repeat, None)
                };
                assert_eq!(state.call(at(ms), repeat, Some(false)), expected);
            }
        }
    }

    #[test]
    fn a_press_delivered_twice_and_then_held_still_toggles_once() {
        // GNOME's default delay, a fast one, and the fastest GNOME Settings offers.
        for delay in [500, 200, 100] {
            for again in [5, 50, 100] {
                // The same press again at once, then the held chord's repeats.
                let mut calls = held(0, delay, 30, delay + 600);
                calls.push(again);
                calls.sort_unstable();
                assert_eq!(
                    toggles(&calls, repeat_after(delay), None),
                    [0],
                    "{delay} ms, again after {again} ms"
                );
            }
        }
    }

    #[test]
    fn a_train_after_a_call_taken_for_a_press_never_toggles_again() {
        // A held chord's repeat that comes outside its window reads as a
        // press: timing alone can't tell it, and it toggles. The repeats that
        // follow it 30 ms apart are the same chord and never toggle.
        let repeat = repeat_after(500);
        // When the held chord's first repeat came, and where its train
        // stalled: late, early because the delay was changed in GNOME
        // Settings after VOCO read it, and on time before a stall as long as
        // a first repeat's wait, or longer than the hold-back. Where GNOME
        // says the modifier stayed down, that first repeat is never open, and
        // the call after the stall toggles instead.
        for (name, first_repeat, stall, mistaken) in [
            ("a first repeat 260 ms late", 760, None, 760),
            ("a repeat delay changed to 250 ms", 250, None, 250),
            ("a stall of 450 ms in the train", 500, Some(800), 1_250),
            ("a stall of 450 ms at once", 500, Some(500), 780),
        ] {
            let mut calls = vec![0];
            let mut ms = first_repeat;
            while ms < 3_000 {
                calls.push(ms);
                ms += if stall == Some(ms) { 450 } else { 30 };
            }
            assert_eq!(toggles(&calls, repeat, None), [0, mistaken], "{name}");
            let mistaken = if stall == Some(500) { 950 } else { mistaken };
            assert_eq!(
                toggles(&calls, repeat, Some(false)),
                [0, mistaken],
                "{name}, the modifier down"
            );
        }
    }

    /// GNOME's keyboard shortcuts and VOCO's config in a folder of a test's
    /// own. Each session runs in a process of its own, since GSettings, the
    /// snap and the kind of session are all read from the environment.
    struct Desk(std::path::PathBuf);

    impl Desk {
        fn new(label: &str) -> Self {
            let folder = std::env::temp_dir()
                .join(format!("voco-gnome-desk-{label}-{}", std::process::id()));
            std::fs::create_dir_all(folder.join("config")).unwrap();
            std::fs::write(folder.join("launcher"), "").unwrap();
            let desk = Self(folder);
            desk.compile_schemas(std::path::Path::new(concat!(
                env!("CARGO_MANIFEST_DIR"),
                "/../../../packaging/snap/schemas"
            )));
            desk
        }

        fn compile_schemas(&self, schemas: &std::path::Path) {
            let compiled = std::process::Command::new("glib-compile-schemas")
                .arg(format!("--targetdir={}", self.0.display()))
                .arg(schemas)
                .status();
            assert!(compiled.expect("glib-compile-schemas").success());
        }

        /// `snap remove voco`, which can't reach GNOME's settings.
        fn remove_snap(&self) {
            std::fs::remove_file(self.0.join("launcher")).unwrap();
        }

        /// Runs `steps` in one session, and returns what GNOME holds after
        /// them: VOCO's keys, its command, and whether anything else is there.
        fn session(&self, snap: Option<&str>, kind: &str, steps: &[&str]) -> [String; 3] {
            let mut session = std::process::Command::new(std::env::current_exe().unwrap());
            session
                .args(["--exact", "gnome_shortcut::tests::desk_session"])
                .arg("--nocapture")
                .env("VOCO_DESK_STEPS", steps.join("\n"))
                .env("GSETTINGS_BACKEND", "keyfile")
                .env("GSETTINGS_SCHEMA_DIR", &self.0)
                .env("VOCO_DESK_LAUNCHER", self.0.join("launcher"))
                .env("XDG_CONFIG_HOME", self.0.join("config"))
                .env("XDG_CURRENT_DESKTOP", "ubuntu:GNOME")
                .env("XDG_SESSION_TYPE", kind)
                .env_remove("SNAP_INSTANCE_NAME")
                .env_remove("SNAP_NAME");
            if let Some(name) = snap {
                session.env("SNAP_NAME", name);
            }
            let output = session.output().unwrap();
            let printed = String::from_utf8_lossy(&output.stdout);
            let errors = String::from_utf8_lossy(&output.stderr);
            assert!(output.status.success(), "{printed}{errors}");
            let mut held = printed
                .lines()
                .filter_map(|line| line.strip_prefix("DESK "))
                .map(str::to_owned);
            std::array::from_fn(|_| held.next().expect("what GNOME holds"))
        }
    }

    impl Drop for Desk {
        fn drop(&mut self) {
            let _ = std::fs::remove_dir_all(&self.0);
        }
    }

    /// One session of a `Desk`; nothing in an ordinary run of the tests.
    #[test]
    fn desk_session() {
        let Ok(steps) = std::env::var("VOCO_DESK_STEPS") else {
            return;
        };
        let save = |hotkey: &str| {
            let config = crate::config::AppConfig {
                onboarding_completed: true,
                hotkey: hotkey.into(),
                ..Default::default()
            };
            config.save().unwrap();
        };
        for step in steps.lines() {
            let (step, text) = step.split_once(' ').unwrap_or((step, ""));
            match step {
                "setup" => {
                    hold(text).unwrap();
                    save(text);
                }
                // The person changes the shortcut in VOCO
                // (persist_config_patch), or resets it.
                "change" => {
                    keep_in_step(text).unwrap();
                    save(text);
                    drop_outdated(text);
                }
                "reset" => forget(),
                "dictate" => hold_shifted(true),
                "quit" => end(),
                // GNOME Settings, under Keyboard.
                "remove" => custom::remove(),
                // An entry's command as another VOCO, or a person, wrote it.
                "command" => custom::set_command_for_test(text),
                "start" => {
                    let launcher = std::env::var("VOCO_DESK_LAUNCHER").unwrap();
                    start(text, &[&launcher]);
                }
                "unclaimed" => assert!(!present(text), "claims {text}"),
                other => panic!("Unknown step: {other}"),
            }
        }
        println!("DESK {}", custom::binding().unwrap_or_default());
        println!("DESK {}", custom::command_of_voco().unwrap_or_default());
        println!("DESK {}", custom::other_paths_for_test());
    }

    #[test]
    fn a_start_gives_an_entry_of_an_earlier_voco_the_current_command() {
        let desk = Desk::new("upgrade");
        let [_, current, _] = desk.session(Some("voco"), "wayland", &["setup Super+X"]);
        let earlier = "sh -c 'dbus-send --session --print-reply --reply-timeout=2000 \
             --dest=com.sergiopesch.voco.Panel /com/sergiopesch/voco/Panel \
             com.sergiopesch.voco.Panel1.Toggle >/dev/null 2>&1 || /snap/bin/voco --toggle'";
        for (command, kind) in [
            (earlier, "wayland"),
            ("/snap/bin/voco --toggle", "wayland"),
            // GNOME runs the entry in its X11 session too.
            (earlier, "x11"),
        ] {
            let steps = [&format!("command {command}"), "start Super+X"];
            let started = desk.session(Some("voco"), kind, &steps);
            assert_eq!(started, ["<Super>x", &current, ""], "{command} on {kind}");
        }
        // One the person wrote stays theirs.
        let steps = ["command voco-wrapper --toggle", "start Super+X"];
        let [_, theirs, _] = desk.session(Some("voco"), "wayland", &steps);
        assert_eq!(theirs, "voco-wrapper --toggle");
    }

    #[test]
    fn a_voco_that_quits_during_a_dictation_gives_the_keys_with_shift_back() {
        let desk = Desk::new("quit");
        let steps = ["setup Super+X", "dictate", "quit"];
        let [keys, _, others] = desk.session(Some("voco"), "wayland", &steps);
        assert_eq!([&*keys, &*others], ["<Super>x", ""]);
    }

    #[test]
    fn a_shortcut_changed_in_an_x11_session_is_the_next_wayland_sessions() {
        let desk = Desk::new("x11");
        let snap = Some("voco");
        let held = |[keys, _, others]: [String; 3]| [keys, others];
        held(desk.session(snap, "wayland", &["setup Super+X", "dictate"]));
        // VOCO died in that dictation. A start in any session takes the keys
        // with Shift back, and leaves the shortcut where it is.
        let started = held(desk.session(snap, "x11", &["start Super+X"]));
        assert_eq!(started, ["<Super>x", ""]);
        // VOCO's own grab holds the new shortcut there. GNOME keeps no old
        // one, which would toggle beside it and be read back as newer.
        let changed = held(desk.session(snap, "x11", &["change Alt+D"]));
        assert_eq!(changed, ["", ""]);
        let next = held(desk.session(snap, "wayland", &["start Alt+D"]));
        assert_eq!(next, ["<Alt>d", ""]);
        // Reset takes the entry away there too, and setup adds it again.
        assert_eq!(held(desk.session(snap, "x11", &["reset"])), ["", ""]);
        // One the person removed in GNOME Settings stays removed.
        desk.session(snap, "wayland", &["setup Super+X", "remove"]);
        desk.session(snap, "x11", &["change Alt+D"]);
        let next = held(desk.session(snap, "wayland", &["start Alt+D"]));
        assert_eq!(next, ["", ""]);
    }

    #[test]
    fn a_package_never_counts_on_the_snaps_shortcut() {
        let desk = Desk::new("claim");
        desk.session(Some("voco"), "wayland", &["setup Super+X"]);
        // It calls the snap's command, which toggles no package.
        desk.session(None, "wayland", &["unclaimed Super+X"]);
        desk.session(None, "x11", &["unclaimed Super+X"]);
    }

    #[test]
    fn a_package_frees_the_keys_a_removed_snap_left_with_gnome() {
        let desk = Desk::new("leftover");
        let snap = Some("voco");
        let held = desk.session(snap, "wayland", &["setup Super+X", "dictate"]);
        // The snap is still there, so its shortcut still works.
        assert_eq!(desk.session(None, "wayland", &["start Super+X"]), held);
        desk.remove_snap();
        let theirs = ["command voco-wrapper --toggle", "start Super+X"];
        let [keys, command, _] = desk.session(None, "wayland", &theirs);
        assert_eq!([&*keys, &*command], ["<Super>x", "voco-wrapper --toggle"]);
        // Nothing is left for VOCO's own command to run.
        desk.session(snap, "wayland", &["setup Super+X", "dictate"]);
        let freed = desk.session(None, "wayland", &["start Super+X"]);
        assert_eq!(freed, ["", "", ""]);
    }

    #[test]
    fn a_package_starts_on_a_desktop_whose_settings_have_no_custom_shortcuts() {
        let desk = Desk::new("without");
        desk.remove_snap();
        // GLib ends a program that reads a key its schema doesn't have.
        std::fs::write(
            desk.0.join("desktop.gschema.xml"),
            r#"<schemalist>
                <schema id="org.gnome.settings-daemon.plugins.media-keys" path="/desk/">
                    <key name="home" type="as"><default>[]</default></key>
                </schema>
            </schemalist>"#,
        )
        .unwrap();
        desk.compile_schemas(&desk.0);
        let started = desk.session(None, "wayland", &["start Super+X"]);
        assert_eq!(started, ["", "", ""]);
    }

    /// The tests that set the process's keyboard repeat run one at a time.
    static REPEAT_IN_USE: Mutex<()> = Mutex::new(());

    #[test]
    fn a_call_left_open_toggles_from_its_timer_unless_a_repeat_came_first() {
        let _in_use = REPEAT_IN_USE
            .lock()
            .unwrap_or_else(|held| held.into_inner());
        // A first repeat can come 350 to 750 ms after a press, and the next
        // up to 260 ms after it.
        set_repeat(Some(Repeat {
            delay: Duration::from_millis(500),
            interval: Duration::from_millis(10),
        }));
        *presses() = Presses::Idle;
        let (toggled, toggles) = std::sync::mpsc::channel();
        let call = move || {
            let toggled = toggled.clone();
            note_bus_call(move |pressed| toggled.send(pressed).unwrap())
        };
        let wait = |ms| std::thread::sleep(Duration::from_millis(ms));
        let context = glib::MainContext::new();
        context
            .with_thread_default(|| {
                // Two presses 400 ms apart: both toggle, the second once its
                // timer has run, as of the moment it came.
                assert_eq!(call(), Call::Press);
                let first = toggles.try_recv().unwrap();
                wait(400);
                assert_eq!(call(), Call::Unsettled);
                assert!(toggles.try_recv().is_err());
                let opened = Instant::now();
                while opened.elapsed() < Duration::from_secs(5) && !context.iteration(false) {
                    wait(5);
                }
                assert!(opened.elapsed() >= Duration::from_millis(250));
                let second = toggles.try_recv().unwrap() - first;
                assert!(second >= Duration::from_millis(400) && second < opened - first);
                // A press held on a VOCO that was busy past the hold-back:
                // the repeat that waits for it is counted before the timer.
                wait(600);
                assert_eq!(call(), Call::Press);
                wait(400);
                assert_eq!(call(), Call::Unsettled);
                let repeated = call.clone();
                context.spawn_local(async move {
                    assert_eq!(repeated(), Call::Repeat);
                });
                wait(300);
                while context.iteration(false) {}
                assert_eq!(toggles.try_iter().count(), 1, "the press alone");
            })
            .unwrap();
        *presses() = Presses::Idle;
    }

    #[test]
    fn a_press_to_stop_held_past_the_repeat_delay_starts_no_other_dictation() {
        let _in_use = REPEAT_IN_USE
            .lock()
            .unwrap_or_else(|held| held.into_inner());
        let _typing = crate::portal_keys::TYPING_IN_USE
            .lock()
            .unwrap_or_else(|held| held.into_inner());
        const SUPER: u32 = 0x40;
        set_repeat(repeat_after(500));
        *presses() = Presses::Idle;
        let wait = |ms| std::thread::sleep(Duration::from_millis(ms));
        let (ours, _gnomes) = std::os::unix::net::UnixStream::pair().unwrap();
        let keyboard = std::sync::Arc::new(crate::portal_eis::Eis::connect(ours.into()).unwrap());
        keyboard.report_for_test(0);
        crate::portal_keys::dictate_with_for_test(keyboard.clone());
        keyboard.report_for_test(SUPER);
        let stopped = Instant::now();
        assert_eq!(note_bus_call(|_| {}), Call::Press);
        // Nothing was said, so the dictation ends under the held chord, and
        // one repeat comes before the chord is let go.
        crate::portal_keys::note_dictating(false);
        wait(450);
        assert_eq!(
            note_bus_call(|_| panic!("it started another dictation")),
            Call::Repeat,
            "{} ms after the press",
            stopped.elapsed().as_millis()
        );
        // A chord that is up keeps nothing open.
        let closed = || !crate::portal_keys::has_keyboard();
        keyboard.report_for_test(0);
        while !closed() {
            assert!(stopped.elapsed() < Duration::from_secs(5));
            wait(5);
        }

        // Nor does one held on once its first repeat's time is over.
        *presses() = Presses::Idle;
        crate::portal_keys::dictate_with_for_test(keyboard.clone());
        keyboard.report_for_test(SUPER);
        assert_eq!(note_bus_call(|_| {}), Call::Press);
        crate::portal_keys::note_dictating(false);
        assert!(!closed());
        wait(650);
        assert!(closed());

        // An ordinary press came up before the dictation ended, and a lock or
        // Quit waits for no chord.
        for (held, end) in [
            (0, (|| crate::portal_keys::note_dictating(false)) as fn()),
            (SUPER, crate::portal_keys::end),
        ] {
            *presses() = Presses::Idle;
            crate::portal_keys::dictate_with_for_test(keyboard.clone());
            assert_eq!(note_bus_call(|_| {}), Call::Press);
            keyboard.report_for_test(held);
            end();
            assert!(closed());
        }
        crate::portal_keys::note_dictating(false);
        *presses() = Presses::Idle;
    }

    #[test]
    fn a_keyboard_repeat_changed_in_gnome_settings_is_followed() {
        let _in_use = REPEAT_IN_USE
            .lock()
            .unwrap_or_else(|held| held.into_inner());
        // GNOME's own keyboard schema, which GTK's packages bring, on a
        // backend of this test's: nothing of the machine's settings is read
        // or written.
        let schema = gio::SettingsSchemaSource::default()
            .and_then(|source| source.lookup("org.gnome.desktop.peripherals.keyboard", true))
            .expect("GNOME's keyboard settings schema");
        let keyboard = follow_repeat(gio::Settings::new_full(
            &schema,
            Some(&gio::memory_settings_backend_new()),
            None,
        ));
        let changed = || {
            let context = gio::glib::MainContext::default();
            while context.iteration(false) {}
            repeat()
        };
        assert_eq!(repeat(), Some(DEFAULT_REPEAT));
        // The sliders in GNOME Settings, under Accessibility, Typing.
        keyboard.set_uint("delay", 250).unwrap();
        assert_eq!(
            changed(),
            Some(Repeat {
                delay: Duration::from_millis(250),
                interval: Duration::from_millis(30),
            })
        );
        // With that delay a press held 250 ms repeats, and is one press.
        for calls in [&[0, 250][..], &[0, 250, 280]] {
            assert_eq!(toggles(calls, repeat(), None), [0]);
        }
        keyboard.set_uint("repeat-interval", 60).unwrap();
        assert_eq!(
            changed().map(|repeat| repeat.interval),
            Some(Duration::from_millis(60))
        );
        // Repeat keys turned off: every call is then a press.
        keyboard.set_boolean("repeat", false).unwrap();
        assert_eq!(changed(), None);
    }

    #[test]
    fn without_keyboard_repeat_every_call_over_the_bus_is_a_press() {
        // No repeat can arrive, and no release ever does.
        let calls = [0, 300, 500, 800, 1_300, 1_500, 4_000];
        assert_eq!(toggles(&calls, None, None), calls);
        let start = Instant::now();
        let at = |ms: u64| start + Duration::from_millis(ms);
        let (state, _, _) = Presses::Idle.call(at(4_000), None, None);
        // The paste after the last one still waits out the modifier's grace.
        assert_eq!(bus_held(state.last(), at(4100), None), Some(true));
        assert_eq!(bus_held(state.last(), at(4500), None), None);
    }

    #[test]
    fn a_start_adds_the_shortcut_once_where_setup_left_none() {
        // (setup complete, noted, listed, removed since)
        // Setup still to finish: it adds the shortcut itself.
        assert_eq!(at_start(false, false, false, false), AtStart::Nothing);
        assert_eq!(at_start(false, false, true, false), AtStart::Nothing);
        // An earlier VOCO's setup finished without one, or GNOME's portal
        // held it: added now.
        assert_eq!(at_start(true, false, false, false), AtStart::Add);
        // An earlier VOCO's entry is there, as on GNOME 46: only noted.
        assert_eq!(at_start(true, false, true, false), AtStart::Note);
        // That VOCO added one on GNOME 46 and the person removed it since.
        assert_eq!(at_start(true, false, false, true), AtStart::Note);
        // Noted: whatever GNOME lists now is the person's choice.
        assert_eq!(at_start(true, true, false, false), AtStart::Nothing);
        assert_eq!(at_start(true, true, true, false), AtStart::Nothing);
    }

    #[test]
    fn a_command_shortcuts_repeats_never_toggle() {
        let start = Instant::now();
        let at = |ms| start + Duration::from_millis(ms);
        let window = command_window(Some(Duration::from_millis(500)));
        assert!(
            !within_repeat(None, at(0), window),
            "the first press toggles"
        );
        assert!(
            within_repeat(Some(at(0)), at(820), window),
            "the first repeat doesn't, even when its launch was slow"
        );
        assert!(within_repeat(Some(at(820)), at(850), window));
        assert!(
            !within_repeat(Some(at(850)), at(1_800), window),
            "a press after the release does"
        );
        assert!(
            !within_repeat(Some(at(0)), at(50), None),
            "no repeat, no filter"
        );
        assert_eq!(
            command_grace(Some(Duration::from_millis(500))),
            Duration::from_millis(900)
        );
        assert_eq!(command_grace(None), COMMAND_GRACE);
    }
}
