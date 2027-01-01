//! The modifiers held on KDE Plasma, as KWin tells them.
//!
//! A Wayland compositor tells a program nothing of the keyboard while
//! another window has the focus. So where VOCO can read no keyboard under
//! `/dev/input`, it couldn't tell that a modifier was down as its own
//! keyboard typed: its Shift+Insert became another chord, which pastes
//! nothing while VOCO counts the words as typed (#390). From Plasma 6.3,
//! KWin tells a program which modifiers are down through
//! `org_kde_kwin_keystate`, version 5: never a key, only whether Shift,
//! Control, Alt, Meta and AltGr are pressed, latched or locked. Before
//! Plasma 6.6, KWin offers that interface only to a program whose desktop
//! entry asks for it, as VOCO.desktop does with `X-KDE-Wayland-Interfaces`.
//!
//! KWin sends every modifier's state at each change to each object of the
//! interface, unasked, and keeps an object the program gives back: it has
//! no handler for the interface's `destroy`, so the object's id is never
//! free again and its events keep coming. So VOCO makes one object, on one
//! connection (wayland_wire.rs), at the first paste that asks, and a thread
//! of its own reads what KWin sends from then on and keeps the last state.
//! A paste reads that, and asks KWin nothing. A connection nobody read
//! would fill, and KWin would close it. A compositor that doesn't offer the
//! interface is asked no more by this process; a connection that failed or
//! ended is opened again, at most every few seconds.

use std::io;
use std::sync::{Arc, Mutex, MutexGuard};
use std::time::{Duration, Instant};

use crate::wayland_wire::{invalid, Event, Wire, FIRST_OBJECT};

const INTERFACE: &str = "org_kde_kwin_keystate";
/// The first version that names the modifiers and says when one is pressed.
const MODIFIERS_VERSION: u32 = 5;
/// VOCO's one object of the interface.
const KEYSTATE: u32 = FIRST_OBJECT;
/// How long after a connection failed or ended VOCO opens the next.
const RETRY_AFTER: Duration = Duration::from_secs(5);

// The protocol's keys, after Caps Lock, Num Lock and Scroll Lock.
const ALT: u32 = 3;
const CONTROL: u32 = 4;
const SHIFT: u32 = 5;
const META: u32 = 6;
const ALTGR: u32 = 7;
/// The state of a key that is neither pressed, latched nor locked.
const UNLOCKED: u32 = 0;

/// Which modifiers are down, as far as a paste's keys care.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct Held {
    shift: bool,
    /// Control, Alt, Meta or AltGr.
    other: bool,
}

/// What KWin last said of each of the five modifiers, from Alt to AltGr:
/// whether it is down, or nothing yet.
#[derive(Debug, Default, Clone, Copy, PartialEq, Eq)]
struct Modifiers([Option<bool>; 5]);

impl Modifiers {
    /// Takes in the object's stateChanged events, in order.
    fn note(&mut self, events: &[Event]) {
        let states = events
            .iter()
            .filter(|event| (event.object, event.opcode) == (KEYSTATE, 0))
            .filter_map(|event| event.uint(0).zip(event.uint(1)));
        for (key, state) in states {
            if let Some(modifier) = key
                .checked_sub(ALT)
                .and_then(|index| self.0.get_mut(index as usize))
            {
                *modifier = Some(state != UNLOCKED);
            }
        }
    }

    /// `None` until KWin has named all five.
    fn held(&self) -> Option<Held> {
        let is_down = |key: u32| self.0[(key - ALT) as usize];
        Some(Held {
            shift: is_down(SHIFT)?,
            other: is_down(CONTROL)? | is_down(ALT)? | is_down(META)? | is_down(ALTGR)?,
        })
    }
}

/// What the listening thread keeps: the modifiers, or `None` once KWin's
/// connection has ended.
type Said = Arc<Mutex<Option<Modifiers>>>;

/// Whether this process hears KWin.
enum Source {
    Unasked,
    /// No compositor to ask, or one that doesn't offer the interface.
    Absent,
    Listening(Said),
    /// The connection failed or ended, as VOCO saw at this time.
    Ended(Instant),
}

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

fn source() -> MutexGuard<'static, Source> {
    static SOURCE: Mutex<Source> = Mutex::new(Source::Unasked);
    lock(&SOURCE)
}

/// The name of the interface's global, where the compositor offers a
/// version that names the modifiers.
fn offered(wire: &Wire) -> Option<u32> {
    wire.global(INTERFACE)
        .filter(|(_, version)| *version >= MODIFIERS_VERSION)
        .map(|(name, _)| name)
}

/// A connection to a compositor that offers the interface, with the name of
/// its global.
fn open() -> io::Result<Option<(Wire, u32)>> {
    let mut wire = Wire::connect()?;
    wire.list_globals()?;
    Ok(offered(&wire).map(|name| (wire, name)))
}

/// Makes VOCO's object, asks KWin once for every state, which it doesn't
/// send unasked before the first change, and leaves the connection to a
/// thread that keeps what KWin says from then on.
fn listen(mut wire: Wire, name: u32) -> io::Result<Said> {
    wire.bind(name, INTERFACE, MODIFIERS_VERSION, KEYSTATE)?;
    // org_kde_kwin_keystate.fetchStates
    wire.send(KEYSTATE, 0, &[])?;
    let mut modifiers = Modifiers::default();
    modifiers.note(&wire.settle()?);
    if modifiers.held().is_none() {
        return Err(invalid("KWin named too few modifiers"));
    }
    let said = Arc::new(Mutex::new(Some(modifiers)));
    let kept = Arc::clone(&said);
    std::thread::Builder::new()
        .name("voco-kwin-modifiers".into())
        .spawn(move || {
            let ended = wire.listen(|events| {
                if let Some(modifiers) = &mut *lock(&kept) {
                    modifiers.note(events);
                }
            });
            log::warn!("KWin no longer tells VOCO which modifiers are held: {ended}");
            *lock(&kept) = None;
        })?;
    Ok(said)
}

fn read() -> Option<Held> {
    // A strict snap types through GNOME alone and asks no other compositor.
    read_from(&mut source(), || {
        if crate::confinement::is_snap() {
            Ok(None)
        } else {
            open()
        }
    })
}

fn read_from(
    source: &mut Source,
    open: impl FnOnce() -> io::Result<Option<(Wire, u32)>>,
) -> Option<Held> {
    if let Source::Listening(said) = &*source {
        if let Some(modifiers) = *lock(said) {
            return modifiers.held();
        }
        *source = Source::Ended(Instant::now());
    }
    match *source {
        Source::Unasked => {}
        Source::Ended(at) if at.elapsed() >= RETRY_AFTER => {}
        _ => return None,
    }
    let listening = match open() {
        Ok(Some((wire, name))) => listen(wire, name),
        Ok(None) => {
            *source = Source::Absent;
            return None;
        }
        Err(error) => Err(error),
    };
    match listening {
        Ok(said) => {
            log::info!("KWin tells VOCO which modifiers are held");
            let held = lock(&said).and_then(|modifiers| modifiers.held());
            *source = Source::Listening(said);
            held
        }
        Err(error) => {
            // Any compositor that didn't answer, or no display to ask, not only KWin.
            log::warn!("The compositor didn't say which modifiers are held: {error}");
            // A refusal is final, and so is no compositor to ask; a
            // connection that failed is opened again.
            *source = match error.kind() {
                io::ErrorKind::PermissionDenied | io::ErrorKind::NotFound => Source::Absent,
                _ => Source::Ended(Instant::now()),
            };
            None
        }
    }
}

/// Whether Shift, Control, Alt, Meta or AltGr is down; `None` where KWin
/// doesn't say.
pub fn modifiers_held() -> Option<bool> {
    read().map(|held| held.shift || held.other)
}

/// The same without Shift, for the read between VOCO's own Shift and its
/// Insert: KWin counts every keyboard's keys, VOCO's among them.
pub fn modifiers_held_besides_shift() -> Option<bool> {
    read().map(|held| held.other)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::wayland_wire::stand_in::{self, Served};
    use crate::wayland_wire::Arg;
    use std::sync::mpsc;

    const PRESSED: u32 = 3;
    const LATCHED: u32 = 1;
    const PATIENCE: Duration = Duration::from_secs(5);

    /// Keys with their states, as KWin sends them.
    type States = Vec<(u32, u32)>;

    /// Every state KWin sends at once: Scroll Lock, the five modifiers, Caps
    /// Lock and Num Lock, in its order.
    fn states(down: &[(u32, u32)]) -> States {
        [2, ALT, SHIFT, CONTROL, META, ALTGR, 0, 1]
            .into_iter()
            .map(|key| {
                let state = down.iter().find(|(named, _)| *named == key);
                (key, state.map_or(UNLOCKED, |(_, state)| *state))
            })
            .collect()
    }

    fn events(states: &[(u32, u32)]) -> Vec<Event> {
        states
            .iter()
            .map(|(key, state)| Event::of(KEYSTATE, 0, &[*key, *state]))
            .collect()
    }

    fn held_in(states: &[(u32, u32)]) -> Option<Held> {
        let mut modifiers = Modifiers::default();
        modifiers.note(&events(states));
        modifiers.held()
    }

    /// A stand-in KWin: it answers the one fetchStates with `first`, then
    /// sends each of the test's changes unasked, and closes once the test
    /// has no more. It takes no other request.
    fn kwin(first: States) -> (Wire, mpsc::Sender<States>, std::thread::JoinHandle<()>) {
        let (change, changes) = mpsc::channel::<States>();
        let (wire, served) = stand_in::compositor(vec![(21, INTERFACE, 5)], move |mut served| {
            let send = |served: &mut Served, states: States| {
                for (key, state) in states {
                    served.event(KEYSTATE, 0, &[Arg::Uint(key), Arg::Uint(state)]);
                }
            };
            let bind = served.next_request().unwrap();
            let (name, interface, version, id) = Served::bound(&bind).unwrap();
            assert_eq!(
                (name, interface.as_str(), version, id),
                (21, INTERFACE, MODIFIERS_VERSION, KEYSTATE)
            );
            // KWin sends nothing before it is asked.
            let fetch = served.next_request().unwrap();
            assert_eq!((fetch.object, fetch.opcode), (KEYSTATE, 0));
            send(&mut served, first);
            served.wait_at_most(Duration::from_millis(5));
            loop {
                match changes.try_recv() {
                    Ok(states) => send(&mut served, states),
                    Err(mpsc::TryRecvError::Empty) => {}
                    Err(mpsc::TryRecvError::Disconnected) => break,
                }
                // Answers the sync after fetchStates; nothing else may come.
                let request = served.next_request();
                assert!(request.is_none(), "KWin was asked again: {request:?}");
            }
        });
        (wire, change, served)
    }

    /// Waits until the listener has what the test expects.
    fn wait_for(said: &Said, wanted: Option<Held>) {
        let deadline = Instant::now() + PATIENCE;
        loop {
            let held = lock(said).and_then(|modifiers| modifiers.held());
            if held == wanted {
                return;
            }
            assert!(Instant::now() < deadline, "still {held:?}, not {wanted:?}");
            std::thread::sleep(Duration::from_millis(2));
        }
    }

    #[test]
    fn kwin_is_asked_once_and_heard_from_then_on() {
        let (mut wire, change, served) = kwin(states(&[(META, PRESSED)]));
        wire.list_globals().unwrap();
        let name = offered(&wire).unwrap();
        let said = listen(wire, name).unwrap();
        let held = |shift, other| Some(Held { shift, other });
        // What KWin answered is known at once.
        assert_eq!(lock(&said).unwrap().held(), held(false, true));
        change.send(states(&[(SHIFT, PRESSED)])).unwrap();
        wait_for(&said, held(true, false));
        change
            .send(states(&[(SHIFT, PRESSED), (CONTROL, PRESSED)]))
            .unwrap();
        wait_for(&said, held(true, true));
        change.send(states(&[])).unwrap();
        wait_for(&said, held(false, false));
        // KWin closes: nothing is known any more.
        drop(change);
        served.join().unwrap();
        wait_for(&said, None);
        assert_eq!(*lock(&said), None);
    }

    #[test]
    fn a_kwin_before_the_modifiers_version_is_not_asked() {
        for (version, name) in [(1, None), (4, None), (5, Some(21)), (6, Some(21))] {
            let (mut wire, served) =
                stand_in::compositor(vec![(21, INTERFACE, version)], |mut served| {
                    assert!(served.next_request().is_none());
                });
            wire.list_globals().unwrap();
            assert_eq!(offered(&wire), name, "version {version}");
            drop(wire);
            served.join().unwrap();
        }
        // Another compositor offers no such interface.
        let (mut wire, served) = stand_in::compositor(vec![(11, "wl_seat", 9)], |mut served| {
            assert!(served.next_request().is_none());
        });
        wire.list_globals().unwrap();
        assert_eq!(offered(&wire), None);
        drop(wire);
        served.join().unwrap();
    }

    #[test]
    fn a_kwin_that_did_not_answer_is_asked_again_and_one_without_the_interface_never() {
        let failed = |kind| move || Err(io::Error::new(kind, "no answer"));
        let never = || -> io::Result<Option<(Wire, u32)>> { panic!("asked again") };
        let long_ago = Instant::now().checked_sub(RETRY_AFTER).unwrap();
        // KWin was busy for longer than VOCO waits, at the first paste.
        let mut source = Source::Unasked;
        assert_eq!(
            read_from(&mut source, failed(io::ErrorKind::TimedOut)),
            None
        );
        // The next pastes don't wait for it again at once.
        assert_eq!(read_from(&mut source, never), None);
        assert!(matches!(source, Source::Ended(_)), "KWin is given up");
        // Later it is asked again, and heard.
        source = Source::Ended(long_ago);
        let (mut wire, change, served) = kwin(states(&[(META, PRESSED)]));
        wire.list_globals().unwrap();
        let name = offered(&wire).unwrap();
        let held = read_from(&mut source, || Ok(Some((wire, name))));
        assert!(held.is_some_and(|held| held.other));
        drop(change);
        served.join().unwrap();
        // No interface, no compositor to ask, or a refusal: that is final.
        for refusal in [
            None,
            Some(io::ErrorKind::NotFound),
            Some(io::ErrorKind::PermissionDenied),
        ] {
            let mut source = Source::Ended(long_ago);
            let opened = || refusal.map_or(Ok(None), |kind| Err(io::Error::new(kind, "no")));
            assert_eq!(read_from(&mut source, opened), None);
            assert!(
                matches!(source, Source::Absent),
                "{refusal:?} is asked again"
            );
        }
    }

    #[test]
    fn a_kwin_that_names_no_modifier_is_not_listened_to() {
        let (mut wire, change, served) = kwin(vec![(0, 0), (1, 0), (2, 0)]);
        wire.list_globals().unwrap();
        let name = offered(&wire).unwrap();
        let error = listen(wire, name).unwrap_err();
        assert_eq!(error.kind(), io::ErrorKind::InvalidData);
        drop(change);
        served.join().unwrap();
    }

    /// The by-hand check against the KWin `WAYLAND_DISPLAY` names: prints
    /// what it says for five seconds, for a person or a script pressing
    /// modifiers meanwhile.
    #[test]
    #[ignore = "needs a running KWin that offers the interface to this program"]
    fn a_real_kwin_says_which_modifiers_are_held() {
        let (wire, name) = open().unwrap().expect("KWin offers no key state here");
        let said = listen(wire, name).unwrap();
        let mut last = None;
        let until = Instant::now() + PATIENCE;
        while Instant::now() < until {
            let now = lock(&said).expect("KWin closed the connection").held();
            if now != last {
                println!("kwin: {now:?}");
                last = now;
            }
            std::thread::sleep(Duration::from_millis(1));
        }
    }

    #[test]
    fn a_modifier_is_down_while_pressed_latched_or_locked() {
        assert_eq!(
            held_in(&states(&[])),
            Some(Held {
                shift: false,
                other: false
            })
        );
        for key in [CONTROL, ALT, META, ALTGR] {
            for state in [PRESSED, LATCHED, 2] {
                assert_eq!(
                    held_in(&states(&[(key, state)])),
                    Some(Held {
                        shift: false,
                        other: true
                    }),
                    "key {key} in state {state}"
                );
            }
        }
        assert_eq!(
            held_in(&states(&[(SHIFT, PRESSED)])),
            Some(Held {
                shift: true,
                other: false
            })
        );
        // The locks are no modifier of a chord.
        assert_eq!(
            held_in(&states(&[(0, 2), (1, 2), (2, 2)])),
            held_in(&states(&[]))
        );
    }

    #[test]
    fn the_last_state_named_counts_and_too_few_modifiers_are_no_answer() {
        let mut changed = states(&[(META, PRESSED)]);
        changed.push((META, UNLOCKED));
        assert_eq!(held_in(&changed), held_in(&states(&[])));
        // A KWin before version 5 names only the locks.
        assert_eq!(held_in(&[(0, 0), (1, 0), (2, 0)]), None);
        let without_altgr: Vec<_> = states(&[])
            .into_iter()
            .filter(|(key, _)| *key != ALTGR)
            .collect();
        assert_eq!(held_in(&without_altgr), None);
        // Another object's events say nothing.
        let mut modifiers = Modifiers::default();
        let others: Vec<_> = states(&[(META, PRESSED)])
            .iter()
            .map(|(key, state)| Event::of(KEYSTATE + 1, 0, &[*key, *state]))
            .collect();
        modifiers.note(&others);
        assert_eq!(modifiers, Modifiers::default());
    }
}
