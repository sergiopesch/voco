//! Bind Wayland paste to its originating login, not logind's elected user display,
//! and follow that login's screen lock, whether it is the one in front, and the
//! screensavers and lockers that lock without telling logind.
use std::collections::HashMap;
use std::future::{poll_fn, Future};
use std::path::Path;
use std::pin::pin;
use std::sync::atomic::{AtomicBool, AtomicU8, Ordering};
use std::sync::{Arc, LazyLock, Mutex, OnceLock};
use std::task::Poll;
use std::time::{Duration, Instant};

use glib::translate::{from_glib_full, ToGlibPtr};
use glib::variant::{ObjectPath, ToVariant};
use webkit2gtk::gio::{self, prelude::CancellableExt};
use x11rb::reexports::x11rb_protocol::parse_display::{parse_display, ConnectAddress};
use x11rb::rust_connection::DefaultStream;

use crate::locker_processes::Looks;

const MANAGER_PATH: &str = "/org/freedesktop/login1";
const MANAGER_INTERFACE: &str = "org.freedesktop.login1.Manager";
const SESSION_INTERFACE: &str = "org.freedesktop.login1.Session";
const LOOKUP_BUDGET: Duration = Duration::from_millis(750);
/// How long a bus get that ran out of time may take to answer that it was
/// cancelled. It does so at once, unless another get of that bus is stuck.
const CANCEL_BUDGET: Duration = Duration::from_millis(100);
const MAX_SESSIONS: usize = 16;
// VOCO's device has no custom ID_SEAT rule, so libinput assigns it to seat0.
const KEYBOARD_SEAT: &str = "seat0";
const REFUSED: &str = "This desktop session isn't the active local session for VOCO's keyboard, so VOCO sent no paste keys.";
const LOCKED_DETAIL: &str = "The screen is locked, so VOCO sent no paste keys.";
/// Why VOCO starts nothing where the login that is locked may not be its own.
/// Shown when the person presses the shortcut: they may sit at another desktop
/// than the locked one, where nothing else would say why VOCO stays silent.
pub const UNSURE_DETAIL: &str = "One of your desktops on this computer is locked or not in front, and VOCO can't tell whether it runs there, so it neither listens nor types. Unlock that desktop or sign out of it. If you started VOCO over SSH, quit it and open it from the desktop you are using instead.";
/// What VOCO says when such a login ended a dictation: the screen in front of
/// the person may not have locked.
const UNSURE_STOP: &str = "VOCO stopped listening because one of your desktops on this computer was locked or no longer in front, and VOCO can't tell whether it runs there.";
pub const LOGIND_DENIED_DETAIL: &str = "The VOCO snap can't see whether this session is active or locked, so it sent no paste keys. Allow it in Settings, under Apps, then VOCO, or run snap connect voco:login-session-observe. Then try again.";
/// What VOCO says when a dictation ended because logind began to refuse the
/// snap: from then on no lock could stop it.
const UNSEEN_STOP: &str = "VOCO stopped listening because the snap can no longer see whether the screen is locked. Allow it in Settings, under Apps, then VOCO, or run snap connect voco:login-session-observe. Then start again.";
/// A snap receives no session signals, so it reads its login this often. A
/// locker's process tells nobody either, so VOCO looks for one as often while
/// a dictation runs or starts.
const LOCK_POLL: Duration = Duration::from_secs(1);
/// After a refusal the snap reads nothing, and looks once in this many seconds
/// whether login-session-observe is connected again. Asking snapctl costs a
/// process, and a paste doesn't wait for it: its own check asks at once.
const REFUSED_POLLS: u32 = 10;
/// What a trace calls a stop at logind's request to lock.
const LOCK_ASKED: &str = "logind-lock";
/// Everything that says the screen is locked now.
static LOCKED: Lockers = Lockers::new();
/// The last look for a locker's process. Held for the whole of a look, so
/// looks from two threads are noted in the order they were made.
static LOOKS: Mutex<Looks> = Mutex::new(Looks::new());
/// Whether the thread that looks for a locker's process during a dictation
/// runs. Only then does a look join the set: at any other time it answers
/// the one question it was made for.
static LOOKING: AtomicBool = AtomicBool::new(false);
/// VOCO's own audit login and user, which tell this login's lockers from
/// another's.
static OWN: LazyLock<crate::locker_processes::Own> =
    LazyLock::new(|| crate::locker_processes::Own {
        login: crate::locker_processes::own_login(Path::new("/proc")),
        // SAFETY: getuid has no preconditions.
        user: unsafe { libc::getuid() },
    });
/// The stop for a lock, for a look made on whichever thread asked.
static ON_LOCK: OnceLock<OnLock> = OnceLock::new();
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
    /// The person has signed out of it. logind lists it, as `closing`, until
    /// its last process ends.
    closing: bool,
    /// The X display its display manager named to logind, or empty.
    display: String,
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
    /// The login of the X server's or the compositor's process behind VOCO's
    /// window.
    fn for_display(&self) -> Result<String, LookupError>;
    /// The X display VOCO's window is on, as logind writes one. None on Wayland.
    fn display(&self) -> Option<String>;
}

#[derive(Clone, Debug, PartialEq, Eq)]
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
    // One that has ended isn't a second one, and is never bound here.
    let candidates = match sessions.for_user(uid) {
        Ok(candidates) if candidates.len() <= MAX_SESSIONS => candidates,
        Ok(_) => return (Binding::Refused, false),
        Err(error) => return undecided(error),
    };
    let mut origin = None;
    let mut ended = false;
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
        if session.closing {
            ended = true;
            continue;
        }
        // A second graphical login, even remote or on another seat, makes the
        // origin ambiguous. Do not infer this app's display from seat/activity.
        if !session.eligible(uid) || session.id.is_empty() || session.id != id || origin.is_some() {
            return (Binding::Refused, false);
        }
        origin = Some((Origin { id, path }, session.usable()));
    }
    match origin {
        Some((origin, active)) => (Binding::Bound(origin), active),
        // This app's login is among those that have ended.
        None if ended => (Binding::Refused, false),
        None => (Binding::Unresolved, true),
    }
}

/// The login whose lock VOCO follows, or the ones, and how it knows them.
#[derive(Clone, Debug, PartialEq, Eq)]
enum Followed {
    /// The login VOCO is bound to.
    Own(Origin),
    /// Not bound to it, but VOCO's window is in it.
    Window(Origin),
    /// VOCO's window could be in any of these, and nothing says which, if any.
    Perhaps(Vec<Origin>),
}

/// The login whose lock VOCO follows. One that may not take VOCO's keys still
/// covers its window when it locks, and on X11 VOCO types without a bound
/// login, through its own connection to the X server.
fn login_to_follow(
    binding: &Binding,
    sessions: &impl Sessions,
    uid: u32,
    hint: Option<&str>,
) -> Watch<Followed> {
    match binding {
        Binding::Bound(origin) => Watch::Ready(Followed::Own(origin.clone())),
        Binding::Unresolved | Binding::Refused => match screen_login(sessions, uid, hint) {
            Ok(Some(followed)) => Watch::Ready(followed),
            Ok(None) if *binding == Binding::Refused => Watch::Never,
            Ok(None) | Err(_) => Watch::Later,
        },
    }
}

/// The user's login that VOCO's window is in, or None when it is in none of
/// them. Its display says best: the X server or compositor behind it runs in
/// that login. One that runs in another, as a VNC server started by hand over
/// SSH does, is a desktop that no other login's lock covers. One that runs in
/// none was started by the display manager, or by the user manager, as GNOME
/// Shell and KWin are on Wayland. Then it is the graphical login VOCO runs in,
/// or the one its session ID names, else the one whose X display is VOCO's.
///
/// Past that nothing is certain, and a microphone left open behind a lock is
/// worse than a dictation refused: VOCO's window could be in any graphical
/// login that names no other X display, first those of Wayland's type where
/// VOCO is on Wayland, or without one in a local console, where a compositor
/// was started from. Which login VOCO itself runs in says nothing here: one
/// started over SSH, or in a tmux begun there, is on the desktop whose
/// variables it was given.
fn screen_login(
    sessions: &impl Sessions,
    uid: u32,
    hint: Option<&str>,
) -> Result<Option<Followed>, LookupError> {
    let read = |found: Result<String, LookupError>| {
        let login = found.and_then(|path| sessions.read(&path).map(|session| (session, path)));
        match login {
            Ok(login) => Ok(Some(login)),
            Err(LookupError::Missing) => Ok(None),
            Err(error) => Err(error),
        }
    };
    let origin = |session: Session, path| Origin {
        id: session.id,
        path,
    };
    if let Some((session, path)) = read(sessions.for_display())? {
        let covers = session.eligible(uid) || session.uid == uid && session.graphical_user();
        return Ok((covers && !session.closing).then(|| Followed::Window(origin(session, path))));
    }
    let hinted = hint
        .filter(|id| !id.is_empty())
        .map(|id| sessions.for_id(id));
    for own in [Some(sessions.for_process()), hinted].into_iter().flatten() {
        let Some((session, path)) = read(own)? else {
            continue;
        };
        if session.graphical_user() && session.uid == uid && !session.closing {
            return Ok(Some(Followed::Window(origin(session, path))));
        }
    }
    let display = sessions.display();
    let (mut named, mut desktops, mut consoles) = (Vec::new(), Vec::new(), Vec::new());
    for (_, path) in sessions.for_user(uid)? {
        let Some((session, path)) = read(Ok(path))? else {
            continue;
        };
        if session.uid != uid || session.closing {
            continue;
        }
        let same = match &display {
            Some(display) => session.display == *display,
            None => session.kind == "wayland",
        };
        if !session.graphical_user() {
            if session.eligible(uid) {
                consoles.push(origin(session, path));
            }
        } else if same {
            named.push(origin(session, path));
        } else if display.is_none() || session.display.is_empty() {
            desktops.push(origin(session, path));
        }
    }
    if let (Some(_), [login]) = (&display, named.as_slice()) {
        return Ok(Some(Followed::Window(login.clone())));
    }
    let could_be = [named, desktops, consoles];
    Ok(could_be
        .into_iter()
        .find(|logins| !logins.is_empty())
        .map(Followed::Perhaps))
}

/// The process that serves VOCO's display, its X server or its compositor: the
/// one that listens on the display's socket.
fn display_server() -> Option<u32> {
    let peer = if crate::is_wayland_session() {
        crate::browser_socket::peer(&crate::wayland_wire::open().ok()?)
    } else {
        let server = parse_display(None)
            .ok()?
            .connect_instruction()
            .filter(|address| matches!(address, ConnectAddress::Socket(_)))
            .find_map(|address| DefaultStream::connect(&address).ok())?;
        crate::browser_socket::peer(&server.0)
    };
    // The kernel gives 0 for a process it can't name here, and logind would
    // take that for VOCO's own.
    u32::try_from(peer.ok()?.pid).ok().filter(|pid| *pid != 0)
}

static BINDING: Mutex<Binding> = Mutex::new(Binding::Unresolved);
static SESSION_HINT: LazyLock<Option<String>> =
    LazyLock::new(|| std::env::var("XDG_SESSION_ID").ok());

/// Called at Wayland startup and before both the copy and keyboard dispatch.
/// Once identified, the originating session remains bound for this process.
pub fn require_active() -> Result<(), String> {
    if let Some(detail) = refusal() {
        return Err(detail.into());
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

/// Whether logind has answered, and didn't refuse the last time.
fn logind_answers() -> bool {
    LOGIND_ANSWERED.load(Ordering::SeqCst) && !LOGIND_DENIED.load(Ordering::SeqCst)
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

/// Whether the screen is locked or the person has switched away: LockedHint is
/// set, or Active is not, for the login VOCO follows (`login_to_follow`), a
/// screensaver VOCO follows is active, or a locker VOCO knows by its process
/// runs. Without logind or a login to follow, and without such a screensaver or
/// locker, this reads as unlocked, the same fail-open policy as paste.
pub fn is_locked() -> bool {
    refusal().is_some()
}

/// Why VOCO starts no dictation and sends no paste keys now, if it doesn't.
/// Called for each shortcut and before a paste's copy and its keys, each with
/// a look for a locker's process that is at most `LOOK_AGE` old: the look
/// comes first, so the set never answers for a locker that has just ended.
pub fn refusal() -> Option<&'static str> {
    let process = locker_process();
    LOCKED.detail().or(process.then_some(LOCKED_DETAIL))
}

/// Why no microphone opens now, where a login that may be VOCO's is locked or
/// away while the person is at another: they can still choose the voice test, Say
/// it or Test microphone there, which no shortcut's `refusal` stops.
pub fn unsure() -> Option<&'static str> {
    LOCKED.unsure().then_some(UNSURE_DETAIL)
}

/// What can say the screen is locked. GNOME and KDE set logind's LockedHint.
/// The Xfce, Cinnamon and MATE screensavers never do, so VOCO follows each of
/// them on the session bus. A login the person switched away from, to a
/// greeter, another login or a console, is covered as a locked one is. The
/// lockers that tell nobody are known by their process.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Locker {
    Logind,
    Xfce,
    Cinnamon,
    Mate,
    /// logind's Active is false for the originating login.
    Away,
    /// A process named in `locker_processes::LOCKERS` runs.
    Process,
    /// Of the logins VOCO's window could be in, one is locked or none is in
    /// front (`Candidates`).
    Unsure,
    /// logind refuses the snap, which can no longer see a lock. It stops a
    /// dictation once and never joins the set: a later start asks for the
    /// permission by name, where a lock would refuse it in silence.
    Unseen,
}

impl Locker {
    /// The name a trace gives the locker that stopped a dictation.
    pub fn label(self) -> &'static str {
        match self {
            Self::Logind => "logind",
            Self::Xfce => "xfce-screensaver",
            Self::Cinnamon => "cinnamon-screensaver",
            Self::Mate => "mate-screensaver",
            Self::Away => "session-inactive",
            Self::Process => "locker-process",
            Self::Unsure => "login-unsure",
            Self::Unseen => "logind-denied",
        }
    }

    fn bit(self) -> u8 {
        1 << self as u8
    }
}

/// What to say of a stop that `watch_lock` reports as `said`, where the
/// renderer's own sentence, that the screen locked, may not be true.
pub fn stop_detail(said: &str) -> Option<&'static str> {
    if said == Locker::Unsure.label() {
        Some(UNSURE_STOP)
    } else if said != Locker::Unseen.label() {
        None
    } else if crate::confinement::replaced() {
        Some(crate::confinement::REPLACED_DETAIL)
    } else {
        Some(UNSEEN_STOP)
    }
}

/// The lockers that say the screen is locked, one bit each, so a ninth needs a
/// wider type. The screen is locked while any does, so one that unlocks never
/// unlocks for another.
struct Lockers(AtomicU8);

impl Lockers {
    const fn new() -> Self {
        Self(AtomicU8::new(0))
    }

    fn any(&self) -> bool {
        self.0.load(Ordering::SeqCst) != 0
    }

    fn unsure(&self) -> bool {
        self.0.load(Ordering::SeqCst) & Locker::Unsure.bit() != 0
    }

    /// Why no keys go out while any locker says so: the login is only
    /// switched away, or a login that may not be VOCO's is locked, or the
    /// screen is.
    fn detail(&self) -> Option<&'static str> {
        match self.0.load(Ordering::SeqCst) {
            0 => None,
            away if away == Locker::Away.bit() => Some(REFUSED),
            unsure if unsure == Locker::Unsure.bit() => Some(UNSURE_DETAIL),
            _ => Some(LOCKED_DETAIL),
        }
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
type OnAsk = Arc<dyn Fn() + Send + Sync>;
/// Takes what logind says of one login's properties.
type OnTold = Arc<dyn Fn(&HashMap<String, glib::Variant>) + Send + Sync>;
/// Runs once a login VOCO follows has left logind.
type OnGone = Arc<dyn Fn() + Send + Sync>;

/// How VOCO knows a login whose lock it follows (`Followed`).
#[derive(Clone)]
enum Follow {
    Own,
    Window,
    Perhaps(Arc<Candidates>),
}

impl Follow {
    /// Record what logind says of the login at `path`.
    fn note(
        &self,
        lockers: &Lockers,
        path: &str,
        properties: &HashMap<String, glib::Variant>,
        on_lock: &dyn Fn(Locker),
    ) {
        match self {
            Self::Own | Self::Window => note_session(lockers, properties, on_lock),
            Self::Perhaps(candidates) => candidates.note(lockers, path, properties, on_lock),
        }
    }

    /// What takes logind's word on the login at `path`, for the life of the
    /// process.
    fn told(&self, path: &str, on_lock: &OnLock) -> OnTold {
        let (follow, path, on_lock) = (self.clone(), path.to_owned(), on_lock.clone());
        Arc::new(move |properties| follow.note(&LOCKED, &path, properties, &*on_lock))
    }

    /// The login at `path` left logind. Whether VOCO must look again for the
    /// one its window is in.
    fn ended(&self, lockers: &Lockers, path: &str, on_lock: &dyn Fn(Locker)) -> bool {
        match self {
            Self::Own => false,
            Self::Window => true,
            Self::Perhaps(candidates) => candidates.ended(lockers, path, on_lock),
        }
    }
}

/// What logind last said of each login VOCO's window could be in, by its path:
/// whether it is locked, and whether it is away from the front.
struct Candidates(Mutex<HashMap<String, (bool, bool)>>);

impl Candidates {
    fn new(logins: &[Origin]) -> Self {
        let unlocked = |login: &Origin| (login.path.clone(), (false, false));
        Self(Mutex::new(logins.iter().map(unlocked).collect()))
    }

    fn note(
        &self,
        lockers: &Lockers,
        path: &str,
        properties: &HashMap<String, glib::Variant>,
        on_lock: &dyn Fn(Locker),
    ) {
        let covered = {
            let mut logins = self.0.lock().unwrap_or_else(|error| error.into_inner());
            let Some((locked, away)) = logins.get_mut(path) else {
                return;
            };
            *locked = told(properties, "LockedHint").unwrap_or(*locked);
            *away = told(properties, "Active").map_or(*away, |active| !active);
            Self::covered(&logins)
        };
        lockers.note(Locker::Unsure, covered, on_lock);
    }

    /// Forget a login that left logind: VOCO still runs, so its window was
    /// never in that one. Whether none is left.
    fn ended(&self, lockers: &Lockers, path: &str, on_lock: &dyn Fn(Locker)) -> bool {
        let covered = {
            let mut logins = self.0.lock().unwrap_or_else(|error| error.into_inner());
            logins.remove(path);
            if logins.is_empty() {
                return true;
            }
            Self::covered(&logins)
        };
        lockers.note(Locker::Unsure, covered, on_lock);
        false
    }

    /// The screen counts as locked while one of the logins is, since that may
    /// be VOCO's, and as away while none is in front, whichever is VOCO's.
    fn covered(logins: &HashMap<String, (bool, bool)>) -> bool {
        logins.values().any(|(locked, _)| *locked) || logins.values().all(|(_, away)| *away)
    }
}

/// Follow the screen lock for the life of the process: LockedHint and Active of
/// the login VOCO's window is in, or of each it could be in, logind's request
/// to lock it, the screensavers that lock without setting the hint, and, while
/// a dictation runs or starts, the lockers known by their process. `on_stop`
/// runs on the GTK main thread each time the screen locks, with the name a
/// trace gives what said so, and once logind refuses the snap, which can then no
/// longer see a lock. While logind doesn't answer or the login isn't bound yet,
/// the watch tries again, waiting up to 30 s between tries, or a second once
/// logind answers a snap whose last try it refused.
pub fn watch_lock(on_stop: impl Fn(&'static str) + Send + Sync + 'static) {
    let on_stop = Arc::new(on_stop);
    let asked = on_stop.clone();
    let on_ask: OnAsk = Arc::new(move || asked(LOCK_ASKED));
    let on_lock: OnLock = Arc::new(move |locker: Locker| on_stop(locker.label()));
    let _ = ON_LOCK.set(on_lock.clone());
    std::thread::spawn(move || {
        follow_screensavers(on_lock.clone());
        follow_login(on_lock, on_ask);
    });
}

/// Find the login whose lock VOCO follows, for as long as that takes, and
/// follow it.
fn follow_login(on_lock: OnLock, on_ask: OnAsk) {
    let tries = std::cell::Cell::new(0);
    // Whether logind answered the whole of the last try. Where it found no login
    // all the same, as on a VNC desktop, asking each second would find none either.
    let answered = std::cell::Cell::new(false);
    let watched = until_bound(
        || {
            tries.set(tries.get() + 1);
            let before = logind_answers();
            let found = bound_session();
            answered.set(before && logind_answers());
            found
        },
        |delay| {
            if tries.get() == 1 {
                log::warn!("VOCO can't follow the screen lock yet, so it will try again.");
            }
            if crate::confinement::is_snap() && !answered.get() {
                wait_for_logind(delay, logind_answers, std::thread::sleep);
            } else {
                std::thread::sleep(delay);
            }
        },
    );
    if let Some((bus, followed)) = watched {
        if tries.get() > 1 {
            log::info!("VOCO follows the screen lock after {} tries.", tries.get());
        }
        let (logins, follow) = match followed {
            Followed::Own(login) => (vec![login], Follow::Own),
            Followed::Window(login) => (vec![login], Follow::Window),
            Followed::Perhaps(logins) => {
                let candidates = Arc::new(Candidates::new(&logins));
                (logins, Follow::Perhaps(candidates))
            }
        };
        match (&follow, logins.as_slice()) {
            (Follow::Own, _) => {}
            (_, [login]) => log::info!("VOCO's window looks to be in login {}, so VOCO starts nothing while that login is locked or not in front.", login.id),
            _ => {
                let ids: Vec<_> = logins.iter().map(|login| login.id.as_str()).collect();
                log::info!("VOCO can't tell which of the logins {} its window is in, so VOCO starts nothing while one of them is locked.", ids.join(", "));
            }
        }
        let mut polled = Vec::new();
        for login in &logins {
            let (bus, path) = (bus.clone(), login.path.clone());
            let on_gone = on_gone(&follow, &path, &on_lock, &on_ask);
            polled.push((path.clone(), follow.told(&path, &on_lock), on_gone.clone()));
            follow_lock(
                bus,
                path,
                follow.clone(),
                on_lock.clone(),
                on_ask.clone(),
                on_gone,
            );
        }
        if crate::confinement::is_snap() {
            poll_logins(bus, polled);
        }
    } else {
        log::warn!("VOCO can't tell which login its window is in, so it won't see that login's screen lock. Stop dictation before you lock the screen.");
    }
}

/// What to do once the login at `path` has left logind, whoever says so first:
/// forget it, and look again for the one VOCO's window is in once none that VOCO
/// followed is left. It is done once.
fn on_gone(follow: &Follow, path: &str, on_lock: &OnLock, on_ask: &OnAsk) -> OnGone {
    let (follow, path) = (follow.clone(), path.to_owned());
    let (on_lock, on_ask) = (on_lock.clone(), on_ask.clone());
    let gone = AtomicBool::new(false);
    Arc::new(move || {
        if gone.swap(true, Ordering::SeqCst) || !follow.ended(&LOCKED, &path, &*on_lock) {
            return;
        }
        forget_login(&LOCKED);
        set_poll(None);
        let (on_lock, on_ask) = (on_lock.clone(), on_ask.clone());
        std::thread::spawn(move || follow_login(on_lock, on_ask));
    })
}

/// Look for a locker's process once a second for as long as `listening` says
/// a dictation runs or starts, or Settings' microphone test is open, on a
/// thread of its own: the lockers in `locker_processes::LOCKERS` tell nobody
/// that they lock. One that appears joins the set and ends either as any
/// locker does. Called whenever the renderer reports one of them; one thread
/// looks at a time, and none while VOCO is idle. A strict snap can't read
/// another program's process.
pub fn watch_lockers(listening: impl Fn() -> bool + Send + 'static) {
    if crate::confinement::is_snap() {
        return;
    }
    if LOOKING
        .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
        .is_err()
    {
        return;
    }
    std::thread::spawn(move || loop {
        while listening() {
            locker_process();
            std::thread::sleep(LOCK_POLL);
        }
        {
            // Nothing is left to stop, and nothing looks from here on:
            // a locker that ended unseen would otherwise stay in the set and
            // keep a later lock from stopping the next dictation.
            let _looks = LOOKS.lock().unwrap_or_else(|error| error.into_inner());
            LOCKED.note(Locker::Process, false, &|_| {});
            LOOKING.store(false, Ordering::SeqCst);
        }
        // What began as this one ended is watched by this thread, unless its
        // own report started another.
        if !listening()
            || LOOKING
                .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
                .is_err()
        {
            return;
        }
    });
}

/// Whether a locker's process of this login runs, from a look at most
/// `LOOK_AGE` old. While a dictation is watched, what the look saw joins the
/// set, so the first paste check to see a locker stops the dictation without
/// waiting for the next second.
fn locker_process() -> bool {
    if crate::confinement::is_snap() {
        return false;
    }
    let stopped = std::cell::Cell::new(None);
    let running = {
        let mut looks = LOOKS.lock().unwrap_or_else(|error| error.into_inner());
        let running = looks.at(Instant::now(), || {
            let on_display = crate::locker_processes::on_own_display;
            crate::locker_processes::running(Path::new("/proc"), *OWN, on_display)
        });
        let watched = LOOKING.load(Ordering::SeqCst);
        note_process(&LOCKED, watched, running, &|locker| {
            stopped.set(Some(locker))
        });
        running
    };
    // The stop belongs on GTK's main thread, and a look is made on whichever
    // thread asks. It runs once the look is over: on the main thread itself
    // it runs at once, and may ask again.
    if let (Some(locker), Some(on_lock)) = (stopped.get(), ON_LOCK.get().cloned()) {
        glib::MainContext::default().invoke(move || on_lock(locker));
    }
    running
}

/// Record what a look for a locker's process saw, only while a dictation is
/// `watched`: outside one nothing looks again, so the set would keep a
/// locker that has since ended.
fn note_process(lockers: &Lockers, watched: bool, running: bool, on_lock: &dyn Fn(Locker)) {
    if watched {
        lockers.note(Locker::Process, running, on_lock);
    }
}

/// logind asked the originating login to lock, as `loginctl lock-session`
/// and an idle daemon do. It stops a dictation and cancels a start, once, and
/// joins no set: logind sends it to a locker that may not be there, and its
/// Unlock, where one follows, says nothing a person did. A screen already
/// locked has no dictation left to stop.
fn lock_asked(lockers: &Lockers, stop: &dyn Fn()) {
    if !lockers.any() {
        stop();
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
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

/// Wait out `delay`, or a second of it once logind answers the snap. Its
/// permission may come long after VOCO started, and a recording may start from
/// then on, so the watch that stops one at a lock can't be far behind.
fn wait_for_logind(
    mut delay: Duration,
    answers: impl Fn() -> bool,
    mut sleep: impl FnMut(Duration),
) {
    while !delay.is_zero() {
        let step = delay.min(LOCK_POLL);
        sleep(step);
        if answers() {
            return;
        }
        delay -= step;
    }
}

/// The system bus and the login whose lock VOCO follows, once logind says which
/// it is.
fn bound_session() -> Watch<(gio::DBusConnection, Followed)> {
    // Without its plug a snap is refused at each try, and each is logged.
    if crate::confinement::is_snap() && logind_denied() {
        return Watch::Later;
    }
    let Some(logind) = Logind::connect() else {
        return Watch::Later;
    };
    let uid = unsafe { libc::geteuid() };
    let mut binding = BINDING.lock().unwrap_or_else(|error| error.into_inner());
    if *binding == Binding::Unresolved {
        *binding = resolve(&logind, uid, SESSION_HINT.as_deref()).0;
    }
    match login_to_follow(&binding, &logind, uid, SESSION_HINT.as_deref()) {
        Watch::Ready(followed) => Watch::Ready((logind.bus.clone(), followed)),
        Watch::Later => Watch::Later,
        Watch::Never => Watch::Never,
    }
}

/// Subscribe to the changes of the login's LockedHint and Active and to
/// logind's request to lock it, then read the two properties, all on GTK's
/// main context. The bus delivers the reply and the signals there in the
/// order logind sent them, so the first read can't undo a newer change. A
/// login VOCO is bound to stays VOCO's when it ends; any other that ends was
/// never the one VOCO's window is in, or that window would have gone with it.
fn follow_lock(
    bus: gio::DBusConnection,
    path: String,
    follow: Follow,
    on_lock: OnLock,
    on_ask: OnAsk,
    on_gone: OnGone,
) {
    glib::MainContext::default().invoke(move || {
        if !matches!(follow, Follow::Own) {
            let ended = path.clone();
            let _subscription = bus.signal_subscribe(
                Some("org.freedesktop.login1"),
                Some(MANAGER_INTERFACE),
                Some("SessionRemoved"),
                Some(MANAGER_PATH),
                None,
                gio::DBusSignalFlags::NONE,
                move |_, _, _, _, _, parameters| {
                    if removed_session(parameters).as_deref() == Some(&ended) {
                        on_gone();
                    }
                },
            );
        }
        let on_told = follow.told(&path, &on_lock);
        // A snap receives no session signals, since login-session-observe passes
        // only the manager's: it reads LockedHint and Active once a second
        // instead (`poll_logins`), and never hears a request to lock.
        if crate::confinement::is_snap() {
            return read_session(bus, path, on_told, LOCK_POLL);
        }
        let signal_told = on_told.clone();
        let _subscription = bus.signal_subscribe(
            Some("org.freedesktop.login1"),
            Some("org.freedesktop.DBus.Properties"),
            Some("PropertiesChanged"),
            Some(&path),
            Some(SESSION_INTERFACE),
            gio::DBusSignalFlags::NONE,
            move |_, _, _, _, _, parameters| {
                if let Some(changed) = session_changes(parameters) {
                    signal_told(&changed);
                }
            },
        );
        let _subscription = bus.signal_subscribe(
            Some("org.freedesktop.login1"),
            Some(SESSION_INTERFACE),
            Some("Lock"),
            Some(&path),
            None,
            gio::DBusSignalFlags::NONE,
            move |_, _, _, _, _, _| lock_asked(&LOCKED, &*on_ask),
        );
        // A lock seen here stops a dictation that started meanwhile.
        read_session(bus.clone(), path, on_told, Duration::from_secs(1));
        // A subscription lasts as long as its connection, and GIO keeps the
        // shared system bus only while something holds it: hold it for good.
        std::mem::forget(bus);
    });
}

/// Read the login's LockedHint and Active, on GTK's main context. A logind
/// that answers without LockedHint reads as unlocked. One that doesn't answer
/// is asked again after `delay`, then twice as long each time up to 30 s, so a
/// screen locked before VOCO started is still seen.
fn read_session(bus: gio::DBusConnection, path: String, on_told: OnTold, delay: Duration) {
    let again = path.clone();
    bus.clone().call(
        Some("org.freedesktop.login1"),
        &path,
        "org.freedesktop.DBus.Properties",
        "GetAll",
        Some(&(SESSION_INTERFACE,).to_variant()),
        None,
        gio::DBusCallFlags::NO_AUTO_START,
        5_000,
        gio::Cancellable::NONE,
        move |reply| match reply {
            Ok(reply) => {
                if let Some(properties) = session_properties(&reply) {
                    on_told(&properties);
                }
            }
            Err(error) if remote_error(&error).is_none() => {
                glib::timeout_add_local_once(delay, move || {
                    read_session(bus, again, on_told, longer(delay));
                });
            }
            Err(_) => {}
        },
    );
}

/// The timer of the snap's poll (`poll_logins`).
static POLL: Mutex<Option<glib::SourceId>> = Mutex::new(None);

/// End the snap's poll, and take `next` for it.
fn set_poll(next: Option<glib::SourceId>) {
    let mut poll = POLL.lock().unwrap_or_else(|error| error.into_inner());
    if let Some(before) = std::mem::replace(&mut *poll, next) {
        before.remove();
    }
}

/// Read the logins whose lock the snap follows once a second, on GTK's main
/// context, until none of them is left. One timer serves them all, so that
/// after a refusal VOCO stops the dictation and looks for the plug once and not
/// once for each. It holds the shared system bus.
fn poll_logins(bus: gio::DBusConnection, logins: Vec<(String, OnTold, OnGone)>) {
    glib::MainContext::default().invoke(move || {
        let mut refused = 0;
        let timer = glib::timeout_add_local(LOCK_POLL, move || {
            refused = poll(
                refused,
                LOGIND_DENIED.load(Ordering::SeqCst),
                || {
                    for (path, on_told, on_gone) in &logins {
                        poll_session(&bus, path, on_told, on_gone);
                    }
                },
                || {
                    if let Some(on_lock) = ON_LOCK.get() {
                        on_lock(Locker::Unseen);
                    }
                },
                // Off GTK's thread, since snapctl can take a while.
                || drop(std::thread::spawn(logind_denied)),
            );
            glib::ControlFlow::Continue
        });
        set_poll(Some(timer));
    });
}

/// One second of the snap's poll: `read` the logins while logind answers. A
/// refusal logs an AppArmor denial, so once logind has `denied` a read there
/// is no other until it answers again, which `check` finds out now and then
/// and a paste or an open VOCO window at once. The first refused second runs
/// `lost`, whichever question logind refused: no lock can stop a dictation
/// from then on. Takes and returns how many seconds in a row logind has
/// refused.
fn poll(
    refused: u32,
    denied: bool,
    read: impl FnOnce(),
    lost: impl FnOnce(),
    check: impl FnOnce(),
) -> u32 {
    if !denied {
        read();
        return 0;
    }
    let refused = refused.saturating_add(1);
    if refused == 1 {
        lost();
    } else if refused.is_multiple_of(REFUSED_POLLS) {
        check();
    }
    refused
}

/// One read of LockedHint and Active for the snap's poll.
fn poll_session(bus: &gio::DBusConnection, path: &str, on_told: &OnTold, on_gone: &OnGone) {
    let (on_told, on_gone) = (on_told.clone(), on_gone.clone());
    bus.call(
        Some("org.freedesktop.login1"),
        path,
        "org.freedesktop.DBus.Properties",
        "GetAll",
        Some(&(SESSION_INTERFACE,).to_variant()),
        None,
        gio::DBusCallFlags::NO_AUTO_START,
        LOCK_POLL.as_millis() as i32,
        gio::Cancellable::NONE,
        move |reply| polled(reply, &LOGIND_DENIED, &*on_told, &*on_gone),
    );
}

/// Take logind's answer to one read of the snap's poll. A refusal is remembered
/// for setup and `poll`. A login that logind no longer knows is gone: the
/// SessionRemoved that says so doesn't reach a snap whose
/// login-session-observe is disconnected then. Anything else waits for the next
/// read.
fn polled(
    reply: Result<glib::Variant, glib::Error>,
    denied: &AtomicBool,
    on_told: &dyn Fn(&HashMap<String, glib::Variant>),
    on_gone: &dyn Fn(),
) {
    match reply {
        Ok(reply) => {
            denied.store(false, Ordering::SeqCst);
            if let Some(properties) = session_properties(&reply) {
                on_told(&properties);
            }
        }
        Err(error) => match lookup_error(&error) {
            LookupError::Denied => denied.store(true, Ordering::SeqCst),
            LookupError::Missing => on_gone(),
            LookupError::Unavailable => {}
        },
    }
}

/// Record what a login's properties say, all of them or the ones a signal
/// names as changed: LockedHint locks, and Active turned false means the
/// person switched away, to a greeter as light-locker shows, to another
/// login or to a console, where this login's keys and microphone have no
/// business. A property that is absent says nothing, so a login that begins
/// inactive counts as away only until logind says it is in front.
fn note_session(
    lockers: &Lockers,
    properties: &HashMap<String, glib::Variant>,
    on_lock: &dyn Fn(Locker),
) {
    if let Some(locked) = told(properties, "LockedHint") {
        lockers.note(Locker::Logind, locked, on_lock);
    }
    if let Some(active) = told(properties, "Active") {
        lockers.note(Locker::Away, !active, on_lock);
    }
}

/// What logind says of one of a login's yes-or-no properties, if anything.
fn told(properties: &HashMap<String, glib::Variant>, name: &str) -> Option<bool> {
    properties.get(name).and_then(|value| value.get::<bool>())
}

/// The login VOCO followed is gone, and what it last said with it: nothing
/// would ever say that it is unlocked or in front again.
fn forget_login(lockers: &Lockers) {
    for locker in [Locker::Logind, Locker::Away, Locker::Unsure] {
        lockers.note(locker, false, &|_| {});
    }
}

/// The path of the login that logind's SessionRemoved names.
fn removed_session(parameters: &glib::Variant) -> Option<String> {
    parameters
        .get::<(String, ObjectPath)>()
        .map(|(_, path)| path.as_str().to_owned())
}

/// A login's properties in logind's answer to GetAll.
fn session_properties(reply: &glib::Variant) -> Option<HashMap<String, glib::Variant>> {
    reply
        .get::<(HashMap<String, glib::Variant>,)>()
        .map(|(properties,)| properties)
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

/// Whether GNOME's own lock screen covers the desktop, locked or only blank.
/// GNOME turns extensions off behind either, and LockedHint tells only of the
/// first. Asked of GNOME Shell itself: its screensaver's own name would start a
/// program. A strict snap may ask neither.
pub(crate) fn gnome_shield_is_up() -> bool {
    if crate::confinement::is_snap() {
        return false;
    }
    let Some(Ok(bus)) = within(LOOKUP_BUDGET, gio::bus_get_future(gio::BusType::Session)) else {
        return false;
    };
    bus.call_sync(
        Some("org.gnome.Shell"),
        "/org/gnome/ScreenSaver",
        "org.gnome.ScreenSaver",
        "GetActive",
        None,
        None,
        gio::DBusCallFlags::NO_AUTO_START,
        500,
        gio::Cancellable::NONE,
    )
    .ok()
    .and_then(|reply| screensaver_active(&reply))
    .unwrap_or(false)
}

/// The properties a logind session PropertiesChanged signal carries new
/// values of.
fn session_changes(parameters: &glib::Variant) -> Option<HashMap<String, glib::Variant>> {
    parameters
        .get::<(String, HashMap<String, glib::Variant>, Vec<String>)>()
        .map(|(_, changed, _)| changed)
}

/// What `future` gives on a private main context, which keeps even the first
/// bus authentication bounded without pumping GTK's, or None after `budget`.
///
/// Both futures must go before the context. A GIO worker thread may hold the
/// context's last reference, so a timeout destroyed after it locked memory
/// that thread was freeing: VOCO then hung in that lock or broke the heap.
fn within<F: Future>(budget: Duration, future: F) -> Option<F::Output> {
    let context = glib::MainContext::new();
    let mut future = pin!(future);
    let mut timeout = glib::timeout_future(budget);
    context.block_on(poll_fn(|cx| match future.as_mut().poll(cx) {
        Poll::Ready(output) => Poll::Ready(Some(output)),
        Poll::Pending => timeout.as_mut().poll(cx).map(|()| None),
    }))
}

/// The system bus, or None when it doesn't answer in time.
///
/// GIO answers a cancelled get too, with a source on the context that holds
/// the context: with nobody left to run it, both stayed for good, and a
/// descriptor with them. So a get that ran out of time is cancelled and its
/// answer still taken.
pub(crate) fn system_bus() -> Option<gio::DBusConnection> {
    within(LOOKUP_BUDGET + CANCEL_BUDGET, async {
        let stop = gio::Cancellable::new();
        let mut get = gio::GioFuture::new(&stop, |stop, _, get| {
            gio::bus_get(gio::BusType::System, Some(stop), |bus| get.resolve(bus));
        });
        let bus = glib::future_with_timeout(LOOKUP_BUDGET, &mut get).await;
        if bus.is_err() {
            stop.cancel();
            let _ = get.await;
        }
        bus.ok()
    })??
    .ok()
}

struct Logind {
    bus: gio::DBusConnection,
    deadline: Instant,
}

impl Logind {
    fn connect() -> Option<Self> {
        let deadline = Instant::now() + LOOKUP_BUDGET;
        let bus = system_bus()?;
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
        self.call(MANAGER_PATH, MANAGER_INTERFACE, method, parameters)?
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

    fn for_display(&self) -> Result<String, LookupError> {
        // Out of a snap's reach, as `for_process` is.
        if crate::confinement::is_snap() {
            return Err(LookupError::Missing);
        }
        let server = display_server().ok_or(LookupError::Missing)?;
        self.session_path("GetSessionByPID", &(server,).to_variant())
    }

    fn display(&self) -> Option<String> {
        let named = parse_display(None).map(|named| format!("{}:{}", named.host, named.display));
        (!crate::is_wayland_session()).then(|| named.unwrap_or_default())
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
        // Without a State it can read, a login counts as live.
        closing: string("State").is_ok_and(|state| state == "closing"),
        display: string("Display").unwrap_or_default(),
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
    fn a_bounded_wait_drops_its_futures_while_their_context_lives() {
        // Woken by a source on the private context. As it drops, it notes
        // whether that context is still there to destroy the source on.
        struct Sourced<'a> {
            source: Option<glib::Source>,
            answers: bool,
            context_lived: &'a RefCell<Option<bool>>,
        }
        impl Future for Sourced<'_> {
            type Output = u8;
            fn poll(mut self: std::pin::Pin<&mut Self>, cx: &mut std::task::Context) -> Poll<u8> {
                if self.source.is_some() && self.answers {
                    return Poll::Ready(7);
                }
                let waker = cx.waker().clone();
                self.source.get_or_insert_with(|| {
                    let source = glib::timeout_source_new(
                        Duration::from_millis(1),
                        None,
                        glib::Priority::DEFAULT,
                        move || {
                            waker.wake_by_ref();
                            glib::ControlFlow::Continue
                        },
                    );
                    source.attach(Some(&glib::MainContext::ref_thread_default()));
                    source
                });
                Poll::Pending
            }
        }
        impl Drop for Sourced<'_> {
            fn drop(&mut self) {
                let source = self.source.take().unwrap();
                self.context_lived.replace(Some(source.context().is_some()));
                source.destroy();
            }
        }
        for (answers, output) in [(true, Some(7)), (false, None)] {
            let context_lived = RefCell::new(None);
            let future = Sourced {
                source: None,
                answers,
                context_lived: &context_lived,
            };
            assert_eq!(within(Duration::from_millis(50), future), output);
            assert_eq!(context_lived.take(), Some(true));
        }
    }

    /// The work of the test below, in a process of its own whose system bus
    /// takes a connection and never answers it.
    #[test]
    fn hanging_bus_child() {
        if std::env::var_os("VOCO_HANGING_BUS_FIXTURE").is_none() {
            return;
        }
        let open = || std::fs::read_dir("/proc/self/fd").unwrap().count();
        // The first get starts GIO's own threads, which keep what they open.
        assert!(Logind::connect().is_none());
        std::thread::sleep(Duration::from_millis(200));
        let before = open();
        for _ in 0..3 {
            assert!(Logind::connect().is_none());
        }
        // GIO's thread may close the last connection a moment later.
        let patience = Instant::now() + Duration::from_secs(5);
        while open() > before && Instant::now() < patience {
            std::thread::sleep(Duration::from_millis(20));
        }
        assert_eq!(
            open(),
            before,
            "a bus get that ran out of time left a descriptor open"
        );
        // Behind a get that nothing cancels, a cancelled one can't answer. A
        // paste waits for this one, so it gives up all the same.
        std::thread::spawn(|| {
            gio::bus_get_sync(gio::BusType::System, gio::Cancellable::NONE).map(|_| ())
        });
        std::thread::sleep(Duration::from_millis(200));
        assert!(Logind::connect().is_none());
    }

    #[test]
    fn a_bus_get_that_ran_out_of_time_leaves_no_descriptor_open() {
        let folder = std::env::temp_dir().join(format!("voco-hanging-bus-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&folder);
        std::fs::create_dir_all(&folder).unwrap();
        // Bound and never accepted from: a connection is made and gets no
        // answer, as from a system bus that is stopped.
        let socket = folder.join("bus");
        let _bus = std::os::unix::net::UnixListener::bind(&socket).unwrap();
        let status = std::process::Command::new(std::env::current_exe().unwrap())
            .args([
                "--exact",
                "desktop_session::tests::hanging_bus_child",
                "--nocapture",
            ])
            .env("VOCO_HANGING_BUS_FIXTURE", "1")
            .env(
                "DBUS_SYSTEM_BUS_ADDRESS",
                format!("unix:path={}", socket.display()),
            )
            .stdout(std::process::Stdio::null())
            .status()
            .unwrap();
        std::fs::remove_dir_all(folder).unwrap();
        assert!(
            status.success(),
            "each bus get that ran out of time kept a descriptor"
        );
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
    fn an_ended_login_and_the_x_display_decode_and_neither_is_needed() {
        let session = decode_session(properties()).unwrap();
        assert!(!session.closing && session.display.is_empty());
        for (state, closing) in [("active", false), ("online", false), ("closing", true)] {
            let mut answer = properties();
            answer.insert("State".into(), state.to_variant());
            answer.insert("Display".into(), ":0".to_variant());
            let session = decode_session(answer).unwrap();
            assert_eq!((session.closing, session.display.as_str()), (closing, ":0"));
        }
    }

    #[test]
    fn a_followed_login_that_ends_takes_its_lock_with_it() {
        let gone = (
            "31",
            ObjectPath::try_from("/org/freedesktop/login1/session/_331").unwrap(),
        );
        assert_eq!(
            removed_session(&gone.to_variant()).as_deref(),
            Some("/org/freedesktop/login1/session/_331")
        );
        assert_eq!(removed_session(&"unexpected".to_variant()), None);
        // It locked, then went inactive as the person signed out.
        let state = Lockers::new();
        signalled(&state, &[("LockedHint", true)]);
        signalled(&state, &[("Active", false)]);
        forget_login(&state);
        assert_eq!(state.detail(), None);
        // What another locker says stands.
        state.note(Locker::Xfce, true, &|_| {});
        forget_login(&state);
        assert_eq!(state.detail(), Some(LOCKED_DETAIL));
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
    fn a_poll_that_logind_refuses_stops_until_the_plug_is_back() {
        let (answered, denied) = (AtomicBool::new(true), AtomicBool::new(false));
        let (reads, refusals) = (std::cell::Cell::new(0), std::cell::Cell::new(0));
        let stops = std::cell::Cell::new(0);
        let mut refused = 0;
        // One second of the poll, with the plug connected or not: logind
        // refuses each question it is asked without it.
        let mut second = |plug: bool| {
            let ask = || {
                denied.store(!plug, Ordering::SeqCst);
                refusals.set(refusals.get() + u32::from(!plug));
            };
            let read = || {
                reads.set(reads.get() + 1);
                ask();
            };
            refused = poll(
                refused,
                denied.load(Ordering::SeqCst),
                read,
                || stops.set(stops.get() + 1),
                || {
                    denied_after(&answered, &denied, || Some(plug), ask);
                },
            );
        };
        for _ in 0..60 {
            second(true);
        }
        assert_eq!((reads.get(), refusals.get(), stops.get()), (60, 0, 0));
        // The plug is taken away while a dictation may run, which no lock
        // could stop any more: it stops within two seconds, for that reason.
        second(false);
        second(false);
        assert_eq!(stops.get(), 1);
        // It stays away for an hour: one refusal, not 3,600, and one stop.
        for _ in 0..3_600 {
            second(false);
        }
        assert_eq!((reads.get(), refusals.get(), stops.get()), (61, 1, 1));
        // Connected again, it is read every second once more, ten seconds
        // later at most.
        for _ in 0..60 {
            second(true);
        }
        assert!(reads.get() >= 61 + 50, "{} reads", reads.get());
        assert_eq!((refusals.get(), stops.get()), (1, 1));
        // Taken away once more, it stops the next dictation too.
        second(false);
        second(false);
        assert_eq!(stops.get(), 2);
    }

    #[test]
    fn a_snap_that_lost_sight_of_the_lock_names_the_permission() {
        let detail = stop_detail(Locker::Unseen.label()).unwrap();
        assert!(detail.contains("snap connect voco:login-session-observe"));
        // A lock says that the screen locked, in the renderer's own words.
        for locked in [Locker::Logind.label(), Locker::Away.label(), LOCK_ASKED] {
            assert_eq!(stop_detail(locked), None);
        }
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
        // Each locker keeps its own bit, and its own name in a trace, and
        // none shares its name with logind's request to lock.
        let lockers = [
            Locker::Logind,
            Locker::Xfce,
            Locker::Cinnamon,
            Locker::Mate,
            Locker::Away,
            Locker::Process,
            Locker::Unsure,
        ];
        let bits: std::collections::HashSet<_> =
            lockers.iter().map(|locker| locker.bit()).collect();
        let labels: std::collections::HashSet<_> =
            lockers.iter().map(|locker| locker.label()).collect();
        assert_eq!((bits.len(), labels.len()), (7, 7));
        assert!(!labels.contains(LOCK_ASKED));
    }

    /// What a PropertiesChanged signal of a logind session carries.
    fn changed(properties: &[(&str, bool)]) -> glib::Variant {
        let properties: HashMap<String, glib::Variant> = properties
            .iter()
            .map(|(name, value)| (name.to_string(), value.to_variant()))
            .collect();
        (SESSION_INTERFACE, properties, Vec::<String>::new()).to_variant()
    }

    /// Note a signal's changes, and return the lockers that stopped a dictation.
    fn signalled(state: &Lockers, properties: &[(&str, bool)]) -> Vec<Locker> {
        let stopped = RefCell::new(Vec::new());
        let changes = session_changes(&changed(properties)).unwrap();
        note_session(state, &changes, &|locker| stopped.borrow_mut().push(locker));
        stopped.into_inner()
    }

    #[test]
    fn properties_changed_reports_the_lock_and_the_login_in_front() {
        let state = Lockers::new();
        assert_eq!(signalled(&state, &[("LockedHint", true)]), [Locker::Logind]);
        assert_eq!(state.detail(), Some(LOCKED_DETAIL));
        assert!(signalled(&state, &[("LockedHint", false)]).is_empty());
        assert!(!state.any());
        // Other properties say nothing of the lock.
        assert!(signalled(&state, &[("IdleHint", true)]).is_empty());
        assert!(!state.any());
        assert!(session_changes(&"unexpected".to_variant()).is_none());
        // A value of another type is no answer.
        let odd = HashMap::from([("Active".to_string(), "no".to_variant())]);
        note_session(&state, &odd, &|_| {
            panic!("stopped for a value that is no boolean")
        });
        assert!(!state.any());
    }

    #[test]
    fn a_login_switched_away_stops_dictation_and_refuses_until_it_is_in_front() {
        let state = Lockers::new();
        // light-locker shows the greeter on another console: the login turns
        // inactive and its LockedHint stays unset.
        assert_eq!(signalled(&state, &[("Active", false)]), [Locker::Away]);
        assert!(state.any());
        assert_eq!(state.detail(), Some(REFUSED));
        // Told twice, it stops once.
        assert!(signalled(&state, &[("Active", false)]).is_empty());
        // A desktop that also locks as the person switches joins a login
        // that is already away, and its own unlock doesn't bring it in front.
        assert!(signalled(&state, &[("LockedHint", true)]).is_empty());
        assert_eq!(state.detail(), Some(LOCKED_DETAIL));
        assert!(signalled(&state, &[("LockedHint", false)]).is_empty());
        assert_eq!(state.detail(), Some(REFUSED));
        assert!(signalled(&state, &[("Active", true)]).is_empty());
        assert!(!state.any());
        assert_eq!(state.detail(), None);
        // One signal can carry both.
        assert_eq!(
            signalled(&state, &[("Active", false), ("LockedHint", true)]).len(),
            1
        );
        assert_eq!(state.detail(), Some(LOCKED_DETAIL));
    }

    #[test]
    fn a_login_that_begins_inactive_refuses_nothing_once_it_is_in_front() {
        // The first read, and the snap's each second, take logind's whole
        // answer: the same properties a paste check decodes.
        let read = |state: &Lockers, active: bool, locked: Option<bool>| {
            let mut answer = properties();
            answer.insert("Active".into(), active.to_variant());
            if let Some(locked) = locked {
                answer.insert("LockedHint".into(), locked.to_variant());
            }
            let stopped = RefCell::new(Vec::new());
            let answer = session_properties(&(answer,).to_variant()).unwrap();
            note_session(state, &answer, &|locker| stopped.borrow_mut().push(locker));
            stopped.into_inner()
        };
        let state = Lockers::new();
        // VOCO started before its login came to the front.
        assert_eq!(read(&state, false, Some(false)), [Locker::Away]);
        assert!(state.any());
        assert!(signalled(&state, &[("Active", true)]).is_empty());
        assert!(!state.any());
        // The snap hears no signal: its next read says the same.
        assert_eq!(read(&state, false, Some(false)), [Locker::Away]);
        assert!(read(&state, true, Some(false)).is_empty());
        assert!(!state.any());
        // An old logind without LockedHint still says which login is in front.
        assert_eq!(read(&state, false, None), [Locker::Away]);
        assert!(read(&state, true, None).is_empty());
        assert!(!state.any());
        assert_eq!(read(&state, true, Some(true)), [Locker::Logind]);
        assert!(session_properties(&"unexpected".to_variant()).is_none());
    }

    #[test]
    fn a_request_to_lock_stops_dictation_once_and_refuses_nothing_later() {
        let state = Lockers::new();
        let stops = std::cell::Cell::new(0);
        let stop = || stops.set(stops.get() + 1);
        // `loginctl lock-session` with a locker VOCO can't see.
        lock_asked(&state, &stop);
        assert_eq!(stops.get(), 1);
        // No Unlock is owed: nothing is locked for VOCO, so the next
        // dictation starts, and the next request stops that one.
        assert!(!state.any());
        assert_eq!(state.detail(), None);
        lock_asked(&state, &stop);
        assert_eq!(stops.get(), 2);
        // A screen already locked has nothing left to stop.
        state.note(Locker::Logind, true, &|_| {});
        lock_asked(&state, &stop);
        assert_eq!(stops.get(), 2);
    }

    #[test]
    fn a_lockers_process_joins_the_set_only_while_a_dictation_is_watched() {
        let state = Lockers::new();
        let stopped = RefCell::new(Vec::new());
        let stop = |locker| stopped.borrow_mut().push(locker);
        // Idle, a look answers the shortcut that asked and records nothing:
        // nothing would look again to see the locker end.
        note_process(&state, false, true, &stop);
        assert!(!state.any() && stopped.borrow().is_empty());
        // During a dictation it stops it, once for as long as it runs.
        note_process(&state, true, true, &stop);
        note_process(&state, true, true, &stop);
        assert_eq!(*stopped.borrow(), [Locker::Process]);
        assert_eq!(state.detail(), Some(LOCKED_DETAIL));
        // It is one of the set: another locker joining stops nothing more,
        // and its end leaves the other's lock.
        state.note(Locker::Away, true, &stop);
        note_process(&state, true, false, &stop);
        assert_eq!(state.detail(), Some(REFUSED));
        state.note(Locker::Away, false, &stop);
        assert!(!state.any());
        assert_eq!(*stopped.borrow(), [Locker::Process]);
        note_process(&state, true, true, &stop);
        assert_eq!(*stopped.borrow(), [Locker::Process, Locker::Process]);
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

    #[test]
    fn a_login_the_snaps_poll_finds_gone_is_forgotten() {
        let answer = |name: &str| -> glib::Error {
            let name = std::ffi::CString::new(name).unwrap();
            unsafe {
                from_glib_full(gio::ffi::g_dbus_error_new_for_dbus_error(
                    name.as_ptr(),
                    c"fixture".as_ptr(),
                ))
            }
        };
        let (state, denied) = (Lockers::new(), AtomicBool::new(false));
        let (one, two) = (login("/session/1"), login("/session/2"));
        let follow = Follow::Perhaps(Arc::new(Candidates::new(&[one.clone(), two])));
        let poll = |reply| {
            polled(
                reply,
                &denied,
                &|properties| follow.note(&state, &one.path, properties, &|_| {}),
                &|| {
                    follow.ended(&state, &one.path, &|_| {});
                },
            )
        };
        let locked = HashMap::from([("LockedHint".to_owned(), true.to_variant())]);
        poll(Ok((locked,).to_variant()));
        // The plug goes, and no signal says that the login ends meanwhile.
        poll(Err(answer("org.freedesktop.DBus.Error.AccessDenied")));
        assert!(denied.load(Ordering::SeqCst));
        poll(Err(answer("org.freedesktop.DBus.Error.NoReply")));
        assert_eq!(state.detail(), Some(UNSURE_DETAIL));
        // The plug is back, and logind no longer knows the login.
        poll(Err(answer("org.freedesktop.DBus.Error.UnknownObject")));
        assert_eq!(state.detail(), None);
    }

    struct Fixture {
        process: Result<String, LookupError>,
        /// The login the X server or the compositor runs in.
        server: Result<String, LookupError>,
        /// VOCO's X display, or None on Wayland.
        display: Option<String>,
        listed: Vec<(String, String)>,
        sessions: RefCell<HashMap<String, Result<Session, LookupError>>>,
    }

    impl Fixture {
        fn new() -> Self {
            Self {
                process: Err(LookupError::Missing),
                server: Err(LookupError::Missing),
                display: None,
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
                    closing: false,
                    display: String::new(),
                }),
            );
            path
        }
        /// A graphical login as logind describes it, State included.
        fn add_in_state(&mut self, id: &str, active: bool, state: glib::Variant) -> String {
            let path = self.add(id, active);
            let mut answer = properties();
            answer.insert("Id".into(), id.to_variant());
            answer.insert("Active".into(), active.to_variant());
            answer.insert("State".into(), state);
            self.sessions
                .get_mut()
                .insert(path.clone(), decode_session(answer));
            path
        }
        /// A login over SSH: a terminal on no seat.
        fn add_ssh(&mut self) -> String {
            let path = self.add("ssh", true);
            self.change(&path, |s| {
                s.kind = "tty".into();
                s.remote = true;
                s.seat.clear();
            });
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
        fn for_display(&self) -> Result<String, LookupError> {
            self.server.clone()
        }
        fn display(&self) -> Option<String> {
            self.display.clone()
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
    fn a_login_that_has_ended_is_no_second_login() {
        // Signed out and in again while a program of the first login still
        // runs: logind lists both, in either order.
        let ended: [fn(&mut Session); 3] =
            [|_| {}, |s| s.remote = true, |s| s.seat = "seat1".into()];
        for change in ended {
            for ended_first in [true, false] {
                let mut f = Fixture::new();
                let closing = f.add_in_state("ended", false, "closing".to_variant());
                f.change(&closing, change);
                let origin = f.add_in_state("origin", true, "active".to_variant());
                if !ended_first {
                    f.listed.reverse();
                }
                let mut binding = Binding::Unresolved;
                assert!(binding.check(&f, 1000, None));
                assert!(matches!(&binding, Binding::Bound(bound) if bound.path == origin));
                // It is checked like any origin.
                f.change(&origin, |s| s.locked = true);
                assert!(!binding.check(&f, 1000, None));
            }
        }
    }

    #[test]
    fn an_ended_login_is_never_bound_and_hides_no_second_live_one() {
        // The last login has ended and none is live, though logind still calls
        // it the active one: there is no login to type into, now or later.
        let mut f = Fixture::new();
        f.add_in_state("ended", true, "closing".to_variant());
        let mut binding = Binding::Unresolved;
        assert!(!binding.check(&f, 1000, None));
        assert_eq!(binding, Binding::Refused);
        // Two live logins are ambiguous with an ended one beside them.
        f.add_in_state("first", true, "active".to_variant());
        f.add_in_state("second", false, "online".to_variant());
        let mut binding = Binding::Unresolved;
        assert!(!binding.check(&f, 1000, None));
        assert_eq!(binding, Binding::Refused);
    }

    #[test]
    fn only_logind_saying_closing_ends_a_login() {
        let mut stateless = Fixture::new();
        stateless.add("other", false);
        stateless.add("origin", true);
        assert!(!Binding::Unresolved.check(&stateless, 1000, None));
        for state in [
            "online".to_variant(),
            "opening".to_variant(),
            "".to_variant(),
            "Closing".to_variant(),
            7u64.to_variant(),
        ] {
            let mut f = Fixture::new();
            f.add_in_state("other", false, state);
            f.add_in_state("origin", true, "active".to_variant());
            let mut binding = Binding::Unresolved;
            assert!(!binding.check(&f, 1000, None));
            assert_eq!(binding, Binding::Refused);
        }
        // An ended login still counts towards the cap.
        let mut f = Fixture::new();
        for n in 0..MAX_SESSIONS {
            f.add_in_state(&n.to_string(), false, "closing".to_variant());
        }
        f.add_in_state("origin", true, "active".to_variant());
        assert!(!Binding::Unresolved.check(&f, 1000, None));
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

    /// What the lock watch follows once this process's login is resolved.
    fn followed(f: &Fixture, hint: Option<&str>) -> (Binding, Watch<Followed>) {
        let binding = resolve(f, 1000, hint).0;
        let watch = login_to_follow(&binding, f, 1000, hint);
        (binding, watch)
    }

    /// The fixture's login at `path`.
    fn login(path: &str) -> Origin {
        Origin {
            id: path.rsplit('/').next().unwrap().into(),
            path: path.into(),
        }
    }

    fn window(path: &str) -> Watch<Followed> {
        Watch::Ready(Followed::Window(login(path)))
    }

    fn perhaps(paths: &[&str]) -> Watch<Followed> {
        Watch::Ready(Followed::Perhaps(
            paths.iter().map(|path| login(path)).collect(),
        ))
    }

    #[test]
    fn a_login_that_may_not_take_keys_still_tells_of_its_lock() {
        // The login VOCO is bound to is the one it follows.
        let mut f = Fixture::new();
        f.display = Some(":0".into());
        let desktop = f.add("desktop", true);
        f.process = Ok(desktop.clone());
        assert_eq!(
            followed(&f, None).1,
            Watch::Ready(Followed::Own(login(&desktop)))
        );
        // Started over SSH with the desktop's DISPLAY: the login VOCO runs in
        // is the SSH one, and the X server's is the desktop's.
        f.process = Ok(f.add_ssh());
        f.server = Ok(desktop.clone());
        let expected = (Binding::Refused, window(&desktop));
        assert_eq!(followed(&f, Some("ssh")), expected);
        assert_eq!(followed(&f, None), expected);
        // A display manager that starts the X server itself names the display.
        f.server = Err(LookupError::Missing);
        f.change(&desktop, |s| s.display = ":0".into());
        assert_eq!(followed(&f, None), expected);
        // Started by the user manager, whose environment names a login that ended.
        f.process = Err(LookupError::Missing);
        assert_eq!(followed(&f, Some("old")), expected);
        // Without that name the only desktop is as good as told.
        f.change(&desktop, |s| s.display.clear());
        assert_eq!(
            followed(&f, Some("old")),
            (Binding::Refused, perhaps(&[&desktop]))
        );
    }

    #[test]
    fn a_voco_from_another_login_follows_the_desktop_of_a_compositor_in_no_login() {
        // GNOME Shell and KWin run in the user manager on Wayland, and so does
        // Hyprland or Sway under uwsm, whose login a display manager or a text
        // console opened: logind knows no login of theirs.
        for kind in ["wayland", "tty"] {
            let mut f = Fixture::new();
            let desktop = f.add("desktop", true);
            f.change(&desktop, |s| s.kind = kind.into());
            let ssh = f.add_ssh();
            let expected = (Binding::Refused, perhaps(&[&desktop]));
            // Started over SSH with the desktop's variables.
            f.process = Ok(ssh.clone());
            assert_eq!(followed(&f, Some("ssh")), expected);
            // From a tmux begun there, whose login has ended since.
            f.change(&ssh, |s| s.closing = true);
            assert_eq!(followed(&f, Some("ssh")), expected);
            // The snap can ask for no process's login, and a program the user
            // manager started may have inherited the ID.
            f.process = Err(LookupError::Missing);
            assert_eq!(followed(&f, Some("ssh")), expected);
        }
        // XWayland's display, where VOCO was given no WAYLAND_DISPLAY: logind
        // names none for the login, or KWin's own.
        for (kind, display) in [("wayland", ""), ("wayland", ":1"), ("tty", "")] {
            let mut f = Fixture::new();
            f.display = Some(":1".into());
            let desktop = f.add("desktop", true);
            f.change(&desktop, |s| s.kind = kind.into());
            f.change(&desktop, |s| s.display = display.into());
            f.process = Ok(f.add_ssh());
            assert_eq!(
                followed(&f, Some("ssh")).1,
                if display.is_empty() {
                    perhaps(&[&desktop])
                } else {
                    window(&desktop)
                }
            );
        }
        // However many other logins there are, as with a terminal left open
        // for each of many SSH connections.
        let mut f = Fixture::new();
        for n in 0..=MAX_SESSIONS {
            let ssh = f.add(&n.to_string(), true);
            f.change(&ssh, |s| s.kind = "tty".into());
            f.change(&ssh, |s| s.remote = true);
        }
        let desktop = f.add("desktop", true);
        assert_eq!(followed(&f, None), (Binding::Refused, perhaps(&[&desktop])));
    }

    #[test]
    fn two_desktops_of_one_user_are_told_apart_or_both_followed() {
        // One on X11 and one on Wayland: the display is of one kind.
        let mut f = Fixture::new();
        let x11 = f.add("x11", false);
        f.change(&x11, |s| s.kind = "x11".into());
        f.change(&x11, |s| s.display = ":0".into());
        let wayland = f.add("wayland", true);
        f.process = Ok(f.add_ssh());
        assert_eq!(followed(&f, None).1, perhaps(&[&wayland]));
        f.display = Some(":0".into());
        assert_eq!(followed(&f, None).1, window(&x11));
        // Two on Wayland: nothing tells, for VOCO in no login either.
        f.display = None;
        f.change(&x11, |s| s.kind = "wayland".into());
        for process in [f.process.clone(), Err(LookupError::Missing)] {
            f.process = process;
            let expected = (Binding::Refused, perhaps(&[&x11, &wayland]));
            assert_eq!(followed(&f, None), expected);
        }
    }

    #[test]
    fn a_vnc_desktop_follows_no_other_desktops_lock() {
        // A VNC server started by hand over SSH, and VOCO in its desktop, on a
        // computer where the same person is signed in too.
        let nothing = (Binding::Refused, Watch::Never);
        for kind in ["x11", "wayland", "tty"] {
            let mut f = Fixture::new();
            f.display = Some(":1".into());
            let local = f.add("local", true);
            f.change(&local, |s| s.kind = kind.into());
            let ssh = f.add_ssh();
            f.process = Ok(ssh.clone());
            f.server = Ok(ssh.clone());
            assert_eq!(followed(&f, Some("ssh")), nothing);
            // The SSH login ended and its processes stayed.
            f.change(&ssh, |s| s.closing = true);
            assert_eq!(followed(&f, None), nothing);
            // VOCO in no login, and a display that is the SSH login's.
            f.process = Err(LookupError::Missing);
            f.server = Ok(ssh);
            assert_eq!(followed(&f, Some("old")), nothing);
            // The snap can't ask for a process's login: the other desktop
            // could be VOCO's, but not one with a display of its own.
            f.server = Err(LookupError::Missing);
            assert_eq!(followed(&f, Some("ssh")).1, perhaps(&[&local]));
            if kind != "tty" {
                f.change(&local, |s| s.display = ":0".into());
                assert_eq!(followed(&f, Some("old")), nothing);
            }
        }
    }

    #[test]
    fn a_desktop_without_a_seat_is_followed_and_never_another_users() {
        let mut f = Fixture::new();
        // An X11 desktop over RDP, on no seat, beside one at the computer.
        f.display = Some(":10".into());
        let local = f.add("local", false);
        let remote = f.add("remote", true);
        f.change(&remote, |s| {
            s.kind = "x11".into();
            s.remote = true;
            s.seat.clear();
        });
        // Its X server runs in it, or VOCO does, or has its ID.
        let expected = (Binding::Refused, window(&remote));
        f.server = Ok(remote.clone());
        assert_eq!(followed(&f, None), expected);
        f.server = Err(LookupError::Missing);
        f.process = Ok(remote.clone());
        assert_eq!(followed(&f, None), expected);
        f.process = Err(LookupError::Missing);
        assert_eq!(followed(&f, Some("remote")), expected);
        // With none of these, either desktop could be the one.
        assert_eq!(
            followed(&f, None),
            (Binding::Refused, perhaps(&[&local, &remote]))
        );
        // Another person's desktop says nothing about this one.
        f.change(&local, |s| s.uid = 1001);
        f.change(&remote, |s| s.uid = 1001);
        for server in [Err(LookupError::Missing), Ok(remote)] {
            f.server = server;
            assert_eq!(
                followed(&f, Some("remote")),
                (Binding::Refused, Watch::Never)
            );
        }
        // logind not answering is asked again.
        f.server = Err(LookupError::Unavailable);
        assert_eq!(
            login_to_follow(&Binding::Refused, &f, 1000, None),
            Watch::Later
        );
    }

    #[test]
    fn an_ended_login_that_a_process_keeps_is_not_the_desktop() {
        // Signed out and in again on X11, with VOCO in no login: logind still
        // lists the first one, as closing.
        for display in ["", ":0"] {
            let mut f = Fixture::new();
            f.display = Some(":0".into());
            let old = f.add("old", false);
            let new = f.add("new", true);
            for login in [&old, &new] {
                f.change(login, |s| {
                    s.kind = "x11".into();
                    s.display = display.into();
                });
            }
            // Two desktops could be VOCO's.
            assert_eq!(
                followed(&f, None),
                (Binding::Refused, perhaps(&[&old, &new]))
            );
            // With the first one ended, keys and lock are the second one's.
            f.change(&old, |s| s.closing = true);
            assert_eq!(
                followed(&f, None),
                (
                    Binding::Bound(login(&new)),
                    Watch::Ready(Followed::Own(login(&new)))
                )
            );
            // A VOCO that may take no keys there follows its lock alone: with
            // the ended one's ID left in its environment, which names no
            // desktop any more, or started over SSH.
            let only = if display.is_empty() {
                perhaps(&[&new])
            } else {
                window(&new)
            };
            let expected = (Binding::Refused, only);
            f.change(&old, |s| s.seat.clear());
            assert_eq!(followed(&f, Some("old")), expected);
            f.process = Ok(f.add_ssh());
            assert_eq!(followed(&f, None), expected);
        }
    }

    #[test]
    fn the_console_a_compositor_runs_in_is_followed_from_the_user_manager() {
        // Sway started from a text console, and VOCO by the user manager,
        // whose environment names no login: keys bind nothing, as before.
        let mut f = Fixture::new();
        let console = f.add("console", true);
        f.change(&console, |s| s.kind = "tty".into());
        let ssh = f.add_ssh();
        assert_eq!(
            followed(&f, None),
            (Binding::Unresolved, perhaps(&[&console]))
        );
        // With a second console either could be the one, unless Sway's own
        // process tells. One logind doesn't answer for is asked again.
        let other = f.add("other", true);
        f.change(&other, |s| s.kind = "tty".into());
        assert_eq!(
            followed(&f, None),
            (Binding::Unresolved, perhaps(&[&console, &other]))
        );
        f.server = Ok(console.clone());
        assert_eq!(followed(&f, None), (Binding::Unresolved, window(&console)));
        f.server = Err(LookupError::Missing);
        f.sessions
            .get_mut()
            .insert(other, Err(LookupError::Unavailable));
        assert_eq!(followed(&f, None).1, Watch::Later);
        // A graphical login is the one, whatever consoles there are and
        // whichever login VOCO runs in.
        let desktop = f.add("desktop", true);
        f.sessions.get_mut().remove("/session/other");
        let expected = (Binding::Refused, perhaps(&[&desktop]));
        assert_eq!(followed(&f, Some("old")), expected);
        f.process = Ok(ssh);
        assert_eq!(followed(&f, None), expected);
    }

    #[test]
    fn a_login_that_may_be_vocos_refuses_while_it_is_locked_and_says_why() {
        let state = Lockers::new();
        let stopped = RefCell::new(Vec::new());
        let stop = |locker| stopped.borrow_mut().push(locker);
        let (one, two) = (login("/session/1"), login("/session/2"));
        let candidates = Arc::new(Candidates::new(&[one.clone(), two.clone()]));
        let follow = Follow::Perhaps(candidates);
        let say = |login: &Origin, name: &str, value: bool| {
            let changes = session_changes(&changed(&[(name, value)])).unwrap();
            follow.note(&state, &login.path, &changes, &stop);
        };
        // Two logins on one seat: one of them is always away, and that alone
        // says nothing.
        say(&one, "Active", false);
        assert!(!state.any() && !state.unsure());
        // Whichever is locked could be VOCO's. The person at the other one is
        // told why the shortcut does nothing.
        say(&one, "LockedHint", true);
        say(&two, "IdleHint", true);
        assert_eq!(*stopped.borrow(), [Locker::Unsure]);
        assert_eq!(state.detail(), Some(UNSURE_DETAIL));
        // Nor does a microphone open there: with one locker in the set, the
        // lock of the desktop in front would stop nothing more.
        assert!(state.unsure());
        state.note(Locker::Xfce, true, &stop);
        assert!(state.unsure());
        assert_eq!(stopped.borrow().len(), 1);
        state.note(Locker::Xfce, false, &stop);
        // Nor does a dictation it stopped say that the screen locked.
        assert_eq!(stop_detail(Locker::Unsure.label()), Some(UNSURE_STOP));
        assert_eq!(stop_detail(Locker::Logind.label()), None);
        assert_eq!(stop_detail(LOCK_ASKED), None);
        // Both locked, and one unlocked: nothing is free yet.
        say(&two, "LockedHint", true);
        say(&one, "LockedHint", false);
        assert!(state.any());
        say(&two, "LockedHint", false);
        assert_eq!(state.detail(), None);
        assert!(!state.unsure());
        // A text console or another person's login in front: away from both.
        say(&two, "Active", false);
        assert_eq!(state.detail(), Some(UNSURE_DETAIL));
        // A lock that is surely this screen's needs no such reason.
        state.note(Locker::Process, true, &stop);
        assert_eq!(state.detail(), Some(LOCKED_DETAIL));
        state.note(Locker::Process, false, &stop);
        // The locked one signs out while VOCO runs on: it was the other's.
        say(&two, "Active", true);
        say(&one, "LockedHint", true);
        assert!(!follow.ended(&state, &one.path, &stop));
        assert_eq!(state.detail(), None);
        say(&one, "LockedHint", true);
        assert_eq!(state.detail(), None);
        // With the last one gone VOCO looks again, and nothing stays locked.
        say(&two, "LockedHint", true);
        assert!(follow.ended(&state, &two.path, &stop));
        forget_login(&state);
        assert_eq!(state.detail(), None);
        // The login VOCO is bound to stays its own when it ends.
        assert!(!Follow::Own.ended(&state, &one.path, &stop));
        assert!(Follow::Window.ended(&state, &one.path, &stop));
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
        // With no login to follow, nothing waits.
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

    #[test]
    fn a_snap_allowed_while_it_runs_follows_the_lock_within_a_second() {
        // The seconds waited of a 30 s delay, with the permission connected,
        // and a paste check or a recording asking logind, in second `at`.
        let waited = |at: u64| {
            let seconds = std::cell::Cell::new(0);
            wait_for_logind(
                Duration::from_secs(30),
                || seconds.get() >= at,
                |step| seconds.set(seconds.get() + step.as_secs()),
            );
            seconds.get()
        };
        assert_eq!(waited(5), 5);
        // Between the try that was refused and this wait.
        assert_eq!(waited(0), 1);
        // While logind refuses, the tries stay as far apart as elsewhere.
        assert_eq!(waited(u64::MAX), 30);
    }
}
