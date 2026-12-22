//! Same-session GNOME panel bridge. Leases restore the native tray after shell loss.
use glib::variant::ToVariant;
use std::cell::RefCell;
use std::collections::VecDeque;
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::{mpsc, Arc, Mutex};
use std::time::{Duration, Instant};
use tauri::Manager;
use webkit2gtk::gio;

// Under the maintainer's own domain, as the Snap Store requires of the snap's
// dbus slot. A companion from before this name speaks only org.voco.Panel and
// never attaches here (AGENTS.md).
pub(crate) const NAME: &str = "com.sergiopesch.voco.Panel";
pub(crate) const PATH: &str = "/com/sergiopesch/voco/Panel";
pub(crate) const INTERFACE: &str = "com.sergiopesch.voco.Panel1";
const XML: &str = r#"<node><interface name="com.sergiopesch.voco.Panel1">
<method name="Attach"><arg type="b" direction="out"/></method>
<method name="GetState"><arg type="s" direction="out"/></method>
<method name="ReserveShortcut"><arg type="s" direction="in"/><arg type="b" direction="out"/></method>
<method name="Action"><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="b" direction="out"/></method>
<method name="Detach"/>
<method name="NextRequest"><arg type="s" direction="out"/><arg type="u" direction="out"/></method>
<method name="PasteDone"><arg type="u" direction="in"/><arg type="t" direction="in"/></method>
<method name="PasteRefused"><arg type="u" direction="in"/><arg type="s" direction="in"/></method>
<method name="ChordsDone"><arg type="u" direction="in"/></method>
<method name="WindowState"><arg type="u" direction="in"/><arg type="s" direction="in"/><arg type="s" direction="in"/><arg type="u" direction="in"/></method>
<method name="ModifiersState"><arg type="u" direction="in"/><arg type="b" direction="in"/></method>
<method name="CompanionAsking"><arg type="b" direction="out"/></method>
<method name="Toggle"/>
</interface></node>"#;
const NOT_ATTACHED: &str = "com.sergiopesch.voco.NotAttached";
const UNAVAILABLE: &str = "com.sergiopesch.voco.Unavailable";
const UNKNOWN_REQUEST: &str = "com.sergiopesch.voco.UnknownRequest";
const UNKNOWN_METHOD: &str = "com.sergiopesch.voco.UnknownMethod";
/// ReserveShortcut: the companion holds its grab at every status and renews it about
/// once a second.
const SHORTCUT_LEASE: Duration = Duration::from_millis(2500);
static OWNER: Mutex<Option<String>> = Mutex::new(None);
static LEVEL: Mutex<Option<(u64, f64, Instant)>> = Mutex::new(None);
// The attached Shell's latest proven grab: a ReserveShortcut accelerator.
static SHORTCUT_UNTIL: Mutex<Option<(String, Instant)>> = Mutex::new(None);
/// The same for its grab of the fix shortcut, a lease of its own: either grab
/// can fail, taken by something else in GNOME, while the other holds.
static FIX_UNTIL: Mutex<Option<Instant>> = Mutex::new(None);
/// The GTK accelerator of `crate::FIX_HOTKEY`.
pub(crate) const FIX_ACCELERATOR: &str = "<Super>z";
// The attached Shell once its companion asks for work with NextRequest: it
// takes the paste keys. Until its first call, VOCO pastes through uinput.
static ASKING: Mutex<Option<String>> = Mutex::new(None);
// The request VOCO waits on, its next id, and the serving thread's context,
// where the companion's pending call waits.
static OPEN: Mutex<Option<Open>> = Mutex::new(None);
static NEXT_REQUEST_ID: AtomicU32 = AtomicU32::new(1);
static SERVE_CONTEXT: Mutex<Option<glib::MainContext>> = Mutex::new(None);
// The companion reports a paste once its 36 ms gesture is out; longer means the
// Shell is stuck, and its keys may or may not have gone.
const PASTE_TIMEOUT: Duration = Duration::from_millis(1000);
/// A run of chords is at most a few hundred key events, 4 ms apart.
const CHORDS_TIMEOUT: Duration = Duration::from_secs(4);
const WINDOW_TIMEOUT: Duration = Duration::from_millis(500);
// A modifier check waits at most this long; the companion reads its state at once.
const MODIFIERS_TIMEOUT: Duration = Duration::from_millis(150);
// How long withdrawing a request waits for the serving thread.
const WITHDRAW_TIMEOUT: Duration = Duration::from_millis(500);
// VOCO keeps a NextRequest call this long before answering it with nothing.
const REQUEST_IDLE: Duration = Duration::from_secs(20);
const IDLE: (&str, u32) = ("idle", 0);

// Refreshed only by the authenticated Shell while it holds the compositor grab.
// A lost extension cannot permanently suppress the passive keyboard fallback.
pub(crate) fn reserves_current_shortcut(app: &tauri::AppHandle) -> bool {
    crate::tray::panel_snapshot(app).is_some_and(|state| reserves(&state))
}

fn reserves(state: &serde_json::Value) -> bool {
    is_attached() && holds_shortcut(state)
}

/// Whether the companion takes the fix shortcut, so passive evdev leaves it.
pub(crate) fn reserves_fix_shortcut() -> bool {
    is_attached() && holds_fix()
}

fn holds_fix() -> bool {
    FIX_UNTIL
        .lock()
        .ok()
        .and_then(|until| *until)
        .is_some_and(|until| Instant::now() < until)
}

/// One fresh reservation decides both routes: while it suppresses passive evdev,
/// Shell's consumed chord toggles; otherwise evdev toggles and Shell's is refused.
fn holds_shortcut(state: &serde_json::Value) -> bool {
    shortcut_accelerator(state).is_some_and(lease_matches)
}

fn lease_matches(key: &str) -> bool {
    SHORTCUT_UNTIL
        .lock()
        .ok()
        .and_then(|until| until.clone())
        .is_some_and(|(reserved, until)| reserved == key && Instant::now() < until)
}

fn reserve(key: &str, lease: Duration) {
    if let Ok(mut until) = SHORTCUT_UNTIL.lock() {
        *until = Some((key.to_owned(), Instant::now() + lease));
    }
}

/// The configured chord Shell grabs whenever attached, idle included.
fn shortcut_accelerator(state: &serde_json::Value) -> Option<&str> {
    state["shortcutAccelerator"]
        .as_str()
        .filter(|value| is_preset_accelerator(value))
}

/// The chords passive Wayland evdev also observes; Shell can reserve no other.
fn is_preset_accelerator(value: &str) -> bool {
    crate::Preset::ALL
        .iter()
        .any(|preset| preset.accelerator() == value)
}

fn reserve_shortcut(state: &serde_json::Value, accelerator: &str) -> bool {
    // The dictation shortcut never has these keys: VOCO then names no fix's.
    if state["fixAccelerator"] == FIX_ACCELERATOR && accelerator == FIX_ACCELERATOR {
        if let Ok(mut until) = FIX_UNTIL.lock() {
            *until = Some(Instant::now() + SHORTCUT_LEASE);
        }
        return true;
    }
    let accepted = shortcut_accelerator(state) == Some(accelerator);
    if accepted {
        reserve(accelerator, SHORTCUT_LEASE);
    }
    accepted
}

pub fn is_attached() -> bool {
    OWNER.lock().is_ok_and(|owner| owner.is_some())
}

fn set_owner(sender: Option<String>) {
    if let Ok(mut owner) = OWNER.lock() {
        *owner = sender;
    }
    if let Ok(mut asking) = ASKING.lock() {
        *asking = None;
    }
    end_requests();
    // Attach, Detach and lease expiry change what the companion check reports.
    crate::panel_setup::invalidate_check();
}

/// Sample the authenticated compositor, not an asynchronously polled shortcut
/// flag. An ordinary streaming paste may race the physical Stop chord. Only a
/// companion that asks for work can answer.
pub(crate) fn paste_modifiers_clear() -> Result<bool, String> {
    if !companion_asks_for_work() {
        return Err("The GNOME panel isn't asking for work; no paste keys were sent.".into());
    }
    let id = next_request_id();
    match ask(Request::Modifiers(id), id, MODIFIERS_TIMEOUT) {
        Ok(Report::Modifiers(clear)) => Ok(clear),
        _ => Err("Could not verify released keyboard modifiers; no paste keys were sent.".into()),
    }
}

/// Whether the attached Shell's companion asks VOCO for work, so it takes the
/// paste keys: from its first NextRequest in this attachment.
pub(crate) fn companion_asks_for_work() -> bool {
    let Some(owner) = OWNER.lock().ok().and_then(|owner| owner.clone()) else {
        return false;
    };
    ASKING
        .lock()
        .is_ok_and(|asking| asking.as_deref() == Some(owner.as_str()))
}

/// Whether the companion asks VOCO for work. The VOCO that serves
/// the bridge knows; another process, such as `voco --check-desktop-input`,
/// asks that VOCO. None when no VOCO answers.
pub(crate) fn companion_asks_for_voco() -> Option<bool> {
    if SERVE_CONTEXT.lock().is_ok_and(|context| context.is_some()) {
        return Some(companion_asks_for_work());
    }
    ask_running_voco()
}

/// The answer of the VOCO that serves the bridge, within half a second.
pub(crate) fn ask_running_voco() -> Option<bool> {
    let bus = gio::bus_get_sync(gio::BusType::Session, gio::Cancellable::NONE).ok()?;
    bus.call_sync(
        Some(NAME),
        PATH,
        INTERFACE,
        "CompanionAsking",
        None,
        None,
        gio::DBusCallFlags::NO_AUTO_START,
        500,
        gio::Cancellable::NONE,
    )
    .ok()?
    .get::<(bool,)>()
    .map(|(asking,)| asking)
}

/// Work for the companion. A confined VOCO can answer the Shell but not call
/// it, so the companion keeps one NextRequest call pending (AGENTS.md).
#[derive(Debug, Clone, PartialEq, Eq)]
enum Request {
    Paste(u32),
    Modifiers(u32),
    /// A fix by keys (fix_keys.rs): the chords' names, and which window has
    /// the keyboard. A companion before version 27 answers neither.
    Chords(u32, String),
    Window(u32),
    Changed,
}

impl Request {
    fn wire(&self) -> (String, u32) {
        match self {
            Self::Paste(id) => ("paste".into(), *id),
            Self::Modifiers(id) => ("modifiers".into(), *id),
            Self::Chords(id, chords) => (format!("chords {chords}"), *id),
            Self::Window(id) => ("window".into(), *id),
            Self::Changed => ("changed".into(), 0),
        }
    }
}

/// What the companion reported for VOCO's open request.
#[derive(Debug, PartialEq)]
enum Report {
    Pasted(u64),
    Refused(String),
    Modifiers(bool),
    Chords,
    Window(crate::focused_window::Window),
}

/// The one request VOCO waits on, and where its report goes: pastes are
/// serialized, and a modifier check comes just before its paste.
struct Open {
    id: u32,
    report: mpsc::Sender<Report>,
}

/// The serving thread's NextRequest call and the work no call has taken yet.
/// gio's invocations aren't Send, so both stay on that thread.
#[derive(Default)]
struct Work {
    pending: Option<(gio::DBusMethodInvocation, glib::SourceId)>,
    queue: VecDeque<Request>,
}

thread_local! {
    static WORK: RefCell<Work> = RefCell::new(Work::default());
}

fn next_request_id() -> u32 {
    NEXT_REQUEST_ID.fetch_add(1, Ordering::Relaxed)
}

/// A NextRequest from the attached Shell: queued work answers it at once;
/// otherwise it waits for some, at most REQUEST_IDLE.
fn hold_request(invocation: gio::DBusMethodInvocation) {
    WORK.with(|work| {
        let mut work = work.borrow_mut();
        if let Some(request) = work.queue.pop_front() {
            invocation.return_value(Some(&request.wire().to_variant()));
            return;
        }
        // The companion re-arms only after an answer, so a second call replaces the first.
        if let Some((earlier, timer)) = work.pending.take() {
            timer.remove();
            earlier.return_value(Some(&IDLE.to_variant()));
        }
        let timer = glib::timeout_add_local_once(REQUEST_IDLE, || {
            WORK.with(|work| {
                if let Some((invocation, _)) = work.borrow_mut().pending.take() {
                    invocation.return_value(Some(&IDLE.to_variant()));
                }
            });
        });
        work.pending = Some((invocation, timer));
    });
}

/// Hand a request to the pending call, or queue it for the next; changes
/// coalesce.
fn give(request: Request) {
    WORK.with(|work| {
        let mut work = work.borrow_mut();
        if let Some((invocation, timer)) = work.pending.take() {
            timer.remove();
            invocation.return_value(Some(&request.wire().to_variant()));
        } else if request != Request::Changed || !work.queue.contains(&Request::Changed) {
            work.queue.push_back(request);
        }
    });
}

/// Take back a request no call has taken. False once one has, when the
/// companion may be acting on it.
fn withdraw(request: Request) -> bool {
    WORK.with(|work| {
        let queue = &mut work.borrow_mut().queue;
        let queued = queue.len();
        queue.retain(|waiting| *waiting != request);
        queue.len() < queued
    })
}

/// A new attachment, or none, ends the old one's call and work.
fn end_requests() {
    WORK.with(|work| {
        let mut work = work.borrow_mut();
        work.queue.clear();
        if let Some((invocation, timer)) = work.pending.take() {
            timer.remove();
            invocation.return_dbus_error(NOT_ATTACHED, "The VOCO panel detached");
        }
    });
}

/// Run f on the serving thread, where the companion's call waits. None when
/// there is no such thread or it doesn't answer in time.
fn on_serving_thread<T: Send + 'static>(
    f: impl FnOnce() -> T + Send + 'static,
    timeout: Duration,
) -> Option<T> {
    let context = SERVE_CONTEXT.lock().ok()?.clone()?;
    let (answer, answers) = mpsc::channel();
    context.invoke(move || {
        let _ = answer.send(f());
    });
    answers.recv_timeout(timeout).ok()
}

/// Why a request came back without its report.
#[derive(Debug, PartialEq)]
enum Unanswered {
    /// Withdrawn before any call took it: the companion never saw it.
    NeverTaken,
    /// Taken, or not known to be withdrawn: the companion may have acted.
    NoReport,
}

/// Ask the companion and wait for its report on this request.
fn ask(request: Request, id: u32, timeout: Duration) -> Result<Report, Unanswered> {
    let (report, reports) = mpsc::channel();
    let asked = request.clone();
    if let Ok(mut open) = OPEN.lock() {
        *open = Some(Open { id, report });
    }
    let started = Instant::now();
    let _ = on_serving_thread(move || give(request), timeout);
    let outcome = reports
        .recv_timeout(timeout.saturating_sub(started.elapsed()))
        // Withdrawn on the serving thread, where calls take work, no call can
        // take it afterwards.
        .map_err(
            |_| match on_serving_thread(move || withdraw(asked), WITHDRAW_TIMEOUT) {
                Some(true) => Unanswered::NeverTaken,
                _ => Unanswered::NoReport,
            },
        );
    if let Ok(mut open) = OPEN.lock() {
        if open.as_ref().is_some_and(|open| open.id == id) {
            *open = None;
        }
    }
    outcome
}

/// A report from the attached Shell, accepted only for VOCO's open request.
fn report_for(id: u32, report: Report) -> Reply {
    let Ok(open) = OPEN.lock() else {
        return Err((UNAVAILABLE, "Panel unavailable"));
    };
    match open.as_ref() {
        Some(open) if open.id == id => {
            let _ = open.report.send(report);
            Ok(None)
        }
        _ => Err((UNKNOWN_REQUEST, "No such request is open")),
    }
}

/// What a failed companion paste leaves behind.
#[derive(Debug, PartialEq)]
pub(crate) enum CompanionPasteError {
    /// No Insert was sent, so the text can wait for the next paste.
    NoMutation(String),
    /// Keys may have been sent.
    Uncertain(String),
}

/// Shift+Insert typed by the companion inside GNOME Shell. Returns when the
/// Insert press went out, by the companion's clock.
pub(crate) fn companion_paste() -> Result<Instant, CompanionPasteError> {
    if !companion_asks_for_work() {
        return Err(CompanionPasteError::NoMutation(
            "The GNOME panel isn't attached; no paste keys were sent.".into(),
        ));
    }
    let id = next_request_id();
    let reply = ask(Request::Paste(id), id, PASTE_TIMEOUT);
    let now = Instant::now();
    let now_us = glib::monotonic_time();
    match reply {
        Ok(Report::Pasted(insert_us)) => Ok(instant_at(insert_us, now, now_us)),
        Ok(Report::Refused(reason)) => Err(refusal(&reason)),
        Ok(_) | Err(Unanswered::NoReport) => Err(CompanionPasteError::Uncertain(
            "The GNOME panel's paste may not have finished.".into(),
        )),
        Err(Unanswered::NeverTaken) => Err(CompanionPasteError::NoMutation(
            "The GNOME panel didn't take the paste; no paste keys were sent.".into(),
        )),
    }
}

/// The chords of a fix by keys, typed by the companion. True when all went out.
pub(crate) fn companion_chords(chords: &[crate::fix_keys::Chord]) -> bool {
    let names: Vec<String> = chords.iter().map(|chord| chord.wire()).collect();
    let id = next_request_id();
    let reply = ask(Request::Chords(id, names.join(" ")), id, CHORDS_TIMEOUT);
    reply == Ok(Report::Chords)
}

/// The window GNOME gives the keyboard, as the companion sees it.
pub(crate) fn companion_window() -> Option<crate::focused_window::Window> {
    let id = next_request_id();
    match ask(Request::Window(id), id, WINDOW_TIMEOUT) {
        Ok(Report::Window(window)) => Some(window),
        _ => None,
    }
}

/// A refusal sent no Insert: it comes before any key, or with a modifier down
/// under the gesture's Shift, which then came back up alone. A gesture cut
/// short by disabling may have typed.
fn refusal(reason: &str) -> CompanionPasteError {
    match reason {
        "Disabled" => CompanionPasteError::Uncertain(
            "The GNOME panel stopped before the paste finished.".into(),
        ),
        "ModifiersHeld" => CompanionPasteError::NoMutation(
            "A keyboard modifier is held; the GNOME panel sent no Insert.".into(),
        ),
        "Busy" => CompanionPasteError::NoMutation(
            "Another paste is in flight; no paste keys were sent.".into(),
        ),
        _ => CompanionPasteError::NoMutation(
            "The GNOME panel refused the paste; no paste keys were sent.".into(),
        ),
    }
}

/// The Instant of a GLib monotonic time (CLOCK_MONOTONIC microseconds, as
/// Instant counts on Linux), from an Instant and the monotonic time read just
/// after it.
fn instant_at(at_us: u64, now: Instant, now_us: i64) -> Instant {
    let ago =
        u64::try_from(now_us.saturating_sub(i64::try_from(at_us).unwrap_or(i64::MAX))).unwrap_or(0);
    now.checked_sub(Duration::from_micros(ago)).unwrap_or(now)
}

pub fn clear_shortcut() {
    if let Ok(mut until) = FIX_UNTIL.lock() {
        *until = None;
    }
    if let Ok(mut until) = SHORTCUT_UNTIL.lock() {
        *until = None;
    }
}

/// Wake only the attached shell when authoritative state changes, through its
/// pending call; meter frames remain bounded polling and no state is broadcast
/// to unrelated bus clients.
pub fn publish() {
    if !companion_asks_for_work() {
        return;
    }
    if let Some(context) = SERVE_CONTEXT
        .lock()
        .ok()
        .and_then(|context| context.clone())
    {
        context.invoke(|| give(Request::Changed));
    }
}

pub fn update_level(app: &tauri::AppHandle, epoch: u64, value: f64) {
    let Some(state) = app.try_state::<crate::tray::TrayMutex>() else {
        return;
    };
    let Ok(state) = state.lock() else {
        return;
    };
    if state.runtime.epoch != epoch
        || state.runtime.dictation_status != crate::tray::DictationStatus::Recording
    {
        return;
    }
    if let Ok(mut level) = LEVEL.lock() {
        *level = Some((
            epoch,
            if value.is_finite() {
                value.clamp(0.0, 1.0)
            } else {
                0.0
            },
            Instant::now(),
        ));
    }
}

pub fn level(epoch: u64, status: crate::tray::DictationStatus) -> f64 {
    if status != crate::tray::DictationStatus::Recording {
        return 0.0;
    }
    LEVEL
        .lock()
        .ok()
        .and_then(|level| *level)
        .filter(|(owner, _, at)| *owner == epoch && at.elapsed() < Duration::from_millis(250))
        .map_or(0.0, |(_, value, _)| value)
}

pub fn reset_level() {
    if let Ok(mut level) = LEVEL.lock() {
        *level = None;
    }
}

#[derive(Default)]
struct Lease {
    sender: String,
    seen: Option<Instant>,
    last_stop: String,
    fix: FixGrab,
}

/// What this companion made of the fix shortcut VOCO offers it.
#[derive(Clone, Copy, Default, PartialEq, Eq)]
enum FixGrab {
    #[default]
    NotOffered,
    Offered(Instant),
    /// It holds the grab, or said that something else has the keys, or the
    /// person was told that it knows of no fix.
    Settled,
}

/// A companion that knows the fix takes it or says why not at its first look
/// at VOCO's state; the ones before version 26 never do.
const FIX_ANSWER: Duration = Duration::from_secs(10);

impl Lease {
    /// At each look at `state`: whether this companion is one from before the
    /// fix, which GNOME keeps running until the next sign-in. Super+Z reaches
    /// the app until then. True once.
    fn leaves_the_fix(&mut self, state: &serde_json::Value, now: Instant) -> bool {
        match self.fix {
            FixGrab::NotOffered if state["fixAccelerator"] == FIX_ACCELERATOR => {
                self.fix = FixGrab::Offered(now);
            }
            FixGrab::Offered(since) if now.saturating_duration_since(since) >= FIX_ANSWER => {
                self.fix = FixGrab::Settled;
                return state["fixAccelerator"] == FIX_ACCELERATOR;
            }
            _ => {}
        }
        false
    }

    fn admits(&self, sender: &str) -> bool {
        self.seen.is_some() && self.sender == sender
    }
}

/// The application behind the bridge; tests substitute a recording double.
trait Host {
    fn snapshot(&self) -> Option<serde_json::Value>;
    /// A press of the snap's GNOME shortcut, or one of its repeats while the
    /// chord is held.
    fn shortcut_press(&self);
    /// The ordinary shortcut toggle, with native debounce and arbitration.
    fn toggle(&self);
    /// The fix shortcut.
    fn fix(&self);
    /// GNOME refused the companion the fix shortcut. True once the person knows.
    fn fix_taken(&self) -> bool;
    /// The attached companion is an older one, which leaves the fix shortcut.
    fn fix_waits_for_sign_in(&self) {}
    fn action(&self, action: &str, token: &str) -> bool;
    fn show_tray(&self, visible: bool);
}

impl Host for tauri::AppHandle {
    fn snapshot(&self) -> Option<serde_json::Value> {
        crate::tray::panel_snapshot(self)
    }

    fn shortcut_press(&self) {
        crate::trace_hotkey_event("bus_toggle_received", Some("gnome_shortcut"));
        if crate::gnome_shortcut::note_bus_press() {
            crate::eval_toggle_with_backend(self, "gnome_shortcut");
        } else {
            crate::trace_hotkey_event("bus_toggle_repeat_ignored", Some("gnome_shortcut"));
        }
    }

    fn toggle(&self) {
        crate::eval_toggle_with_backend(self, "gnome_panel");
    }

    fn fix(&self) {
        crate::eval_fix(self, "gnome_panel");
    }

    fn fix_taken(&self) -> bool {
        crate::command_binding::fix_taken()
    }

    fn fix_waits_for_sign_in(&self) {
        crate::command_binding::fix_waits_for_sign_in();
    }

    fn action(&self, action: &str, token: &str) -> bool {
        crate::tray::panel_action(self, action, token)
    }

    fn show_tray(&self, visible: bool) {
        crate::tray::panel_visibility(self, visible);
    }
}

/// Forget the Shell connection: nothing stays reserved and the native tray returns.
fn release(host: &impl Host, lease: &mut Lease) {
    *lease = Lease::default();
    clear_shortcut();
    set_owner(None);
    host.show_tray(true);
}

type Reply = Result<Option<glib::Variant>, (&'static str, &'static str)>;

/// Only the snap answers Toggle: a package's shortcut has other routes.
fn toggle_admitted() -> bool {
    #[cfg(test)]
    if TOGGLE_ADMITTED.load(std::sync::atomic::Ordering::SeqCst) {
        return true;
    }
    crate::confinement::is_snap()
}

/// The tests answer Toggle as the snap does.
#[cfg(test)]
static TOGGLE_ADMITTED: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);

/// Every method but Attach, answered only for the attached Shell connection,
/// except CompanionAsking, which any caller may ask, and in the snap Toggle:
/// GNOME 46's custom shortcut calls it for each press, where launching
/// `voco --toggle` took about 150 ms. Any program of the session may run that
/// command, so any may call this.
fn handle(
    host: &impl Host,
    lease: &mut Lease,
    sender: &str,
    method: &str,
    parameters: &glib::Variant,
) -> Reply {
    if method == "CompanionAsking" {
        return Ok(Some((companion_asks_for_work(),).to_variant()));
    }
    if method == "Toggle" && toggle_admitted() {
        // Answered whatever the press did, a repeat included: the shortcut's
        // command falls back to `voco --toggle` only when this call fails.
        host.shortcut_press();
        return Ok(None);
    }
    if !lease.admits(sender) {
        return Err((NOT_ATTACHED, "Attach from GNOME Shell first"));
    }
    let accepted = match method {
        "ReserveShortcut" => {
            let (accelerator,) = parameters.get::<(String,)>().unwrap_or_default();
            if accelerator == FIX_ACCELERATOR {
                lease.fix = FixGrab::Settled;
            }
            host.snapshot()
                .is_some_and(|state| reserve_shortcut(&state, &accelerator))
        }
        "Action" => {
            let (action, token) = parameters.get::<(String, String)>().unwrap_or_default();
            if action == "shortcut" {
                // The ReserveShortcut grab covers every status; its chord is the plain toggle.
                let accepted = host.snapshot().is_some_and(|state| holds_shortcut(&state));
                if accepted {
                    host.toggle();
                }
                accepted
            } else if action == "fix" {
                let accepted = holds_fix();
                if accepted {
                    host.fix();
                }
                accepted
            } else if action == "fix-taken" {
                lease.fix = FixGrab::Settled;
                // Only where VOCO asks for the grab, and has none.
                let named = host
                    .snapshot()
                    .is_some_and(|state| state["fixAccelerator"] == FIX_ACCELERATOR);
                named && !holds_fix() && host.fix_taken()
            } else {
                let repeated = action == "stop" && lease.last_stop == token;
                let accepted = !repeated && host.action(&action, &token);
                if accepted && action == "stop" {
                    lease.last_stop = token;
                    // An already queued evdev observation must not
                    // turn this consumed Stop into a fresh Start.
                    crate::LAST_TOGGLE_MS.store(
                        crate::shortcut_monotonic_ms(),
                        std::sync::atomic::Ordering::SeqCst,
                    );
                }
                accepted
            }
        }
        "GetState" => {
            lease.seen = Some(Instant::now());
            let state = host.snapshot().unwrap_or(serde_json::Value::Null);
            if lease.leaves_the_fix(&state, Instant::now()) {
                host.fix_waits_for_sign_in();
            }
            return Ok(Some((state.to_string(),).to_variant()));
        }
        "Detach" => {
            release(host, lease);
            return Ok(None);
        }
        "PasteDone" => {
            let (id, insert_us) = parameters.get::<(u32, u64)>().unwrap_or_default();
            return report_for(id, Report::Pasted(insert_us));
        }
        "PasteRefused" => {
            let (id, reason) = parameters.get::<(u32, String)>().unwrap_or_default();
            return report_for(id, Report::Refused(reason));
        }
        "ChordsDone" => {
            let (id,) = parameters.get::<(u32,)>().unwrap_or_default();
            return report_for(id, Report::Chords);
        }
        "WindowState" => {
            let (id, window, class, process) = parameters
                .get::<(u32, String, String, u32)>()
                .unwrap_or_default();
            let window = crate::focused_window::Window {
                id: window,
                class,
                process: Some(process),
            };
            return report_for(id, Report::Window(window));
        }
        "ModifiersState" => {
            let (id, clear) = parameters.get::<(u32, bool)>().unwrap_or_default();
            return report_for(id, Report::Modifiers(clear));
        }
        _ => return Err((UNKNOWN_METHOD, "Unknown panel method")),
    };
    Ok(Some((accepted,).to_variant()))
}

pub fn setup(app: &tauri::AppHandle) {
    serve(app.clone());
}

/// Owns the bridge's name and answers the attached Shell for host. Its calls run
/// on the thread-default main context of the caller.
fn serve<H: Host + Clone + Send + Sync + 'static>(app: H) {
    if let Ok(mut context) = SERVE_CONTEXT.lock() {
        *context = Some(glib::MainContext::ref_thread_default());
    }
    let lease = Arc::new(Mutex::new(Lease::default()));
    let expiry_app = app.clone();
    let expiry_lease = lease.clone();
    glib::timeout_add_seconds(1, move || {
        if let Ok(mut lease) = expiry_lease.lock() {
            if lease
                .seen
                .is_some_and(|seen| seen.elapsed() > Duration::from_secs(5))
            {
                release(&expiry_app, &mut lease);
            }
        }
        glib::ControlFlow::Continue
    });
    let lost_app = app.clone();
    gio::bus_own_name(
        gio::BusType::Session,
        NAME,
        gio::BusNameOwnerFlags::DO_NOT_QUEUE,
        move |connection, _| {
            let info = gio::DBusNodeInfo::for_xml(XML).expect("static panel interface");
            let interface = info.lookup_interface(INTERFACE).expect("panel interface");
            let app = app.clone();
            let lease = lease.clone();
            let result = connection.register_object(
                PATH,
                &interface,
                move |connection, sender, _, _, method, parameters, invocation| {
                    let Ok(mut lease) = lease.lock() else {
                        invocation.return_dbus_error(UNAVAILABLE, "Panel unavailable");
                        return;
                    };
                    if method == "Attach" {
                        // Only the session's GNOME Shell can lease the indicator or
                        // read the meter; never trust a caller-supplied identity.
                        let owner = connection
                            .call_sync(
                                Some("org.freedesktop.DBus"),
                                "/org/freedesktop/DBus",
                                "org.freedesktop.DBus",
                                "GetNameOwner",
                                Some(&("org.gnome.Shell",).to_variant()),
                                None,
                                gio::DBusCallFlags::NONE,
                                500,
                                gio::Cancellable::NONE,
                            )
                            .ok()
                            .and_then(|v| v.get::<(String,)>());
                        let allowed = owner.is_some_and(|(owner,)| owner == sender);
                        if allowed {
                            lease.sender = sender.to_owned();
                            lease.seen = Some(Instant::now());
                            // A new lease never inherits a grab; Shell proves its own.
                            clear_shortcut();
                            set_owner(Some(sender.to_owned()));
                            app.show_tray(false);
                        }
                        invocation.return_value(Some(&(allowed,).to_variant()));
                        return;
                    }
                    // Kept until VOCO has work for the companion: a confined
                    // VOCO can only answer the Shell (AGENTS.md).
                    if method == "NextRequest" {
                        if !lease.admits(sender) {
                            invocation
                                .return_dbus_error(NOT_ATTACHED, "Attach from GNOME Shell first");
                            return;
                        }
                        if let Ok(mut asking) = ASKING.lock() {
                            *asking = Some(sender.to_owned());
                        }
                        hold_request(invocation);
                        return;
                    }
                    match handle(&app, &mut lease, sender, method, &parameters) {
                        Ok(reply) => invocation.return_value(reply.as_ref()),
                        Err((name, message)) => invocation.return_dbus_error(name, message),
                    }
                },
                |_, _, _, _, _| ().to_variant(),
                |_, _, _, _, _, _| false,
            );
            if let Err(error) = result {
                log::warn!("Panel bridge unavailable: {error}");
            }
        },
        |_, _| {},
        move |_, _| {
            crate::panel_setup::invalidate_check();
            lost_app.show_tray(true);
        },
    );
}

/// For insertion.rs's private-desktop paste test, which pastes as one process
/// per chunk: serves the panel bridge for an idle host and returns once the
/// session's companion has attached and asked for work.
#[cfg(test)]
pub(crate) fn serve_for_fixture(timeout: Duration) -> Result<(), String> {
    #[derive(Clone)]
    struct Idle;
    impl Host for Idle {
        fn snapshot(&self) -> Option<serde_json::Value> {
            Some(
                serde_json::json!({"version": 1, "token": "fixture", "stopSession": "", "status": "idle",
                "description": "Ready", "canStop": false, "canOpen": false, "level": 0}),
            )
        }
        fn shortcut_press(&self) {}
        fn toggle(&self) {}
        fn fix(&self) {}
        fn fix_taken(&self) -> bool {
            false
        }
        fn action(&self, _action: &str, _token: &str) -> bool {
            false
        }
        fn show_tray(&self, _visible: bool) {}
    }
    std::thread::spawn(|| {
        let context = glib::MainContext::new();
        let _default = context.acquire().expect("a new main context");
        context
            .with_thread_default(|| {
                serve(Idle);
                glib::MainLoop::new(Some(&context), false).run();
            })
            .expect("a thread-default main context");
    });
    let started = Instant::now();
    while !companion_asks_for_work() {
        if started.elapsed() > timeout {
            return Err("GNOME Shell's companion did not ask for work".into());
        }
        std::thread::sleep(Duration::from_millis(20));
    }
    Ok(())
}

/// For the portal suite (portal_fixture.rs): serves the bridge for a host
/// that only counts the calls of GNOME's shortcut, which the snap answers
/// for any caller. Returns once this process owns the bridge's name.
#[cfg(test)]
pub(crate) fn serve_shortcut_for_fixture(pressed: fn(), timeout: Duration) -> Result<(), String> {
    #[derive(Clone)]
    struct Shortcut(fn());
    impl Host for Shortcut {
        fn snapshot(&self) -> Option<serde_json::Value> {
            None
        }
        fn shortcut_press(&self) {
            (self.0)();
        }
        fn toggle(&self) {}
        fn fix(&self) {}
        fn fix_taken(&self) -> bool {
            false
        }
        fn action(&self, _action: &str, _token: &str) -> bool {
            false
        }
        fn show_tray(&self, _visible: bool) {}
    }
    std::thread::spawn(move || {
        let context = glib::MainContext::new();
        let _default = context.acquire().expect("a new main context");
        context
            .with_thread_default(|| {
                serve(Shortcut(pressed));
                glib::MainLoop::new(Some(&context), false).run();
            })
            .expect("a thread-default main context");
    });
    let bus = gio::bus_get_sync(gio::BusType::Session, gio::Cancellable::NONE)
        .map_err(|error| error.to_string())?;
    let started = Instant::now();
    loop {
        let owned = bus
            .call_sync(
                Some("org.freedesktop.DBus"),
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus",
                "NameHasOwner",
                Some(&(NAME,).to_variant()),
                None,
                gio::DBusCallFlags::NONE,
                500,
                gio::Cancellable::NONE,
            )
            .ok()
            .and_then(|reply| reply.get::<(bool,)>())
            .is_some_and(|(owned,)| owned);
        if owned {
            return Ok(());
        }
        if started.elapsed() > timeout {
            return Err(format!("{NAME} has no owner"));
        }
        std::thread::sleep(Duration::from_millis(20));
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::{Cell, RefCell};

    // OWNER and SHORTCUT_UNTIL are process-wide; tests using them take turns.
    static SERIAL: Mutex<()> = Mutex::new(());

    fn serial() -> std::sync::MutexGuard<'static, ()> {
        SERIAL.lock().unwrap_or_else(|error| error.into_inner())
    }

    #[derive(Default)]
    struct FakeHost {
        state: Option<serde_json::Value>,
        presses: Cell<usize>,
        toggles: Cell<usize>,
        fixes: Cell<usize>,
        fixes_taken: Cell<usize>,
        actions: RefCell<Vec<(String, String)>>,
        tray: Cell<Option<bool>>,
    }

    impl Host for FakeHost {
        fn snapshot(&self) -> Option<serde_json::Value> {
            self.state.clone()
        }

        fn shortcut_press(&self) {
            self.presses.set(self.presses.get() + 1);
        }

        fn toggle(&self) {
            self.toggles.set(self.toggles.get() + 1);
        }

        fn fix(&self) {
            self.fixes.set(self.fixes.get() + 1);
        }

        fn fix_taken(&self) -> bool {
            self.fixes_taken.set(self.fixes_taken.get() + 1);
            true
        }

        fn action(&self, action: &str, token: &str) -> bool {
            self.actions
                .borrow_mut()
                .push((action.to_owned(), token.to_owned()));
            true
        }

        fn show_tray(&self, visible: bool) {
            self.tray.set(Some(visible));
        }
    }

    fn fake(state: serde_json::Value) -> FakeHost {
        FakeHost {
            state: Some(state),
            ..FakeHost::default()
        }
    }

    fn idle(accelerator: Option<&str>) -> serde_json::Value {
        serde_json::json!({"token":"3:7", "status":"idle", "canStop":false,
            "shortcutAccelerator":accelerator})
    }

    /// Start from an empty bridge with `sender` attached as the Shell.
    fn attach(sender: &str) -> Lease {
        clear_shortcut();
        set_owner(Some(sender.to_owned()));
        Lease {
            sender: sender.to_owned(),
            seen: Some(Instant::now()),
            ..Lease::default()
        }
    }

    fn call(
        host: &FakeHost,
        lease: &mut Lease,
        sender: &str,
        method: &str,
        parameters: glib::Variant,
    ) -> Result<bool, &'static str> {
        handle(host, lease, sender, method, &parameters)
            .map(|reply| {
                reply
                    .and_then(|reply| reply.get::<(bool,)>())
                    .is_some_and(|(accepted,)| accepted)
            })
            .map_err(|(name, _)| name)
    }

    fn reserve_call(accelerator: &str) -> glib::Variant {
        (accelerator,).to_variant()
    }

    fn shortcut_call() -> glib::Variant {
        ("shortcut", "").to_variant()
    }

    #[test]
    fn shell_may_grab_only_a_preset_accelerator() {
        let named = |accelerator: &str| {
            shortcut_accelerator(&serde_json::json!({ "shortcutAccelerator": accelerator }))
                .map(str::to_owned)
        };
        for preset in ["<Super>x", "<Alt>d", "<Alt><Shift>d"] {
            assert_eq!(named(preset).as_deref(), Some(preset));
        }
        for other in ["<Super>d", "<Alt>x", "<Super><Shift>x", "<Control>v", ""] {
            assert_eq!(named(other), None, "{other}");
        }
    }

    #[test]
    fn fresh_idle_reservation_suppresses_only_its_attached_current_chord() {
        let _serial = serial();
        let host = fake(idle(Some("<Alt>d")));
        let mut lease = attach(":1.5");
        assert_eq!(
            call(
                &host,
                &mut lease,
                ":1.5",
                "ReserveShortcut",
                reserve_call("<Alt>d")
            ),
            Ok(true)
        );
        let (_, until) = SHORTCUT_UNTIL.lock().unwrap().clone().unwrap();
        assert!(until > Instant::now() + Duration::from_secs(1));
        let mut state = idle(Some("<Alt>d"));
        assert!(reserves(&state));
        // One grab covers every status, not only an active capture.
        for status in ["recording", "processing", "attention"] {
            state["status"] = status.into();
            assert!(reserves(&state));
        }
        assert!(!reserves(&idle(Some("<Alt><Shift>d"))));
        assert!(!reserves(&idle(Some("<Control>v"))));
        assert!(!reserves(&idle(None)));
        set_owner(None);
        assert!(!reserves(&idle(Some("<Alt>d"))));
        set_owner(Some(":1.5".into()));
        assert!(reserves(&idle(Some("<Alt>d"))));
        *SHORTCUT_UNTIL.lock().unwrap() =
            Some(("<Alt>d".into(), Instant::now() - Duration::from_millis(1)));
        assert!(!reserves(&idle(Some("<Alt>d"))));
        assert_eq!(
            call(
                &host,
                &mut lease,
                ":1.5",
                "ReserveShortcut",
                reserve_call("<Alt>d")
            ),
            Ok(true)
        );
        clear_shortcut();
        assert!(!reserves(&idle(Some("<Alt>d"))));
        set_owner(None);
    }

    #[test]
    fn only_the_attached_shell_can_reserve_the_current_supported_chord() {
        let _serial = serial();
        let host = fake(idle(Some("<Alt>d")));
        let mut lease = attach(":1.5");
        for (sender, lease) in [(":1.9", &mut lease), (":1.5", &mut Lease::default())] {
            assert_eq!(
                call(
                    &host,
                    lease,
                    sender,
                    "ReserveShortcut",
                    reserve_call("<Alt>d")
                ),
                Err(NOT_ATTACHED)
            );
        }
        assert!(!reserves(&idle(Some("<Alt>d"))));
        for accelerator in ["<Alt><Shift>d", "<Control>v", "", "3:1/<Alt>d"] {
            assert_eq!(
                call(
                    &host,
                    &mut lease,
                    ":1.5",
                    "ReserveShortcut",
                    reserve_call(accelerator)
                ),
                Ok(false)
            );
            assert!(!reserves(&idle(Some("<Alt>d"))));
        }
        let unsupported = fake(idle(Some("<Control>v")));
        assert_eq!(
            call(
                &unsupported,
                &mut lease,
                ":1.5",
                "ReserveShortcut",
                reserve_call("<Control>v")
            ),
            Ok(false)
        );
        assert!(SHORTCUT_UNTIL.lock().unwrap().is_none());
        assert_eq!(
            call(
                &host,
                &mut lease,
                ":1.5",
                "ReserveShortcut",
                reserve_call("<Alt>d")
            ),
            Ok(true)
        );
        assert_eq!(
            call(&host, &mut lease, ":1.5", "Detach", ().to_variant()),
            Ok(false)
        );
        assert_eq!(host.tray.get(), Some(true));
        assert!(!is_attached());
        assert!(SHORTCUT_UNTIL.lock().unwrap().is_none());
        assert_eq!(
            call(
                &host,
                &mut lease,
                ":1.5",
                "ReserveShortcut",
                reserve_call("<Alt>d")
            ),
            Err(NOT_ATTACHED)
        );
    }

    #[test]
    fn consumed_shortcut_toggles_only_for_the_reserving_attached_shell() {
        let _serial = serial();
        let host = fake(idle(Some("<Alt>d")));
        let mut lease = attach(":1.5");
        assert_eq!(
            call(
                &host,
                &mut lease,
                ":1.5",
                "ReserveShortcut",
                reserve_call("<Alt>d")
            ),
            Ok(true)
        );
        for (sender, lease) in [(":1.9", &mut lease), (":1.5", &mut Lease::default())] {
            assert_eq!(
                call(&host, lease, sender, "Action", shortcut_call()),
                Err(NOT_ATTACHED)
            );
        }
        assert_eq!(host.toggles.get(), 0);
        for _ in 0..2 {
            assert_eq!(
                call(&host, &mut lease, ":1.5", "Action", shortcut_call()),
                Ok(true)
            );
        }
        // Each consumed chord is one ordinary toggle; native debounce is the only one.
        assert_eq!(host.toggles.get(), 2);
        assert!(host.actions.borrow().is_empty());
        // Without a fresh reservation passive evdev owns the chord instead.
        for state in [idle(Some("<Alt><Shift>d")), idle(None)] {
            let other = fake(state);
            assert_eq!(
                call(&other, &mut lease, ":1.5", "Action", shortcut_call()),
                Ok(false)
            );
            assert_eq!(other.toggles.get(), 0);
        }
        clear_shortcut();
        assert_eq!(
            call(&host, &mut lease, ":1.5", "Action", shortcut_call()),
            Ok(false)
        );
        assert_eq!(host.toggles.get(), 2);
        set_owner(None);
    }

    #[test]
    fn a_companion_from_before_the_fix_is_told_from_one_that_answers() {
        let offers = serde_json::json!({ "fixAccelerator": FIX_ACCELERATOR });
        let start = Instant::now();
        let mut old = Lease::default();
        assert!(!old.leaves_the_fix(&offers, start));
        assert!(!old.leaves_the_fix(&offers, start + Duration::from_secs(9)));
        assert!(old.leaves_the_fix(&offers, start + FIX_ANSWER));
        assert!(!old.leaves_the_fix(&offers, start + FIX_ANSWER * 2), "once");
        // Dictation has the keys: there is no fix for a companion to take.
        let mut none = Lease::default();
        assert!(!none.leaves_the_fix(&serde_json::json!({}), start));
        assert!(!none.leaves_the_fix(&serde_json::json!({}), start + FIX_ANSWER));

        let _serial = serial();
        clear_shortcut();
        let mut state = idle(Some("<Super>x"));
        state["fixAccelerator"] = serde_json::json!(FIX_ACCELERATOR);
        let host = fake(state);
        for answer in [
            ("ReserveShortcut", reserve_call(FIX_ACCELERATOR)),
            ("Action", ("fix-taken", "").to_variant()),
        ] {
            let mut lease = attach(":1.5");
            assert!(call(&host, &mut lease, ":1.5", answer.0, answer.1).is_ok());
            assert!(!lease.leaves_the_fix(&offers, start));
            assert!(!lease.leaves_the_fix(&offers, start + FIX_ANSWER * 2));
        }
        clear_shortcut();
        set_owner(None);
    }

    #[test]
    fn a_consumed_fix_shortcut_needs_its_own_reservation() {
        let _serial = serial();
        clear_shortcut();
        let mut state = idle(Some("<Super>x"));
        state["fixAccelerator"] = serde_json::json!(FIX_ACCELERATOR);
        let host = fake(state);
        let mut lease = attach(":1.5");
        let press = || ("fix", "").to_variant();
        // The dictation shortcut's grab says nothing about the fix's.
        assert_eq!(
            call(
                &host,
                &mut lease,
                ":1.5",
                "ReserveShortcut",
                reserve_call("<Super>x")
            ),
            Ok(true)
        );
        assert_eq!(
            call(&host, &mut lease, ":1.5", "Action", press()),
            Ok(false)
        );
        assert!(!reserves_fix_shortcut());
        // GNOME refusing that grab is told; a companion that holds it is not believed.
        let refused = || ("fix-taken", "").to_variant();
        assert_eq!(
            call(&host, &mut lease, ":1.5", "Action", refused()),
            Ok(true)
        );
        assert_eq!(
            call(
                &host,
                &mut lease,
                ":1.5",
                "ReserveShortcut",
                reserve_call(FIX_ACCELERATOR)
            ),
            Ok(true)
        );
        assert!(reserves_fix_shortcut());
        assert_eq!(call(&host, &mut lease, ":1.5", "Action", press()), Ok(true));
        assert_eq!((host.fixes.get(), host.toggles.get()), (1, 0));
        assert_eq!(
            call(&host, &mut lease, ":1.5", "Action", refused()),
            Ok(false)
        );
        assert_eq!(host.fixes_taken.get(), 1);
        // A shortcut dictation has taken over is never leased to the fix.
        let taken = fake(idle(Some("<Super>x")));
        assert_eq!(
            call(
                &taken,
                &mut lease,
                ":1.5",
                "ReserveShortcut",
                reserve_call(FIX_ACCELERATOR)
            ),
            Ok(false)
        );
        clear_shortcut();
        assert!(!reserves_fix_shortcut());
        assert_eq!(
            call(&host, &mut lease, ":1.5", "Action", press()),
            Ok(false)
        );
        set_owner(None);
    }

    #[test]
    fn released_or_expired_reservation_does_not_suppress_passive_start() {
        let _serial = serial();
        *SHORTCUT_UNTIL.lock().unwrap() =
            Some(("<Alt>d".into(), Instant::now() + Duration::from_secs(1)));
        assert!(lease_matches("<Alt>d"));
        assert!(!lease_matches("<Alt><Shift>d"));
        clear_shortcut();
        assert!(!lease_matches("<Alt>d"));
        *SHORTCUT_UNTIL.lock().unwrap() =
            Some(("<Alt>d".into(), Instant::now() - Duration::from_millis(1)));
        assert!(!lease_matches("<Alt>d"));
        clear_shortcut();
    }

    #[test]
    fn the_bridge_lives_under_the_maintainers_domain() {
        // The Snap Store reviews the snap's dbus slot by its name (#256).
        for name in [
            NAME,
            INTERFACE,
            NOT_ATTACHED,
            UNAVAILABLE,
            UNKNOWN_REQUEST,
            UNKNOWN_METHOD,
        ] {
            assert!(name.starts_with("com.sergiopesch.voco."), "{name}");
        }
        assert!(PATH.starts_with("/com/sergiopesch/voco/"), "{PATH}");
        // No companion from before the name can attach, so its members are gone.
        let info = gio::DBusNodeInfo::for_xml(XML).unwrap();
        let interface = info.lookup_interface(INTERFACE).unwrap();
        assert!(interface.lookup_method("ReserveStopShortcut").is_none());
        assert!(interface.lookup_signal("Changed").is_none());
        assert!(interface.lookup_method("NextRequest").is_some());
    }

    #[test]
    fn each_request_has_its_wire_name() {
        assert_eq!(Request::Paste(4).wire(), ("paste".to_string(), 4));
        assert_eq!(Request::Modifiers(5).wire(), ("modifiers".to_string(), 5));
        assert_eq!(Request::Changed.wire(), ("changed".to_string(), 0));
    }

    #[test]
    fn waiting_changes_coalesce_and_withdrawn_work_is_gone() {
        end_requests();
        give(Request::Changed);
        give(Request::Changed);
        give(Request::Paste(3));
        WORK.with(|work| {
            assert_eq!(
                work.borrow().queue,
                VecDeque::from([Request::Changed, Request::Paste(3)])
            );
        });
        assert!(withdraw(Request::Paste(3)));
        assert!(!withdraw(Request::Paste(3)), "already withdrawn");
        end_requests();
        WORK.with(|work| assert!(work.borrow().queue.is_empty()));
    }

    #[test]
    fn only_the_open_request_takes_a_report() {
        let _serial = serial();
        let (report, reports) = mpsc::channel();
        *OPEN.lock().unwrap() = Some(Open { id: 5, report });
        assert_eq!(
            report_for(4, Report::Pasted(9)),
            Err((UNKNOWN_REQUEST, "No such request is open"))
        );
        assert_eq!(report_for(5, Report::Pasted(9)), Ok(None));
        assert_eq!(reports.try_recv(), Ok(Report::Pasted(9)));
        *OPEN.lock().unwrap() = None;
    }

    #[test]
    fn refusals_typed_nothing_and_a_cut_gesture_may_have() {
        for reason in ["ModifiersHeld", "Busy", "Unfamiliar"] {
            assert!(
                matches!(refusal(reason), CompanionPasteError::NoMutation(_)),
                "{reason}"
            );
        }
        assert!(matches!(
            refusal("Disabled"),
            CompanionPasteError::Uncertain(_)
        ));
    }

    #[test]
    fn work_goes_to_the_shell_that_asked_in_this_attachment() {
        let _serial = serial();
        set_owner(Some(":1.5".into()));
        assert!(!companion_asks_for_work(), "attached, not yet asking");
        *ASKING.lock().unwrap() = Some(":1.5".into());
        assert!(companion_asks_for_work());
        set_owner(Some(":1.6".into()));
        assert!(!companion_asks_for_work(), "a new attachment asks again");
        set_owner(None);
    }

    #[test]
    fn any_caller_learns_whether_the_companion_asks_for_work() {
        let _serial = serial();
        let host = fake(idle(Some("<Alt>d")));
        let mut lease = attach(":1.5");
        let ask = |lease: &mut Lease, sender: &str| {
            call(&host, lease, sender, "CompanionAsking", ().to_variant())
        };
        // `voco --check-desktop-input` in the snap asks from its own connection.
        assert_eq!(ask(&mut Lease::default(), ":1.9"), Ok(false));
        *ASKING.lock().unwrap() = Some(":1.5".into());
        assert_eq!(ask(&mut Lease::default(), ":1.9"), Ok(true));
        assert_eq!(ask(&mut lease, ":1.5"), Ok(true));
        assert!(lease.admits(":1.5"), "asking changes no lease");
        set_owner(None);
        assert_eq!(ask(&mut Lease::default(), ":1.9"), Ok(false));
        let info = gio::DBusNodeInfo::for_xml(XML).unwrap();
        let interface = info.lookup_interface(INTERFACE).unwrap();
        assert!(interface.lookup_method("CompanionAsking").is_some());
    }

    #[test]
    fn the_snaps_shortcut_calls_toggle_from_any_sender() {
        use std::sync::atomic::Ordering;
        let _serial = serial();
        let host = fake(idle(None));
        let toggle = |host: &FakeHost| {
            handle(
                host,
                &mut Lease::default(),
                ":1.77",
                "Toggle",
                &().to_variant(),
            )
            .map_err(|(name, _)| name)
        };
        // A package answers it as any other method: for the attached Shell only.
        assert_eq!(toggle(&host), Err(NOT_ATTACHED));
        assert_eq!(host.presses.get(), 0);
        TOGGLE_ADMITTED.store(true, Ordering::SeqCst);
        let answered = toggle(&host);
        TOGGLE_ADMITTED.store(false, Ordering::SeqCst);
        // An answer whatever the press did: the command behind GNOME's
        // shortcut launches `voco --toggle` only when the call fails.
        assert_eq!(answered, Ok(None));
        assert_eq!((host.presses.get(), host.toggles.get()), (1, 0));
        let info = gio::DBusNodeInfo::for_xml(XML).unwrap();
        assert!(info
            .lookup_interface(INTERFACE)
            .unwrap()
            .lookup_method("Toggle")
            .is_some());
    }

    #[test]
    fn the_voco_serving_the_bridge_answers_for_itself() {
        let _serial = serial();
        *SERVE_CONTEXT.lock().unwrap() = Some(glib::MainContext::new());
        set_owner(Some(":1.5".into()));
        assert_eq!(companion_asks_for_voco(), Some(false));
        *ASKING.lock().unwrap() = Some(":1.5".into());
        assert_eq!(companion_asks_for_voco(), Some(true));
        set_owner(None);
        *SERVE_CONTEXT.lock().unwrap() = None;
    }

    #[test]
    fn work_no_call_took_is_withdrawn_and_typed_nothing() {
        let _serial = serial();
        // A serving thread with no pending call: the paste waits in its queue.
        let (ready, serving) = mpsc::channel();
        let thread = std::thread::spawn(move || {
            let context = glib::MainContext::new();
            let main = glib::MainLoop::new(Some(&context), false);
            context
                .with_thread_default(|| {
                    ready.send((context.clone(), main.clone())).unwrap();
                    main.run();
                })
                .unwrap();
        });
        let (context, main) = serving.recv().unwrap();
        *SERVE_CONTEXT.lock().unwrap() = Some(context);
        assert_eq!(
            ask(Request::Paste(8), 8, Duration::from_millis(50)),
            Err(Unanswered::NeverTaken)
        );
        assert!(OPEN.lock().unwrap().is_none(), "the request is closed");
        *SERVE_CONTEXT.lock().unwrap() = None;
        main.quit();
        thread.join().unwrap();
    }

    #[test]
    fn the_companions_insert_time_becomes_an_instant() {
        let now = Instant::now();
        assert_eq!(
            now.duration_since(instant_at(9_000, now, 10_000)),
            Duration::from_micros(1_000)
        );
        // A time after now, or beyond any clock, is now.
        assert_eq!(instant_at(11_000, now, 10_000), now);
        assert_eq!(instant_at(u64::MAX, now, 10_000), now);
    }
}
