//! Same-session GNOME panel bridge. Leases restore the native tray after shell loss.
use glib::translate::{from_glib_borrow, from_glib_full, from_glib_none, ToGlibPtr};
use glib::variant::ToVariant;
use std::cell::RefCell;
use std::collections::VecDeque;
use std::sync::atomic::{AtomicU32, Ordering};
use std::sync::{mpsc, Arc, Mutex};
use std::time::{Duration, Instant};
use tauri::Manager;
use webkit2gtk::gio;

use crate::insertion::GnomeKeyboard;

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
<method name="ModifiersState"><arg type="u" direction="in"/><arg type="b" direction="in"/></method>
<method name="ShellHasKeyboard"><arg type="u" direction="in"/></method>
<method name="NoWindow"><arg type="u" direction="in"/></method>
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
/// How long the indicator stays the companion's without a GetState from it.
const PANEL_LEASE: Duration = Duration::from_secs(5);
static OWNER: Mutex<Option<String>> = Mutex::new(None);
// Counts each Attach and each end of an attachment.
static ATTACHMENT: AtomicU32 = AtomicU32::new(0);
static LEVEL: Mutex<Option<(u64, f64, Instant)>> = Mutex::new(None);
// The attached Shell's latest proven grab: a ReserveShortcut accelerator.
static SHORTCUT_UNTIL: Mutex<Option<(String, Instant)>> = Mutex::new(None);
// The attached Shell once its companion asks for work with NextRequest: it
// takes the paste keys. Until its first call, VOCO pastes through uinput.
static ASKING: Mutex<Option<String>> = Mutex::new(None);
// The request VOCO waits on, its next id, and the serving thread's context,
// where the companion's pending call waits.
static OPEN: Mutex<Option<Open>> = Mutex::new(None);
static NEXT_REQUEST_ID: AtomicU32 = AtomicU32::new(1);
static SERVE_CONTEXT: Mutex<Option<glib::MainContext>> = Mutex::new(None);
// The companion reports a paste as soon as its keys are out, which beside a
// screen reader takes up to 200 ms, and longer with Bounce Keys. After that the
// Shell is stuck, and they may or may not have gone.
const PASTE_TIMEOUT: Duration = Duration::from_millis(1000);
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
    let accepted = shortcut_accelerator(state) == Some(accelerator);
    if accepted {
        reserve(accelerator, SHORTCUT_LEASE);
    }
    accepted
}

pub fn is_attached() -> bool {
    OWNER.lock().is_ok_and(|owner| owner.is_some())
}

/// 0 until a companion has attached, and a new number each time one attaches
/// or is gone.
pub(crate) fn attachment() -> u32 {
    ATTACHMENT.load(Ordering::SeqCst)
}

fn set_owner(sender: Option<String>) {
    if let Ok(mut owner) = OWNER.lock() {
        *owner = sender;
    }
    ATTACHMENT.fetch_add(1, Ordering::SeqCst);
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

/// Who would get a paste's keys. A companion from before version 27 can't tell
/// that nobody would, nor one from before 26 that the Shell would, and it answers
/// only about the modifiers.
pub(crate) fn keyboard() -> Option<GnomeKeyboard> {
    if !companion_asks_for_work() {
        return None;
    }
    let id = next_request_id();
    match ask(Request::Modifiers(id), id, MODIFIERS_TIMEOUT) {
        Ok(Report::ShellHasKeyboard) => Some(GnomeKeyboard::Shell),
        Ok(Report::NoWindow) => Some(GnomeKeyboard::Nobody),
        Ok(Report::Modifiers(_)) => Some(GnomeKeyboard::App),
        _ => None,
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
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Request {
    Paste(u32),
    Modifiers(u32),
    Changed,
}

impl Request {
    fn wire(self) -> (&'static str, u32) {
        match self {
            Self::Paste(id) => ("paste", id),
            Self::Modifiers(id) => ("modifiers", id),
            Self::Changed => ("changed", 0),
        }
    }
}

/// What the companion reported for VOCO's open request.
#[derive(Debug, PartialEq)]
enum Report {
    Pasted(u64),
    Refused(String),
    Modifiers(bool),
    /// In place of the modifiers: the Shell would take the keys itself, or
    /// nobody would.
    ShellHasKeyboard,
    NoWindow,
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
            |_| match on_serving_thread(move || withdraw(request), WITHDRAW_TIMEOUT) {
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
    let bounce = crate::key_filters::gnome().bounce.unwrap_or_default();
    let reply = ask(Request::Paste(id), id, PASTE_TIMEOUT + bounce);
    let now = Instant::now();
    let now_us = glib::monotonic_time();
    match reply {
        Ok(Report::Pasted(insert_us)) => Ok(instant_at(insert_us, now, now_us)),
        Ok(Report::Refused(reason)) => Err(refusal(&reason)),
        Ok(Report::Modifiers(_) | Report::ShellHasKeyboard | Report::NoWindow)
        | Err(Unanswered::NoReport) => Err(CompanionPasteError::Uncertain(
            "The GNOME panel's paste may not have finished.".into(),
        )),
        Err(Unanswered::NeverTaken) => Err(CompanionPasteError::NoMutation(
            "The GNOME panel didn't take the paste; no paste keys were sent.".into(),
        )),
    }
}

/// A refusal comes before any key, except that a modifier can go down just as
/// the keys do, and the app may then have got another chord. A companion before
/// version 27, and beside a screen reader a later one too, waits between its
/// keys. It also refuses there, while another paste is in flight, and when it is
/// disabled, by when the Insert may have gone.
fn refusal(reason: &str) -> CompanionPasteError {
    match reason {
        "Disabled" => CompanionPasteError::Uncertain(
            "The GNOME panel stopped before the paste finished.".into(),
        ),
        "ModifierWentDown" => {
            CompanionPasteError::Uncertain(crate::x11_keyboard::WENT_UNDER.into())
        }
        "ModifiersHeld" => CompanionPasteError::NoMutation(
            "A keyboard modifier is held; the GNOME panel sent no Insert.".into(),
        ),
        "ShellHasKeyboard" => CompanionPasteError::NoMutation(
            "GNOME's own menu, dialog or overview has the keyboard; the GNOME panel sent no Insert."
                .into(),
        ),
        "Busy" => CompanionPasteError::NoMutation(
            "Another paste is in flight; no paste keys were sent.".into(),
        ),
        "NoWindow" => CompanionPasteError::NoMutation(
            "No app you can see has the keyboard, so the GNOME panel sent no paste keys.".into(),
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

/// VOCO applied `current` as its shortcut, in place of `previous`. The lease
/// names the keys the Shell holds, so only other keys end it. Retry and Reset
/// apply the shortcut VOCO already had: the Shell keeps its grab then and
/// proves it again only within a second, and until it did every press was
/// refused, reaching neither VOCO nor the focused app.
pub fn shortcut_applied(previous: &str, current: &str) {
    if previous != current {
        clear_shortcut();
    }
}

fn clear_shortcut() {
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

/// The meter's level. The window's recorder names the page it is of; VOCO's own
/// sends none with a read, which only the page that records can make.
pub fn update_level(app: &tauri::AppHandle, epoch: Option<u64>, value: f64) {
    let Some(state) = app.try_state::<crate::tray::TrayMutex>() else {
        return;
    };
    let Ok(state) = state.lock() else {
        return;
    };
    let current = state.runtime.epoch;
    if epoch.is_some_and(|epoch| epoch != current)
        || state.runtime.dictation_status != crate::tray::DictationStatus::Recording
    {
        return;
    }
    if let Ok(mut level) = LEVEL.lock() {
        *level = Some((
            current,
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
    /// A `watch` runs. It outlives a lease given back until its next look.
    watched: bool,
}

impl Lease {
    fn admits(&self, sender: &str) -> bool {
        self.seen.is_some() && self.sender == sender
    }

    /// What is left of the lease at each look: None without one, and once it
    /// ends here because nothing is.
    fn look(&mut self, host: &impl Host) -> Option<Duration> {
        let left = self
            .seen
            .map(|seen| PANEL_LEASE.saturating_sub(seen.elapsed()));
        if left == Some(Duration::ZERO) {
            release(host, self);
        }
        let left = left.filter(|left| !left.is_zero());
        self.watched = left.is_some();
        left
    }
}

/// Ends a lease that Shell stopped renewing, which brings back GNOME's tray
/// icon. Runs only beside a lease, and looks when it could have run out.
fn watch<H: Host + Send + 'static>(host: H, lease: Arc<Mutex<Lease>>, left: Duration) {
    // A timer counts whole milliseconds: one more, so that it can't look early.
    glib::timeout_add_once(left + Duration::from_millis(1), move || {
        let left = lease
            .lock()
            .unwrap_or_else(std::sync::PoisonError::into_inner)
            .look(&host);
        if let Some(left) = left {
            watch(host, lease, left);
        }
    });
}

/// The application behind the bridge; tests substitute a recording double.
trait Host {
    fn snapshot(&self) -> Option<serde_json::Value>;
    /// A press of the snap's GNOME shortcut, or one of its repeats while the
    /// chord is held.
    fn shortcut_press(&self);
    /// The ordinary shortcut toggle, with native debounce and arbitration.
    fn toggle(&self);
    fn action(&self, action: &str, token: &str) -> bool;
    fn show_tray(&self, visible: bool);
    /// The companion that was attached is gone.
    fn companion_gone(&self) {}
}

impl Host for tauri::AppHandle {
    fn snapshot(&self) -> Option<serde_json::Value> {
        crate::tray::panel_snapshot(self)
    }

    fn shortcut_press(&self) {
        use crate::gnome_shortcut::{note_bus_call, Call};
        crate::trace_hotkey_event("bus_toggle_received", Some("gnome_shortcut"));
        let app = self.clone();
        let call = note_bus_call(move |pressed| {
            crate::eval_press_with_backend(&app, "gnome_shortcut", pressed);
        });
        let event = match call {
            Call::Press => return,
            Call::Unsettled => "bus_toggle_held_back",
            Call::SamePress | Call::Repeat => "bus_toggle_repeat_ignored",
        };
        crate::trace_hotkey_event(event, Some("gnome_shortcut"));
    }

    fn toggle(&self) {
        crate::eval_toggle_with_backend(self, "gnome_panel");
    }

    fn action(&self, action: &str, token: &str) -> bool {
        crate::tray::panel_action(self, action, token)
    }

    fn show_tray(&self, visible: bool) {
        crate::tray::panel_visibility(self, visible);
    }

    fn companion_gone(&self) {
        crate::watch_for_lost_shortcut(self);
    }
}

/// Forget the Shell connection: nothing stays reserved and the native tray returns.
fn release(host: &impl Host, lease: &mut Lease) {
    *lease = Lease {
        watched: lease.watched,
        ..Lease::default()
    };
    clear_shortcut();
    set_owner(None);
    host.show_tray(true);
    host.companion_gone();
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
        // Answered whatever the press did, a repeat included: after any error
        // the shortcut's command runs `voco --toggle`.
        host.shortcut_press();
        return Ok(None);
    }
    if !lease.admits(sender) {
        return Err((NOT_ATTACHED, "Attach from GNOME Shell first"));
    }
    let accepted = match method {
        "ReserveShortcut" => {
            let (accelerator,) = parameters.get::<(String,)>().unwrap_or_default();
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
        "ModifiersState" => {
            let (id, clear) = parameters.get::<(u32, bool)>().unwrap_or_default();
            return report_for(id, Report::Modifiers(clear));
        }
        "ShellHasKeyboard" => {
            let (id,) = parameters.get::<(u32,)>().unwrap_or_default();
            return report_for(id, Report::ShellHasKeyboard);
        }
        "NoWindow" => {
            let (id,) = parameters.get::<(u32,)>().unwrap_or_default();
            return report_for(id, Report::NoWindow);
        }
        _ => return Err((UNKNOWN_METHOD, "Unknown panel method")),
    };
    Ok(Some((accepted,).to_variant()))
}

pub fn setup(app: &tauri::AppHandle) {
    serve(app.clone());
}

/// Answers the calls that arrive for `interface` at `PATH`: the caller, the
/// method, its parameters and the invocation to answer.
type Answer =
    Box<dyn Fn(&gio::DBusConnection, &str, &str, glib::Variant, gio::DBusMethodInvocation)>;

/// Registers `answer` on `connection`, on the caller's thread-default context.
///
/// gio's `register_object` takes GLib's route for bindings, which hands the
/// invocation to the closure and never drops its own reference. Each call then
/// stayed in memory, and the companion polls 20 times a second as VOCO records.
/// The C interface gives the invocation away, so answering it frees it.
fn register(
    connection: &gio::DBusConnection,
    interface: &gio::DBusInterfaceInfo,
    answer: Answer,
) -> Result<(), glib::Error> {
    unsafe extern "C" fn call(
        connection: *mut gio::ffi::GDBusConnection,
        sender: *const std::ffi::c_char,
        _path: *const std::ffi::c_char,
        _interface: *const std::ffi::c_char,
        method: *const std::ffi::c_char,
        parameters: *mut glib::ffi::GVariant,
        invocation: *mut gio::ffi::GDBusMethodInvocation,
        answer: glib::ffi::gpointer,
    ) {
        let answer = unsafe { &*answer.cast::<Answer>() };
        let connection = unsafe { from_glib_borrow::<_, gio::DBusConnection>(connection) };
        // A peer-to-peer connection has no sender names.
        let sender: Option<glib::GString> = unsafe { from_glib_none(sender) };
        let method: glib::GString = unsafe { from_glib_none(method) };
        answer(
            &connection,
            sender.as_deref().unwrap_or_default(),
            &method,
            unsafe { from_glib_none(parameters) },
            unsafe { from_glib_full(invocation) },
        );
    }
    unsafe extern "C" fn free(answer: glib::ffi::gpointer) {
        drop(unsafe { Box::from_raw(answer.cast::<Answer>()) });
    }
    let table = gio::ffi::GDBusInterfaceVTable {
        method_call: Some(call),
        get_property: None,
        set_property: None,
        padding: [std::ptr::null_mut(); 8],
    };
    let mut error = std::ptr::null_mut();
    // SAFETY: GLib copies the table, keeps `answer` until it calls `free` once,
    // and passes `call` live arguments with the invocation's own reference.
    let id = unsafe {
        gio::ffi::g_dbus_connection_register_object(
            connection.to_glib_none().0,
            PATH.to_glib_none().0,
            interface.to_glib_none().0,
            &table,
            Box::into_raw(Box::new(answer)).cast(),
            Some(free),
            &mut error,
        )
    };
    if id == 0 {
        return Err(unsafe { from_glib_full(error) });
    }
    Ok(())
}

/// Owns the bridge's name and answers the attached Shell for host. Its calls run
/// on the thread-default main context of the caller.
fn serve<H: Host + Clone + Send + Sync + 'static>(app: H) {
    if let Ok(mut context) = SERVE_CONTEXT.lock() {
        *context = Some(glib::MainContext::ref_thread_default());
    }
    let lease = Arc::new(Mutex::new(Lease::default()));
    let lost_app = app.clone();
    gio::bus_own_name(
        gio::BusType::Session,
        NAME,
        gio::BusNameOwnerFlags::DO_NOT_QUEUE,
        move |connection, _| {
            let info = gio::DBusNodeInfo::for_xml(XML).expect("static panel interface");
            let interface = info.lookup_interface(INTERFACE).expect("panel interface");
            let app = app.clone();
            let shared = lease.clone();
            let result = register(
                &connection,
                &interface,
                Box::new(move |connection, sender, method, parameters, invocation| {
                    let Ok(mut lease) = shared.lock() else {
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
                            if !std::mem::replace(&mut lease.watched, true) {
                                watch(app.clone(), shared.clone(), PANEL_LEASE);
                            }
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
                }),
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
        actions: RefCell<Vec<(String, String)>>,
        tray: Cell<Option<bool>>,
        gone: Cell<usize>,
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

        fn action(&self, action: &str, token: &str) -> bool {
            self.actions
                .borrow_mut()
                .push((action.to_owned(), token.to_owned()));
            true
        }

        fn show_tray(&self, visible: bool) {
            self.tray.set(Some(visible));
        }

        fn companion_gone(&self) {
            self.gone.set(self.gone.get() + 1);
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
    fn only_a_change_of_shortcut_ends_the_lease() {
        let _serial = serial();
        let host = fake(idle(Some("<Super>x")));
        let mut lease = attach(":1.5");
        let press = |lease: &mut Lease| call(&host, lease, ":1.5", "Action", shortcut_call());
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
        // Retry and Reset apply the shortcut VOCO already had. The Shell still
        // holds its keys, so the next press is VOCO's.
        shortcut_applied("Super+X", "Super+X");
        assert_eq!(press(&mut lease), Ok(true));
        // Other keys: the Shell proves its grab of them itself.
        shortcut_applied("Super+X", "Alt+D");
        assert_eq!(press(&mut lease), Ok(false));
        assert_eq!(host.toggles.get(), 1);
        set_owner(None);
    }

    #[test]
    fn a_lease_is_watched_until_it_ends_and_no_longer() {
        let _serial = serial();
        let host = fake(idle(None));
        let mut lease = attach(":1.5");
        lease.watched = true;
        // Renewed a second ago: the next look is when it could have run out.
        lease.seen = Some(Instant::now() - Duration::from_secs(1));
        let left = lease.look(&host).unwrap();
        assert!(left <= PANEL_LEASE - Duration::from_secs(1));
        assert!(left > PANEL_LEASE - Duration::from_secs(2));
        assert!(lease.watched && lease.admits(":1.5"));
        // Given back: one look more, unless Shell attaches again before it.
        release(&host, &mut lease);
        assert!(lease.watched);
        assert_eq!(lease.look(&host), None);
        assert!(!lease.watched);
        // Not renewed for the whole lease: it ends at that look.
        let mut lease = attach(":1.5");
        lease.watched = true;
        host.tray.set(None);
        lease.seen = Some(Instant::now() - PANEL_LEASE);
        assert_eq!(lease.look(&host), None);
        assert!(!lease.watched && !lease.admits(":1.5"));
        assert_eq!(host.tray.get(), Some(true));
    }

    #[test]
    fn a_companion_that_goes_is_noticed_however_it_went() {
        let _serial = serial();
        let host = fake(idle(None));
        let mut lease = attach(":1.5");
        let attached = attachment();
        assert_ne!(attached, 0);
        let detach = ().to_variant();
        assert_eq!(call(&host, &mut lease, ":1.5", "Detach", detach), Ok(false));
        assert_eq!(host.gone.get(), 1);
        assert_ne!(attachment(), attached);
        // Or Shell just stops asking.
        let mut lease = attach(":1.5");
        lease.seen = Some(Instant::now() - PANEL_LEASE);
        lease.look(&host);
        assert_eq!(host.gone.get(), 2);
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
        assert_eq!(Request::Paste(4).wire(), ("paste", 4));
        assert_eq!(Request::Modifiers(5).wire(), ("modifiers", 5));
        assert_eq!(Request::Changed.wire(), ("changed", 0));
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
    fn refusals_typed_nothing_and_keys_met_by_a_modifier_may_have() {
        for reason in ["ModifiersHeld", "ShellHasKeyboard", "Busy", "Unfamiliar"] {
            assert!(
                matches!(refusal(reason), CompanionPasteError::NoMutation(_)),
                "{reason}"
            );
        }
        // Said as on X11, not as a reason this VOCO doesn't know.
        assert!(matches!(
            refusal("NoWindow"),
            CompanionPasteError::NoMutation(message) if message.contains("No app you can see")
        ));
        for reason in ["Disabled", "ModifierWentDown"] {
            assert!(
                matches!(refusal(reason), CompanionPasteError::Uncertain(_)),
                "{reason}"
            );
        }
    }

    #[test]
    fn the_companion_says_when_no_app_has_the_keyboard() {
        let _serial = serial();
        let mut lease = attach(":1.5");
        // No companion that asks for work, so nobody can tell.
        assert_eq!(keyboard(), None);
        *ASKING.lock().unwrap() = Some(":1.5".into());
        let mut answered = |method: &str, clear: Option<bool>| {
            std::thread::scope(|threads| {
                let asked = threads.spawn(keyboard);
                let id = loop {
                    if let Some(open) = OPEN.lock().unwrap().as_ref() {
                        break open.id;
                    }
                    std::thread::yield_now();
                };
                let parameters = match clear {
                    Some(clear) => (id, clear).to_variant(),
                    None => (id,).to_variant(),
                };
                let host = FakeHost::default();
                assert!(call(&host, &mut lease, ":1.5", method, parameters).is_ok());
                asked.join().unwrap()
            })
        };
        let shell = Some(GnomeKeyboard::Shell);
        assert_eq!(answered("ShellHasKeyboard", None), shell);
        assert_eq!(answered("NoWindow", None), Some(GnomeKeyboard::Nobody));
        // An app has it, and a modifier is another matter.
        let app = Some(GnomeKeyboard::App);
        assert_eq!(answered("ModifiersState", Some(true)), app);
        assert_eq!(answered("ModifiersState", Some(false)), app);
        set_owner(None);
        let info = gio::DBusNodeInfo::for_xml(XML).unwrap();
        let interface = info.lookup_interface(INTERFACE).unwrap();
        for method in ["ShellHasKeyboard", "NoWindow"] {
            assert!(interface.lookup_method(method).is_some(), "{method}");
        }
    }

    /// GNOME's X11 session, where the Shell opens a menu between VOCO's look
    /// before its copy and the keys, which then reached the menu. Run by the X11
    /// application delivery suite.
    #[test]
    #[ignore = "Needs a private X server; its keys reach whatever has the focus"]
    fn a_menu_the_shell_opens_after_the_copy_gets_no_words_on_a_real_server() {
        use x11rb::connection::Connection;
        use x11rb::protocol::xproto::{ConnectionExt, GrabMode};
        assert!(
            !std::path::Path::new("/dev/input").exists(),
            "Run only in a private desktop namespace"
        );
        let _serial = serial();
        let mut lease = attach(":1.5");
        *ASKING.lock().unwrap() = Some(":1.5".into());
        let (shell, screen) = x11rb::connect(None).unwrap();
        let (root, now, mode) = (
            shell.setup().roots[screen].root,
            x11rb::CURRENT_TIME,
            GrabMode::ASYNC,
        );
        let error = std::thread::scope(|threads| {
            let pasted = threads.spawn(|| crate::insertion::desktop_paste("Never typed."));
            let mut menu = false;
            while !pasted.is_finished() {
                let Some(id) = OPEN.lock().unwrap().as_ref().map(|open| open.id) else {
                    std::thread::yield_now();
                    continue;
                };
                let (method, parameters) = if menu {
                    ("ShellHasKeyboard", (id,).to_variant())
                } else {
                    ("ModifiersState", (id, true).to_variant())
                };
                let host = FakeHost::default();
                let _ = call(&host, &mut lease, ":1.5", method, parameters);
                if !menu {
                    let taken = shell.grab_keyboard(true, root, now, mode, mode);
                    taken.unwrap().reply().unwrap();
                    menu = true;
                }
            }
            pasted.join().unwrap().unwrap_err()
        });
        set_owner(None);
        assert_eq!(error.held_back, Some(crate::insertion::HeldBack::Shell));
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
    fn an_answered_call_is_freed() {
        use gio::prelude::{ObjectExt, SocketExt};
        // The companion's two ends on one private socket pair, with no bus.
        let (here, there) = std::os::unix::net::UnixStream::pair().unwrap();
        let connect = |stream: std::os::unix::net::UnixStream, flags, guid: Option<&str>| {
            let socket = unsafe { gio::Socket::from_fd(stream) }.unwrap();
            let stream = socket.connection_factory_create_connection();
            gio::DBusConnection::new_sync(&stream, guid, flags, None, gio::Cancellable::NONE)
                .unwrap()
        };
        let (ready, serving) = mpsc::channel();
        let server = std::thread::spawn(move || {
            let context = glib::MainContext::new();
            let main = glib::MainLoop::new(Some(&context), false);
            let answered = std::rc::Rc::new(RefCell::new(Vec::new()));
            let calls = answered.clone();
            context
                .with_thread_default(|| {
                    let connection = connect(
                        here,
                        gio::DBusConnectionFlags::AUTHENTICATION_SERVER
                            | gio::DBusConnectionFlags::AUTHENTICATION_ALLOW_ANONYMOUS,
                        Some(&gio::dbus_generate_guid()),
                    );
                    let info = gio::DBusNodeInfo::for_xml(XML).unwrap();
                    register(
                        &connection,
                        &info.lookup_interface(INTERFACE).unwrap(),
                        Box::new(move |_, _, method, parameters, invocation| {
                            assert_eq!(method, "ReserveShortcut");
                            assert_eq!(parameters, reserve_call("<Super>x"));
                            calls.borrow_mut().push(invocation.downgrade());
                            invocation.return_value(Some(&(true,).to_variant()));
                        }),
                    )
                    .unwrap();
                    ready.send(main.clone()).unwrap();
                    main.run();
                })
                .unwrap();
            let answered = answered.borrow();
            let kept = answered.iter().filter(|call| call.upgrade().is_some());
            (answered.len(), kept.count())
        });
        let caller = connect(
            there,
            gio::DBusConnectionFlags::AUTHENTICATION_CLIENT
                | gio::DBusConnectionFlags::AUTHENTICATION_ALLOW_ANONYMOUS,
            None,
        );
        let main = serving.recv().unwrap();
        for _ in 0..3 {
            let reply = caller
                .call_sync(
                    None,
                    PATH,
                    INTERFACE,
                    "ReserveShortcut",
                    Some(&reserve_call("<Super>x")),
                    None,
                    gio::DBusCallFlags::NONE,
                    2000,
                    gio::Cancellable::NONE,
                )
                .unwrap();
            assert_eq!(reply.get::<(bool,)>(), Some((true,)));
        }
        main.quit();
        // Answered, and still in memory.
        assert_eq!(server.join().unwrap(), (3, 0));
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
