//! The snap's paste keys on GNOME Wayland without the companion: GNOME's
//! RemoteDesktop portal, in a keyboard-only session (AGENTS.md, Delivery).
//!
//! GNOME asks once, from setup's or Settings' button; the restore token it
//! returns lets every later session start without a dialog. A session exists
//! only while a desktop dictation runs, and the chord that stopped it is still
//! down, because GNOME shows its remote-access icon for as long as one does.
//!
//! Where GNOME also holds the shortcut through its portal (GNOME 48 and
//! later), the session asks for GNOME's own keyboard connection
//! (portal_eis.rs). GNOME 50 says over it which modifiers are down, and the
//! keys then go through it. Elsewhere, or when that connection fails or
//! reports no modifiers, the keys go through the portal's own calls.

use crate::portal::{self, Refusal};
use crate::portal_eis::Eis;
use evdev::KeyCode;
use glib::variant::ToVariant;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, MutexGuard, OnceLock};
use std::time::{Duration, Instant};
use webkit2gtk::gio;

const INTERFACE: &str = "org.freedesktop.portal.RemoteDesktop";
/// SelectDevices' keyboard device type.
const KEYBOARD: u32 = 1;
/// Remember the permission until the person revokes it.
const PERSIST_UNTIL_REVOKED: u32 = 2;
/// The gap between the four key events, as the companion and uinput keep.
const KEY_GAP: Duration = Duration::from_millis(12);
/// With a saved token GNOME answers in well under a second; a longer wait
/// means it is showing its dialog again, after the permission was revoked.
const RESTORE_TIMEOUT: Duration = Duration::from_secs(120);
/// How long setup's button waits for the person to answer GNOME's dialog.
const DIALOG_TIMEOUT: Duration = Duration::from_secs(300);
/// How long a paste waits for a session still starting.
const STARTING_WAIT: Duration = Duration::from_millis(400);
/// GNOME's keyboard is ready within about 10 ms of the connection; without it
/// by now the session opens again without one.
const KEYBOARD_WAIT: Duration = Duration::from_secs(2);
/// GNOME 50 reports the modifiers as it resumes the keyboard. A GNOME that
/// has reported none this long after never will, and its connection would
/// only be another way to send the same keys.
const MODIFIERS_WAIT: Duration = Duration::from_millis(300);
const TOKEN_FILE: &str = "remote-desktop-token";

pub const NOT_ALLOWED: &str = "VOCO isn't allowed to type yet. Open VOCO's Settings and choose Allow typing, then turn on Allow Remote Interaction in GNOME's dialog.";
const NOT_READY: &str = "VOCO's typing connection to GNOME isn't ready, so it sent no paste keys.";
const CLOSED_BY_GNOME: &str = "GNOME's Stop ended VOCO's typing, so it sent no paste keys.";
const DENIED: &str = "GNOME didn't allow VOCO to type. Choose Allow typing again, turn on Allow Remote Interaction, then choose Share.";
/// The box in GNOME's dialog starts ticked, and has its focus: Space clears it.
const NOT_REMEMBERED: &str = "GNOME didn't remember the permission. Choose Allow typing again, leave Remember This Selection ticked, turn on Allow Remote Interaction, then choose Share.";

/// Why a paste through the portal failed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum PortalPasteError {
    /// No key was sent.
    NoMutation(String),
    /// Shift went out and came back, and nothing else: a modifier went down
    /// under it. Nothing was typed, and the same text can go once it is up.
    HeldBack(String),
    /// Some keys may have been sent.
    Uncertain(String),
}

#[derive(Default)]
struct Typing {
    session: Option<String>,
    /// The session's keyboard connection to GNOME, where it types through one.
    keyboard: Option<Arc<Eis>>,
    /// A session is starting for this generation.
    opening: Option<u64>,
    /// Each begin and end starts a new generation, so a session that finishes
    /// starting after its dictation ended is closed at once.
    generation: u64,
    /// GNOME closed the session (the remote-access Stop), not VOCO.
    closed_by_gnome: bool,
    /// Its dictation ended, and it stays until then at most for the chord
    /// that stopped it (`end_after_the_chord`).
    closing: Option<Instant>,
}

static TYPING: Mutex<Typing> = Mutex::new(Typing {
    session: None,
    keyboard: None,
    opening: None,
    generation: 0,
    closed_by_gnome: false,
    closing: None,
});
static APP: OnceLock<tauri::AppHandle> = OnceLock::new();
/// The stops GNOME's Stop asked for. The portal suite (portal_fixture.rs)
/// runs without a tauri app, so it counts them here.
#[cfg(test)]
pub(crate) static STOPS_REQUESTED: std::sync::atomic::AtomicUsize =
    std::sync::atomic::AtomicUsize::new(0);
/// The renderer's dictation status: starting, recording or processing.
static DICTATING: AtomicBool = AtomicBool::new(false);
/// GNOME's keyboard connection failed or reported no modifiers once, so this
/// process stops asking.
static NO_KEYBOARD: AtomicBool = AtomicBool::new(false);
/// The portal hasn't answered this session's last Shift release, so it may
/// still wait there (key_calls).
static RELEASE_WAITS: AtomicBool = AtomicBool::new(false);
/// The portal suite has GNOME 50's connection count as one that reports no
/// modifiers, as an earlier GNOME's would.
#[cfg(test)]
static SILENT_KEYBOARD: AtomicBool = AtomicBool::new(false);
/// How often an open session checks that a dictation still needs it.
const IDLE_CHECK: Duration = Duration::from_secs(3);
/// How often one that waits for a chord looks whether it came up.
const CHORD_CHECK: Duration = Duration::from_millis(10);

fn typing() -> MutexGuard<'static, Typing> {
    TYPING
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

pub fn setup(app: &tauri::AppHandle) {
    let _ = APP.set(app.clone());
}

/// The snap types through this portal on GNOME Wayland unless the companion
/// asks for work.
pub fn applies() -> bool {
    crate::confinement::is_snap()
        && crate::session_type_from_environment() == crate::SessionType::Wayland
        && crate::is_gnome_desktop(&crate::current_desktop())
}

fn token_path() -> Option<std::path::PathBuf> {
    crate::config::AppConfig::config_dir_without_migration()
        .ok()
        .map(|dir| dir.join(TOKEN_FILE))
}

fn load_token() -> Option<String> {
    let token = std::fs::read_to_string(token_path()?).ok()?;
    let token = token.trim();
    (!token.is_empty()).then(|| token.to_owned())
}

fn save_token(token: &str) {
    if let Some(path) = token_path() {
        if let Err(error) = crate::config::atomic_write(&path, token) {
            log::warn!("Could not save GNOME's typing permission: {error}");
        }
    }
}

/// GNOME allowed VOCO to type, and its restore token is saved.
pub fn allowed() -> bool {
    load_token().is_some()
}

/// The session a dictation opened, for the portal suite (portal_fixture.rs).
#[cfg(test)]
pub(crate) fn session() -> Option<String> {
    typing().session.clone()
}

/// For Reset: GNOME asks again at the next setup.
pub fn forget() {
    end();
    if let Some(path) = token_path() {
        let _ = std::fs::remove_file(path);
    }
}

/// Starts a keyboard session; `token` restores an earlier permission.
/// Returns the session and GNOME's new restore token. Portal thread only.
fn open(
    connection: &gio::DBusConnection,
    token: Option<&str>,
    timeout: Duration,
) -> Result<(String, Option<String>), Refusal> {
    let created = portal::request(
        connection,
        INTERFACE,
        "CreateSession",
        |handle| {
            Ok(glib::Variant::tuple_from_iter([portal::options(&[
                ("handle_token", handle.to_variant()),
                ("session_handle_token", portal::token("typing").to_variant()),
            ])]))
        },
        Duration::from_secs(10),
    )?;
    let session = portal::result_string(&created, "session_handle")
        .ok_or_else(|| Refusal::Failed("GNOME returned no session.".into()))?;
    let started = (|| {
        portal::request(
            connection,
            INTERFACE,
            "SelectDevices",
            |handle| {
                let mut entries = vec![
                    ("handle_token", handle.to_variant()),
                    ("types", KEYBOARD.to_variant()),
                    ("persist_mode", PERSIST_UNTIL_REVOKED.to_variant()),
                ];
                if let Some(token) = token {
                    entries.push(("restore_token", token.to_variant()));
                }
                Ok(glib::Variant::tuple_from_iter([
                    portal::object_path(&session)?,
                    portal::options(&entries),
                ]))
            },
            Duration::from_secs(10),
        )?;
        let results = portal::request(
            connection,
            INTERFACE,
            "Start",
            |handle| {
                Ok(glib::Variant::tuple_from_iter([
                    portal::object_path(&session)?,
                    "".to_variant(),
                    portal::options(&[("handle_token", handle.to_variant())]),
                ]))
            },
            timeout,
        )?;
        let devices = results
            .lookup_value("devices", None)
            .and_then(|value| value.get::<u32>())
            .unwrap_or(0);
        if devices & KEYBOARD == 0 {
            return Err(Refusal::Denied);
        }
        Ok(portal::result_string(&results, "restore_token"))
    })();
    match started {
        Ok(token) => Ok((session, token)),
        Err(refusal) => {
            portal::close_session(connection, &session);
            Err(refusal)
        }
    }
}

/// Asks GNOME for `session`'s keyboard connection. Once GNOME has given one,
/// the session no longer takes the portal's own key calls. Portal thread only.
fn connect_keyboard(connection: &gio::DBusConnection, session: &str) -> Result<Eis, String> {
    use gio::prelude::*;
    use std::os::fd::{FromRawFd, OwnedFd};
    let parameters =
        glib::Variant::tuple_from_iter([portal::object_path(session)?, portal::options(&[])]);
    let (reply, descriptors) = connection
        .call_with_unix_fd_list_sync(
            Some(portal::DESTINATION),
            portal::OBJECT,
            INTERFACE,
            "ConnectToEIS",
            Some(&parameters),
            Some(glib::VariantTy::new("(h)").expect("static type")),
            gio::DBusCallFlags::NONE,
            5_000,
            None::<&gio::UnixFDList>,
            gio::Cancellable::NONE,
        )
        .map_err(|error| error.to_string())?;
    let index = reply
        .child_value(0)
        .get::<glib::variant::Handle>()
        .ok_or("GNOME returned no connection.")?
        .0;
    let descriptor = descriptors.get(index).map_err(|error| error.to_string())?;
    // SAFETY: g_unix_fd_list_get returns a duplicate that its caller owns.
    let descriptor = unsafe { OwnedFd::from_raw_fd(descriptor) };
    Eis::connect(descriptor).map_err(|error| error.to_string())
}

/// What a new keyboard connection turned out to be.
#[derive(Debug, PartialEq, Eq)]
enum Keyboard {
    /// Ready, and GNOME reports the modifiers over it.
    Informed,
    /// Ready, but GNOME reports no modifiers.
    Silent,
    /// GNOME closed it, or its keyboard never became ready.
    Unready,
}

/// Waits for GNOME's keyboard and its first modifier report while the portal
/// thread's signals keep flowing, the shortcut's among them.
fn keyboard_state(keyboard: &Eis) -> Keyboard {
    #[cfg(test)]
    if SILENT_KEYBOARD.load(Ordering::SeqCst) {
        return if keyboard.ready(KEYBOARD_WAIT) {
            Keyboard::Silent
        } else {
            Keyboard::Unready
        };
    }
    let context = glib::MainContext::ref_thread_default();
    let mut deadline = Instant::now() + KEYBOARD_WAIT;
    let mut ready = false;
    loop {
        if keyboard.informed(Duration::from_millis(5)) {
            return Keyboard::Informed;
        }
        if !ready && keyboard.ready(Duration::ZERO) {
            ready = true;
            deadline = Instant::now() + MODIFIERS_WAIT;
        }
        if keyboard.closed() {
            return Keyboard::Unready;
        }
        if Instant::now() >= deadline {
            return if ready {
                Keyboard::Silent
            } else {
                Keyboard::Unready
            };
        }
        while context.iteration(false) {}
    }
}

/// Whether this GNOME has the GlobalShortcuts portal, which came with GNOME
/// 48. VOCO binds nothing through it: it tells a GNOME new enough to be
/// asked for its keyboard connection from GNOME 46, and a VOCO from before
/// 2026.0.73 held its shortcut through it (gnome_shortcut.rs).
pub fn gnome_has_shortcut_portal() -> bool {
    // The session's portal can't gain or lose the interface while VOCO runs.
    static FOUND: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    applies()
        && *FOUND.get_or_init(|| {
            portal::run(|connection| {
                portal::has_interface(connection, "org.freedesktop.portal.GlobalShortcuts", 1)
            })
            .unwrap_or(false)
        })
}

/// Whether a new session asks GNOME for its keyboard connection: on GNOME 48
/// and later, so GNOME 46, which reports no modifiers through it, keeps the
/// portal's own key calls, and not after the connection failed once.
fn wants_keyboard() -> bool {
    !NO_KEYBOARD.load(Ordering::SeqCst) && gnome_has_shortcut_portal()
}

/// A dictation's session with its keyboard connection, where GNOME gives one
/// that reports the modifiers. A session that connected for nothing no longer
/// takes the portal's own key calls, so it closes and a plain one opens.
/// Portal thread only.
fn open_typing(
    connection: &gio::DBusConnection,
    token: &str,
) -> Result<(String, Option<Arc<Eis>>), Refusal> {
    let (session, renewed) = open(connection, Some(token), RESTORE_TIMEOUT)?;
    if let Some(renewed) = &renewed {
        save_token(renewed);
    }
    if !wants_keyboard() {
        return Ok((session, None));
    }
    match connect_keyboard(connection, &session).map(|keyboard| {
        let state = keyboard_state(&keyboard);
        (keyboard, state)
    }) {
        Ok((keyboard, Keyboard::Informed)) => return Ok((session, Some(Arc::new(keyboard)))),
        Ok((_, state)) => {
            // Expected on a GNOME before 50, which reports no modifiers.
            log::info!("GNOME's keyboard connection is {state:?}; using the portal's key calls");
            NO_KEYBOARD.store(true, Ordering::SeqCst);
        }
        Err(error) => {
            log::warn!(
                "GNOME gave VOCO no keyboard connection ({error}); using the portal's key calls"
            );
            NO_KEYBOARD.store(true, Ordering::SeqCst);
            return Ok((session, None));
        }
    }
    portal::close_session(connection, &session);
    let token = renewed.as_deref().unwrap_or(token);
    let (session, renewed) = open(connection, Some(token), RESTORE_TIMEOUT)?;
    if let Some(renewed) = &renewed {
        save_token(renewed);
    }
    Ok((session, None))
}

thread_local! {
    /// The Closed subscription for the current session, on the portal thread.
    static CLOSED_WATCH: std::cell::RefCell<Option<gio::SignalSubscriptionId>> =
        const { std::cell::RefCell::new(None) };
}

/// Follows GNOME closing `session`, for the remote-access icon's Stop or as
/// the screen locks: the dictation ends as at Stop, and no later key goes out.
/// Which of the two it was isn't known yet: GNOME tells logind of a lock only
/// after this, and the renderer names the lock once it is read. Portal thread
/// only.
fn watch_closed(connection: &gio::DBusConnection, session: &str) {
    let watched = session.to_owned();
    let id = connection.signal_subscribe(
        Some(portal::DESTINATION),
        Some(portal::SESSION),
        Some("Closed"),
        Some(session),
        None,
        gio::DBusSignalFlags::NONE,
        move |_, _, _, _, _, _| {
            let mut state = typing();
            if state.session.as_deref() != Some(watched.as_str()) {
                return;
            }
            state.session = None;
            state.keyboard = None;
            state.closed_by_gnome = true;
            drop(state);
            log::info!("GNOME closed VOCO's typing session");
            #[cfg(test)]
            STOPS_REQUESTED.fetch_add(1, Ordering::SeqCst);
            if let Some(app) = APP.get() {
                use tauri::Emitter;
                let stop = serde_json::json!({"triggerId": "typing:closed", "action": "stop"});
                let _ = app.emit_to("main", crate::TOGGLE_DICTATION_EVENT, stop);
            }
        },
    );
    unwatch(connection);
    CLOSED_WATCH.with(|watch| *watch.borrow_mut() = Some(id));
}

fn unwatch(connection: &gio::DBusConnection) {
    CLOSED_WATCH.with(|watch| {
        if let Some(id) = watch.borrow_mut().take() {
            connection.signal_unsubscribe(id);
        }
    });
}

/// Each runtime status snapshot. Only a change from dictating to idle closes
/// the session: a snapshot sent for another reason still says idle just after
/// `begin`, before the renderer reports the dictation starting.
pub fn note_dictating(dictating: bool) {
    if DICTATING.swap(dictating, Ordering::SeqCst) && !dictating {
        end_after_the_chord();
    }
}

/// A dictation with nothing left to type ends within the keyboard's repeat
/// delay of the press that stopped it. Only the session says that a chord
/// still held then is no second press when its first repeat comes, which
/// would start another dictation (gnome_shortcut.rs). So it stays while GNOME
/// reports the chord down, until that repeat's time is over.
fn end_after_the_chord() {
    let Some(until) = crate::gnome_shortcut::first_repeat_over() else {
        return end();
    };
    typing().closing = Some(until);
    if !close_once_up(until) {
        std::thread::spawn(move || {
            while !close_once_up(until) {
                std::thread::sleep(CHORD_CHECK);
            }
        });
    }
}

/// Closes the session that stayed for a chord once that is up or `until` has
/// passed. False while it still waits; a new dictation that took the session
/// over, or another end, leaves nothing to wait for.
fn close_once_up(until: Instant) -> bool {
    let state = typing();
    if state.closing != Some(until) {
        return true;
    }
    let held = state
        .keyboard
        .as_ref()
        .and_then(|keyboard| keyboard.modifiers_held());
    if held == Some(true) && Instant::now() < until {
        return false;
    }
    close(state);
    true
}

/// The renderer was replaced (AGENTS.md, Delivery): the dictation it ran
/// ended with no status saying so, so the session closes now.
pub fn renderer_replaced() {
    DICTATING.store(false, Ordering::SeqCst);
    end();
}

/// Closes a session that has stayed open while VOCO was idle for two checks
/// in a row, as after a dictation that failed before its status changed, so
/// GNOME's icon never stays up. Portal thread only.
fn watch_idle(generation: u64) {
    let idle_checks = std::cell::Cell::new(0);
    // On the portal thread's own context: g_timeout_add would use GTK's.
    let source = glib::timeout_source_new(IDLE_CHECK, None, glib::Priority::DEFAULT, move || {
        if typing().generation != generation {
            return glib::ControlFlow::Break;
        }
        if DICTATING.load(Ordering::SeqCst) {
            idle_checks.set(0);
            return glib::ControlFlow::Continue;
        }
        idle_checks.set(idle_checks.get() + 1);
        if idle_checks.get() < 2 {
            return glib::ControlFlow::Continue;
        }
        log::info!("Closing VOCO's typing session: no dictation needs it");
        end();
        glib::ControlFlow::Break
    });
    source.attach(Some(&glib::MainContext::ref_thread_default()));
}

/// A desktop dictation starts: open a session from the saved permission, in
/// the background. Without one, nothing opens and pastes are refused.
pub fn begin() {
    if !applies() || crate::panel::companion_asks_for_work() {
        return;
    }
    let Some(token) = load_token() else {
        return;
    };
    let generation = {
        let mut state = typing();
        state.closing = None;
        if state.session.is_some() || state.opening.is_some() {
            return;
        }
        state.generation += 1;
        state.closed_by_gnome = false;
        RELEASE_WAITS.store(false, Ordering::SeqCst);
        state.opening = Some(state.generation);
        state.generation
    };
    let spawned = portal::spawn(move |connection| {
        let opened = open_typing(connection, &token);
        let mut state = typing();
        if state.opening == Some(generation) {
            state.opening = None;
        }
        match opened {
            Ok((session, keyboard)) => {
                if state.generation == generation {
                    state.session = Some(session.clone());
                    state.keyboard = keyboard;
                    drop(state);
                    watch_closed(connection, &session);
                    watch_idle(generation);
                } else {
                    drop(state);
                    portal::close_session(connection, &session);
                }
            }
            Err(refusal) => {
                drop(state);
                log::warn!("VOCO's typing session didn't start: {refusal:?}");
            }
        }
    });
    if !spawned {
        typing().opening = None;
    }
}

/// The dictation ended, or the screen locked, or VOCO quits: close the
/// session, so GNOME's remote-access icon goes.
pub fn end() {
    close(typing());
}

fn close(mut state: MutexGuard<'_, Typing>) {
    state.generation += 1;
    state.opening = None;
    state.closing = None;
    // Dropped here: the connection closes with its session.
    state.keyboard = None;
    let session = state.session.take();
    drop(state);
    if let Some(session) = session {
        portal::spawn(move |connection| {
            unwatch(connection);
            portal::close_session(connection, &session);
        });
    }
}

/// The open session and its keyboard connection, if it types through one.
fn current_session() -> Result<(String, Option<Arc<Eis>>), PortalPasteError> {
    let deadline = Instant::now() + STARTING_WAIT;
    loop {
        let state = typing();
        if let Some(session) = &state.session {
            return Ok((session.clone(), state.keyboard.clone()));
        }
        if state.closed_by_gnome {
            return Err(PortalPasteError::NoMutation(CLOSED_BY_GNOME.into()));
        }
        let starting = state.opening.is_some();
        drop(state);
        if !starting || Instant::now() >= deadline {
            let detail = if allowed() { NOT_READY } else { NOT_ALLOWED };
            return Err(PortalPasteError::NoMutation(detail.into()));
        }
        std::thread::sleep(Duration::from_millis(10));
    }
}

fn key(
    connection: &gio::DBusConnection,
    session: &str,
    code: KeyCode,
    pressed: bool,
) -> Result<(), String> {
    let parameters = glib::Variant::tuple_from_iter([
        portal::object_path(session)?,
        portal::options(&[]),
        // An evdev key code, as NotifyKeyboardKeycode takes it.
        i32::from(code.0).to_variant(),
        u32::from(pressed).to_variant(),
    ]);
    connection
        .call_sync(
            Some(portal::DESTINATION),
            portal::OBJECT,
            INTERFACE,
            "NotifyKeyboardKeycode",
            Some(&parameters),
            None,
            gio::DBusCallFlags::NONE,
            1_000,
            gio::Cancellable::NONE,
        )
        .map(|_| ())
        .map_err(|error| error.to_string())
}

/// A session is open, or opens within the starting wait: checked before the
/// clipboard copy, so a missing session typed nothing and changed nothing.
pub fn ready() -> Result<(), PortalPasteError> {
    match current_session()? {
        (_, Some(keyboard)) if !keyboard.ready(STARTING_WAIT) => {
            Err(PortalPasteError::NoMutation(NOT_READY.into()))
        }
        _ => Ok(()),
    }
}

/// Whether Shift, Control, Alt, Super or AltGr is down, as GNOME reports it
/// through the open session's keyboard connection: from GNOME 50, and only
/// while a session is open. Unknown otherwise, and the timing of the
/// shortcut's presses then says what it can (gnome_shortcut.rs).
pub fn modifiers_held() -> Option<bool> {
    typing()
        .keyboard
        .as_ref()
        .and_then(|keyboard| keyboard.modifiers_held())
}

/// Whether every modifier was up at some moment since `since`, as GNOME
/// reports through the open session's keyboard connection: a shortcut press
/// after that is a new one, never a held chord's repeat (gnome_shortcut.rs).
/// Unknown without a session, on a GNOME that reports no modifiers, or when
/// its reports began later.
pub fn modifiers_lifted_since(since: Instant) -> Option<bool> {
    typing()
        .keyboard
        .as_ref()
        .and_then(|keyboard| keyboard.modifiers_lifted_since(since))
}

/// Whether the open session types through GNOME's keyboard connection, for
/// the portal suite (portal_fixture.rs).
#[cfg(test)]
pub(crate) fn has_keyboard() -> bool {
    typing().keyboard.is_some()
}

/// A dictation's session whose keyboard connection is `keyboard`, for the
/// tests of what its reports decide. It never reaches GNOME, and the next end
/// drops it.
#[cfg(test)]
pub(crate) fn dictate_with_for_test(keyboard: Arc<Eis>) {
    DICTATING.store(true, Ordering::SeqCst);
    typing().keyboard = Some(keyboard);
}

/// The tests that hold a typing session run one at a time.
#[cfg(test)]
pub(crate) static TYPING_IN_USE: Mutex<()> = Mutex::new(());

/// The portal suite runs GNOME 50 three ways: with the keyboard connection,
/// as a GNOME that offers none, and as one whose connection reports no
/// modifiers.
#[cfg(test)]
pub(crate) fn use_keyboard(wanted: bool, silent: bool) {
    NO_KEYBOARD.store(!wanted, Ordering::SeqCst);
    SILENT_KEYBOARD.store(silent, Ordering::SeqCst);
}

/// Shift, Insert and their releases, 12 ms apart, never another key. Shift is
/// the right one where the layout gives the left one another job. Returns when
/// the Insert press went out.
pub fn paste() -> Result<Instant, PortalPasteError> {
    let (session, keyboard) = current_session()?;
    let shift = crate::virtual_keyboard::session_shift();
    if let Some(keyboard) = keyboard {
        return keyboard.paste(shift);
    }
    let connection = gio::bus_get_sync(gio::BusType::Session, gio::Cancellable::NONE)
        .map_err(|error| PortalPasteError::NoMutation(error.to_string()))?;
    key_calls(shift, &RELEASE_WAITS, |code, pressed| {
        key(&connection, &session, code, pressed)
    })
}

/// That gesture through `key`, one of the portal's own calls for each key.
fn key_calls(
    shift: KeyCode,
    release_waits: &AtomicBool,
    key: impl Fn(KeyCode, bool) -> Result<(), String>,
) -> Result<Instant, PortalPasteError> {
    let refused = |error: String| {
        PortalPasteError::NoMutation(format!("GNOME refused VOCO's paste keys: {error}"))
    };
    let release = || {
        let released = key(shift, false);
        release_waits.store(released.is_err(), Ordering::SeqCst);
        released
    };
    if release_waits.load(Ordering::SeqCst) {
        // An earlier paste's release can still wait at the portal, which might
        // take it after this paste's press: Insert would go without Shift, and
        // the words would count as typed. Once this one is answered, that one
        // is done too.
        release().map_err(refused)?;
        std::thread::sleep(KEY_GAP);
    }
    key(shift, true).map_err(|error| {
        // A press the portal didn't answer in time still goes out once the
        // portal runs again, so Shift is released here too. The portal takes
        // calls that waited together in any order: once it answers, the
        // release goes again, and is then sure to come after the press.
        if release().is_ok() {
            std::thread::sleep(KEY_GAP);
            let _ = release();
        }
        refused(error)
    })?;
    let uncertain = |error: String| {
        let _ = release();
        PortalPasteError::Uncertain(format!(
            "VOCO's paste keys may not have reached the app: {error}. Automatic typing stopped."
        ))
    };
    std::thread::sleep(KEY_GAP);
    key(KeyCode::KEY_INSERT, true).map_err(uncertain)?;
    let inserted = Instant::now();
    std::thread::sleep(KEY_GAP);
    key(KeyCode::KEY_INSERT, false).map_err(uncertain)?;
    std::thread::sleep(KEY_GAP);
    key(shift, false).map_err(uncertain)?;
    Ok(inserted)
}

/// Setup's and Settings' Allow typing: GNOME shows its dialog, and its answer
/// is kept for every later dictation. The test session closes at once.
pub fn allow() -> Result<(), String> {
    if !applies() {
        return Err("VOCO types through GNOME's portal only in the snap on GNOME Wayland.".into());
    }
    let result = portal::run(|connection| {
        if !portal::has_interface(connection, INTERFACE, 2) {
            return Err("This GNOME can't remember VOCO's typing permission.".to_string());
        }
        match open(connection, None, DIALOG_TIMEOUT) {
            Ok((session, token)) => {
                portal::close_session(connection, &session);
                token.ok_or_else(|| NOT_REMEMBERED.to_string())
            }
            Err(Refusal::Denied) => Err(DENIED.to_string()),
            Err(Refusal::Ended) => {
                Err("GNOME closed its typing dialog. Choose Allow typing again.".to_string())
            }
            Err(Refusal::TimedOut) => {
                Err("GNOME's dialog wasn't answered. Choose Allow typing again.".to_string())
            }
            Err(Refusal::Failed(error)) => {
                Err(format!("GNOME couldn't open its typing dialog: {error}"))
            }
        }
    })
    .unwrap_or_else(|| Err("VOCO can't reach GNOME's portal.".to_string()))?;
    save_token(&result);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_replaced_renderer_ends_the_dictation_and_its_session() {
        let _in_use = TYPING_IN_USE
            .lock()
            .unwrap_or_else(|held| held.into_inner());
        note_dictating(true);
        let before = typing().generation;
        renderer_replaced();
        assert!(!DICTATING.load(Ordering::SeqCst));
        assert!(
            typing().generation > before,
            "a session opening now is closed"
        );
        assert!(typing().session.is_none());
    }

    #[test]
    fn a_shift_press_the_portal_answers_too_late_is_released_after_it() {
        const SHIFT: KeyCode = KeyCode::KEY_LEFTSHIFT;
        // The portal's calls that get no answer in time, the calls made, and
        // whether a release may still wait there: the release goes twice, but
        // not to a portal that still answers none.
        for (unanswered, expected, waits) in [
            (
                &[1][..],
                &[(SHIFT, true), (SHIFT, false), (SHIFT, false)][..],
                false,
            ),
            (&[1, 2], &[(SHIFT, true), (SHIFT, false)], true),
            (
                &[1, 3],
                &[(SHIFT, true), (SHIFT, false), (SHIFT, false)],
                true,
            ),
        ] {
            let release_waits = AtomicBool::new(false);
            let calls = std::cell::RefCell::new(Vec::new());
            let failure = key_calls(SHIFT, &release_waits, |code, pressed| {
                calls.borrow_mut().push((code, pressed));
                if unanswered.contains(&calls.borrow().len()) {
                    return Err("Timeout was reached".into());
                }
                Ok(())
            })
            .unwrap_err();
            // Without an Insert nothing was typed, so the text can go again.
            assert!(
                matches!(failure, PortalPasteError::NoMutation(_)),
                "{failure:?}"
            );
            assert_eq!(calls.into_inner(), expected);
            assert_eq!(release_waits.into_inner(), waits);
        }
    }

    #[test]
    fn a_paste_waits_for_the_shift_release_that_got_no_answer() {
        const SHIFT: KeyCode = KeyCode::KEY_LEFTSHIFT;
        const INSERT: KeyCode = KeyCode::KEY_INSERT;
        let release_waits = AtomicBool::new(false);
        let paste = |answered: bool| {
            let calls = std::cell::RefCell::new(Vec::new());
            let pasted = key_calls(SHIFT, &release_waits, |code, pressed| {
                calls.borrow_mut().push((code, pressed));
                answered
                    .then_some(())
                    .ok_or_else(|| "Timeout was reached".into())
            });
            if !answered {
                assert!(
                    matches!(pasted, Err(PortalPasteError::NoMutation(_))),
                    "{pasted:?}"
                );
            } else {
                pasted.unwrap();
            }
            calls.into_inner()
        };
        let gesture = [
            (SHIFT, true),
            (INSERT, true),
            (INSERT, false),
            (SHIFT, false),
        ];
        // The portal answers neither the press nor its release.
        assert_eq!(paste(false), [(SHIFT, true), (SHIFT, false)]);
        // That release can still wait there, and would let up a new press
        // before Insert, so no press goes out until one is answered.
        assert_eq!(paste(false), [(SHIFT, false)]);
        assert_eq!(paste(true), [&[(SHIFT, false)][..], &gesture].concat());
        assert_eq!(paste(true), gesture);
    }

    #[test]
    fn messages_say_what_to_do() {
        assert!(NOT_ALLOWED.contains("Allow typing"));
        for refusal in [DENIED, NOT_REMEMBERED] {
            assert!(refusal.contains("Choose Allow typing again"));
            assert!(refusal.contains("Allow Remote Interaction"));
        }
        assert!(NOT_REMEMBERED.contains("Remember This Selection"));
    }
}
