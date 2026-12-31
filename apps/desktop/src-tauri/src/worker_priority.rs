//! A higher priority for the threads that recognize speech, so they get a
//! processor as soon as they need one. Beside a program that keeps every
//! processor busy, such as a build, a video export or a computer that has just
//! started, they otherwise wait their turn, and wait for one another meanwhile
//! (worker_threads.rs), and recognition falls behind the speech.
//!
//! No program may take a higher priority by itself. RealtimeKit, the system
//! service that gives PipeWire and browsers theirs, grants one to a thread of
//! the same user. Where it is missing or refuses, the worker keeps the usual
//! priority. The strict snap can't reach it and never asks.

use std::path::Path;

use glib::variant::ToVariant;
use webkit2gtk::gio;

const SERVICE: &str = "org.freedesktop.RealtimeKit1";
const OBJECT: &str = "/org/freedesktop/RealtimeKit1";
/// The nice level PipeWire asks for its own threads. RealtimeKit grants no
/// lower one than -15.
const NICE: i32 = -11;
const ANSWER_MS: i32 = 2_000;

/// Asks for the threads of the worker `process`, which has loaded its model
/// and recognized its warm-up. Returns at once: nothing waits for the answer.
pub(crate) fn raise(process: u32) {
    if crate::confinement::is_snap() {
        return;
    }
    std::thread::spawn(move || {
        let threads = working_threads(Path::new("/proc"), process);
        if threads.is_empty() {
            return;
        }
        match ask(process, &threads) {
            Ok(()) => log::info!("Speech worker: {} threads with priority", threads.len()),
            Err(error) => log::warn!("Speech worker keeps the usual priority: {error}"),
        }
    });
}

fn ask(process: u32, threads: &[u32]) -> Result<(), String> {
    let bus = crate::desktop_session::system_bus().ok_or("no system bus")?;
    for thread in threads {
        bus.call_sync(
            Some(SERVICE),
            OBJECT,
            SERVICE,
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
    fn the_request_has_the_types_realtimekit_takes() {
        let request = (71_u64, 345_u64, NICE).to_variant();
        assert_eq!(request.type_().as_str(), "(tti)");
    }
}
