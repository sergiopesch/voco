//! A higher priority for the threads that recognize speech, so they get a
//! processor as soon as they need one. Beside a program that keeps every
//! processor busy, such as a build, a video export or a computer that has just
//! started, they otherwise wait their turn, and wait for one another meanwhile
//! (worker_threads.rs), and recognition falls behind the speech.
//!
//! No program may take a higher priority by itself. RealtimeKit, the system
//! service that gives PipeWire and browsers theirs, grants one to a thread of
//! the same user. The strict snap can't reach it and asks the desktop portal,
//! which passes the request on. xdg-desktop-portal does so for a snap from
//! 1.20 on; an earlier one, as on Ubuntu 24.04, refuses. Where nobody grants a
//! priority, the worker keeps the usual one.
//!
//! A priority counts only among the programs of one control group. Where each
//! app of the session has a processor share of its own, as on Fedora but
//! not on Debian or Ubuntu, every app gets the same however urgent its work is:
//! beside four busy ones VOCO got a fifth of the processors. There the user's
//! systemd moves the worker into a unit of its own with a larger share.

use std::path::Path;

use glib::variant::ToVariant;
use webkit2gtk::gio;

/// Who grants a thread a higher priority: a bus, a name on it, an object and
/// an interface. Both have the same method.
type Grantor = (gio::BusType, &'static str, &'static str, &'static str);
const REALTIMEKIT: Grantor = (
    gio::BusType::System,
    "org.freedesktop.RealtimeKit1",
    "/org/freedesktop/RealtimeKit1",
    "org.freedesktop.RealtimeKit1",
);
const PORTAL: Grantor = (
    gio::BusType::Session,
    "org.freedesktop.portal.Desktop",
    "/org/freedesktop/portal/desktop",
    "org.freedesktop.portal.Realtime",
);
/// The nice level PipeWire asks for its own threads. RealtimeKit grants no
/// lower one than -15.
const NICE: i32 = -11;
/// Nothing waits for the answers, and a request given up on leaves the threads
/// after it without the priority for as long as the worker lives.
const ANSWER_MS: i32 = 30_000;

/// The worker's share where apps have shares, 100 each: about what NICE is
/// worth beside a program at the usual level.
const SHARE: u64 = 1_000;
/// systemd's slice for the apps of a user's session.
const APPS: &str = "app.slice";

/// Asks for the threads of the worker `process`, which has loaded its model
/// and recognized its warm-up. Returns at once: nothing waits for the answer.
pub(crate) fn raise(process: u32) {
    let confined = crate::confinement::is_snap();
    std::thread::spawn(move || {
        // The strict snap can start no unit.
        let shares = |cgroup: String| apps_have_shares(Path::new("/sys/fs/cgroup"), &cgroup);
        if !confined && std::fs::read_to_string(format!("/proc/{process}/cgroup")).is_ok_and(shares)
        {
            match take_share(process) {
                Ok(()) => log::info!("Speech worker: a processor share of its own"),
                Err(error) => log::warn!("Speech worker keeps VOCO's processor share: {error}"),
            }
        }
        let threads = working_threads(Path::new("/proc"), process);
        if threads.is_empty() {
            return;
        }
        match ask(grantor(confined), process, &threads) {
            Ok(()) => log::info!("Speech worker: {} threads with priority", threads.len()),
            Err(error) => log::warn!("Speech worker keeps the usual priority: {error}"),
        }
    });
}

/// Whether the apps of the user's session, the worker's among them, each have
/// a processor share. Where they have none, a unit with one would give every
/// app one, and the nice level would count for nothing.
fn apps_have_shares(root: &Path, cgroup: &str) -> bool {
    let Some(path) = cgroup.lines().find_map(|line| line.strip_prefix("0::/")) else {
        return false;
    };
    let Some((manager, app)) = path.split_once(&format!(".service/{APPS}/")) else {
        return false;
    };
    let app = app.split('/').next().unwrap_or_default();
    manager.contains("/user@")
        && root
            .join(format!("{manager}.service/{APPS}/{app}/cpu.weight"))
            .exists()
}

/// Asks the user's systemd for the worker's own unit. It ends with the worker.
fn take_share(process: u32) -> Result<(), String> {
    let bus = gio::bus_get_sync(gio::BusType::Session, gio::Cancellable::NONE)
        .map_err(|error| error.to_string())?;
    bus.call_sync(
        Some("org.freedesktop.systemd1"),
        "/org/freedesktop/systemd1",
        "org.freedesktop.systemd1.Manager",
        "StartTransientUnit",
        Some(&own_unit(process)),
        None,
        gio::DBusCallFlags::NONE,
        ANSWER_MS,
        gio::Cancellable::NONE,
    )
    .map(drop)
    .map_err(|error| error.to_string())
}

fn own_unit(process: u32) -> glib::Variant {
    let properties = vec![
        ("Description", "VOCO speech recognition".to_variant()),
        ("Slice", APPS.to_variant()),
        ("PIDs", vec![process].to_variant()),
        ("CPUWeight", SHARE.to_variant()),
        ("CollectMode", "inactive-or-failed".to_variant()),
    ];
    let others: Vec<(String, Vec<(String, glib::Variant)>)> = Vec::new();
    let name = format!("voco-speech-{process}.scope");
    (name, "fail", properties, others).to_variant()
}

fn grantor(confined: bool) -> Grantor {
    if confined {
        PORTAL
    } else {
        REALTIMEKIT
    }
}

fn ask(grantor: Grantor, process: u32, threads: &[u32]) -> Result<(), String> {
    let (bus, name, object, interface) = grantor;
    let bus = match bus {
        gio::BusType::System => crate::desktop_session::system_bus().ok_or("no system bus")?,
        _ => gio::bus_get_sync(bus, gio::Cancellable::NONE).map_err(|error| error.to_string())?,
    };
    for thread in threads {
        bus.call_sync(
            Some(name),
            object,
            interface,
            "MakeThreadHighPriorityWithPID",
            Some(&(u64::from(process), u64::from(*thread), NICE).to_variant()),
            None,
            gio::DBusCallFlags::NONE,
            ANSWER_MS,
            gio::Cancellable::NONE,
        )
        .map_err(|error| error.to_string())?;
    }
    Ok(())
}

/// The snap's request, for this process, and the portal's answer.
#[cfg(test)]
pub(crate) fn ask_as_the_snap() -> Result<(), String> {
    let process = std::process::id();
    ask(grantor(true), process, &[process])
}

/// The threads of `process` that have used a processor. The worker's others
/// only wait, and RealtimeKit counts each request against what it grants a
/// user in 20 seconds, sound included.
fn working_threads(proc: &Path, process: u32) -> Vec<u32> {
    let tasks = proc.join(process.to_string()).join("task");
    let Ok(entries) = std::fs::read_dir(tasks) else {
        return Vec::new();
    };
    let mut threads: Vec<u32> = entries
        .flatten()
        .filter(|entry| {
            std::fs::read_to_string(entry.path().join("stat"))
                .is_ok_and(|stat| processor_ticks(&stat) > Some(0))
        })
        .filter_map(|entry| entry.file_name().to_str()?.parse().ok())
        .collect();
    threads.sort_unstable();
    threads
}

/// The time a thread has run, user and system, from its stat line. Its name,
/// in parentheses, can hold spaces and parentheses itself.
fn processor_ticks(stat: &str) -> Option<u64> {
    let (_, fields) = stat.rsplit_once(')')?;
    let mut times = fields.split_whitespace().skip(11);
    let user: u64 = times.next()?.parse().ok()?;
    let system: u64 = times.next()?.parse().ok()?;
    user.checked_add(system)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn stat(name: &str, user: &str, system: &str) -> String {
        format!("71 ({name}) S 1 71 71 0 -1 4194304 9 0 0 0 {user} {system} 0 0 20 0 6 0 100\n")
    }

    #[test]
    fn a_threads_time_is_read_past_any_name() {
        for name in ["python3", "a b", "x) R 1 (y", ""] {
            assert_eq!(processor_ticks(&stat(name, "12", "3")), Some(15), "{name}");
        }
        for broken in ["", "71 (python3", "71 (python3) S 1", &stat("p", "x", "3")] {
            assert_eq!(processor_ticks(broken), None, "{broken:?}");
        }
    }

    #[test]
    fn only_threads_that_have_worked_are_asked_for() {
        let proc = std::env::temp_dir().join(format!("voco-worker-tasks-{}", std::process::id()));
        for (thread, user, system) in [(71, "240", "7"), (345, "109", "0"), (357, "0", "0")] {
            let task = proc.join(format!("71/task/{thread}"));
            std::fs::create_dir_all(&task).unwrap();
            std::fs::write(task.join("stat"), stat("python3", user, system)).unwrap();
        }
        // One that ended between the listing and the read.
        std::fs::create_dir_all(proc.join("71/task/360")).unwrap();
        let threads = working_threads(&proc, 71);
        let gone = working_threads(&proc, 72);
        std::fs::remove_dir_all(&proc).unwrap();
        assert_eq!(threads, [71, 345]);
        assert!(gone.is_empty());
    }

    #[test]
    fn the_snap_asks_the_portal_and_every_other_package_realtimekit() {
        // The portal suite (portal_fixture.rs) sends the snap's request.
        assert_eq!(grantor(true), PORTAL);
        assert_eq!(grantor(false), REALTIMEKIT);
    }

    #[test]
    fn the_request_has_the_types_realtimekit_takes() {
        let request = (71_u64, 345_u64, NICE).to_variant();
        assert_eq!(request.type_().as_str(), "(tti)");
    }

    #[test]
    fn a_share_is_taken_only_where_the_apps_of_the_session_have_one() {
        let root = std::env::temp_dir().join(format!("voco-shares-{}", std::process::id()));
        let apps = "user.slice/user-1000.slice/user@1000.service/app.slice";
        let session = "user.slice/user-1000.slice/session-2.scope";
        let plasma = format!("{apps}/app-VOCO@1.service");
        for shared in [plasma.as_str(), session] {
            std::fs::create_dir_all(root.join(shared)).unwrap();
            std::fs::write(root.join(shared).join("cpu.weight"), "100\n").unwrap();
        }
        let gnome = format!("{apps}/app-gnome-VOCO-9.scope");
        std::fs::create_dir_all(root.join(&gnome)).unwrap();
        let shares = |path: &str| apps_have_shares(&root, &format!("1:name=x:/y\n0::/{path}\n"));
        let found = [
            shares(&plasma),
            // A group inside the app's own, and an app without a share.
            shares(&format!("{plasma}/inner/most")),
            shares(&gnome),
            // The login session's own share isn't an app's.
            shares(session),
            shares(apps),
            shares(""),
        ];
        std::fs::remove_dir_all(&root).unwrap();
        assert_eq!(found, [true, true, false, false, false, false]);
        assert!(!apps_have_shares(&root, "4:cpu:/user.slice\n"));
    }

    #[test]
    fn the_unit_has_the_types_systemd_takes() {
        assert_eq!(own_unit(71).type_().as_str(), "(ssa(sv)a(sa(sv)))");
        assert_eq!(vec![71_u32].to_variant().type_().as_str(), "au");
        assert_eq!(SHARE.to_variant().type_().as_str(), "t");
    }
}
