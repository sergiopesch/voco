//! What a second `voco` asks of the VOCO already running, with the real
//! program: one a person starts opens the popover, one the session starts at
//! login, beside another, opens nothing.
#![cfg(target_os = "linux")]
use std::fs::{self, DirBuilder, File, OpenOptions, Permissions};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{symlink, DirBuilderExt, OpenOptionsExt, PermissionsExt};
use std::os::unix::net::UnixListener;
use std::path::PathBuf;
use std::process::Command;

/// The running VOCO's side: its runtime directory, the lock it holds and the
/// socket a launcher click reaches.
struct Running {
    directory: PathBuf,
    socket: UnixListener,
    _lock: File,
}

impl Running {
    fn new(test: &str) -> Self {
        let directory =
            std::env::temp_dir().join(format!("voco-second-{}-{test}", std::process::id()));
        let _ = fs::remove_dir_all(&directory);
        let private = |path| DirBuilder::new().mode(0o700).create(path).unwrap();
        private(directory.clone());
        private(directory.join("voco"));
        let lock = OpenOptions::new()
            .create(true)
            .truncate(false)
            .write(true)
            .mode(0o600)
            .open(directory.join("voco/instance.lock"))
            .unwrap();
        // SAFETY: the descriptor is live and the call takes no pointer.
        assert_eq!(unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX) }, 0);
        let path = directory.join("voco-activate.sock");
        let socket = UnixListener::bind(&path).unwrap();
        fs::set_permissions(path, Permissions::from_mode(0o600)).unwrap();
        socket.set_nonblocking(true).unwrap();
        Self {
            directory,
            socket,
            _lock: lock,
        }
    }

    /// Start `voco` from a shell called `parent`, as the kernel names it, and
    /// say whether it asked for the popover. The shell runs `setup` first.
    fn opened_by(&self, parent: &str, setup: &str) -> bool {
        let shell = self.directory.join(parent);
        symlink("/bin/sh", &shell).unwrap();
        let voco = env!("CARGO_BIN_EXE_voco");
        let status = Command::new(shell)
            .args(["-c", &format!("{setup}'{voco}'\nexit $?")])
            .env_clear()
            .env("PATH", "/usr/bin:/bin")
            .env("HOME", &self.directory)
            .env("XDG_RUNTIME_DIR", &self.directory)
            .status()
            .unwrap();
        assert!(status.success(), "a second launch by {parent} failed");
        self.socket.accept().is_ok()
    }
}

impl Drop for Running {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.directory);
    }
}

#[test]
fn a_second_start_at_login_opens_nothing() {
    let running = Running::new("login");
    // The Xfce and MATE session managers start each entry themselves.
    for manager in ["xfce4-session", "mate-session"] {
        assert!(
            !running.opened_by(manager, ""),
            "a login start by {manager} opened the popover"
        );
    }
    // GNOME's and Cinnamon's name the entry and the process they started.
    let named = "export GIO_LAUNCHED_DESKTOP_FILE=/home/u/.config/autostart/mine.desktop\n\
                 GIO_LAUNCHED_DESKTOP_FILE_PID=$$ exec ";
    assert!(
        !running.opened_by("a-session", named),
        "a login start GIO names opened the popover"
    );
}

#[test]
fn a_second_start_by_a_person_opens_the_popover() {
    let running = Running::new("person");
    for parent in ["sh", "xfce4-panel", "sway"] {
        assert!(
            running.opened_by(parent, ""),
            "a click in {parent} was lost"
        );
    }
    // From a terminal that itself started at login, which passes on its own
    // entry, IDs and unit.
    let inherited = "export GIO_LAUNCHED_DESKTOP_FILE=/home/u/.config/autostart/kitty.desktop\n\
                     export GIO_LAUNCHED_DESKTOP_FILE_PID=$$ SYSTEMD_EXEC_PID=$$\n\
                     export DESKTOP_AUTOSTART_ID=10abc\n";
    assert!(running.opened_by("kitty", inherited));
}
