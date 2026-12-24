//! VOCO's shortcuts on KDE Plasma's Wayland session, held by KWin itself.
//!
//! A Wayland program can't grab a key, and VOCO has no companion on Plasma.
//! KWin takes shortcuts for programs over D-Bus, `org.kde.kglobalaccel`, as
//! every KDE app does, and asks nobody: it consumes the chord, so no `z`
//! reaches the app, and says when the chord is pressed and let go. VOCO
//! keeps the dictation shortcut and the fix there under one entry, VOCO, in
//! System Settings > Shortcuts, where the person can change either.
//!
//! VOCO asks who has the keys first and never takes them from anything:
//! KWin would store a refused shortcut as no shortcut, for good. So an
//! action that comes back without keys is one the person cleared, and stays
//! so until they choose a shortcut in VOCO. Each chord is taken with Shift
//! too, where that is free, since VOCO holds Shift while it pastes.
//!
//! Plasma on X11 uses VOCO's own grab, and the snap has no way to this bus
//! name.

use crate::shortcut_chord::{hotkey_from_qt, qt_key, QT_SHIFT};
use glib::variant::ToVariant;
use glib::{Variant, VariantTy};
use std::sync::atomic::{AtomicI32, Ordering};
use std::sync::{Mutex, MutexGuard, OnceLock};
use std::time::{Duration, Instant};
use webkit2gtk::gio;

const NAME: &str = "org.kde.kglobalaccel";
const PATH: &str = "/kglobalaccel";
const INTERFACE: &str = "org.kde.KGlobalAccel";
/// VOCO's entry. Not a desktop file's name, which KWin would launch by itself.
const COMPONENT: &str = "voco";
const TIMEOUT_MS: i32 = 1000;

// KGlobalAccel's flags for setShortcutKeys.
const SET_PRESENT: u32 = 2;
/// Set these keys, whatever System Settings stored for the action.
const NO_AUTOLOADING: u32 = 4;
const IS_DEFAULT: u32 = 8;

/// A chord pressed again this soon after KWin last spoke of it, with no
/// release in between, is a held key. Past it the release was lost.
const HELD: Duration = Duration::from_secs(1);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Action {
    Dictation,
    Fix,
}

impl Action {
    const ALL: [Self; 2] = [Self::Dictation, Self::Fix];

    fn unique(self) -> &'static str {
        match self {
            Self::Dictation => "dictation",
            Self::Fix => "fix",
        }
    }

    fn of(unique: &str) -> Option<Self> {
        Self::ALL
            .into_iter()
            .find(|action| action.unique() == unique)
    }

    /// The four names KGlobalAccel knows an action by; the last is the text
    /// System Settings shows.
    fn id(self) -> Vec<&'static str> {
        let text = match self {
            Self::Dictation => "Start or stop dictation",
            Self::Fix => "Fix the last dictation",
        };
        vec![COMPONENT, self.unique(), "VOCO", text]
    }

    /// The shortcut KWin holds for it now, as Qt writes one, or 0.
    fn held(self) -> &'static AtomicI32 {
        static HELD: [AtomicI32; 2] = [AtomicI32::new(0), AtomicI32::new(0)];
        &HELD[self as usize]
    }

    fn is_held(self) -> bool {
        self.held().load(Ordering::SeqCst) != 0
    }
}

/// Why KWin didn't take an action's keys.
#[derive(Debug, PartialEq, Eq)]
enum Refused {
    /// Something else has them.
    Taken,
    /// The person's own binding of a VOCO command does, which works as well.
    OwnCommand,
    /// KWin didn't answer.
    Unavailable,
}

/// What VOCO asked KWin for: the dictation shortcut it took or tried, None
/// while KWin's service isn't there. Never held as an event is delivered.
static ASKED: Mutex<Option<String>> = Mutex::new(None);
/// The shortcut to take once KWin's service appears.
static WANTED: Mutex<String> = Mutex::new(String::new());
static APP: OnceLock<tauri::AppHandle> = OnceLock::new();

fn lock<T>(mutex: &'static Mutex<T>) -> MutexGuard<'static, T> {
    mutex
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

fn is_plasma(desktop: &str) -> bool {
    desktop
        .split(':')
        .any(|name| name.eq_ignore_ascii_case("KDE"))
}

fn applies() -> bool {
    !crate::confinement::is_snap()
        && crate::is_wayland_session()
        && is_plasma(&crate::current_desktop())
}

/// KWin holds the dictation shortcut for VOCO, and consumes it.
pub fn holds_dictation() -> bool {
    Action::Dictation.is_held()
}

/// KWin holds the fix shortcut for VOCO, and consumes it.
pub fn holds_fix() -> bool {
    Action::Fix.is_held()
}

/// The keys KWin holds for the fix, which the person may have changed.
pub fn fix_keys() -> Option<String> {
    hotkey_from_qt(Action::Fix.held().load(Ordering::SeqCst))
}

fn call(method: &str, args: Variant, reply: Option<&str>) -> Option<Variant> {
    gio::bus_get_sync(gio::BusType::Session, gio::Cancellable::NONE)
        .ok()?
        .call_sync(
            Some(NAME),
            PATH,
            INTERFACE,
            method,
            Some(&args),
            reply.and_then(|reply| VariantTy::new(reply).ok()),
            gio::DBusCallFlags::NO_AUTO_START,
            TIMEOUT_MS,
            gio::Cancellable::NONE,
        )
        .ok()
}

/// Qt's key sequence of one chord, as it goes over D-Bus.
fn sequence(key: i32) -> (Vec<i32>,) {
    (vec![key, 0, 0, 0],)
}

/// Each shortcut's first chord, of an `a(ai)`.
fn first_keys(shortcuts: &Variant) -> Vec<i32> {
    shortcuts
        .iter()
        .filter_map(|keys| keys.child_value(0).iter().next()?.get::<i32>())
        .filter(|key| *key != 0)
        .collect()
}

/// The names of the action that has `key` now, none where nothing does.
fn holder_names(key: i32) -> Result<Vec<String>, Refused> {
    Ok(
        call("actionList", (sequence(key),).to_variant(), Some("(as)"))
            .ok_or(Refused::Unavailable)?
            .child_value(0)
            .get::<Vec<String>>()
            .unwrap_or_default(),
    )
}

/// Whether nothing has `key` now, VOCO's own actions aside.
fn holder(key: i32) -> Result<(), Refused> {
    read_holder(&holder_names(key)?)
}

/// Whether these names are VOCO's `action`.
fn is_ours(names: &[String], action: Action) -> bool {
    names.first().is_some_and(|name| name == COMPONENT)
        && names.get(1).is_some_and(|name| name == action.unique())
}

/// Whether `action` can have the Shift twin `key`: KWin gives one action no
/// keys that another has, VOCO's other one included.
fn twin_is_free(action: Action, key: i32) -> bool {
    holder_names(key).is_ok_and(|names| names.is_empty() || is_ours(&names, action))
}

fn read_holder(names: &[String]) -> Result<(), Refused> {
    match names.first() {
        None => Ok(()),
        Some(component) if component == COMPONENT => Ok(()),
        // System Settings names a command's entry by the command.
        Some(_)
            if names
                .iter()
                .any(|name| name.to_lowercase().contains("voco")) =>
        {
            Err(Refused::OwnCommand)
        }
        Some(_) => Err(Refused::Taken),
    }
}

/// The keys to take for a chord: with Shift too, for the letters and the
/// function keys, whose name Shift doesn't change.
fn chords(key: i32) -> Vec<i32> {
    let plain = key & 0x01ff_ffff;
    let named = plain >= 0x0100_0000 || (0x41..=0x5a).contains(&plain);
    let mut chords = vec![key];
    if named && key & QT_SHIFT == 0 {
        chords.push(key | QT_SHIFT);
    }
    chords
}

/// Which of an action's keys is its shortcut, the rest being its Shift twin:
/// VOCO's own, `known`, while it is there, and then the one without Shift.
/// Plasma keeps them in no particular order.
fn shown(keys: &[i32], known: i32) -> Option<i32> {
    let bare = || keys.iter().find(|key| *key & QT_SHIFT == 0);
    keys.iter()
        .find(|key| **key == known)
        .or_else(bare)
        .or(keys.first())
        .copied()
}

/// Has KWin hold `hotkey` for `action`, and answers the key it holds now:
/// `chosen` in VOCO just now, or else what System Settings stored. None when
/// the person cleared it there.
fn take(action: Action, hotkey: &str, chosen: bool) -> Result<Option<i32>, Refused> {
    let key = qt_key(hotkey).ok_or(Refused::Taken)?;
    let id = action.id();
    let stored = call("shortcutKeys", (id.clone(),).to_variant(), Some("(a(ai))"))
        .ok_or(Refused::Unavailable)?;
    if chosen || first_keys(&stored.child_value(0)).is_empty() {
        holder(key)?;
    }
    let mut keys = chords(key);
    keys.retain(|chord| *chord == key || twin_is_free(action, *chord));
    let keys: Vec<_> = keys.into_iter().map(sequence).collect();
    call("doRegister", (id.clone(),).to_variant(), None).ok_or(Refused::Unavailable)?;
    let set = |flags: u32| {
        call(
            "setShortcutKeys",
            (id.clone(), keys.clone(), flags).to_variant(),
            Some("(a(ai))"),
        )
        .ok_or(Refused::Unavailable)
    };
    set(IS_DEFAULT)?;
    let now = set(SET_PRESENT | if chosen { NO_AUTOLOADING } else { 0 })?;
    let held = shown(&first_keys(&now.child_value(0)), key);
    action.held().store(held.unwrap_or(0), Ordering::SeqCst);
    Ok(held)
}

/// Gives the action's keys up and forgets it in System Settings.
fn drop_action(action: Action) {
    if action.held().swap(0, Ordering::SeqCst) != 0 {
        call(
            "unregister",
            (COMPONENT, action.unique()).to_variant(),
            None,
        );
    }
}

fn take_fix(hotkey: &str, chosen: bool) {
    if !crate::fix_has_its_keys(hotkey) {
        return drop_action(Action::Fix);
    }
    if holds_fix() {
        return;
    }
    match take(Action::Fix, crate::FIX_HOTKEY, chosen) {
        Ok(Some(_)) => log::info!("KDE Plasma holds the fix shortcut for VOCO"),
        Ok(None) => log::info!("The fix shortcut was cleared in System Settings"),
        Err(Refused::Taken) => {
            crate::command_binding::fix_taken();
        }
        Err(refused) => log::info!("KDE Plasma holds no fix shortcut for VOCO: {refused:?}"),
    }
}

/// The dictation shortcut changed in VOCO, or was applied again. The error is
/// for the person: something else has these keys, and nothing changed.
pub fn sync(hotkey: &str) -> Result<(), String> {
    bring(hotkey, false)
}

/// The person chose the shortcut VOCO already has: that brings back keys that
/// were cleared in System Settings, or that something else had before.
pub fn choose_again(hotkey: &str) -> Result<(), String> {
    bring(hotkey, true)
}

fn bring(hotkey: &str, again: bool) -> Result<(), String> {
    if !applies() {
        return Ok(());
    }
    let mut asked = lock(&ASKED);
    *lock(&WANTED) = hotkey.to_owned();
    // Without KWin's service yet, `appeared` takes it.
    let Some(current) = asked.as_deref() else {
        return Ok(());
    };
    if current == hotkey && (!again || holds_dictation() && holds_fix()) {
        return Ok(());
    }
    let key = qt_key(hotkey)
        .ok_or_else(|| format!("KDE Plasma can't hold {hotkey}. Choose another shortcut."))?;
    if holder(key) == Err(Refused::Taken) {
        *lock(&WANTED) = current.to_owned();
        return Err(format!(
            "Something else in KDE Plasma uses {hotkey}. Choose another shortcut."
        ));
    }
    // Dictation is what the person chose there: the fix gives the keys up,
    // also where they are only its Shift twin or its keys in System Settings.
    if !crate::fix_has_its_keys(hotkey)
        || holder_names(key).is_ok_and(|names| is_ours(&names, Action::Fix))
    {
        drop_action(Action::Fix);
    }
    match take(Action::Dictation, hotkey, true) {
        Ok(Some(_)) => {}
        Ok(None) => log::warn!("KDE Plasma gave VOCO no {hotkey}"),
        Err(refused) => {
            // Their own command has the keys, or KWin is away: the old ones go.
            log::info!("KDE Plasma holds no {hotkey} for VOCO: {refused:?}");
            drop_action(Action::Dictation);
        }
    }
    *asked = Some(hotkey.to_owned());
    take_fix(hotkey, true);
    Ok(())
}

/// KWin's service is there, at VOCO's start or after KWin's own.
fn appeared() {
    let mut asked = lock(&ASKED);
    let hotkey = lock(&WANTED).clone();
    let setup_done =
        crate::config::AppConfig::load().is_ok_and(|config| config.onboarding_completed);
    // A new setup starts from VOCO's own shortcut, and one changed in VOCO where
    // KWin couldn't hear of it, as in an X11 session, is the person's last word.
    let chosen = !setup_done || moved_in_voco(&hotkey);
    let taken = match take(Action::Dictation, &hotkey, chosen) {
        Err(Refused::Taken) if chosen && setup_done => take(Action::Dictation, &hotkey, false),
        taken => taken,
    };
    match taken {
        Ok(Some(key)) => {
            log::info!("KDE Plasma holds the dictation shortcut for VOCO");
            follow(key, &hotkey);
        }
        Ok(None) => log::info!("The dictation shortcut was cleared in System Settings"),
        Err(refused) => {
            log::warn!("KDE Plasma holds no dictation shortcut for VOCO: {refused:?}")
        }
    }
    take_fix(&hotkey, false);
    *asked = Some(hotkey);
}

/// Whether VOCO's setting changed since KWin last had it. KWin keeps it as the
/// action's default, whatever the person sets in System Settings.
fn moved_in_voco(hotkey: &str) -> bool {
    let id = Action::Dictation.id();
    let known = call("defaultShortcutKeys", (id,).to_variant(), Some("(a(ai))"))
        .map(|keys| first_keys(&keys.child_value(0)))
        .unwrap_or_default();
    // Of two that differ by Shift alone, the one with it is the twin.
    let bare = known
        .iter()
        .find(|key| *key & QT_SHIFT == 0)
        .or(known.first());
    bare.is_some_and(|known| qt_key(hotkey).is_some_and(|key| key != *known))
}

fn vanished() {
    for action in Action::ALL {
        action.held().store(0, Ordering::SeqCst);
    }
    *lock(&ASKED) = None;
}

/// System Settings has other keys than VOCO: VOCO's settings follow.
fn follow(key: i32, hotkey: &str) {
    if qt_key(hotkey) == Some(key) {
        return;
    }
    if let (Some(app), Some(chosen)) = (APP.get(), hotkey_from_qt(key)) {
        crate::follow_desktop_shortcut(app, chosen);
    }
}

/// The person changed an action's keys in System Settings.
fn changed(action: Action, keys: &[i32]) {
    let mut asked = lock(&ASKED);
    if asked.is_none() {
        return;
    }
    let known = match action {
        Action::Dictation => asked.as_deref().and_then(qt_key),
        Action::Fix => qt_key(crate::FIX_HOTKEY),
    }
    .unwrap_or_default();
    let now = shown(keys, known);
    action.held().store(now.unwrap_or(0), Ordering::SeqCst);
    if let (Action::Dictation, Some(key)) = (action, now) {
        if let Some(chosen) = hotkey_from_qt(key).filter(|_| key != known) {
            // KWin already holds them, so following takes nothing.
            *asked = Some(chosen.clone());
            *lock(&WANTED) = chosen.clone();
            let keys: Vec<_> = chords(key).into_iter().map(sequence).collect();
            let id = Action::Dictation.id();
            call(
                "setShortcutKeys",
                (id, keys, IS_DEFAULT).to_variant(),
                Some("(a(ai))"),
            );
            drop(asked);
            if let Some(app) = APP.get() {
                crate::follow_desktop_shortcut(app, chosen);
            }
        }
    }
}

/// Where a chord stands, from what KWin says of it.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
enum Chord {
    #[default]
    Up,
    /// Down, last heard then.
    Down(Instant),
}

impl Chord {
    /// KWin says it is pressed; true when that is a press and not a held
    /// key's repeat, which KWin 5 reports the same way.
    fn pressed(&mut self, now: Instant) -> bool {
        let press = match *self {
            Self::Up => true,
            Self::Down(last) => now.saturating_duration_since(last) >= HELD,
        };
        *self = Self::Down(now);
        press
    }
}

fn heard(chords: &mut [Chord; 2], member: &str, action: Action) {
    let now = Instant::now();
    let chord = &mut chords[action as usize];
    // The modifier often comes up after the letter: pastes wait for it as
    // they do after a command, where KWin doesn't say which are down.
    crate::note_command_call(now);
    match member {
        "globalShortcutPressed" if chord.pressed(now) => {
            if let Some(app) = APP.get() {
                match action {
                    Action::Dictation => crate::eval_toggle_with_backend(app, "kde"),
                    Action::Fix => crate::eval_fix(app, "kde"),
                }
            }
        }
        "globalShortcutPressed" | "globalShortcutRepeated" => *chord = Chord::Down(now),
        "globalShortcutReleased" => *chord = Chord::Up,
        _ => {}
    }
}

/// Once, at VOCO's start: takes the shortcuts when KWin's service is there,
/// again whenever it comes back, and listens to it, on a thread of its own.
pub fn start(app: &tauri::AppHandle, hotkey: &str) {
    if !applies() || APP.set(app.clone()).is_err() {
        return;
    }
    *lock(&WANTED) = hotkey.to_owned();
    std::thread::spawn(|| {
        let context = glib::MainContext::new();
        let ran = context.with_thread_default(|| {
            let Ok(bus) = gio::bus_get_sync(gio::BusType::Session, gio::Cancellable::NONE) else {
                return log::warn!("KDE Plasma's shortcuts are unavailable: no session bus");
            };
            let chords = std::cell::RefCell::new([Chord::default(); 2]);
            let _presses = bus.signal_subscribe(
                Some(NAME),
                Some("org.kde.kglobalaccel.Component"),
                None,
                None,
                Some(COMPONENT),
                gio::DBusSignalFlags::NONE,
                move |_, _, _, _, member, args| {
                    let action = args.child_value(1).get::<String>();
                    if let Some(action) = action.as_deref().and_then(Action::of) {
                        heard(&mut chords.borrow_mut(), member, action);
                    }
                },
            );
            let _changes = bus.signal_subscribe(
                Some(NAME),
                Some(INTERFACE),
                Some("yourShortcutsChanged"),
                Some(PATH),
                None,
                gio::DBusSignalFlags::NONE,
                |_, _, _, _, _, args| {
                    let id = args.child_value(0).get::<Vec<String>>().unwrap_or_default();
                    if id.first().is_some_and(|component| component == COMPONENT) {
                        if let Some(action) = id.get(1).and_then(|action| Action::of(action)) {
                            changed(action, &first_keys(&args.child_value(1)));
                        }
                    }
                },
            );
            let _watch = gio::bus_watch_name_on_connection(
                &bus,
                NAME,
                gio::BusNameWatcherFlags::NONE,
                |_, _, _| appeared(),
                |_, _| vanished(),
            );
            glib::MainLoop::new(Some(&context), false).run();
        });
        if ran.is_err() {
            log::warn!("KDE Plasma's shortcuts are unavailable");
        }
    });
}

/// VOCO quits: its keys do what they did without it. System Settings keeps
/// the person's choice for the next start.
pub fn end() {
    for action in Action::ALL {
        if action.held().swap(0, Ordering::SeqCst) != 0 {
            call("setInactive", (action.id(),).to_variant(), None);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_plasma_holds_shortcuts_this_way() {
        assert!(is_plasma("KDE"));
        assert!(is_plasma("neon:KDE"));
        assert!(!is_plasma("ubuntu:GNOME"));
        assert!(!is_plasma(""));
    }

    #[test]
    fn a_held_chord_is_one_press() {
        let start = Instant::now();
        let at = |ms| start + Duration::from_millis(ms);
        let mut chord = Chord::default();
        assert!(chord.pressed(at(0)));
        // KWin 5's repeats, after the longest usual delay.
        assert!(!chord.pressed(at(660)));
        assert!(!chord.pressed(at(700)));
        chord = Chord::Up;
        assert!(chord.pressed(at(720)));
        // A release that never came doesn't take the next press.
        assert!(chord.pressed(at(1720)));
    }

    #[test]
    fn keys_belong_to_whoever_has_them() {
        let names = |names: &[&str]| {
            names
                .iter()
                .map(|name| (*name).to_owned())
                .collect::<Vec<_>>()
        };
        assert_eq!(read_holder(&[]), Ok(()));
        assert_eq!(read_holder(&names(&["voco", "fix", "VOCO", "Fix"])), Ok(()));
        assert_eq!(
            read_holder(&names(&[
                "net.local.voco.desktop",
                "_launch",
                "voco --fix",
                "voco --fix"
            ])),
            Err(Refused::OwnCommand)
        );
        assert_eq!(
            read_holder(&names(&["kwin", "Overview", "KWin", "Toggle Overview"])),
            Err(Refused::Taken)
        );
    }

    #[test]
    fn vocos_two_actions_are_told_apart() {
        let names = |action: Action| {
            action
                .id()
                .into_iter()
                .map(String::from)
                .collect::<Vec<_>>()
        };
        assert!(is_ours(&names(Action::Fix), Action::Fix));
        assert!(!is_ours(&names(Action::Fix), Action::Dictation));
        assert!(!is_ours(&[], Action::Fix));
        assert!(!is_ours(
            &["other".to_owned(), "fix".to_owned()],
            Action::Fix
        ));
    }

    #[test]
    fn a_chord_is_taken_with_vocos_own_shift_where_its_name_stays() {
        let key = |hotkey| qt_key(hotkey).unwrap();
        assert_eq!(
            chords(key("Super+Z")),
            [key("Super+Z"), key("Super+Shift+Z")]
        );
        assert_eq!(chords(key("Ctrl+F8")).len(), 2);
        assert_eq!(chords(key("Alt+Shift+D")), [key("Alt+Shift+D")]);
        // Shift+1 is another key's name on most layouts.
        assert_eq!(chords(key("Ctrl+1")), [key("Ctrl+1")]);
    }

    #[test]
    fn a_shortcut_is_told_from_its_shift_twin() {
        let key = |hotkey| qt_key(hotkey).unwrap();
        let (own, twin) = (key("Super+X"), key("Super+Shift+X"));
        assert_eq!(shown(&[twin, own], own), Some(own));
        // The person chose another in System Settings, and left the twin.
        assert_eq!(shown(&[twin, key("Super+J")], own), Some(key("Super+J")));
        assert_eq!(shown(&[key("Alt+Shift+D")], own), Some(key("Alt+Shift+D")));
        assert_eq!(shown(&[], own), None);
    }

    #[test]
    fn an_answer_gives_each_shortcuts_first_key() {
        let reply = vec![sequence(0x1000_005a), sequence(0)].to_variant();
        assert_eq!(first_keys(&reply), [0x1000_005a]);
    }
}
