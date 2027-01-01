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

/// Looks at how many of the processors VOCO may use are free now, and chooses.
pub(crate) fn choose() -> Threads {
    let allowed = allowed_processors();
    choose_from(
        std::env::var_os(VARIABLE).is_some(),
        allowed.len(),
        |look| free_processors(&allowed, look),
    )
}

fn choose_from(
    set_by_hand: bool,
    allowed: usize,
    mut free_processors: impl FnMut(Duration) -> Option<f64>,
) -> Threads {
    // The worker's own choice: configure_cpu_threads in worker_main.py.
    let usual = allowed.saturating_sub(1).clamp(1, 4);
    if set_by_hand || usual == 1 {
        return Threads::Usual;
    }
    let mut taken =
        |look| free_processors(look).is_some_and(|free| free + TOLERANCE < usual as f64);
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

/// The processors VOCO and its worker may run on, or none when the system
/// doesn't say. Someone who keeps processors for a virtual machine or a game
/// leaves VOCO only the others, and room elsewhere is no room for the worker.
fn allowed_processors() -> Vec<usize> {
    // SAFETY: the set is plain bits, for which zero is valid, and the kernel
    // writes no more than the size it is given.
    let set = unsafe {
        let mut set: libc::cpu_set_t = std::mem::zeroed();
        if libc::sched_getaffinity(0, size_of_val(&set), &mut set) != 0 {
            return Vec::new();
        }
        set
    };
    (0..libc::CPU_SETSIZE as usize)
        // SAFETY: every number is below the size of the set.
        .filter(|processor| unsafe { libc::CPU_ISSET(*processor, &set) })
        .collect()
}

/// How many of the `allowed` processors nothing used during `look`, or None
/// when the system doesn't say.
fn free_processors(allowed: &[usize], look: Duration) -> Option<f64> {
    let before = std::fs::read_to_string("/proc/stat").ok()?;
    std::thread::sleep(look);
    free_between(
        &before,
        &std::fs::read_to_string("/proc/stat").ok()?,
        allowed,
    )
}

/// The same from two readings of /proc/stat.
fn free_between(before: &str, after: &str, allowed: &[usize]) -> Option<f64> {
    let (free_before, all_before) = processor_time(before, allowed)?;
    let (free, all) = processor_time(after, allowed)?;
    let passed = all.checked_sub(all_before).filter(|passed| *passed > 0)?;
    let free_share = free.saturating_sub(free_before) as f64 / passed as f64;
    Some(free_share * allowed.len() as f64)
}

/// Free and total time of the `allowed` processors since boot, from the line
/// /proc/stat has for each: user, nice, system, idle, iowait, irq, softirq and
/// steal. The guest times that follow are part of user and nice already.
fn processor_time(stat: &str, allowed: &[usize]) -> Option<(u64, u64)> {
    let mut sum = (0, 0);
    for processor in allowed {
        let name = format!("cpu{processor} ");
        let times = stat
            .lines()
            .find_map(|line| line.strip_prefix(&name))?
            .split_whitespace()
            .take(8)
            .map(|field| field.parse().ok())
            .collect::<Option<Vec<u64>>>()?;
        if times.len() != 8 {
            return None;
        }
        sum.0 += times[3] + times[4];
        sum.1 += times.iter().sum::<u64>();
    }
    Some(sum)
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
            Some(processors as f64 - busy)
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
    fn processor_time_counts_only_the_processors_it_is_given() {
        let stat = "cpu  4 4 4 1110 4 4 4 4 0 0\ncpu0 1 1 1 100 1 1 1 1 9 9\n\
                    cpu1 2 2 2 10 2 2 2 2 9 9\ncpu10 1 1 1 1000 1 1 1 1 9 9\nintr 7\n";
        assert_eq!(processor_time(stat, &[1]), Some((12, 24)));
        assert_eq!(processor_time(stat, &[0, 10]), Some((1102, 1114)));
        assert_eq!(processor_time(stat, &[0, 2]), None);
        for broken in ["", "cpu0 1 2 3 4\n", "cpu0 1 2 3 x 5 6 7 8\n"] {
            assert_eq!(processor_time(broken, &[0]), None, "{broken:?}");
        }
    }

    #[test]
    fn only_free_processors_voco_may_use_count() {
        let before = "cpu0 9 0 0 50 5 0 0 0\ncpu1 9 0 0 50 5 0 0 0\n\
                      cpu2 9 0 0 50 5 0 0 0\ncpu3 9 0 0 50 5 0 0 0\n";
        // Other programs hold the first two for all of the 20 ticks.
        let after = "cpu0 29 0 0 50 5 0 0 0\ncpu1 9 0 20 50 5 0 0 0\n\
                     cpu2 9 0 0 68 7 0 0 0\ncpu3 9 0 0 70 5 0 0 0\n";
        for (allowed, free) in [
            (&[0, 1, 2, 3][..], 2.0),
            (&[0, 1, 2], 1.0),
            (&[2, 3], 2.0),
            (&[1], 0.0),
        ] {
            assert_eq!(free_between(before, after, allowed), Some(free));
        }
        assert_eq!(free_between(before, before, &[0]), None);
        assert_eq!(free_between(after, before, &[0]), None);
    }

    #[test]
    fn a_look_at_this_computer_counts_the_processors_this_thread_may_use() {
        let all = allowed_processors();
        let look = Duration::from_millis(50);
        let free = free_processors(&all, look).unwrap();
        assert!((0.0..=all.len() as f64).contains(&free), "{free}");

        let last = *all.last().unwrap();
        // SAFETY: as in allowed_processors. It binds this test's thread only.
        unsafe {
            let mut one: libc::cpu_set_t = std::mem::zeroed();
            libc::CPU_SET(last, &mut one);
            assert_eq!(libc::sched_setaffinity(0, size_of_val(&one), &one), 0);
        }
        assert_eq!(allowed_processors(), [last]);
    }
}
