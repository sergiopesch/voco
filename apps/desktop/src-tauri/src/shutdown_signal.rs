//! SIGINT and SIGTERM, handed to one thread of VOCO.
//!
//! The signals are caught, not blocked. A blocked signal stays blocked in
//! every program VOCO starts, and the helper that holds the clipboard outlives
//! VOCO: it could not be asked to stop, so whatever stopped it waited out its
//! timeout first, and Fedora, which aborts what does not stop in time,
//! recorded a crash of it. A handler is gone from a program once it starts.

use std::sync::atomic::{AtomicBool, AtomicI32, Ordering};

/// Where the handler writes the signal's number: the pipe's writing end.
static PIPE: AtomicI32 = AtomicI32::new(-1);
/// The process that watches. A program VOCO is starting still has the handler
/// and the pipe until it has started, and its signals are not VOCO's.
static WATCHER: AtomicI32 = AtomicI32::new(0);
/// Whether one of the two signals has come.
static RECEIVED: AtomicBool = AtomicBool::new(false);

extern "C" fn note(signal: libc::c_int) {
    // SAFETY: getpid and write may be called from a signal handler, the byte
    // outlives the write, and the thread's errno is left as it was found.
    unsafe {
        let errno = *libc::__errno_location();
        if libc::getpid() == WATCHER.load(Ordering::Relaxed) {
            RECEIVED.store(true, Ordering::Relaxed);
            let byte = signal as u8;
            libc::write(PIPE.load(Ordering::Relaxed), (&raw const byte).cast(), 1);
        }
        *libc::__errno_location() = errno;
    }
}

/// Whether a signal is ending VOCO. A Ctrl+C in a terminal, or a session that
/// stops all of VOCO's processes, ends its window's at the same moment, which
/// is then no crash of the window.
pub(crate) fn received() -> bool {
    RECEIVED.load(Ordering::Relaxed)
}

/// SIGINT and SIGTERM, as a set.
fn both() -> libc::sigset_t {
    let mut signals = std::mem::MaybeUninit::<libc::sigset_t>::uninit();
    // SAFETY: sigemptyset initializes the set before it is used.
    unsafe {
        libc::sigemptyset(signals.as_mut_ptr());
        libc::sigaddset(signals.as_mut_ptr(), libc::SIGINT);
        libc::sigaddset(signals.as_mut_ptr(), libc::SIGTERM);
        signals.assume_init()
    }
}

/// Start `command` with both signals blocked: a Ctrl+C in the terminal VOCO
/// was opened from ends VOCO, never a package manager half way through.
pub(crate) fn hold_back(command: &mut std::process::Command) {
    use std::os::unix::process::CommandExt;
    let signals = both();
    // SAFETY: sigprocmask is async-signal-safe and the set is initialized.
    unsafe {
        command.pre_exec(move || {
            if libc::sigprocmask(libc::SIG_BLOCK, &raw const signals, std::ptr::null_mut()) != 0 {
                return Err(std::io::Error::last_os_error());
            }
            Ok(())
        });
    }
}

/// Run `act` once, on a thread of its own, with the first SIGINT or SIGTERM.
/// Call it before VOCO starts a thread.
pub(crate) fn watch(act: impl FnOnce(i32) + Send + 'static) -> Result<(), String> {
    let failed = |call: &str| format!("{call}: {}", std::io::Error::last_os_error());
    let mut ends = [0; 2];
    // SAFETY: `ends` has room for the pipe's two descriptors.
    if unsafe { libc::pipe2(ends.as_mut_ptr(), libc::O_CLOEXEC) } != 0 {
        return Err(failed("pipe2"));
    }
    let [read, write] = ends;
    // A handler must never wait: a full pipe already holds a signal.
    // SAFETY: `write` is the descriptor pipe2 just returned.
    if unsafe { libc::fcntl(write, libc::F_SETFL, libc::O_NONBLOCK) } != 0 {
        return Err(failed("fcntl"));
    }
    // SAFETY: getpid has no preconditions.
    WATCHER.store(unsafe { libc::getpid() }, Ordering::Relaxed);
    PIPE.store(write, Ordering::Relaxed);
    for signal in [libc::SIGINT, libc::SIGTERM] {
        // SAFETY: the action is zeroed and then filled in, and `note` only
        // makes calls that are safe in a signal handler.
        let installed = unsafe {
            let mut action: libc::sigaction = std::mem::zeroed();
            action.sa_sigaction = note as extern "C" fn(libc::c_int) as libc::sighandler_t;
            action.sa_flags = libc::SA_RESTART;
            libc::sigemptyset(&raw mut action.sa_mask);
            libc::sigaction(signal, &raw const action, std::ptr::null_mut())
        };
        if installed != 0 {
            return Err(failed("sigaction"));
        }
    }
    // A VOCO that blocked them starts the version that replaces it.
    // SAFETY: the set is initialized.
    let status = unsafe { libc::pthread_sigmask(libc::SIG_UNBLOCK, &both(), std::ptr::null_mut()) };
    if status != 0 {
        return Err(format!("pthread_sigmask: {status}"));
    }
    std::thread::Builder::new()
        .name("shutdown-signal".into())
        .spawn(move || {
            let mut byte = 0_u8;
            loop {
                // SAFETY: `byte` is one writable byte, and `read` stays open.
                match unsafe { libc::read(read, (&raw mut byte).cast(), 1) } {
                    1 => break,
                    -1 if std::io::Error::last_os_error().kind()
                        == std::io::ErrorKind::Interrupted => {}
                    _ => return,
                }
            }
            act(i32::from(byte));
        })
        .map(|_| ())
        .map_err(|error| format!("thread: {error}"))
}

#[cfg(test)]
mod tests {
    use std::time::Duration;

    const STOP: u64 = (1 << (libc::SIGINT - 1)) | (1 << (libc::SIGTERM - 1));

    /// Which of the two signals a program started now begins with blocked.
    fn blocked_in(command: &mut std::process::Command) -> u64 {
        let output = command
            .args(["SigBlk", "/proc/self/status"])
            .output()
            .expect("grep should run");
        let line = String::from_utf8(output.stdout).expect("status is text");
        let mask = line.split_whitespace().nth(1).expect("SigBlk has a value");
        u64::from_str_radix(mask, 16).expect("SigBlk is hexadecimal") & STOP
    }

    fn grep() -> std::process::Command {
        std::process::Command::new("grep")
    }

    /// The next test's child, whose handlers are its whole process's. Its
    /// thread starts with both signals blocked, as VOCO does when the version
    /// before it, which blocked them, started it after an update.
    #[test]
    fn watching_child() {
        if std::env::var_os("VOCO_WATCHING_FIXTURE").is_none() {
            return;
        }
        // SAFETY: the set is initialized.
        let status =
            unsafe { libc::pthread_sigmask(libc::SIG_BLOCK, &super::both(), std::ptr::null_mut()) };
        assert_eq!(status, 0);
        let (tell, told) = std::sync::mpsc::channel();
        super::watch(move |signal| {
            let _ = tell.send(signal);
        })
        .expect("the signals should be watched");
        assert_eq!(
            blocked_in(&mut grep()),
            0,
            "a helper that outlives VOCO must still end on SIGTERM"
        );
        assert!(!super::received());
        // SAFETY: this process watches the signal, so it ends nothing.
        unsafe { libc::raise(libc::SIGTERM) };
        assert!(super::received());
        assert_eq!(told.recv_timeout(Duration::from_secs(5)), Ok(libc::SIGTERM));
    }

    #[test]
    fn what_voco_starts_can_be_asked_to_stop_and_voco_still_hears_the_signal() {
        let child = std::process::Command::new(std::env::current_exe().unwrap())
            .args(["--exact", "shutdown_signal::tests::watching_child"])
            .env("VOCO_WATCHING_FIXTURE", "1")
            .output()
            .unwrap();
        let said = String::from_utf8_lossy(&child.stdout);
        assert!(
            child.status.success() && said.contains("1 passed"),
            "{said}"
        );
    }

    #[test]
    fn a_package_manager_starts_with_both_signals_held_back() {
        let mut command = grep();
        super::hold_back(&mut command);
        assert_eq!(blocked_in(&mut command), STOP);
    }
}
