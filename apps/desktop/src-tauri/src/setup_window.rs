//! Whether setup is in front of the person, which VOCO's notices about a
//! start wait for.
//!
//! Twenty seconds after a start VOCO says when its shortcut reaches nothing
//! and when it has nothing in the top bar. On a new computer both came down
//! over setup's window, often during the voice test, although setup's last
//! screen says what they say, in its place and with what to do. So they wait
//! while setup is open. Once the person has finished it, they have read that
//! screen. Someone who puts setup away unfinished never sees it, and gets the
//! notices then.

use std::sync::{Condvar, Mutex, PoisonError};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Setup {
    /// Finished before this start.
    Behind,
    /// Unfinished, and its window hasn't come up yet. The renderer hides the
    /// window as it loads, before it opens setup: nobody put anything away.
    Opening,
    Open,
    /// Unfinished, and the person hid its window.
    PutAway,
    /// Finished since VOCO started: the person has seen its last screen.
    Finished,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Event {
    /// The settings were saved, with setup finished or, as after Run setup
    /// again or a reset, not.
    Saved {
        finished: bool,
    },
    Shown,
    Hidden,
    /// VOCO gave up on the window, and no page shows setup or hides it.
    Gone,
}

fn step(setup: Setup, event: Event) -> Setup {
    match (setup, event) {
        (Setup::Behind | Setup::Finished, Event::Saved { finished: false }) => Setup::Opening,
        (Setup::Opening | Setup::Open | Setup::PutAway, Event::Saved { finished: true }) => {
            Setup::Finished
        }
        (Setup::Opening | Setup::PutAway, Event::Shown) => Setup::Open,
        (Setup::Open, Event::Hidden) | (Setup::Opening | Setup::Open, Event::Gone) => {
            Setup::PutAway
        }
        (unchanged, _) => unchanged,
    }
}

/// What the notices do: nothing while setup is in front of the person, else
/// whether its last screen was seen since VOCO started.
fn seen_last_screen(setup: Setup) -> Option<bool> {
    match setup {
        Setup::Opening | Setup::Open => None,
        Setup::Behind | Setup::PutAway => Some(false),
        Setup::Finished => Some(true),
    }
}

static SETUP: Mutex<Setup> = Mutex::new(Setup::Behind);
static CHANGED: Condvar = Condvar::new();

fn note(event: Event) {
    let mut setup = SETUP.lock().unwrap_or_else(PoisonError::into_inner);
    *setup = step(*setup, event);
    CHANGED.notify_all();
}

/// Settings were read at startup or saved.
pub(crate) fn settings(finished: bool) {
    note(Event::Saved { finished });
}

/// VOCO presented its window.
pub(crate) fn shown() {
    note(Event::Shown);
}

/// The renderer put the window away.
pub(crate) fn hidden() {
    note(Event::Hidden);
}

/// VOCO gave up on its window.
pub(crate) fn gone() {
    note(Event::Gone);
}

/// Waits while setup is in front of the person. Returns whether they have
/// seen its last screen since VOCO started.
pub(crate) fn wait() -> bool {
    let mut setup = SETUP.lock().unwrap_or_else(PoisonError::into_inner);
    loop {
        if let Some(seen) = seen_last_screen(*setup) {
            return seen;
        }
        setup = CHANGED.wait(setup).unwrap_or_else(PoisonError::into_inner);
    }
}

#[cfg(test)]
mod tests {
    use super::{hidden, seen_last_screen, settings, shown, step, wait, Event, Setup};
    use std::sync::mpsc::{channel, RecvTimeoutError::Timeout};
    use std::time::Duration;

    fn after(setup: Setup, events: &[Event]) -> Option<bool> {
        seen_last_screen(
            events
                .iter()
                .fold(setup, |setup, event| step(setup, *event)),
        )
    }

    const UNFINISHED: Event = Event::Saved { finished: false };
    const FINISHED: Event = Event::Saved { finished: true };

    #[test]
    fn a_start_with_setup_finished_waits_for_nothing() {
        assert_eq!(after(Setup::Behind, &[]), Some(false));
        // Nor do the popover and Settings, or a setting saved there.
        assert_eq!(
            after(
                Setup::Behind,
                &[FINISHED, Event::Hidden, Event::Shown, FINISHED]
            ),
            Some(false)
        );
    }

    #[test]
    fn a_first_start_waits_until_setup_is_finished_or_put_away() {
        // The renderer hides the window as it loads, before setup opens.
        assert_eq!(after(Setup::Behind, &[UNFINISHED, Event::Hidden]), None);
        let open = [UNFINISHED, Event::Hidden, Event::Shown];
        assert_eq!(after(Setup::Behind, &open), None);
        // Its choices save before it is finished.
        assert_eq!(
            after(Setup::Behind, &[&open[..], &[UNFINISHED]].concat()),
            None
        );
        // Finished: its last screen has said it, whatever opens or closes next.
        let finished = [&open[..], &[FINISHED, Event::Hidden]].concat();
        assert_eq!(after(Setup::Behind, &finished), Some(true));
        assert_eq!(
            after(
                Setup::Behind,
                &[&finished[..], &[Event::Shown, FINISHED]].concat()
            ),
            Some(true)
        );
        // Put away unfinished: nobody has said it. Opened again, setup may yet.
        let away = [&open[..], &[Event::Hidden]].concat();
        assert_eq!(after(Setup::Behind, &away), Some(false));
        assert_eq!(
            after(Setup::Behind, &[&away[..], &[Event::Shown]].concat()),
            None
        );
    }

    #[test]
    fn a_window_voco_gave_up_on_ends_the_wait() {
        // Whether setup was open or still to open: no page comes to end it.
        let open = [UNFINISHED, Event::Hidden, Event::Shown];
        for before in [&open[..], &open[..1]] {
            assert_eq!(after(Setup::Behind, before), None);
            assert_eq!(
                after(Setup::Behind, &[before, &[Event::Gone]].concat()),
                Some(false)
            );
        }
    }

    #[test]
    fn a_notice_waits_for_setup_and_then_comes() {
        let notice = |then: fn()| {
            let (send, said) = channel();
            std::thread::spawn(move || send.send(wait()));
            assert_eq!(said.recv_timeout(Duration::from_millis(50)), Err(Timeout));
            then();
            said.recv_timeout(Duration::from_secs(5))
        };
        settings(false);
        hidden();
        shown();
        assert_eq!(notice(hidden), Ok(false));
        shown();
        assert_eq!(notice(|| settings(true)), Ok(true));
    }

    #[test]
    fn setup_run_again_is_in_front_again() {
        assert_eq!(after(Setup::Behind, &[Event::Shown, UNFINISHED]), None);
        assert_eq!(
            after(
                Setup::Behind,
                &[Event::Shown, UNFINISHED, Event::Shown, FINISHED]
            ),
            Some(true)
        );
    }
}
