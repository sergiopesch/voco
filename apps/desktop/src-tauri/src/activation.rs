//! Launcher activation has its own owner-only socket; it can never toggle capture.
use std::ffi::OsStr;
use std::io::{ErrorKind, Read};
use std::os::unix::net::UnixStream;
use std::path::Path;
use std::sync::atomic::Ordering;
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant};
use tauri::Emitter;

/// What the renderer's next question about a launcher click is answered from.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Pending {
    Nothing,
    /// This start came with a startup ID or, on Wayland, an activation token,
    /// and no autostart ID: a click on Plasma's launcher if the process is in
    /// the launcher's unit when the renderer asks (`in_launcher_unit`).
    StartupId,
    /// A launcher click, at this start or from a second launch.
    Click,
}

static PENDING: Mutex<Pending> = Mutex::new(Pending::Nothing);

/// The second start whose request the window hasn't taken yet: it waits for
/// this connection to close.
static ASKING: Mutex<Option<UnixStream>> = Mutex::new(None);

/// The app, once it is there to show a window.
static APP: OnceLock<tauri::AppHandle> = OnceLock::new();

fn set_pending(pending: Pending) {
    *PENDING
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner()) = pending;
}

fn path() -> std::io::Result<std::path::PathBuf> {
    Ok(crate::trigger_socket::paths()?[0].with_file_name("voco-activate.sock"))
}

pub const UNANSWERED: &str = "VOCO is running but could not receive the launcher request. Quit VOCO from its menu, or sign out and back in, then open it again.";

/// How long the VOCO that holds the instance lock has to listen, since it may
/// have started a moment ago itself.
const LISTENS_WITHIN: Duration = Duration::from_secs(2);
/// How long it then has to take the request. A window that has loaded does so at once.
const ANSWERS_WITHIN: Duration = Duration::from_secs(5);

/// Takes the instance lock with `lock`, or asks the VOCO that holds it to present
/// itself: None once it has taken the request. A start the session itself made
/// asks for nothing, and only waits in case that VOCO is ending.
pub fn lock_or_ask<L>(
    lock: impl FnMut() -> Result<Option<L>, String>,
) -> Result<Option<L>, String> {
    lock_or_ask_at(path, ANSWERS_WITHIN, started_at_login, lock)
}

fn lock_or_ask_at<L>(
    path: impl Fn() -> std::io::Result<std::path::PathBuf>,
    answers_within: Duration,
    at_login: impl Fn() -> bool,
    mut lock: impl FnMut() -> Result<Option<L>, String>,
) -> Result<Option<L>, String> {
    let mut deadline = Instant::now() + LISTENS_WITHIN;
    loop {
        if let Some(lock) = lock()? {
            return Ok(Some(lock));
        }
        if at_login() {
            if Instant::now() >= deadline {
                return Ok(None);
            }
            std::thread::sleep(Duration::from_millis(25));
            continue;
        }
        let path = path().map_err(|error| error.to_string())?;
        let answer = crate::trigger_socket::connect_trigger(&path)
            .and_then(|stream| wait_until_taken(stream, answers_within));
        match answer.map_err(|error| error.kind()) {
            // Or it ended before its window could, and this start is the one. The
            // kernel frees the lock up to some milliseconds after the connection.
            Ok(()) => {
                std::thread::sleep(Duration::from_millis(100));
                return lock();
            }
            // It ended with the request still waiting, so this start is the one.
            Err(ErrorKind::ConnectionReset) => deadline = Instant::now() + LISTENS_WITHIN,
            Err(ErrorKind::NotFound | ErrorKind::ConnectionRefused)
                if Instant::now() < deadline => {}
            Err(ErrorKind::WouldBlock) => return Err("VOCO is already running but doesn't answer. Wait a moment, then open it again. If it still doesn't answer, sign out and back in.".to_string()),
            Err(_) => return Err(UNANSWERED.to_string()),
        }
        std::thread::sleep(Duration::from_millis(25));
    }
}

/// The kernel accepts a connection for a VOCO that is frozen, or that is ending
/// and still holds its sockets, and VOCO's listener does while its window hangs.
/// A running VOCO closes the connection when its window has taken the request,
/// an earlier one as soon as it has accepted it.
fn wait_until_taken(mut stream: UnixStream, answers_within: Duration) -> std::io::Result<()> {
    stream.set_nonblocking(false)?;
    stream.set_read_timeout(Some(answers_within))?;
    // VOCO never writes here: a read ends when the connection does.
    stream.read(&mut [0]).map(|_| ())
}

/// Takes the requests of second starts, from before VOCO's window is made: that
/// can take seconds on a cold or busy machine, and a start that found no socket
/// gave up and said VOCO could not start. One that comes before the window is
/// kept for it.
pub fn listen() -> Result<(), String> {
    let listener = crate::trigger_socket::bind(&path().map_err(|error| error.to_string())?)
        .map_err(|error| error.to_string())?;
    std::thread::spawn(move || {
        for stream in listener.incoming() {
            let Ok(stream) = stream else { break };
            if crate::trigger_socket::validate_peer(&stream).is_err() {
                continue;
            }
            let app = APP.get();
            if app.is_some_and(crate::tray::window_is_closed) {
                crate::say_window_closed();
                continue;
            }
            request(
                stream,
                crate::FRONTEND_HOTKEY_HANDLER_READY.load(Ordering::SeqCst),
            );
            crate::trace_hotkey_event("launcher_activation_requested", None);
            if let Some(app) = app {
                let _ = app.emit_to("main", "voco:activate", ());
            }
        }
    });
    Ok(())
}

/// From here a request reaches the window; one that came before waits for it.
pub fn start(app: &tauri::AppHandle) {
    let _ = APP.set(app.clone());
}

/// Leaves a second start's request for the window. One that is still loading
/// can take longer than that start waits, and asks once it is there.
fn request(stream: UnixStream, window_loaded: bool) {
    *ASKING
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner()) = window_loaded.then_some(stream);
    set_pending(Pending::Click);
}

/// A click on VOCO's own launcher opens VOCO even when it wasn't running, as a
/// second launch does. GIO names the desktop entry it launched and that process's
/// ID. A program started from a terminal inherits the terminal's entry and ID, and
/// a login autostart, from VOCO's own `voco-login.desktop` (`login_start.rs`) or
/// another, carries DESKTOP_AUTOSTART_ID, an autostart entry or neither, so those
/// leave VOCO in the tray. KDE Plasma's launchers name no entry: such a start is
/// told by its startup ID or activation token, noted here, and by the unit it
/// runs in, read only when the renderer asks (`take_launcher_activation`). Call
/// it before GTK starts, which removes DESKTOP_AUTOSTART_ID and
/// DESKTOP_STARTUP_ID.
pub fn note_launch() {
    let entry = std::env::var_os("GIO_LAUNCHED_DESKTOP_FILE");
    let pid = std::env::var_os("GIO_LAUNCHED_DESKTOP_FILE_PID");
    let autostart = std::env::var_os("DESKTOP_AUTOSTART_ID").is_some();
    let pending = at_start(
        opened_by_launcher(
            entry.as_deref(),
            pid.as_deref(),
            autostart,
            std::process::id(),
            crate::confinement::is_snap(),
        ),
        std::env::var_os("DESKTOP_STARTUP_ID").is_some()
            || std::env::var_os(ACTIVATION_TOKEN).is_some(),
        autostart,
    );
    // GTK 3 neither reads it nor removes it, as it does the startup ID. What
    // VOCO starts must not inherit it: a VOCO started after an update runs in
    // the launcher's unit too. No other thread runs yet.
    std::env::remove_var(ACTIVATION_TOKEN);
    set_pending(pending);
    if pending == Pending::Click {
        crate::trace_hotkey_event("launcher_activation_requested", Some("launch"));
    }
}

/// The session managers that start each startup entry themselves, by the names
/// the kernel gives their processes, at most 15 bytes. Xfce's gives a program
/// it starts no other sign, and MATE's only an ID that programs pass on.
const SESSION_MANAGERS: [&str; 4] = [
    "gnome-session-b",
    "cinnamon-sessio",
    "mate-session",
    "xfce4-session",
];

/// Whether the session started this very process at login. Where a person keeps
/// a startup entry of their own beside VOCO's, each login starts VOCO twice, and
/// the second start opened the popover as a click does. A program that itself
/// started at login, such as a terminal or a launcher, passes on its entry, IDs
/// and unit to a `voco` that a person starts from it, so only a sign that names
/// this process counts, and never DESKTOP_AUTOSTART_ID.
pub fn started_at_login() -> bool {
    let read = |path: &str| std::fs::read_to_string(path).unwrap_or_default();
    // A strict snap may not read another program's process.
    let parent = if crate::confinement::is_snap() {
        String::new()
    } else {
        read(&format!(
            "/proc/{}/comm",
            std::os::unix::process::parent_id()
        ))
    };
    at_login(
        std::env::var_os("GIO_LAUNCHED_DESKTOP_FILE").as_deref(),
        std::env::var_os("GIO_LAUNCHED_DESKTOP_FILE_PID").as_deref(),
        std::env::var_os("SYSTEMD_EXEC_PID").as_deref(),
        std::process::id(),
        &parent,
        &read("/proc/self/cgroup"),
    )
}

/// The entry GIO started this process for is in an autostart folder, systemd
/// started it as the program of an autostart unit, as KDE Plasma and newer
/// GNOME sessions have it do, or a session manager is its parent.
fn at_login(
    entry: Option<&OsStr>,
    entry_pid: Option<&OsStr>,
    unit_pid: Option<&OsStr>,
    own_pid: u32,
    parent: &str,
    cgroup: &str,
) -> bool {
    (names(entry_pid, own_pid) && entry.is_some_and(|entry| in_autostart(Path::new(entry))))
        || (names(unit_pid, own_pid)
            && cgroup
                .lines()
                .any(|line| line.ends_with("@autostart.service")))
        || SESSION_MANAGERS.contains(&parent.trim_end())
}

fn names(pid: Option<&OsStr>, own_pid: u32) -> bool {
    pid.and_then(OsStr::to_str)
        .and_then(|pid| pid.parse::<u32>().ok())
        == Some(own_pid)
}

fn in_autostart(entry: &Path) -> bool {
    entry
        .components()
        .any(|part| part.as_os_str() == "autostart")
}

/// The startup ID's counterpart on Wayland, where KIO sets no startup ID.
const ACTIVATION_TOKEN: &str = "XDG_ACTIVATION_TOKEN";

fn at_start(gio_launcher: bool, startup_id: bool, autostart: bool) -> Pending {
    if gio_launcher {
        Pending::Click
    } else if startup_id && !autostart {
        Pending::StartupId
    } else {
        Pending::Nothing
    }
}

fn opened_by_launcher(
    entry: Option<&OsStr>,
    pid: Option<&OsStr>,
    autostart: bool,
    own_pid: u32,
    confined: bool,
) -> bool {
    let Some(entry) = entry.map(Path::new) else {
        return false;
    };
    !autostart
        && names(pid, own_pid)
        && entry
            .file_name()
            .is_some_and(|name| launcher_entry(name, confined))
        && !in_autostart(entry)
}

/// KDE Plasma's launchers start a program through KIO, not GIO, so nothing in
/// its environment names a desktop entry. KIO gives it a startup ID on X11 and
/// an activation token on Wayland, and has systemd run it, alone, in a unit
/// named after the entry. From KIO 6, with systemd 250 or later, that is the
/// service `app-VOCO@<32 hex digits>.service`. Plasma 5 and KIO with an older
/// systemd start it themselves and then have it moved into the scope
/// `app-VOCO-<32 hex digits>.scope`. GTK removes the startup ID as it starts and
/// `note_launch` the token, so a VOCO that this one starts, as after an update,
/// has neither. A start from a terminal runs in the terminal's unit, and a login
/// start in one named after its autostart entry: both stay in the tray.
///
/// The move comes after the start: a program Plasma 5's menu started was still
/// in `plasma-plasmashell.service` for its first 18 to 36 ms. VOCO reads its
/// start within about 50 ms, and with the unit read there too, a launcher
/// click now and then started VOCO in the tray. So the unit is read when the
/// renderer asks, most of a second later.
fn in_launcher_unit(cgroup: &str) -> bool {
    cgroup.lines().any(launcher_unit)
}

/// Whether a line of `/proc/self/cgroup` ends in a unit KIO names after VOCO's
/// desktop entry.
fn launcher_unit(line: &str) -> bool {
    let unit = line.rsplit('/').next().unwrap_or_default();
    [("app-VOCO@", ".service"), ("app-VOCO-", ".scope")]
        .iter()
        .filter_map(|(before, after)| unit.strip_prefix(before)?.strip_suffix(after))
        .any(|id| id.len() == 32 && id.bytes().all(|byte| byte.is_ascii_hexdigit()))
}

/// The package's desktop entry, or snapd's copy of the snap's, which it names
/// after the snap and its app.
fn launcher_entry(name: &OsStr, confined: bool) -> bool {
    name == "VOCO.desktop" || (confined && name == "voco_voco.desktop")
}

#[tauri::command]
pub fn take_launcher_activation() -> bool {
    let pending = std::mem::replace(
        &mut *PENDING
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner()),
        Pending::Nothing,
    );
    let click = answer(pending, || {
        std::fs::read_to_string("/proc/self/cgroup").ok()
    });
    if click && pending == Pending::StartupId {
        crate::trace_hotkey_event("launcher_activation_requested", Some("launch"));
    }
    if click {
        ASKING
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .take();
    }
    click
}

/// `cgroup` is read only for a start that came with a startup ID, and only now.
fn answer(pending: Pending, cgroup: impl FnOnce() -> Option<String>) -> bool {
    match pending {
        Pending::Nothing => false,
        Pending::Click => true,
        Pending::StartupId => cgroup().is_some_and(|cgroup| in_launcher_unit(&cgroup)),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn opened(entry: Option<&str>, pid: Option<&str>, autostart: bool) -> bool {
        opened_by_launcher(
            entry.map(OsStr::new),
            pid.map(OsStr::new),
            autostart,
            4242,
            false,
        )
    }

    #[test]
    fn the_snap_s_launcher_is_snapd_s_copy_of_its_entry() {
        let snapd = Some(OsStr::new(
            "/var/lib/snapd/desktop/applications/voco_voco.desktop",
        ));
        let pid = Some(OsStr::new("4242"));
        assert!(opened_by_launcher(snapd, pid, false, 4242, true));
        assert!(!opened_by_launcher(snapd, pid, false, 4242, false));
        assert!(!opened_by_launcher(snapd, pid, true, 4242, true));
    }

    #[test]
    fn vocos_login_start_stays_in_the_tray() {
        let entry = crate::login_start::ENTRY_NAME;
        let pid = Some(OsStr::new("4242"));
        // Even if GIO named the entry and this process, its name isn't the
        // launcher's, and it lives in an autostart folder: the packages' and
        // the snap's, which snapd reads through the current revision.
        for (folder, confined) in [
            ("/home/u/.config/autostart", false),
            ("/home/u/snap/voco/current/.config/autostart", true),
            ("/home/u/snap/voco/3/.config/autostart", true),
        ] {
            let path = format!("{folder}/{entry}");
            for autostart in [false, true] {
                assert!(!opened_by_launcher(
                    Some(OsStr::new(&path)),
                    pid,
                    autostart,
                    4242,
                    confined
                ));
            }
            assert!(!launcher_entry(OsStr::new(entry), confined));
        }
    }

    #[test]
    fn only_a_sign_of_this_very_process_is_a_login_start() {
        let own = Some(OsStr::new("4242"));
        let other = Some(OsStr::new("1000"));
        let slice = "0::/user.slice/user-1000.slice/user@1000.service/app.slice";
        let unit = format!("{slice}/app-voco\\x2dlogin@autostart.service\n");
        let entry = Some(OsStr::new("/home/u/.config/autostart/mine.desktop"));
        // systemd starts the entries, VOCO's and any other, whatever its name.
        assert!(at_login(None, None, own, 4242, "systemd\n", &unit));
        let mine = format!("{slice}/app-mine@autostart.service\n");
        assert!(at_login(None, None, own, 4242, "systemd\n", &mine));
        // A terminal that started that way passes on its unit and its number.
        assert!(!at_login(None, None, other, 4242, "bash\n", &unit));
        assert!(!at_login(None, None, None, 4242, "bash\n", &unit));
        // Plasma can start a click as a service too, and a person's own
        // service or scope is no autostart unit.
        for clicked in [
            "app-VOCO@0123456789abcdef0123456789abcdef.service",
            "app-VOCO-0123456789abcdef0123456789abcdef.scope",
            "voco.service",
        ] {
            let cgroup = format!("{slice}/{clicked}\n");
            assert!(!at_login(None, None, own, 4242, "systemd\n", &cgroup));
        }
        // GIO names the entry and the process, in GNOME's and Cinnamon's
        // sessions and in the snap, which sees no parent.
        assert!(at_login(entry, own, None, 4242, "", ""));
        assert!(!at_login(entry, other, None, 4242, "", ""));
        let launcher = Some(OsStr::new("/usr/share/applications/VOCO.desktop"));
        assert!(!at_login(launcher, own, None, 4242, "gnome-shell\n", ""));
        for manager in SESSION_MANAGERS {
            // The kernel cuts a longer name, so one could never match.
            assert!(manager.len() < 16, "{manager} is no process name");
            assert!(at_login(
                None,
                None,
                None,
                4242,
                &format!("{manager}\n"),
                ""
            ));
        }
        for parent in ["xfce4-panel\n", "mate-panel\n", "sway\n", "bash\n", ""] {
            assert!(!at_login(None, None, None, 4242, parent, ""), "{parent}");
        }
    }

    #[test]
    fn kde_s_launcher_opens_it_at_start() {
        let slice = "0::/user.slice/user-1000.slice/user@1000.service";
        // A startup ID alone decides nothing: the unit does, when the renderer
        // asks.
        assert_eq!(at_start(false, true, false), Pending::StartupId);
        for unit in [
            // Plasma 6, and Plasma 5.
            "app-VOCO@9c892522d38844f99b82a268634a925a.service",
            "app-VOCO-0123456789abcdef0123456789abcdef.scope",
        ] {
            let cgroup = format!("{slice}/app.slice/{unit}\n");
            assert!(answer(Pending::StartupId, || Some(cgroup)), "{unit}");
        }
        // Plasma 5 moves VOCO into the scope only after it started it: read at
        // the start, VOCO is still in the launcher's own unit.
        let launcher = format!("{slice}/session.slice/plasma-plasmashell.service\n");
        assert!(!answer(Pending::StartupId, || Some(launcher.clone())));
        assert!(!answer(Pending::StartupId, || None));
        // A VOCO that VOCO started inherits the unit, without the startup ID,
        // and a login start has an autostart ID: neither reads the unit.
        assert_eq!(at_start(false, false, false), Pending::Nothing);
        assert_eq!(at_start(false, true, true), Pending::Nothing);
        assert!(!answer(Pending::Nothing, || panic!("read the unit")));
        // GIO's launcher needs no unit.
        assert_eq!(at_start(true, true, false), Pending::Click);
        assert_eq!(at_start(true, false, false), Pending::Click);
        assert!(answer(Pending::Click, || panic!("read the unit")));
        for other in [
            // A terminal's unit, VOCO's login start, an entry of VOCO's own
            // name in an autostart folder, another entry's unit and names
            // that only resemble KIO's.
            "app-org.kde.konsole-0123456789abcdef0123456789abcdef.scope",
            "app-org.kde.konsole@0123456789abcdef0123456789abcdef.service",
            "app-voco\\x2dlogin@autostart.service",
            "app-VOCO@autostart.service",
            "app-voco\\x2dlogin-0123456789abcdef0123456789abcdef.scope",
            "app-VOCO-0123456789abcdef0123456789abcde.scope",
            "app-VOCO-0123456789abcdef0123456789abcdeg.scope",
            "app-VOCO-0123456789abcdef0123456789abcdef.service",
            "app-VOCO@0123456789abcdef0123456789abcdef.scope",
            "app-VOCO@0123456789abcdef0123456789abcde.service",
            "app-gnome-VOCO-4242.scope",
            "session-2.scope",
        ] {
            let cgroup = format!("{slice}/app.slice/{other}\n");
            assert!(!in_launcher_unit(&cgroup), "{other}");
        }
    }

    /// KIO's launch on X11 and on Wayland, and VOCO's login start with each.
    #[test]
    fn kde_s_launch_is_noted_from_the_environment_and_handed_on_to_nobody() {
        const LAUNCHED: [&str; 5] = [
            "GIO_LAUNCHED_DESKTOP_FILE",
            "GIO_LAUNCHED_DESKTOP_FILE_PID",
            "DESKTOP_AUTOSTART_ID",
            "DESKTOP_STARTUP_ID",
            "XDG_ACTIVATION_TOKEN",
        ];
        // The environment is the whole process's, so each runs in one of its own.
        if let Ok(expected) = std::env::var("VOCO_LAUNCH_FIXTURE") {
            note_launch();
            assert_eq!(format!("{:?}", *PENDING.lock().unwrap()), expected);
            // GTK removes the startup ID itself.
            assert_eq!(std::env::var_os("XDG_ACTIVATION_TOKEN"), None);
            return;
        }
        for (set, expected) in [
            (["DESKTOP_STARTUP_ID"].as_slice(), "StartupId"),
            (&["XDG_ACTIVATION_TOKEN"], "StartupId"),
            (&["DESKTOP_AUTOSTART_ID", "XDG_ACTIVATION_TOKEN"], "Nothing"),
            (&[], "Nothing"),
        ] {
            let mut launch = std::process::Command::new(std::env::current_exe().unwrap());
            launch.args([
                "--exact",
                "activation::tests::kde_s_launch_is_noted_from_the_environment_and_handed_on_to_nobody",
            ]);
            for name in LAUNCHED {
                launch.env_remove(name);
            }
            launch.envs(set.iter().map(|name| (name, "from-the-launcher")));
            let launched = launch
                .env("VOCO_LAUNCH_FIXTURE", expected)
                .output()
                .unwrap();
            let output = String::from_utf8_lossy(&launched.stdout);
            // libtest also exits 0 when its filter matches nothing.
            let ran = launched.status.success() && output.contains("1 passed");
            assert!(ran, "{set:?}: {output}");
        }
    }

    #[test]
    fn only_voco_s_own_launcher_opens_it_at_start() {
        assert!(opened(
            Some("/usr/share/applications/VOCO.desktop"),
            Some("4242"),
            false
        ));
        assert!(opened(
            Some("/home/u/.local/share/applications/VOCO.desktop"),
            Some("4242"),
            false
        ));
        // A program started from a terminal inherits the terminal's entry and ID.
        assert!(!opened(
            Some("/usr/share/applications/org.gnome.Ptyxis.desktop"),
            Some("1000"),
            false
        ));
        assert!(!opened(
            Some("/usr/share/applications/VOCO.desktop"),
            Some("1000"),
            false
        ));
        // A login autostart keeps VOCO in the tray.
        assert!(!opened(
            Some("/home/u/.config/autostart/VOCO.desktop"),
            Some("4242"),
            false
        ));
        assert!(!opened(
            Some("/usr/share/applications/VOCO.desktop"),
            Some("4242"),
            true
        ));
        assert!(!opened(None, None, false));
        assert!(!opened(
            Some("/usr/share/applications/VOCO.desktop"),
            Some("pid"),
            false
        ));
    }

    /// The running VOCO's side of the launcher socket, and what a second start
    /// makes of it. `lock` says whether that start gets the instance lock.
    fn second_start(
        label: &str,
        running: impl FnOnce(std::os::unix::net::UnixListener) + Send + 'static,
        mut lock: impl FnMut() -> bool,
    ) -> Result<Option<()>, String> {
        use std::os::unix::fs::{DirBuilderExt, PermissionsExt};
        let directory =
            std::env::temp_dir().join(format!("voco-activate-{label}-{}", std::process::id()));
        std::fs::DirBuilder::new()
            .mode(0o700)
            .create(&directory)
            .unwrap();
        let path = directory.join("voco-activate.sock");
        let listener = std::os::unix::net::UnixListener::bind(&path).unwrap();
        std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o600)).unwrap();
        let running = std::thread::spawn(move || running(listener));
        let outcome = lock_or_ask_at(
            || Ok(path.clone()),
            Duration::from_millis(300),
            || false,
            move || Ok(lock().then_some(())),
        );
        running.join().unwrap();
        std::fs::remove_dir_all(directory).unwrap();
        outcome
    }

    #[test]
    fn a_second_start_ends_once_the_running_voco_has_taken_its_request() {
        let outcome = second_start(
            "runs",
            |listener| drop(listener.accept().unwrap()),
            || false,
        );
        assert_eq!(outcome, Ok(None));
    }

    #[test]
    fn a_second_start_says_so_when_the_running_voco_is_frozen() {
        // The kernel accepts for it, and nobody takes the connection until the
        // second start has ended.
        let (ended, frozen) = std::sync::mpsc::channel::<()>();
        let outcome = second_start(
            "frozen",
            move |listener| {
                let _ = frozen.recv();
                drop(listener);
            },
            move || {
                let _ = &ended;
                false
            },
        );
        assert!(outcome.unwrap_err().contains("doesn't answer"));
    }

    #[test]
    fn a_second_start_ends_once_the_window_has_taken_its_request() {
        // A window that is still loading takes it later, however long that is.
        let loading = second_start(
            "loading",
            |listener| request(listener.accept().unwrap().0, false),
            || false,
        );
        assert_eq!(loading, Ok(None));
        assert!(take_launcher_activation());

        let loaded = second_start(
            "loaded",
            |listener| {
                request(listener.accept().unwrap().0, true);
                assert!(take_launcher_activation());
            },
            || false,
        );
        assert_eq!(loaded, Ok(None));

        // It has loaded, and hangs until the second start has ended.
        let (ended, hangs) = std::sync::mpsc::channel::<()>();
        let hung = second_start(
            "hung",
            move |listener| {
                request(listener.accept().unwrap().0, true);
                let _ = hangs.recv();
                assert!(take_launcher_activation());
            },
            move || {
                let _ = &ended;
                false
            },
        );
        assert!(hung.unwrap_err().contains("doesn't answer"));

        // It ends instead, as when the person ends a VOCO whose window hangs.
        let mut asked = 0;
        let ended = second_start(
            "ended",
            |listener| {
                request(listener.accept().unwrap().0, true);
                ASKING.lock().unwrap().take();
            },
            || {
                asked += 1;
                asked > 1
            },
        );
        assert_eq!(ended, Ok(Some(())));
    }

    #[test]
    fn a_second_start_at_login_asks_for_nothing_and_takes_over_from_a_voco_that_ends() {
        let nowhere = || Err(std::io::Error::other("asked"));
        let start = |mut lock: Box<dyn FnMut() -> bool>| {
            lock_or_ask_at(
                nowhere,
                ANSWERS_WITHIN,
                || true,
                move || Ok(lock().then_some(())),
            )
        };
        assert_eq!(start(Box::new(|| false)), Ok(None));
        let mut asked = 0;
        let ends = move || {
            asked += 1;
            asked > 3
        };
        assert_eq!(start(Box::new(ends)), Ok(Some(())));
    }

    #[test]
    fn a_second_start_starts_when_the_running_voco_ends_with_its_request() {
        let mut asked = 0;
        let outcome = second_start(
            "ends",
            |listener| {
                std::thread::sleep(Duration::from_millis(100));
                drop(listener);
            },
            || {
                asked += 1;
                asked > 1
            },
        );
        assert_eq!(outcome, Ok(Some(())));
        assert_eq!(asked, 2);
    }
}
