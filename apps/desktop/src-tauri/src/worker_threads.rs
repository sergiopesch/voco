//! How many processor threads the speech worker starts with. The recognizer's
//! threads wait for one another after every small step of arithmetic, and spin
//! while they wait. When other programs hold the processors, one of them is
//! always off its processor and the rest burn theirs, so more threads recognize
//! far more slowly. One thread waits for nobody and keeps up. On a free
//! computer it keeps up too, but the last words of a dictation come later, so
//! VOCO uses it only while the processors are taken.

use std::time::Duration;

/// The variable the native runtime and the worker read. When it is set, as
/// research runs do, VOCO never chooses.
pub(crate) const VARIABLE: &str = "NEMO_SPEECH_CPU_THREADS";

/// The worker's thread count is fixed when it loads the model.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Threads {
    /// What the worker chooses by itself: at most four, one processor left free.
    Usual,
    /// One thread, while other programs hold the processors.
    One,
}

/// Every start waits for the first look, while its audio is already kept. The
/// second one is longer, so the burst of work a key press causes in the
/// desktop itself doesn't count as another program.
const FIRST_LOOK: Duration = Duration::from_millis(150);
const SECOND_LOOK: Duration = Duration::from_millis(450);

/// How much of a processor may be missing before the usual threads are too
/// many: a desktop is never quite idle.
const TOLERANCE: f64 = 0.7;

/// Looks at how much of the processors is free now, and chooses.
pub(crate) fn choose() -> Threads {
    let processors = std::thread::available_parallelism().map_or(1, usize::from);
    choose_from(std::env::var_os(VARIABLE).is_some(), processors, free_share)
}

fn choose_from(
    set_by_hand: bool,
    processors: usize,
    mut free_share: impl FnMut(Duration) -> Option<f64>,
) -> Threads {
    // The worker's own choice: configure_cpu_threads in worker_main.py.
    let usual = processors.saturating_sub(1).clamp(1, 4);
    if set_by_hand || usual == 1 {
        return Threads::Usual;
    }
    let mut taken = |look| {
        free_share(look).is_some_and(|share| share * processors as f64 + TOLERANCE < usual as f64)
    };
    if taken(FIRST_LOOK) && taken(SECOND_LOOK) {
        Threads::One
    } else {
        Threads::Usual
    }
}

/// Looks in a row that must find the processors free before a worker with one
/// thread is replaced. Work that takes most of them has short lulls, and each
/// change of worker makes the next dictation wait for the model.
const FREE_LOOKS: u32 = 3;

/// How long the processors have been free, in looks.
#[derive(Default)]
pub(crate) struct Lull(u32);

impl Lull {
    /// `choice`, but One until it was Usual often enough in a row.
    pub(crate) fn lasts(&mut self, choice: Threads) -> Threads {
        self.0 = if choice == Threads::Usual {
            self.0 + 1
        } else {
            0
        };
        if self.0 < FREE_LOOKS {
            Threads::One
        } else {
            choice
        }
    }
}

/// The share of all processor time that nothing used during `look`, or None
/// when the system doesn't say.
fn free_share(look: Duration) -> Option<f64> {
    let read = || processor_time(&std::fs::read_to_string("/proc/stat").ok()?);
    let (free_before, all_before) = read()?;
    std::thread::sleep(look);
    let (free, all) = read()?;
    let passed = all.checked_sub(all_before).filter(|passed| *passed > 0)?;
    Some(free.saturating_sub(free_before) as f64 / passed as f64)
}

/// Free and total processor time since boot, from the first line of /proc/stat:
/// user, nice, system, idle, iowait, irq, softirq and steal. The guest times
/// that follow are part of user and nice already.
fn processor_time(stat: &str) -> Option<(u64, u64)> {
    let times = stat
        .lines()
        .next()?
        .strip_prefix("cpu ")?
        .split_whitespace()
        .take(8)
        .map(|field| field.parse().ok())
        .collect::<Option<Vec<u64>>>()?;
    (times.len() == 8).then(|| (times[3] + times[4], times.iter().sum()))
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Each look finds this many processors in use.
    fn with_busy(processors: usize, looks: &[f64]) -> (Threads, usize) {
        let mut taken = 0;
        let choice = choose_from(false, processors, |_| {
            let busy = looks[taken];
            taken += 1;
            Some(1.0 - busy / processors as f64)
        });
        (choice, taken)
    }

    #[test]
    fn a_free_computer_keeps_the_usual_threads_after_one_short_look() {
        for (processors, busy) in [(4, 0.0), (4, 1.0), (4, 1.6), (8, 3.0), (16, 11.0)] {
            assert_eq!(
                with_busy(processors, &[busy]),
                (Threads::Usual, 1),
                "{processors} processors, {busy} in use"
            );
        }
    }

    #[test]
    fn a_short_lull_among_busy_looks_keeps_one_thread() {
        use Threads::{One, Usual};
        let mut lull = Lull::default();
        let looks = [Usual, One, Usual, Usual, One, Usual, Usual, Usual, Usual];
        assert_eq!(
            looks.map(|look| lull.lasts(look)),
            [One, One, One, One, One, One, One, Usual, Usual]
        );
    }

    #[test]
    fn processors_other_programs_hold_leave_one_thread() {
        for (processors, busy) in [(3, 2.0), (4, 2.0), (4, 4.0), (8, 5.0), (8, 8.0), (16, 13.0)] {
            assert_eq!(
                with_busy(processors, &[busy, busy]),
                (Threads::One, 2),
                "{processors} processors, {busy} in use"
            );
        }
    }

    #[test]
    fn a_burst_that_ends_within_the_first_look_changes_nothing() {
        assert_eq!(with_busy(4, &[4.0, 0.5]), (Threads::Usual, 2));
    }

    #[test]
    fn a_count_set_by_hand_or_already_one_is_never_looked_at() {
        let looked = |_| -> Option<f64> { panic!("needless look") };
        assert_eq!(choose_from(true, 8, looked), Threads::Usual);
        assert_eq!(choose_from(false, 1, looked), Threads::Usual);
        assert_eq!(choose_from(false, 2, looked), Threads::Usual);
    }

    #[test]
    fn a_system_that_does_not_say_keeps_the_usual_threads() {
        assert_eq!(choose_from(false, 8, |_| None), Threads::Usual);
    }

    #[test]
    fn processor_time_reads_the_line_for_all_processors() {
        let stat = "cpu  10 20 30 400 50 6 7 8 9 10\ncpu0 1 2 3 4 5 6 7 8 9 10\n";
        assert_eq!(processor_time(stat), Some((450, 531)));
        for broken in [
            "",
            "cpu0 1 2 3 4 5 6 7 8\n",
            "cpu  1 2 3 4\n",
            "cpu  1 2 3 x 5 6 7 8\n",
        ] {
            assert_eq!(processor_time(broken), None, "{broken:?}");
        }
        assert!(processor_time(&std::fs::read_to_string("/proc/stat").unwrap()).is_some());
    }

    #[test]
    fn a_look_at_this_computer_is_a_share() {
        let share = free_share(Duration::from_millis(50)).unwrap();
        assert!((0.0..=1.0).contains(&share), "{share}");
    }
}
