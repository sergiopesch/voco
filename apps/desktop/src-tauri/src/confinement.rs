//! VOCO's strict snap, which can't use what confinement forbids: /dev/uinput,
//! evdev, its IBus engine, systemd's user manager or the network (AGENTS.md).
use std::ffi::OsString;
use std::path::PathBuf;
use std::sync::OnceLock;

/// Whether this process runs as VOCO's snap.
pub fn is_snap() -> bool {
    names_voco(std::env::var_os("SNAP_NAME").as_deref())
}

/// The Snap Store updates the snap, so it never checks for updates.
#[tauri::command]
pub fn store_updates() -> bool {
    is_snap()
}

fn names_voco(snap_name: Option<&std::ffi::OsStr>) -> bool {
    snap_name.is_some_and(|name| name == "voco")
}

/// The cgroup snapd made for this run of the app, from a process's
/// `/proc/<pid>/cgroup`: a path that ends in "snap.voco.<app>-<id>.scope".
/// None anywhere else, such as a session's own scope, whose other processes
/// aren't VOCO's.
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
fn snap_scope(cgroup: &str) -> Option<&str> {
    let path = cgroup
        .lines()
        .find_map(|line| line.strip_prefix("0::"))?
        .trim();
    let scope = path.rsplit('/').next()?;
    (scope.starts_with("snap.voco.") && scope.ends_with(".scope")).then_some(path)
}

/// Whether a process is an xclip VOCO left in `scope`, its own run's cgroup.
#[cfg_attr(not(target_os = "linux"), allow(dead_code))]
fn is_left_helper(comm: &str, cgroup: &str, scope: &str) -> bool {
    comm.trim() == "xclip" && snap_scope(cgroup) == Some(scope)
}

/// A clean exit of the snap ends the xclip helpers it left holding the
/// clipboard and the primary selection (AGENTS.md, The snap). snapd counts
/// every process in the app's cgroup as the app still running, and holds a
/// refresh from the Snap Store back while one lives, so after Quit VOCO the
/// update the store had waiting never arrived. GNOME's clipboard manager
/// keeps CLIPBOARD's text; PRIMARY's goes with its helper. Packages keep
/// their helpers, as before.
#[cfg(target_os = "linux")]
pub fn end_clipboard_helpers() {
    use std::os::unix::fs::MetadataExt;
    if !is_snap() {
        return;
    }
    let Ok(own) = std::fs::read_to_string("/proc/self/cgroup") else {
        return;
    };
    let Some(scope) = snap_scope(&own) else {
        return;
    };
    // SAFETY: geteuid has no preconditions.
    let uid = unsafe { libc::geteuid() };
    let me = std::process::id();
    let Ok(processes) = std::fs::read_dir("/proc") else {
        return;
    };
    for process in processes.flatten() {
        let Some(pid) = process
            .file_name()
            .to_str()
            .and_then(|name| name.parse::<u32>().ok())
        else {
            continue;
        };
        // Only this user's processes: confinement refuses the others' files,
        // and asking would fill the log with its denials.
        if pid == me || !process.metadata().is_ok_and(|entry| entry.uid() == uid) {
            continue;
        }
        let read = |file: &str| std::fs::read_to_string(process.path().join(file));
        let (Ok(comm), Ok(cgroup)) = (read("comm"), read("cgroup")) else {
            continue;
        };
        if is_left_helper(&comm, &cgroup, scope) {
            // The helpers hold nothing a kill could lose.
            // SAFETY: a signal to a process of this app's own cgroup, read
            // just above.
            unsafe { libc::kill(pid as libc::pid_t, libc::SIGKILL) };
        }
    }
}

/// Shown once snapd updated the snap under this process.
pub const REPLACED_DETAIL: &str = "VOCO was updated. Quit VOCO and open it again.";

/// Whether snapd runs another revision of the snap than this process, as after
/// an update that went in under a running VOCO. The snap's AppArmor profile then
/// lets only the new revision change its own folders, so this process can still
/// run and read but saves nothing there: no setting and not the next typing
/// permission GNOME hands out. Nor can it count on typing or copying any more.
pub fn replaced() -> bool {
    is_snap()
        && std::env::var_os("SNAP")
            .is_some_and(|snap| another_is_current(std::path::Path::new(&snap)))
}

/// Whether `current`, beside the folder this revision runs from, leads to
/// another. snapd takes the link away for a moment as it updates, when nothing
/// is known yet.
fn another_is_current(snap: &std::path::Path) -> bool {
    std::fs::read_link(snap.with_file_name("current")).is_ok_and(|current| {
        current.file_name().is_some() && current.file_name() != snap.file_name()
    })
}

/// The snap's folder that every revision shares (`SNAP_USER_COMMON`), for the
/// words of a dictation: a process that snapd updated the snap under can still
/// write here, and the next VOCO finds them (`replaced`). None outside the snap.
pub fn shared_folder() -> Option<PathBuf> {
    shared_folder_for(is_snap(), std::env::var_os("SNAP_USER_COMMON"))
}

fn shared_folder_for(confined: bool, common: Option<OsString>) -> Option<PathBuf> {
    common
        .filter(|_| confined)
        .map(PathBuf::from)
        .filter(|folder| folder.is_absolute())
}

/// Until the store connects the snap's audio-record plug on its own, setup
/// names the command that does (AGENTS.md).
pub const MICROPHONE_DETAIL: &str =
    "The VOCO snap can't use the microphone yet. Allow it in Settings, under Apps, then VOCO, or run snap connect voco:audio-record. Then try again.";
/// The window records in an X11 session whose sound server VOCO's own
/// recorder can't record from, or couldn't ask at startup, as a snap can't
/// before it may record (native_capture_commands.rs). WebKit lists its
/// microphones once, through a PipeWire connection that keeps what the snap
/// could record when it opened. So there a plug connected after VOCO started
/// needs a restart.
pub const MICROPHONE_RESTART_DETAIL: &str = "The VOCO snap can't use the microphone yet. Allow it in Settings, under Apps, then VOCO, or run snap connect voco:audio-record. Then quit VOCO and open it again.";
pub const MICROPHONE_RECONNECTED_DETAIL: &str =
    "VOCO can use the microphone you connected once it restarts. Quit VOCO and open it again.";

/// Without snapd, which alone knows what the snap may do, Ubuntu's sound server
/// shows it no microphone, however many are connected.
const SNAPD_SILENT_DETAIL: &str = "Your system's snap service isn't answering, so VOCO can't use the microphone. Restart the computer, then try again.";

/// The audio-record plug as this process started, about when WebKit listed
/// its microphones; set only in the snap.
static RECORD_AT_START: OnceLock<Option<bool>> = OnceLock::new();

/// Read the snap's audio-record plug once, at startup.
pub fn note_startup() {
    if is_snap() {
        RECORD_AT_START.get_or_init(|| plug_connected("audio-record"));
    }
}

/// Whether this process could record as it started, for what is settled
/// then: outside the snap always, and in it unless the plug read as not
/// connected. A snapctl that couldn't answer leaves the sound server to refuse.
pub(crate) fn microphone_access_at_start() -> MicrophoneAccess {
    access_at_start(RECORD_AT_START.get().copied().flatten())
}

fn access_at_start(at_start: Option<bool>) -> MicrophoneAccess {
    let refused = at_start == Some(false);
    MicrophoneAccess {
        allowed: !refused,
        detail: refused.then_some(MICROPHONE_DETAIL),
    }
}

#[derive(Debug, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MicrophoneAccess {
    pub allowed: bool,
    /// Why it isn't, and what to do; where it is, what to say all the same of a
    /// microphone that is missing or won't record.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub detail: Option<&'static str>,
}

/// Whether a recording may open the microphone. Only the snap's audio-record
/// plug and an update can stop it here; outside the snap capture reports its own
/// failures.
/// Off the GTK main thread: the snap waits for snapctl, up to two seconds.
#[tauri::command(async)]
pub fn microphone_access() -> MicrophoneAccess {
    if replaced() {
        return MicrophoneAccess {
            allowed: false,
            detail: Some(REPLACED_DETAIL),
        };
    }
    microphone_access_for(
        is_snap(),
        || plug_connected("audio-record"),
        crate::native_capture_commands::uses_native_backend(),
        RECORD_AT_START.get().copied().flatten(),
    )
}

/// A snapctl that can't answer refuses nothing, since snapd may be back before
/// the capture needs it, and only names the reason for one that fails.
/// `native` is native capture, which connects to PipeWire only once it may
/// record; `at_start` is the plug as this process started.
fn microphone_access_for(
    confined: bool,
    connected: impl FnOnce() -> Option<bool>,
    native: bool,
    at_start: Option<bool>,
) -> MicrophoneAccess {
    let connected = if confined { connected() } else { Some(true) };
    let refusal = if connected == Some(false) {
        Some(if native {
            MICROPHONE_DETAIL
        } else {
            MICROPHONE_RESTART_DETAIL
        })
    } else if confined && !native && at_start == Some(false) {
        Some(MICROPHONE_RECONNECTED_DETAIL)
    } else {
        None
    };
    MicrophoneAccess {
        allowed: refusal.is_none(),
        detail: refusal.or(connected.is_none().then_some(SNAPD_SILENT_DETAIL)),
    }
}

/// Shown when nothing could tell VOCO that the screen locked, which must end
/// whatever records. A dictation's paste check says it of the paste keys first;
/// the voice test, Say it and the microphone test paste nothing and ask only here.
const UNSEEN_LOCK_DETAIL: &str = "The VOCO snap can't see whether the screen is locked, so it opens no microphone. Allow it in Settings, under Apps, then VOCO, or run snap connect voco:login-session-observe. Then try again.";

/// Whether a recording may start: the microphone may be opened, and a lock
/// would still close it. In the snap logind must say whether the screen is
/// locked, and nowhere may a desktop that could be VOCO's be locked already:
/// only the first lock stops anything, so VOCO's own would close nothing.
#[tauri::command(async)]
pub fn recording_access() -> MicrophoneAccess {
    #[cfg(target_os = "linux")]
    let uncovered = || {
        if is_snap() && crate::desktop_session::logind_denied() {
            Some(UNSEEN_LOCK_DETAIL)
        } else {
            crate::desktop_session::unsure()
        }
    };
    #[cfg(not(target_os = "linux"))]
    let uncovered = || None;
    recording_access_for(microphone_access(), uncovered)
}

fn recording_access_for(
    microphone: MicrophoneAccess,
    uncovered: impl FnOnce() -> Option<&'static str>,
) -> MicrophoneAccess {
    if !microphone.allowed {
        return microphone;
    }
    match uncovered() {
        None => microphone,
        detail => MicrophoneAccess {
            allowed: false,
            detail,
        },
    }
}

/// snapctl's answer for one of this snap's plugs, within two seconds.
pub(crate) fn plug_connected(plug: &str) -> Option<bool> {
    let child = crate::process_runner::command("snapctl")
        .args(["is-connected", plug])
        .spawn()
        .ok()?;
    let output =
        crate::process_runner::wait_with_output(child, std::time::Duration::from_secs(2), 4096)
            .ok()?;
    plug_state(output.status.code(), &output.stderr)
}

/// `snapctl is-connected` exits 0 for a connected plug and, in silence, 1 for
/// one that isn't. It also exits 1 with an `error:` line when snapd didn't
/// answer it, which says nothing about the plug.
fn plug_state(code: Option<i32>, stderr: &[u8]) -> Option<bool> {
    match code {
        Some(0) => Some(true),
        Some(1) if !stderr.starts_with(b"error:") => Some(false),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const SCOPE: &str = "/user.slice/user-1000.slice/user@1000.service/app.slice/snap.voco.voco-de92a011-db2a-4cc0-930b-f20ab2ae3d5f.scope";

    #[test]
    fn only_snapds_scope_for_this_run_counts_as_vocos() {
        assert_eq!(snap_scope(&format!("0::{SCOPE}\n")), Some(SCOPE));
        // A session's scope, a service's, another snap's, or cgroup v1 lines:
        // nothing there is known to be VOCO's.
        for other in [
            "0::/user.slice/user-1000.slice/session-2.scope\n",
            "0::/user.slice/user-1000.slice/user@1000.service/app.slice/run-p3850-i13269.service\n",
            "0::/user.slice/user-1000.slice/user@1000.service/app.slice/snap.firefox.firefox-1234.scope\n",
            "12:pids:/user.slice\n1:name=systemd:/user.slice/user-1000.slice/session-2.scope\n",
            "",
        ] {
            assert_eq!(snap_scope(other), None, "{other:?}");
        }
    }

    #[test]
    fn a_clean_exit_ends_only_xclip_in_its_own_scope() {
        let own = format!("0::{SCOPE}\n");
        assert!(is_left_helper("xclip\n", &own, SCOPE));
        // The worker and WebKit's processes end with VOCO by themselves.
        assert!(!is_left_helper("python3.12\n", &own, SCOPE));
        // Someone's own xclip, and another run of the snap's.
        assert!(!is_left_helper(
            "xclip\n",
            "0::/user.slice/user-1000.slice/session-2.scope\n",
            SCOPE
        ));
        let other_run = own.replace("de92a011", "5972a9ce");
        assert!(!is_left_helper("xclip\n", &other_run, SCOPE));
    }
    use std::ffi::OsStr;

    #[test]
    fn only_a_plug_read_as_unconnected_at_startup_keeps_the_sound_server_unasked() {
        let refused = access_at_start(Some(false));
        assert_eq!(
            (refused.allowed, refused.detail),
            (false, Some(MICROPHONE_DETAIL))
        );
        for at_start in [Some(true), None] {
            let allowed = access_at_start(at_start);
            assert_eq!(
                (allowed.allowed, allowed.detail),
                (true, None),
                "{at_start:?}"
            );
        }
    }

    #[test]
    fn the_snap_names_its_microphone_connection_before_capture() {
        let allowed = MicrophoneAccess {
            allowed: true,
            detail: None,
        };
        // Native capture: connect the plug, then try again.
        let refused = microphone_access_for(true, || Some(false), true, Some(false));
        assert!(!refused.allowed);
        assert_eq!(refused.detail, Some(MICROPHONE_DETAIL));
        assert!(MICROPHONE_DETAIL.contains("snap connect voco:audio-record"));
        // Connected: the capture itself decides.
        assert_eq!(
            microphone_access_for(true, || Some(true), true, Some(false)),
            allowed
        );
        // Outside the snap nothing asks snapctl.
        assert!(microphone_access_for(false, || panic!("asked snapctl"), false, None).allowed);
    }

    #[test]
    fn each_recordings_question_waits_for_snapctl_off_the_main_thread() {
        // Tauri runs a plain command on the GTK main thread, and hands one
        // marked async to its own threads.
        let (before, _) = include_str!("confinement.rs")
            .split_once("pub fn microphone_access() ")
            .unwrap();
        assert!(before.ends_with("\n#[tauri::command(async)]\n"));
    }

    #[test]
    fn nothing_records_where_no_lock_would_close_the_microphone() {
        let connected = || microphone_access_for(true, || Some(true), true, Some(true));
        let refused = recording_access_for(connected(), || Some(UNSEEN_LOCK_DETAIL));
        assert!(!refused.allowed);
        assert!(refused
            .detail
            .unwrap()
            .contains("snap connect voco:login-session-observe"));
        assert!(recording_access_for(connected(), || None).allowed);
        // Nor does anything where another desktop that may be VOCO's is locked.
        let refused = recording_access_for(connected(), || Some("another is locked"));
        assert!(!refused.allowed);
        assert_eq!(refused.detail, Some("another is locked"));
        // Of two missing permissions the microphone's is named first.
        let neither = microphone_access_for(true, || Some(false), true, Some(false));
        let refused = recording_access_for(neither, || panic!("asked logind"));
        assert_eq!(refused.detail, Some(MICROPHONE_DETAIL));
    }

    #[test]
    fn webkit_capture_needs_a_restart_for_a_plug_connected_after_start() {
        let allowed = MicrophoneAccess {
            allowed: true,
            detail: None,
        };
        let refused = microphone_access_for(true, || Some(false), false, Some(false));
        assert_eq!(refused.detail, Some(MICROPHONE_RESTART_DETAIL));
        assert!(MICROPHONE_RESTART_DETAIL.contains("snap connect voco:audio-record"));
        // Connected since, WebKit still lists the microphones it saw at start.
        let stale = microphone_access_for(true, || Some(true), false, Some(false));
        assert!(!stale.allowed);
        assert_eq!(stale.detail, Some(MICROPHONE_RECONNECTED_DETAIL));
        // Connected at start, or unknown then: the capture decides.
        for at_start in [Some(true), None] {
            assert_eq!(
                microphone_access_for(true, || Some(true), false, at_start),
                allowed
            );
        }
    }

    #[test]
    fn snapctl_exit_codes_read_as_connected_or_not() {
        assert_eq!(plug_state(Some(0), b""), Some(true));
        assert_eq!(plug_state(Some(1), b""), Some(false));
        for code in [Some(2), Some(-1), None] {
            assert_eq!(plug_state(code, b""), None);
        }
    }

    #[test]
    fn a_snapd_that_does_not_answer_takes_no_plug_away() {
        // What snapctl prints while snapd is stopped, with exit code 1.
        let stopped = b"error: cannot communicate with server: Post \"http://localhost/v2/snapctl\": dial unix /run/snapd-snap.socket: connect: connection refused\n";
        assert_eq!(plug_state(Some(1), stopped), None);
        // So the capture decides, and where it finds no microphone the person
        // reads why. It isn't that none is connected.
        let access = || microphone_access_for(true, || plug_state(Some(1), stopped), true, None);
        assert!(access().allowed);
        assert!(access().detail.unwrap().contains("snap service"));
        assert_eq!(recording_access_for(access(), || None), access());
    }

    #[test]
    fn an_update_under_a_running_voco_is_known_by_the_current_link() {
        let snaps = std::env::temp_dir().join(format!("voco-snap-{}", std::process::id()));
        let own = snaps.join("18");
        std::fs::create_dir_all(&own).unwrap();
        let link = snaps.join("current");
        let point = |to: &str| {
            let _ = std::fs::remove_file(&link);
            std::os::unix::fs::symlink(to, &link).unwrap();
        };
        // No link, as for a moment during an update: nothing is known.
        assert!(!another_is_current(&own));
        point("18");
        assert!(!another_is_current(&own));
        point("19");
        assert!(another_is_current(&own));
        // A revision installed from a file is named x1, and so on.
        point("x1");
        assert!(another_is_current(&own));
        std::fs::remove_dir_all(&snaps).unwrap();
    }

    #[test]
    fn only_the_snap_keeps_words_in_the_folder_its_revisions_share() {
        let common = || Some(OsString::from("/home/u/snap/voco/common"));
        assert_eq!(
            shared_folder_for(true, common()),
            Some("/home/u/snap/voco/common".into())
        );
        // Started from another snap's terminal, a package has that one's.
        assert_eq!(shared_folder_for(false, common()), None);
        for unusable in [None, Some(OsString::new()), Some("snap/voco".into())] {
            assert_eq!(shared_folder_for(true, unusable), None);
        }
    }

    #[test]
    fn only_vocos_own_snap_counts() {
        assert!(names_voco(Some(OsStr::new("voco"))));
        assert!(!names_voco(Some(OsStr::new("voco-dbus-probe"))));
        assert!(!names_voco(None));
    }
}
