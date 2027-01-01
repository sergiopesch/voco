//! The real programs, crashed: neither leaves a core dump, which would hold
//! dictated words and keep the crashed process, its microphone included, until
//! it is written.
#![cfg(target_os = "linux")]
use std::fs::{self, DirBuilder, File};
use std::os::fd::AsRawFd;
use std::os::unix::fs::{DirBuilderExt, PermissionsExt};
use std::os::unix::net::UnixListener;
use std::os::unix::process::{CommandExt, ExitStatusExt};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, ExitStatus, Stdio};

struct Directory(PathBuf);

impl Directory {
    fn new(label: &str) -> Self {
        let path = std::env::temp_dir().join(format!("voco-dump-{label}-{}", std::process::id()));
        DirBuilder::new().mode(0o700).create(&path).unwrap();
        Self(path)
    }

    fn private(&self, name: &str) -> PathBuf {
        let path = self.0.join(name);
        DirBuilder::new().mode(0o700).create(&path).unwrap();
        path
    }

    fn listen(&self, path: &Path) -> UnixListener {
        let listener = UnixListener::bind(path).unwrap();
        fs::set_permissions(path, fs::Permissions::from_mode(0o600)).unwrap();
        listener
    }

    /// `program` in this directory, where a dump may be as large as it likes.
    fn command(&self, program: &str) -> Command {
        let mut command = Command::new(program);
        command
            .current_dir(&self.0)
            .env("XDG_RUNTIME_DIR", &self.0)
            .env_remove("VOCO_DEV_CORE_DUMPS")
            .stderr(Stdio::null());
        // SAFETY: between fork and exec the closure makes two system calls on
        // its own structure.
        unsafe {
            command.pre_exec(|| {
                let mut limit = std::mem::zeroed::<libc::rlimit>();
                libc::getrlimit(libc::RLIMIT_CORE, &raw mut limit);
                limit.rlim_cur = limit.rlim_max;
                libc::setrlimit(libc::RLIMIT_CORE, &raw const limit);
                Ok(())
            });
        }
        command
    }
}

impl Drop for Directory {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn crash(mut child: Child) -> ExitStatus {
    // SAFETY: kill takes the ID of a child that hasn't been waited for.
    assert_eq!(unsafe { libc::kill(child.id() as i32, libc::SIGABRT) }, 0);
    child.wait().unwrap()
}

#[test]
fn a_crash_of_voco_leaves_no_core_dump() {
    let directory = Directory::new("voco");
    // Another VOCO holds the lock, so this one asks it to present itself and
    // waits: it opens no window.
    let lock = File::create(directory.private("voco").join("instance.lock")).unwrap();
    // SAFETY: flock takes a live descriptor.
    assert_eq!(unsafe { libc::flock(lock.as_raw_fd(), libc::LOCK_EX) }, 0);
    let running = directory.listen(&directory.0.join("voco-activate.sock"));
    let voco = directory
        .command(env!("CARGO_BIN_EXE_voco"))
        .spawn()
        .unwrap();
    let _asked = running.accept().unwrap();
    let status = crash(voco);
    assert_eq!(status.signal(), Some(libc::SIGABRT));
    assert!(!status.core_dumped());
}

#[test]
fn a_crash_of_the_browser_host_leaves_no_core_dump() {
    let directory = Directory::new("host");
    let voco = directory.listen(&directory.private("voco-browser").join("exact-field.sock"));
    let host = directory
        .command(env!("CARGO_BIN_EXE_voco-browser-host"))
        .arg("chrome-extension://dohnphckdenppjhdafmhefhomomodgcc/")
        .stdin(Stdio::piped())
        .stdout(Stdio::null())
        .spawn()
        .unwrap();
    let _connected = voco.accept().unwrap();
    let status = crash(host);
    assert_eq!(status.signal(), Some(libc::SIGABRT));
    assert!(!status.core_dumped());
}
