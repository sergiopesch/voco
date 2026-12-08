//! Bind Wayland paste to its originating login, not logind's elected user display,
//! and follow that login's screen lock and the screensavers that lock without
//! telling logind.
use std::collections::HashMap;
use std::sync::atomic::{AtomicBool, AtomicU8, Ordering};
use std::sync::{Arc, LazyLock, Mutex};
use std::task::Poll;
use std::time::{Duration, Instant};

use glib::translate::{from_glib_full, ToGlibPtr};
use glib::variant::{ObjectPath, ToVariant};
use webkit2gtk::gio;

const SESSION_INTERFACE: &str = "org.freedesktop.login1.Session";
const LOOKUP_BUDGET: Duration = Duration::from_millis(750);
const MAX_SESSIONS: usize = 16;
// VOCO's device has no custom ID_SEAT rule, so libinput assigns it to seat0.
const KEYBOARD_SEAT: &str = "seat0";
const REFUSED: &str = "This desktop session isn't the active local session for VOCO's keyboard, so VOCO sent no paste keys.";
pub const LOCKED_DETAIL: &str = "The screen is locked, so VOCO sent no paste keys.";
pub const LOGIND_DENIED_DETAIL: &str = "The VOCO snap can't see whether this session is active or locked, so it sent no paste keys. Allow it in Settings, under Apps, then VOCO, or run snap connect voco:login-session-observe. Then try again.";
/// A snap receives no session signals, so it reads LockedHint this often.
const LOCK_POLL: Duration = Duration::from_secs(1);
/// Everything that says the screen is locked now.
static LOCKED: Lockers = Lockers::new();
/// Whether logind's last answer refused this process, as it refuses a snap
/// without login-session-observe.
static LOGIND_DENIED: AtomicBool = AtomicBool::new(false);
/// Whether logind has answered this process at all, even with an error.
static LOGIND_ANSWERED: AtomicBool = AtomicBool::new(false);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum LookupError {
    Missing,
    Unavailable,
    /// logind refused this process. Unlike Unavailable, this refuses keys.
    Denied,
}

#[derive(Clone, Debug)]
struct Session {
    id: String,
    uid: u32,
    kind: String,
    class: String,
    remote: bool,
    seat: String,
    active: bool,
    locked: bool,
}

impl Session {
    /// Keys may reach this login: it is in the foreground and not locked.
    fn usable(&self) -> bool {
        self.active && !self.locked
    }

    fn graphical_user(&self) -> bool {
        matches!(self.kind.as_str(), "wayland" | "x11") && self.class == "user"
    }

    /// Keys may reach this login when it is the user's, local and on the
    /// keyboard's seat, and graphical, or the text console a compositor such as
    /// Sway was started from, which logind types tty. Only process membership or
    /// a session ID binds a console; the fallback for user services binds only a
    /// graphical login.
    fn eligible(&self, uid: u32) -> bool {
        self.uid == uid
            && (self.graphical_user() || (self.kind == "tty" && self.class == "user"))
            && !self.remote
            && self.seat == KEYBOARD_SEAT
    }
}

trait Sessions {
    fn for_process(&self) -> Result<String, LookupError>;
    fn for_id(&self, id: &str) -> Result<String, LookupError>;
    fn for_user(&self, uid: u32) -> Result<Vec<(String, String)>, LookupError>;
    fn read(&self, path: &str) -> Result<Session, LookupError>;
}

#[derive(Debug, PartialEq, Eq)]
struct Origin {
    id: String,
    path: String,
}

#[derive(Debug, Default, PartialEq, Eq)]
enum Binding {
    #[default]
    Unresolved,
    Bound(Origin),
    Refused,
}

impl Binding {
    fn check(&mut self, sessions: &impl Sessions, uid: u32, hint: Option<&str>) -> bool {
        if *self == Self::Unresolved {
            let (binding, allowed) = resolve(sessions, uid, hint);
            *self = binding;
            return allowed;
        }
        let Self::Bound(origin) = self else {
            // Genuine unavailability retains the existing fail-open policy.
            return *self == Self::Unresolved;
        };
        match sessions.read(&origin.path) {
            Ok(session) if session.id == origin.id && session.eligible(uid) => session.usable(),
            Ok(_) | Err(LookupError::Missing) => {
                // A known departed/changed origin never becomes a different login.
                *self = Self::Refused;
                false
            }
            Err(LookupError::Unavailable) => true,
            Err(LookupError::Denied) => false,
        }
    }
}

/// Not bound yet. Genuine unavailability keeps the fail-open policy; a refusal
/// by logind refuses keys until a later check binds.
fn undecided(error: LookupError) -> (Binding, bool) {
    (Binding::Unresolved, error != LookupError::Denied)
}

fn bind(sessions: &impl Sessions, path: String, uid: u32, id: Option<&str>) -> (Binding, bool) {
    match sessions.read(&path) {
        Ok(session)
            if !session.id.is_empty()
                && session.eligible(uid)
                && id.is_none_or(|id| id == session.id) =>
        {
            let usable = session.usable();
            (
                Binding::Bound(Origin {
                    id: session.id,
                    path,
                }),
                usable,
            )
        }
        Ok(_) | Err(LookupError::Missing) => (Binding::Refused, false),
        Err(error) => undecided(error),
    }
}

fn resolve(sessions: &impl Sessions, uid: u32, hint: Option<&str>) -> (Binding, bool) {
    match sessions.for_process() {
        // Kernel/cgroup membership takes precedence over an inherited environment.
        Ok(path) => return bind(sessions, path, uid, None),
        Err(LookupError::Missing) => {}
        Err(error) => return undecided(error),
    }
    if let Some(id) = hint.filter(|id| !id.is_empty()) {
        return match sessions.for_id(id) {
            Ok(path) => bind(sessions, path, uid, Some(id)),
            Err(LookupError::Missing) => (Binding::Refused, false),
            Err(error) => undecided(error),
        };
    }
    // User-service apps often have neither cgroup session membership nor an ID
    // in their environment. One local graphical login is unambiguous; choosing
    // whichever login is active would silently rebind a background application.
    let candidates = match sessions.for_user(uid) {
        Ok(candidates) if candidates.len() <= MAX_SESSIONS => candidates,
        Ok(_) => return (Binding::Refused, false),
        Err(error) => return undecided(error),
    };
    let mut origin = None;
    for (id, path) in candidates {
        let session = match sessions.read(&path) {
            Ok(session) => session,
            // A login known to have departed cannot be replaced on a later check.
            Err(LookupError::Missing) => return (Binding::Refused, false),
            // An incomplete enumeration cannot establish a unique origin.
            Err(error) => return undecided(error),
        };
        if session.uid != uid || !session.graphical_user() {
            continue;
        }
        // A second graphical login, even remote or on another seat, makes the
        // origin ambiguous. Do not infer this app's display from seat/activity.
        if !session.eligible(uid) || session.id.is_empty() || session.id != id || origin.is_some() {
            return (Binding::Refused, false);
        }
        origin = Some((Origin { id, path }, session.usable()));
    }
    origin.map_or((Binding::Unresolved, true), |(origin, active)| {
        (Binding::Bound(origin), active)
    })
}

static BINDING: Mutex<Binding> = Mutex::new(Binding::Unresolved);
static SESSION_HINT: LazyLock<Option<String>> =
    LazyLock::new(|| std::env::var("XDG_SESSION_ID").ok());

/// Called at Wayland startup and before both the copy and keyboard dispatch.
/// Once identified, the originating session remains bound for this process.
pub fn require_active() -> Result<(), String> {
    if is_locked() {
        return Err(LOCKED_DETAIL.into());
    }
    let mut binding = BINDING.lock().unwrap_or_else(|error| error.into_inner());
    if *binding == Binding::Refused {
        return Err(REFUSED.into());
    }
    let Some(logind) = Logind::connect() else {
        return Ok(());
    };
    if binding.check(&logind, unsafe { libc::geteuid() }, SESSION_HINT.as_deref()) {
        Ok(())
    } else if logind_denied() {
        Err(LOGIND_DENIED_DETAIL.into())
    } else {
        Err(REFUSED.into())
    }
}

/// Whether logind refuses this process, as it does a snap until
/// login-session-observe is connected; setup then shows the remedy. Until
/// logind answers without refusing, each read finds out again. So
/// `voco --check-desktop-input` sees a refusal before any other call, and a
/// plug connected a moment ago reads as connected.
pub fn logind_denied() -> bool {
    denied_after(
        &LOGIND_ANSWERED,
        &LOGIND_DENIED,
        || {
            crate::confinement::is_snap()
                .then(|| crate::confinement::plug_connected("login-session-observe"))
                .flatten()
        },
        || {
            if let Some(logind) = Logind::connect() {
                // Any answer will do: the user's own object is one the snap may read.
                let _ = logind.session_path("GetUser", &(unsafe { libc::geteuid() },).to_variant());
            }
        },
    )
}

/// `denied` as logind answers `ask`, asked only while it has never answered or
/// last refused. Then the snap's plug, which `plugged` reads, says first: while
/// it is unconnected logind would refuse again, and each refusal logs an
/// AppArmor denial, once a second while a VOCO window polls.
fn denied_after(
    answered: &AtomicBool,
    denied: &AtomicBool,
    plugged: impl FnOnce() -> Option<bool>,
    ask: impl FnOnce(),
) -> bool {
    if answered.load(Ordering::SeqCst) && !denied.load(Ordering::SeqCst) {
        return false;
    }
    if plugged() == Some(false) {
        return true;
    }
    ask();
    denied.load(Ordering::SeqCst)
}

/// Whether the screen is locked: the originating login's LockedHint is set, or
/// a screensaver VOCO follows is active. Without logind or a bound login, and
/// without such a screensaver, this reads as unlocked, the same fail-open
/// policy as paste.
pub fn is_locked() -> bool {
    LOCKED.any()
}

/// What can say the screen is locked. GNOME and KDE set logind's LockedHint.
/// The Xfce, Cinnamon and MATE screensavers never do, so VOCO follows each of
/// them on the session bus.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Locker {
    Logind,
    Xfce,
    Cinnamon,
    Mate,
}

impl Locker {
    /// The name a trace gives the locker that stopped a dictation.
    pub fn label(self) -> &'static str {
        match self {
            Self::Logind => "logind",
            Self::Xfce => "xfce-screensaver",
            Self::Cinnamon => "cinnamon-screensaver",
            Self::Mate => "mate-screensaver",
        }
    }

    fn bit(self) -> u8 {
        1 << self as u8
    }
}

/// The lockers that say the screen is locked, one bit each. The screen is
/// locked while any does, so one that unlocks never unlocks for another.
struct Lockers(AtomicU8);

impl Lockers {
    const fn new() -> Self {
        Self(AtomicU8::new(0))
    }

    fn any(&self) -> bool {
        self.0.load(Ordering::SeqCst) != 0
    }

    /// Record what one locker says, from a signal or a read. Only the change
    /// from unlocked to locked stops dictation: seeing one lock twice, or a
    /// second locker joining the first, stops nothing more.
    fn note(&self, locker: Locker, locked: bool, on_lock: &dyn Fn(Locker)) {
        if !locked {
            self.0.fetch_and(!locker.bit(), Ordering::SeqCst);
        } else if self.0.fetch_or(locker.bit(), Ordering::SeqCst) == 0 {
            on_lock(locker);
        }
    }
}

type OnLock = Arc<dyn Fn(Locker) + Send + Sync>;

/// Follow the screen lock for the life of the process: the originating login's
/// LockedHint, and the screensavers that lock without setting it. `on_lock`
/// runs on the GTK main thread each time the screen locks, with the locker
/// that said so. While logind doesn't answer or the login isn't bound yet, the
/// watch tries again, waiting up to 30 s between tries; a refused binding has
/// no LockedHint to follow.
pub fn watch_lock(on_lock: impl Fn(Locker) + Send + Sync + 'static) {
    let on_lock: OnLock = Arc::new(on_lock);
    std::thread::spawn(move || {
        follow_screensavers(on_lock.clone());
        let tries = std::cell::Cell::new(0);
        let watched = until_bound(
            || {
                tries.set(tries.get() + 1);
                bound_session()
            },
            |delay| {
                if tries.get() == 1 {
                    log::warn!("VOCO can't follow the screen lock yet, so it will try again.");
                }
                std::thread::sleep(delay);
            },
        );
        if let Some((bus, path)) = watched {
            if tries.get() > 1 {
                log::info!("VOCO follows the screen lock after {} tries.", tries.get());
            }
            follow_lock(bus, path, on_lock);
        }
    });
}

enum Watch<T> {
    Ready(T),
    Later,
    Never,
}

/// Run `attempt` until it is ready or never can be, sleeping 1 s after the
/// first try and twice as long after each later one, up to 30 s.
fn until_bound<T>(
    mut attempt: impl FnMut() -> Watch<T>,
    mut sleep: impl FnMut(Duration),
) -> Option<T> {
    let mut delay = Duration::from_secs(1);
    loop {
        match attempt() {
            Watch::Ready(value) => return Some(value),
            Watch::Never => return None,
            Watch::Later => sleep(delay),
        }
        delay = longer(delay);
    }
}

/// The system bus and the originating login's path, once the login is bound.
fn bound_session() -> Watch<(gio::DBusConnection, String)> {
    let Some(logind) = Logind::connect() else {
        return Watch::Later;
    };
    let mut binding = BINDING.lock().unwrap_or_else(|error| error.into_inner());
    if *binding == Binding::Unresolved {
        let uid = unsafe { libc::geteuid() };
        *binding = resolve(&logind, uid, SESSION_HINT.as_deref()).0;
    }
    match &*binding {
        Binding::Bound(origin) => Watch::Ready((logind.bus.clone(), origin.path.clone())),
        Binding::Unresolved => Watch::Later,
        Binding::Refused => Watch::Never,
    }
}

/// Subscribe to the login's LockedHint changes, then read its current value,
/// both on GTK's main context. The bus delivers the reply and the signals there
/// in the order logind sent them, so the first read can't undo a newer change.
fn follow_lock(bus: gio::DBusConnection, path: String, on_lock: OnLock) {
    glib::MainContext::default().invoke(move || {
        // A snap receives no session signals, since login-session-observe passes
        // only the manager's: it reads LockedHint once a second instead. The
        // timeout keeps the shared system bus for good.
        if crate::confinement::is_snap() {
            read_locked_hint(bus.clone(), path.clone(), on_lock.clone(), LOCK_POLL);
            glib::timeout_add_local(LOCK_POLL, move || {
                poll_locked_hint(&bus, &path, &on_lock);
                glib::ControlFlow::Continue
            });
            return;
        }
        let signal_lock = on_lock.clone();
        let _subscription = bus.signal_subscribe(
            Some("org.freedesktop.login1"),
            Some("org.freedesktop.DBus.Properties"),
            Some("PropertiesChanged"),
            Some(&path),
            Some(SESSION_INTERFACE),
            gio::DBusSignalFlags::NONE,
            move |_, _, _, _, _, parameters| {
                if let Some(locked) = locked_hint_change(parameters) {
                    LOCKED.note(Locker::Logind, locked, &*signal_lock);
                }
            },
        );
        // A lock seen here stops a dictation that started meanwhile.
        read_locked_hint(bus.clone(), path, on_lock, Duration::from_secs(1));
        // A subscription lasts as long as its connection, and GIO keeps the
        // shared system bus only while something holds it: hold it for good.
        std::mem::forget(bus);
    });
}

/// Read the login's LockedHint, on GTK's main context. A logind that answers
/// without the property reads as unlocked. One that doesn't answer is asked
/// again after `delay`, then twice as long each time up to 30 s, so a screen
/// locked before VOCO started is still seen.
fn read_locked_hint(bus: gio::DBusConnection, path: String, on_lock: OnLock, delay: Duration) {
    let again = path.clone();
    bus.clone().call(
        Some("org.freedesktop.login1"),
        &path,
        "org.freedesktop.DBus.Properties",
        "Get",
        Some(&(SESSION_INTERFACE, "LockedHint").to_variant()),
        None,
        gio::DBusCallFlags::NO_AUTO_START,
        5_000,
        gio::Cancellable::NONE,
        move |reply| match reply {
            Ok(reply) => {
                let locked = reply
                    .get::<(glib::Variant,)>()
                    .and_then(|(value,)| value.get::<bool>());
                if let Some(locked) = locked {
                    LOCKED.note(Locker::Logind, locked, &*on_lock);
                }
            }
            Err(error) if remote_error(&error).is_none() => {
                glib::timeout_add_local_once(delay, move || {
                    read_locked_hint(bus, again, on_lock, longer(delay));
                });
            }
            Err(_) => {}
        },
    );
}

/// One read of LockedHint for the snap's poll. A refusal is remembered for
/// setup; anything else waits for the next read.
fn poll_locked_hint(bus: &gio::DBusConnection, path: &str, on_lock: &OnLock) {
    let on_lock = on_lock.clone();
    bus.call(
        Some("org.freedesktop.login1"),
        path,
        "org.freedesktop.DBus.Properties",
        "Get",
        Some(&(SESSION_INTERFACE, "LockedHint").to_variant()),
        None,
        gio::DBusCallFlags::NO_AUTO_START,
        LOCK_POLL.as_millis() as i32,
        gio::Cancellable::NONE,
        move |reply| match reply {
            Ok(reply) => {
                LOGIND_DENIED.store(false, Ordering::SeqCst);
                let locked = reply
                    .get::<(glib::Variant,)>()
                    .and_then(|(value,)| value.get::<bool>());
                if let Some(locked) = locked {
                    LOCKED.note(Locker::Logind, locked, &*on_lock);
                }
            }
            Err(error) => {
                if lookup_error(&error) == LookupError::Denied {
                    LOGIND_DENIED.store(true, Ordering::SeqCst);
                }
            }
        },
    );
}

/// The next wait between tries: twice as long, up to 30 s.
fn longer(delay: Duration) -> Duration {
    (delay * 2).min(Duration::from_secs(30))
}

/// A desktop screensaver VOCO follows. Each one's interface has the name of
/// its bus name.
struct Screensaver {
    locker: Locker,
    name: &'static str,
    path: &'static str,
}

/// The screensavers that lock Xfce, Cinnamon and MATE. Never GNOME's or
/// `org.freedesktop.ScreenSaver`: GNOME and KDE set LockedHint, so those names
/// would only add stops at a screensaver that locks nothing.
static SCREENSAVERS: [Screensaver; 3] = [
    Screensaver {
        locker: Locker::Xfce,
        name: "org.xfce.ScreenSaver",
        path: "/org/xfce/ScreenSaver",
    },
    Screensaver {
        locker: Locker::Cinnamon,
        name: "org.cinnamon.ScreenSaver",
        path: "/org/cinnamon/ScreenSaver",
    },
    Screensaver {
        locker: Locker::Mate,
        name: "org.mate.ScreenSaver",
        path: "/org/mate/ScreenSaver",
    },
];

/// Follow each screensaver's ActiveChanged on the session bus, on GTK's main
/// context, and ask it whether it is active whenever it takes its name: at
/// once for one that already runs, later for one that starts after VOCO or
/// starts again. The subscription comes first and names the bus name, not its
/// owner, so a change made while VOCO asks still arrives, after the answer. A
/// screensaver that leaves the bus covers the screen no longer and reads as
/// not active. Nothing here starts a screensaver.
fn follow_screensavers(on_lock: OnLock) {
    // A strict snap may neither call an unconfined program on the session bus
    // nor receive its signals, so the snap follows LockedHint alone.
    if crate::confinement::is_snap() {
        return;
    }
    let bus = match gio::bus_get_sync(gio::BusType::Session, gio::Cancellable::NONE) {
        Ok(bus) => bus,
        Err(_) => {
            log::warn!("VOCO can't follow a desktop screensaver without the session bus.");
            return;
        }
    };
    glib::MainContext::default().invoke(move || {
        for screensaver in &SCREENSAVERS {
            let signal_lock = on_lock.clone();
            let _subscription = bus.signal_subscribe(
                Some(screensaver.name),
                Some(screensaver.name),
                Some("ActiveChanged"),
                Some(screensaver.path),
                None,
                gio::DBusSignalFlags::NONE,
                move |_, _, _, _, _, parameters| {
                    if let Some(active) = screensaver_active(parameters) {
                        LOCKED.note(screensaver.locker, active, &*signal_lock);
                    }
                },
            );
            let read_lock = on_lock.clone();
            let _watch = gio::bus_watch_name_on_connection(
                &bus,
                screensaver.name,
                gio::BusNameWatcherFlags::NONE,
                move |bus, _, _| {
                    read_screensaver(bus, screensaver, read_lock.clone(), Duration::from_secs(1));
                },
                move |_, _| LOCKED.note(screensaver.locker, false, &|_| {}),
            );
        }
        // As for logind's bus: the subscriptions last as long as the connection.
        std::mem::forget(bus);
    });
}

/// Ask a screensaver whether it is active, on GTK's main context. One that
/// doesn't answer is asked again after `delay`, then twice as long each time
/// up to 30 s, so a screen locked before VOCO started is still seen. One that
/// answers with an error, as the bus does for a name nobody owns, isn't asked
/// again: its next start is.
fn read_screensaver(
    bus: gio::DBusConnection,
    screensaver: &'static Screensaver,
    on_lock: OnLock,
    delay: Duration,
) {
    bus.clone().call(
        Some(screensaver.name),
        screensaver.path,
        screensaver.name,
        "GetActive",
        None,
        None,
        gio::DBusCallFlags::NO_AUTO_START,
        5_000,
        gio::Cancellable::NONE,
        move |reply| match reply {
            Ok(reply) => {
                if let Some(active) = screensaver_active(&reply) {
                    LOCKED.note(screensaver.locker, active, &*on_lock);
                }
            }
            Err(error) if remote_error(&error).is_none() => {
                glib::timeout_add_local_once(delay, move || {
                    read_screensaver(bus, screensaver, on_lock, longer(delay));
                });
            }
            Err(_) => {}
        },
    );
}

/// Whether a screensaver is active, from its ActiveChanged signal or its
/// answer to GetActive: both carry one boolean and nothing else. The type is
/// compared whole, since glib would read the first field of a longer tuple.
fn screensaver_active(parameters: &glib::Variant) -> Option<bool> {
    if parameters.type_().as_str() != "(b)" {
        return None;
    }
    parameters.get::<(bool,)>().map(|(active,)| active)
}

/// LockedHint's new value in a logind session PropertiesChanged signal.
fn locked_hint_change(parameters: &glib::Variant) -> Option<bool> {
    let (_, changed, _) =
        parameters.get::<(String, HashMap<String, glib::Variant>, Vec<String>)>()?;
    changed.get("LockedHint")?.get::<bool>()
}

struct Logind {
    bus: gio::DBusConnection,
    deadline: Instant,
}

impl Logind {
    fn connect() -> Option<Self> {
        let deadline = Instant::now() + LOOKUP_BUDGET;
        // A private context keeps even initial bus authentication bounded without
        // pumping GTK's main context. Dropping GioFuture cancels a timed-out get.
        let mut connection = gio::bus_get_future(gio::BusType::System);
        let mut timeout = glib::timeout_future(LOOKUP_BUDGET);
        let bus = glib::MainContext::new().block_on(std::future::poll_fn(|cx| {
            if let Poll::Ready(result) = connection.as_mut().poll(cx) {
                return Poll::Ready(result.ok());
            }
            if timeout.as_mut().poll(cx).is_ready() {
                return Poll::Ready(None);
            }
            Poll::Pending
        }))?;
        Some(Self { bus, deadline })
    }

    fn call(
        &self,
        path: &str,
        interface: &str,
        method: &str,
        parameters: &glib::Variant,
    ) -> Result<glib::Variant, LookupError> {
        let remaining = self.deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return Err(LookupError::Unavailable);
        }
        let mut answered = true;
        let reply = self
            .bus
            .call_sync(
                Some("org.freedesktop.login1"),
                path,
                interface,
                method,
                Some(parameters),
                None,
                gio::DBusCallFlags::NO_AUTO_START,
                remaining.as_millis().clamp(1, 250) as i32,
                gio::Cancellable::NONE,
            )
            .map_err(|error| {
                // An error with a D-Bus name is still an answer; a timeout isn't.
                answered = remote_error(&error).is_some();
                lookup_error(&error)
            });
        if answered {
            LOGIND_ANSWERED.store(true, Ordering::SeqCst);
        }
        LOGIND_DENIED.store(
            reply.as_ref().err() == Some(&LookupError::Denied),
            Ordering::SeqCst,
        );
        reply
    }

    fn session_path(
        &self,
        method: &str,
        parameters: &glib::Variant,
    ) -> Result<String, LookupError> {
        self.call(
            "/org/freedesktop/login1",
            "org.freedesktop.login1.Manager",
            method,
            parameters,
        )?
        .get::<(ObjectPath,)>()
        .map(|(path,)| path.as_str().to_owned())
        .ok_or(LookupError::Unavailable)
    }
}

/// The D-Bus error name logind answered with, or None when it didn't answer.
fn remote_error(error: &glib::Error) -> Option<glib::GString> {
    // GIO 0.18 exposes this through its C binding. The returned string is newly
    // allocated; GString takes and frees ownership.
    unsafe {
        from_glib_full(gio::ffi::g_dbus_error_get_remote_error(
            error.to_glib_none().0,
        ))
    }
}

fn lookup_error(error: &glib::Error) -> LookupError {
    match remote_error(error).as_deref() {
        Some(
            "org.freedesktop.login1.NoSessionForPID"
            | "org.freedesktop.login1.NoSuchSession"
            | "org.freedesktop.DBus.Error.UnknownObject",
        ) => LookupError::Missing,
        Some("org.freedesktop.DBus.Error.AccessDenied") => LookupError::Denied,
        _ => LookupError::Unavailable,
    }
}

impl Sessions for Logind {
    fn for_process(&self) -> Result<String, LookupError> {
        // Out of a snap's reach even with login-session-observe; the snap binds
        // through its session ID or the user's sessions.
        if crate::confinement::is_snap() {
            return Err(LookupError::Missing);
        }
        self.session_path("GetSessionByPID", &(std::process::id(),).to_variant())
    }

    fn for_id(&self, id: &str) -> Result<String, LookupError> {
        self.session_path("GetSession", &(id,).to_variant())
    }

    fn for_user(&self, uid: u32) -> Result<Vec<(String, String)>, LookupError> {
        let path = self.session_path("GetUser", &(uid,).to_variant())?;
        self.call(
            &path,
            "org.freedesktop.DBus.Properties",
            "Get",
            &("org.freedesktop.login1.User", "Sessions").to_variant(),
        )?
        .get::<(glib::Variant,)>()
        .and_then(|(sessions,)| sessions.get::<Vec<(String, ObjectPath)>>())
        .map(|sessions| {
            sessions
                .into_iter()
                .map(|(id, path)| (id, path.as_str().to_owned()))
                .collect()
        })
        .ok_or(LookupError::Unavailable)
    }

    fn read(&self, path: &str) -> Result<Session, LookupError> {
        let (properties,) = self
            .call(
                path,
                "org.freedesktop.DBus.Properties",
                "GetAll",
                &(SESSION_INTERFACE,).to_variant(),
            )?
            .get::<(HashMap<String, glib::Variant>,)>()
            .ok_or(LookupError::Unavailable)?;
        decode_session(properties)
    }
}

fn decode_session(properties: HashMap<String, glib::Variant>) -> Result<Session, LookupError> {
    let string = |name: &str| {
        properties
            .get(name)
            .and_then(|value| value.get::<String>())
            .ok_or(LookupError::Unavailable)
    };
    let boolean = |name: &str| {
        properties
            .get(name)
            .and_then(|value| value.get::<bool>())
            .ok_or(LookupError::Unavailable)
    };
    let (uid, _) = properties
        .get("User")
        .and_then(|value| value.get::<(u32, ObjectPath)>())
        .ok_or(LookupError::Unavailable)?;
    let (seat, _) = properties
        .get("Seat")
        .and_then(|value| value.get::<(String, ObjectPath)>())
        .ok_or(LookupError::Unavailable)?;
    Ok(Session {
        id: string("Id")?,
        uid,
        kind: string("Type")?,
        class: string("Class")?,
        remote: boolean("Remote")?,
        seat,
        active: boolean("Active")?,
        // logind has reported it since v230; an older one never locks here.
        locked: properties
            .get("LockedHint")
            .and_then(|value| value.get::<bool>())
            .unwrap_or(false),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::RefCell;

    fn properties() -> HashMap<String, glib::Variant> {
        let root = ObjectPath::try_from("/").unwrap();
        HashMap::from([
            ("Id".into(), "origin".to_variant()),
            ("User".into(), (1000u32, root.clone()).to_variant()),
            ("Seat".into(), ("seat0", root).to_variant()),
            ("Type".into(), "wayland".to_variant()),
            ("Class".into(), "user".to_variant()),
            ("Remote".into(), false.to_variant()),
            ("Active".into(), true.to_variant()),
        ])
    }

    #[test]
    fn locked_hint_decodes_and_an_old_logind_without_it_reads_unlocked() {
        let session = decode_session(properties()).unwrap();
        assert!(!session.locked && session.usable());
        let mut locked = properties();
        locked.insert("LockedHint".into(), true.to_variant());
        let session = decode_session(locked).unwrap();
        assert!(session.locked && session.active && !session.usable());
    }

    #[test]
    fn a_refusal_is_asked_again_only_once_the_plug_could_change_it() {
        let answered = AtomicBool::new(false);
        let denied = AtomicBool::new(false);
        let asks = std::cell::Cell::new(0);
        let ask = |refused: bool| {
            asks.set(asks.get() + 1);
            answered.store(true, Ordering::SeqCst);
            denied.store(refused, Ordering::SeqCst);
        };
        let read = |plug: Option<bool>, refused: bool| {
            denied_after(&answered, &denied, || plug, || ask(refused))
        };
        // `voco --check-desktop-input` in a snap without the plug knows the
        // answer without asking logind, and logs no denial.
        assert!(read(Some(false), true));
        assert_eq!(asks.get(), 0);
        // Outside the snap, or with snapctl silent, it asks logind.
        assert!(read(None, true));
        assert_eq!(asks.get(), 1);
        // While the plug stays unconnected, a refusal isn't asked again.
        assert!(read(Some(false), true));
        assert_eq!(asks.get(), 1);
        // Once it is connected, the next read asks, so it counts at once.
        assert!(!read(Some(true), false));
        assert_eq!(asks.get(), 2);
        // After an answer without a refusal, a read asks nothing, not even snapctl.
        assert!(!denied_after(
            &answered,
            &denied,
            || panic!("asked snapctl"),
            || ask(true)
        ));
        assert_eq!(asks.get(), 2);
    }

    #[test]
    fn only_the_change_to_locked_stops_dictation() {
        let state = Lockers::new();
        let stops = std::cell::Cell::new(0);
        let stop = |_| stops.set(stops.get() + 1);
        // The first read and the signal can both report the same lock.
        state.note(Locker::Logind, true, &stop);
        state.note(Locker::Logind, true, &stop);
        assert_eq!(stops.get(), 1);
        state.note(Locker::Logind, false, &stop);
        assert!(!state.any());
        state.note(Locker::Logind, true, &stop);
        assert_eq!(stops.get(), 2);
    }

    #[test]
    fn the_screen_is_locked_while_logind_or_a_screensaver_says_so() {
        let state = Lockers::new();
        let stopped = std::cell::RefCell::new(Vec::new());
        let stop = |locker| stopped.borrow_mut().push(locker);
        assert!(!state.any());
        state.note(Locker::Xfce, true, &stop);
        assert!(state.any());
        // A second locker joins a locked screen: nothing is left to stop.
        state.note(Locker::Logind, true, &stop);
        assert_eq!(*stopped.borrow(), [Locker::Xfce]);
        // One of two unlocking leaves the screen locked.
        state.note(Locker::Xfce, false, &stop);
        assert!(state.any());
        state.note(Locker::Xfce, true, &stop);
        assert_eq!(*stopped.borrow(), [Locker::Xfce]);
        state.note(Locker::Xfce, false, &stop);
        state.note(Locker::Logind, false, &stop);
        assert!(!state.any());
        // An unlock by a locker that never locked changes nothing.
        state.note(Locker::Mate, false, &stop);
        assert!(!state.any());
        state.note(Locker::Cinnamon, true, &stop);
        assert_eq!(*stopped.borrow(), [Locker::Xfce, Locker::Cinnamon]);
    }

    #[test]
    fn a_screensaver_reports_active_as_one_boolean() {
        assert_eq!(screensaver_active(&(true,).to_variant()), Some(true));
        assert_eq!(screensaver_active(&(false,).to_variant()), Some(false));
        assert_eq!(screensaver_active(&true.to_variant()), None);
        assert_eq!(screensaver_active(&(true, 1u32).to_variant()), None);
        assert_eq!(screensaver_active(&("unexpected",).to_variant()), None);
    }

    #[test]
    fn only_the_screensavers_that_set_no_locked_hint_are_followed() {
        let followed: Vec<_> = SCREENSAVERS
            .iter()
            .map(|screensaver| (screensaver.locker, screensaver.name, screensaver.path))
            .collect();
        assert_eq!(
            followed,
            [
                (
                    Locker::Xfce,
                    "org.xfce.ScreenSaver",
                    "/org/xfce/ScreenSaver"
                ),
                (
                    Locker::Cinnamon,
                    "org.cinnamon.ScreenSaver",
                    "/org/cinnamon/ScreenSaver"
                ),
                (
                    Locker::Mate,
                    "org.mate.ScreenSaver",
                    "/org/mate/ScreenSaver"
                ),
            ]
        );
        // Each locker keeps its own bit, and its own name in a trace.
        let lockers = [Locker::Logind, Locker::Xfce, Locker::Cinnamon, Locker::Mate];
        let bits: std::collections::HashSet<_> =
            lockers.iter().map(|locker| locker.bit()).collect();
        let labels: std::collections::HashSet<_> =
            lockers.iter().map(|locker| locker.label()).collect();
        assert_eq!((bits.len(), labels.len()), (4, 4));
    }

    #[test]
    fn properties_changed_reports_only_a_locked_hint_value() {
        let changed = |props: HashMap<String, glib::Variant>| {
            (SESSION_INTERFACE, props, Vec::<String>::new()).to_variant()
        };
        let lock = changed(HashMap::from([("LockedHint".into(), true.to_variant())]));
        assert_eq!(locked_hint_change(&lock), Some(true));
        let unlock = changed(HashMap::from([("LockedHint".into(), false.to_variant())]));
        assert_eq!(locked_hint_change(&unlock), Some(false));
        let other = changed(HashMap::from([("IdleHint".into(), true.to_variant())]));
        assert_eq!(locked_hint_change(&other), None);
        assert_eq!(locked_hint_change(&"unexpected".to_variant()), None);
    }

    #[test]
    fn a_locked_origin_refuses_keys_and_unlocking_allows_them_again() {
        let mut fixture = Fixture::new();
        let path = fixture.add("origin", true);
        fixture.process = Ok(path.clone());
        let mut binding = Binding::default();
        assert!(binding.check(&fixture, 1000, None));
        fixture.change(&path, |session| session.locked = true);
        assert!(!binding.check(&fixture, 1000, None));
        assert!(
            matches!(binding, Binding::Bound(_)),
            "a lock never unbinds the origin"
        );
        fixture.change(&path, |session| session.locked = false);
        assert!(binding.check(&fixture, 1000, None));
    }

    #[test]
    fn logind_get_all_variants_decode_and_malformed_replies_stay_unknown() {
        let reply = (properties(),).to_variant();
        let (decoded,) = reply.get::<(HashMap<String, glib::Variant>,)>().unwrap();
        let session = decode_session(decoded).unwrap();
        assert!(session.eligible(1000) && session.active);
        for name in ["Id", "User", "Seat", "Type", "Class", "Remote", "Active"] {
            let mut missing = properties();
            missing.remove(name);
            assert!(matches!(
                decode_session(missing),
                Err(LookupError::Unavailable)
            ));
            let mut malformed = properties();
            malformed.insert(name.into(), 7u64.to_variant());
            assert!(matches!(
                decode_session(malformed),
                Err(LookupError::Unavailable)
            ));
        }
    }

    #[test]
    fn remote_errors_distinguish_missing_session_from_unavailable_logind() {
        for (name, expected) in [
            (
                "org.freedesktop.login1.NoSessionForPID",
                LookupError::Missing,
            ),
            ("org.freedesktop.login1.NoSuchSession", LookupError::Missing),
            (
                "org.freedesktop.DBus.Error.UnknownObject",
                LookupError::Missing,
            ),
            (
                "org.freedesktop.DBus.Error.ServiceUnknown",
                LookupError::Unavailable,
            ),
            (
                "org.freedesktop.DBus.Error.NoReply",
                LookupError::Unavailable,
            ),
            // What a snap without login-session-observe hears.
            (
                "org.freedesktop.DBus.Error.AccessDenied",
                LookupError::Denied,
            ),
        ] {
            let name = std::ffi::CString::new(name).unwrap();
            let error: glib::Error = unsafe {
                from_glib_full(gio::ffi::g_dbus_error_new_for_dbus_error(
                    name.as_ptr(),
                    c"fixture".as_ptr(),
                ))
            };
            assert_eq!(lookup_error(&error), expected);
        }
        let timeout = glib::Error::new(gio::IOErrorEnum::TimedOut, "fixture timeout");
        assert_eq!(lookup_error(&timeout), LookupError::Unavailable);
    }

    struct Fixture {
        process: Result<String, LookupError>,
        listed: Vec<(String, String)>,
        sessions: RefCell<HashMap<String, Result<Session, LookupError>>>,
    }

    impl Fixture {
        fn new() -> Self {
            Self {
                process: Err(LookupError::Missing),
                listed: vec![],
                sessions: RefCell::new(HashMap::new()),
            }
        }
        fn add(&mut self, id: &str, active: bool) -> String {
            let path = format!("/session/{id}");
            self.listed.push((id.into(), path.clone()));
            self.sessions.get_mut().insert(
                path.clone(),
                Ok(Session {
                    id: id.into(),
                    uid: 1000,
                    kind: "wayland".into(),
                    class: "user".into(),
                    remote: false,
                    seat: "seat0".into(),
                    active,
                    locked: false,
                }),
            );
            path
        }
        fn change(&mut self, path: &str, change: impl FnOnce(&mut Session)) {
            change(
                self.sessions
                    .get_mut()
                    .get_mut(path)
                    .unwrap()
                    .as_mut()
                    .unwrap(),
            );
        }
    }
    impl Sessions for Fixture {
        fn for_process(&self) -> Result<String, LookupError> {
            self.process.clone()
        }
        fn for_id(&self, id: &str) -> Result<String, LookupError> {
            self.listed
                .iter()
                .find(|(candidate, _)| candidate == id)
                .map(|(_, path)| path.clone())
                .ok_or(LookupError::Missing)
        }
        fn for_user(&self, _: u32) -> Result<Vec<(String, String)>, LookupError> {
            Ok(self.listed.clone())
        }
        fn read(&self, path: &str) -> Result<Session, LookupError> {
            self.sessions
                .borrow()
                .get(path)
                .cloned()
                .unwrap_or(Err(LookupError::Missing))
        }
    }

    #[test]
    fn a_refusal_by_logind_refuses_keys_until_a_later_check_binds() {
        let mut f = Fixture::new();
        f.process = Err(LookupError::Denied);
        let mut binding = Binding::Unresolved;
        assert!(!binding.check(&f, 1000, None));
        assert_eq!(
            binding,
            Binding::Unresolved,
            "a refusal never binds or refuses for good"
        );
        // Connected later: the next check binds through the session ID.
        f.process = Err(LookupError::Missing);
        let origin = f.add("origin", true);
        assert!(binding.check(&f, 1000, Some("origin")));
        assert!(matches!(&binding, Binding::Bound(bound) if bound.path == origin));
        // A refusal on a bound origin refuses keys without replacing it.
        f.sessions
            .get_mut()
            .insert(origin, Err(LookupError::Denied));
        assert!(!binding.check(&f, 1000, None));
        assert!(matches!(binding, Binding::Bound(_)));
    }

    #[test]
    fn a_secondary_origin_is_checked_instead_of_the_primary() {
        for origin_active in [false, true] {
            let mut f = Fixture::new();
            f.add("primary", !origin_active);
            let origin = f.add("origin", origin_active);
            f.process = Ok(origin.clone());
            let mut binding = Binding::Unresolved;
            assert_eq!(binding.check(&f, 1000, None), origin_active);
            assert_eq!(
                binding,
                Binding::Bound(Origin {
                    id: "origin".into(),
                    path: origin
                })
            );
        }
    }

    #[test]
    fn process_membership_precedes_a_stale_environment_hint() {
        let mut f = Fixture::new();
        f.add("primary", true);
        f.process = Ok(f.add("origin", false));
        assert!(!Binding::Unresolved.check(&f, 1000, Some("primary")));
    }

    #[test]
    fn user_service_can_bind_a_valid_environment_hint() {
        let mut f = Fixture::new();
        f.add("primary", false);
        f.add("origin", true);
        assert!(Binding::Unresolved.check(&f, 1000, Some("origin")));
    }

    #[test]
    fn user_service_without_a_hint_binds_the_only_graphical_login() {
        let mut f = Fixture::new();
        let manager = f.add("manager", true);
        f.change(&manager, |s| {
            s.kind = "unspecified".into();
            s.class = "manager".into();
            s.seat.clear();
        });
        let tty = f.add("tty", true);
        f.change(&tty, |s| s.kind = "tty".into());
        f.add("origin", true);
        assert!(Binding::Unresolved.check(&f, 1000, None));
    }

    #[test]
    fn activity_never_disambiguates_multiple_logins() {
        let mut f = Fixture::new();
        f.add("primary", false);
        f.add("origin", true);
        let mut binding = Binding::Unresolved;
        assert!(!binding.check(&f, 1000, None));
        assert_eq!(binding, Binding::Refused);
    }

    #[test]
    fn a_bound_origin_can_return_to_the_foreground_without_rebinding() {
        let mut f = Fixture::new();
        let path = f.add("origin", true);
        let mut binding = Binding::Unresolved;
        assert!(binding.check(&f, 1000, None));
        f.add("new_primary", true);
        f.change(&path, |s| s.active = false);
        assert!(!binding.check(&f, 1000, None));
        f.change(&path, |s| s.active = true);
        assert!(binding.check(&f, 1000, None));
    }

    #[test]
    fn a_departed_origin_is_never_replaced_even_after_a_transport_error() {
        let mut f = Fixture::new();
        let path = f.add("origin", true);
        let mut binding = Binding::Unresolved;
        assert!(binding.check(&f, 1000, None));
        f.sessions.get_mut().remove(&path);
        f.add("replacement", true);
        assert!(!binding.check(&f, 1000, None));
        f.process = Err(LookupError::Unavailable);
        assert!(!binding.check(&f, 1000, None));
    }

    #[test]
    fn an_origin_missing_during_enumeration_is_never_replaced() {
        let mut f = Fixture::new();
        let path = f.add("origin", true);
        f.sessions.get_mut().remove(&path);
        let mut binding = Binding::Unresolved;
        assert!(!binding.check(&f, 1000, None));
        assert_eq!(binding, Binding::Refused);

        f.listed.clear();
        f.add("replacement", true);
        assert!(!binding.check(&f, 1000, None));
        assert_eq!(binding, Binding::Refused);
    }

    #[test]
    fn unknown_transport_state_preserves_the_binding_and_existing_policy() {
        let mut f = Fixture::new();
        f.process = Err(LookupError::Unavailable);
        let mut binding = Binding::Unresolved;
        assert!(binding.check(&f, 1000, None));
        assert_eq!(binding, Binding::Unresolved);
        f.process = Err(LookupError::Missing);
        let path = f.add("origin", true);
        assert!(binding.check(&f, 1000, None));
        f.sessions
            .get_mut()
            .insert(path.clone(), Err(LookupError::Unavailable));
        assert!(binding.check(&f, 1000, None));
        assert_eq!(
            binding,
            Binding::Bound(Origin {
                id: "origin".into(),
                path
            })
        );
    }

    #[test]
    fn known_wrong_owner_type_class_remote_or_seat_is_refused() {
        let changes: [fn(&mut Session); 6] = [
            |s| s.uid = 1001,
            |s| s.kind = "unspecified".into(),
            |s| s.class = "greeter".into(),
            |s| s.remote = true,
            |s| s.seat = "seat1".into(),
            |s| s.seat.clear(),
        ];
        for change in changes {
            let mut f = Fixture::new();
            let path = f.add("origin", true);
            f.change(&path, change);
            f.process = Ok(path);
            assert!(!Binding::Unresolved.check(&f, 1000, None));
        }
    }

    #[test]
    fn the_console_a_compositor_runs_in_binds_only_as_the_process_origin() {
        // Sway started from a text console runs in that console's login, which
        // logind types tty: process membership or a session ID binds it.
        let mut f = Fixture::new();
        let console = f.add("console", true);
        f.change(&console, |s| s.kind = "tty".into());
        f.process = Ok(console.clone());
        let mut binding = Binding::Unresolved;
        assert!(binding.check(&f, 1000, None));
        assert!(matches!(binding, Binding::Bound(_)));
        // Bound, it is checked like any origin.
        f.change(&console, |s| s.active = false);
        assert!(!binding.check(&f, 1000, None));
        f.change(&console, |s| s.active = true);
        f.process = Err(LookupError::Missing);
        assert!(Binding::Unresolved.check(&f, 1000, Some("console")));
        // The fallback for user services never binds one.
        let mut fallback = Binding::Unresolved;
        fallback.check(&f, 1000, None);
        assert_eq!(fallback, Binding::Unresolved);
    }

    #[test]
    fn explicit_missing_or_aliased_hint_never_falls_back_to_another_login() {
        let mut f = Fixture::new();
        let path = f.add("origin", true);
        assert!(!Binding::Unresolved.check(&f, 1000, Some("old")));
        f.listed.push(("auto".into(), path));
        assert!(!Binding::Unresolved.check(&f, 1000, Some("auto")));
    }

    #[test]
    fn remote_or_other_seat_login_prevents_ambiguous_fallback() {
        for remote in [false, true] {
            let mut f = Fixture::new();
            f.add("origin", true);
            let other = f.add("other", true);
            f.change(&other, |s| {
                s.remote = remote;
                s.seat = if remote { "" } else { "seat1" }.into();
            });
            assert!(!Binding::Unresolved.check(&f, 1000, None));
        }
    }

    #[test]
    fn enumeration_is_capped_and_an_incomplete_snapshot_cannot_bind() {
        let mut f = Fixture::new();
        for n in 0..=MAX_SESSIONS {
            f.add(&n.to_string(), true);
        }
        assert!(!Binding::Unresolved.check(&f, 1000, None));
        let mut f = Fixture::new();
        f.add("origin", true);
        let second = f.add("second", true);
        f.sessions
            .get_mut()
            .insert(second, Err(LookupError::Unavailable));
        let mut binding = Binding::Unresolved;
        assert!(binding.check(&f, 1000, None));
        assert_eq!(binding, Binding::Unresolved);
    }

    #[test]
    fn the_lock_watch_tries_again_until_the_login_is_bound() {
        let mut tries = [Watch::Later, Watch::Later, Watch::Ready("origin")].into_iter();
        let mut slept = Vec::new();
        let bound = until_bound(|| tries.next().unwrap(), |delay| slept.push(delay));
        assert_eq!(bound, Some("origin"));
        assert_eq!(slept, [Duration::from_secs(1), Duration::from_secs(2)]);
        // A refused binding has no lock to follow, so nothing waits.
        let mut slept = Vec::new();
        assert_eq!(
            until_bound(|| Watch::<()>::Never, |delay| slept.push(delay)),
            None
        );
        assert!(slept.is_empty());
        // The wait doubles up to 30 s.
        let (mut count, mut slept) = (0, Vec::new());
        let bound = until_bound(
            || {
                count += 1;
                if count > 7 {
                    Watch::Ready(())
                } else {
                    Watch::Later
                }
            },
            |delay| slept.push(delay.as_secs()),
        );
        assert_eq!(bound, Some(()));
        assert_eq!(slept, [1, 2, 4, 8, 16, 30, 30]);
    }
}
