//! Launcher activation has its own owner-only socket; it can never toggle capture.
use std::ffi::OsStr;
use std::os::unix::net::UnixListener;
use std::path::Path;
use std::sync::Mutex;
use std::time::{Duration, Instant};
use tauri::Emitter;

/// What the renderer's next question about a launcher click is answered from.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Pending {
    Nothing,
    /// This start came with a startup ID and no autostart ID: a click on
    /// Plasma's launcher if the process is in the launcher's scope when the
    /// renderer asks (`in_launcher_scope`).
    StartupId,
    /// A launcher click, at this start or from a second launch.
    Click,
}

static PENDING: Mutex<Pending> = Mutex::new(Pending::Nothing);

fn set_pending(pending: Pending) {
    *PENDING
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner()) = pending;
}

fn path() -> std::io::Result<std::path::PathBuf> {
    Ok(crate::trigger_socket::paths()?[0].with_file_name("voco-activate.sock"))
}

pub fn request() -> Result<(), String> {
    let path = path().map_err(|error| error.to_string())?;
    let deadline = Instant::now() + Duration::from_secs(2);
    loop {
        match crate::trigger_socket::connect_trigger(&path) {
            Ok(()) => return Ok(()),
            Err(error) if Instant::now() < deadline && matches!(error.kind(),
                std::io::ErrorKind::NotFound | std::io::ErrorKind::ConnectionRefused) => {
                std::thread::sleep(Duration::from_millis(25));
            }
            Err(_) => return Err("VOCO is running but could not receive the launcher request. Use its tray or panel menu, or quit and reopen VOCO after upgrading.".to_string()),
        }
    }
}

/// Opens the socket a second launch asks on, before VOCO's window is made. That
/// can take seconds on a cold or busy machine, and a launch that found no socket
/// gave up and said VOCO could not start. One that comes before `start` waits in
/// the socket's queue.
pub fn bind() -> Result<UnixListener, String> {
    let path = path().map_err(|error| error.to_string())?;
    crate::trigger_socket::bind(&path).map_err(|error| error.to_string())
}

/// Takes the launches the socket has and those to come.
pub fn start(listener: UnixListener, app: &tauri::AppHandle) {
    let app = app.clone();
    std::thread::spawn(move || {
        for stream in listener.incoming() {
            let Ok(stream) = stream else { break };
            if crate::trigger_socket::validate_peer(&stream).is_err() {
                continue;
            }
            set_pending(Pending::Click);
            crate::trace_hotkey_event("launcher_activation_requested", None);
            let _ = app.emit_to("main", "voco:activate", ());
        }
    });
}

/// A click on VOCO's own launcher opens VOCO even when it wasn't running, as a
/// second launch does. GIO names the desktop entry it launched and that process's
/// ID. A program started from a terminal inherits the terminal's entry and ID, and
/// a login autostart, from VOCO's own `voco-login.desktop` (`login_start.rs`) or
/// another, carries DESKTOP_AUTOSTART_ID, an autostart entry or neither, so those
/// leave VOCO in the tray. KDE Plasma's launchers name no entry: such a start is
/// told by its startup ID, noted here, and by the scope it runs in, read only
/// when the renderer asks (`take_launcher_activation`). Call it before GTK
/// starts, which removes DESKTOP_AUTOSTART_ID and DESKTOP_STARTUP_ID.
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
        std::env::var_os("DESKTOP_STARTUP_ID").is_some(),
        autostart,
    );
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
/// its environment names a desktop entry. KIO gives it a startup ID and, once
/// it runs, asks systemd to move it, alone, into a scope named after the
/// entry, `app-VOCO-<32 hex digits>.scope`. GTK removes the startup ID as it
/// starts, so a VOCO that this one starts, as after an update, has none. A
/// start from a terminal runs in the terminal's scope, and a login start in a
/// unit named after its autostart entry: both stay in the tray.
///
/// The move comes after the start: a program Plasma's menu started was still
/// in `plasma-plasmashell.service` for its first 18 to 36 ms. VOCO reads its
/// start within about 50 ms, and with the scope read there too, a launcher
/// click now and then started VOCO in the tray. So the scope is read when the
/// renderer asks, most of a second later.
fn in_launcher_scope(cgroup: &str) -> bool {
    cgroup.lines().any(launcher_scope)
}

/// Whether a line of `/proc/self/cgroup` ends in the scope KIO names after
/// VOCO's desktop entry.
fn launcher_scope(line: &str) -> bool {
    line.rsplit('/')
        .next()
        .and_then(|unit| unit.strip_prefix("app-VOCO-"))
        .and_then(|unit| unit.strip_suffix(".scope"))
        .is_some_and(|id| id.len() == 32 && id.bytes().all(|byte| byte.is_ascii_hexdigit()))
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
    click
}

/// `cgroup` is read only for a start that came with a startup ID, and only now.
fn answer(pending: Pending, cgroup: impl FnOnce() -> Option<String>) -> bool {
    match pending {
        Pending::Nothing => false,
        Pending::Click => true,
        Pending::StartupId => cgroup().is_some_and(|cgroup| in_launcher_scope(&cgroup)),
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
        let scope = format!("{slice}/app.slice/app-VOCO-0123456789abcdef0123456789abcdef.scope\n");
        // A startup ID alone decides nothing: the scope does, when the
        // renderer asks.
        assert_eq!(at_start(false, true, false), Pending::StartupId);
        assert!(answer(Pending::StartupId, || Some(scope.clone())));
        // Plasma moves VOCO into the scope only after it started it: read at
        // the start, VOCO is still in the launcher's own unit.
        let launcher = format!("{slice}/session.slice/plasma-plasmashell.service\n");
        assert!(!answer(Pending::StartupId, || Some(launcher.clone())));
        assert!(!answer(Pending::StartupId, || None));
        // A VOCO that VOCO started inherits the scope, without the startup
        // ID, and a login start has an autostart ID: neither reads the scope.
        assert_eq!(at_start(false, false, false), Pending::Nothing);
        assert_eq!(at_start(false, true, true), Pending::Nothing);
        assert!(!answer(Pending::Nothing, || panic!("read the scope")));
        // GIO's launcher needs no scope.
        assert_eq!(at_start(true, true, false), Pending::Click);
        assert_eq!(at_start(true, false, false), Pending::Click);
        assert!(answer(Pending::Click, || panic!("read the scope")));
        for other in [
            // A terminal's scope, VOCO's login start, another entry's scope
            // and names that only resemble KIO's.
            "app-org.kde.konsole-0123456789abcdef0123456789abcdef.scope",
            "app-voco\\x2dlogin@autostart.service",
            "app-voco\\x2dlogin-0123456789abcdef0123456789abcdef.scope",
            "app-VOCO-0123456789abcdef0123456789abcde.scope",
            "app-VOCO-0123456789abcdef0123456789abcdeg.scope",
            "app-VOCO-0123456789abcdef0123456789abcdef.service",
            "app-gnome-VOCO-4242.scope",
            "session-2.scope",
        ] {
            let cgroup = format!("{slice}/app.slice/{other}\n");
            assert!(!in_launcher_scope(&cgroup), "{other}");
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
}
