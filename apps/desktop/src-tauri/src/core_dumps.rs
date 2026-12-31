//! A crash of VOCO, its speech worker or its window writes no core dump.
//!
//! A dump holds the memory of the process: dictated words, and audio. And until
//! the dump is written the kernel keeps the process with all it holds, for most
//! of a minute where a program such as systemd-coredump or Ubuntu's Apport takes
//! it: the microphone stayed open and VOCO couldn't be started again, and a
//! speech worker that had crashed looked alive, so the next dictations were lost.
//!
//! Emptying the dump through `/proc/self/coredump_filter` isn't enough. Every
//! dump has the registers of each thread, and those held a whole dictated phrase
//! after a crash; the snap may not write that file either.
use std::io;
use std::os::unix::process::CommandExt;
use std::process::Command;
use std::sync::OnceLock;

/// The core size limit that stops a dump. A program the kernel hands dumps to
/// gets them at a limit of 0 too, but not at 1, which the kernel keeps for this
/// (`coredump_pipe` in its fs/coredump.c). No dump fits in one byte of a file.
const NO_DUMP: libc::rlim_t = 1;

/// The limit VOCO started with, once `refuse` has changed it.
static STARTED_WITH: OnceLock<libc::rlimit> = OnceLock::new();

/// Call it first of all. Every process VOCO starts takes the limit over.
/// `VOCO_DEV_CORE_DUMPS=1` keeps the system's own handling, for a developer.
/// It fails where an administrator allows no core dumps at all, a hard limit of
/// 0: then none is written to a file, but such a program is still handed one.
pub fn refuse() -> io::Result<()> {
    if std::env::var_os("VOCO_DEV_CORE_DUMPS").is_some_and(|value| value == "1") {
        return Ok(());
    }
    let mut limit = libc::rlimit {
        rlim_cur: 0,
        rlim_max: 0,
    };
    // SAFETY: getrlimit fills the live structure it is given.
    if unsafe { libc::getrlimit(libc::RLIMIT_CORE, &raw mut limit) } != 0 {
        return Err(io::Error::last_os_error());
    }
    set(libc::rlimit {
        rlim_cur: NO_DUMP,
        ..limit
    })?;
    let _ = STARTED_WITH.set(limit);
    Ok(())
}

/// A program VOCO opens for the person, such as their browser, isn't VOCO's: it
/// runs with the limit VOCO started with. So does the VOCO an update restarts,
/// or it would take the limit of 1 for the one it started with.
pub fn allow_again(command: &mut Command) {
    let Some(limit) = STARTED_WITH.get().copied() else {
        return;
    };
    // SAFETY: between fork and exec the closure makes one system call, on its
    // own copy of the limit.
    unsafe { command.pre_exec(move || set(limit)) };
}

fn set(limit: libc::rlimit) -> io::Result<()> {
    // SAFETY: setrlimit reads the live structure it is given.
    if unsafe { libc::setrlimit(libc::RLIMIT_CORE, &raw const limit) } != 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn soft_limit_of(command: &mut Command) -> String {
        let output = command.output().unwrap();
        let limits = String::from_utf8(output.stdout).unwrap();
        let line = limits
            .lines()
            .find_map(|line| line.strip_prefix("Max core file size"))
            .unwrap();
        line.split_whitespace().next().unwrap().to_owned()
    }

    #[test]
    fn voco_s_processes_take_the_limit_over_and_what_it_opens_does_not() {
        let limits = || {
            let mut command = Command::new("/bin/cat");
            command.arg("/proc/self/limits");
            command
        };
        let before = soft_limit_of(&mut limits());
        if let Err(error) = refuse() {
            // Where the highest limit allowed is 0, nothing can set it to 1.
            assert_eq!((error.raw_os_error(), &*before), (Some(libc::EINVAL), "0"));
            return;
        }
        assert_eq!(soft_limit_of(&mut limits()), "1");
        let mut opened = limits();
        allow_again(&mut opened);
        assert_eq!(soft_limit_of(&mut opened), before);
    }
}
