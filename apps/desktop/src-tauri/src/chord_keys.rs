//! The chords that fix a text by keys (fix_keys.rs), as key events, for each
//! of VOCO's keyboards. A paste is Shift+Insert and has its own gesture
//! (virtual_keyboard.rs); these are the only other keys VOCO ever sends, and
//! only for a fix.

use evdev::KeyCode;

use crate::fix_keys::Chord;

/// Between the bursts of a long run, and after each run. A key the person
/// presses while VOCO holds Control would be a shortcut, such as Ctrl+W, and one
/// pressed while a page is selected would replace the page. So a keyboard gets a
/// burst as one piece, which no other key can come between. A longer run needs
/// pauses: the kernel keeps 64 events, two for each key that goes down or up, for
/// a compositor that hasn't read them, and drops them all when more come. Its
/// keyboard waits longer (virtual_keyboard.rs).
pub(crate) const GAP: std::time::Duration = std::time::Duration::from_millis(1);

/// The most keys going down or up in one burst.
pub(crate) const BURST: usize = 30;

/// A key that goes down (1) or up (0).
pub(crate) type Press = (KeyCode, i32);

/// Every key a chord may use, for a keyboard that declares its keys.
pub(crate) const KEYS: [KeyCode; 8] = [
    KeyCode::KEY_LEFTSHIFT,
    KeyCode::KEY_LEFTCTRL,
    KeyCode::KEY_INSERT,
    KeyCode::KEY_PAGEUP,
    KeyCode::KEY_PAGEDOWN,
    KeyCode::KEY_HOME,
    KeyCode::KEY_LEFT,
    KeyCode::KEY_RIGHT,
];

impl Chord {
    /// Its modifiers, its key, and how often the key is pressed.
    pub(crate) fn keys(self) -> (&'static [KeyCode], KeyCode, usize) {
        const SHIFT: &[KeyCode] = &[KeyCode::KEY_LEFTSHIFT];
        const CONTROL: &[KeyCode] = &[KeyCode::KEY_LEFTCTRL];
        const BOTH: &[KeyCode] = &[KeyCode::KEY_LEFTCTRL, KeyCode::KEY_LEFTSHIFT];
        match self {
            Self::Up(times) => (SHIFT, KeyCode::KEY_PAGEUP, times),
            Self::Down(times) => (SHIFT, KeyCode::KEY_PAGEDOWN, times),
            Self::Home => (SHIFT, KeyCode::KEY_HOME, 1),
            Self::Copy => (CONTROL, KeyCode::KEY_INSERT, 1),
            Self::Right => (&[], KeyCode::KEY_RIGHT, 1),
            Self::Words(times) => (BOTH, KeyCode::KEY_LEFT, times),
            Self::Back(times) => (SHIFT, KeyCode::KEY_LEFT, times),
            Self::Forth(times) => (SHIFT, KeyCode::KEY_RIGHT, times),
        }
    }

    /// Its name for the GNOME companion (paster.js), which presses no key more
    /// than MOST_TIMES in one: more go as several.
    pub(crate) fn wire(self) -> String {
        const MOST_TIMES: usize = 200;
        match self {
            Self::Back(times) if times > MOST_TIMES => {
                format!(
                    "back*{MOST_TIMES} {}",
                    Self::Back(times - MOST_TIMES).wire()
                )
            }
            Self::Forth(times) if times > MOST_TIMES => {
                format!(
                    "forth*{MOST_TIMES} {}",
                    Self::Forth(times - MOST_TIMES).wire()
                )
            }
            Self::Up(times) => format!("up*{times}"),
            Self::Down(times) => format!("down*{times}"),
            Self::Home => "home".into(),
            Self::Copy => "copy".into(),
            Self::Right => "right".into(),
            Self::Words(times) => format!("words*{times}"),
            Self::Back(times) => format!("back*{times}"),
            Self::Forth(times) => format!("forth*{times}"),
        }
    }
}

/// The chords as bursts that each start and end with every key up: as many
/// chords as fit, and a chord with more presses in parts. The same one more than
/// once in a row holds its modifiers down meanwhile.
fn bursts(chords: &[Chord]) -> Vec<(&'static [KeyCode], Vec<Press>)> {
    let mut bursts: Vec<(&'static [KeyCode], Vec<Press>)> = Vec::new();
    for same in
        chords.chunk_by(|one, next| one.keys().1 == next.keys().1 && one.keys().0 == next.keys().0)
    {
        let (modifiers, key, _) = same[0].keys();
        let mut left: usize = same.iter().map(|chord| chord.keys().2).sum();
        let most = (BURST - 2 * modifiers.len()) / 2;
        while left > 0 {
            let times = left.min(most);
            left -= times;
            let mut presses: Vec<Press> = modifiers.iter().map(|key| (*key, 1)).collect();
            presses.extend((0..times).flat_map(|_| [(key, 1), (key, 0)]));
            presses.extend(modifiers.iter().rev().map(|key| (*key, 0)));
            match bursts.last_mut() {
                Some((_, last)) if last.len() + presses.len() <= BURST => last.extend(presses),
                _ => bursts.push((modifiers, presses)),
            }
        }
    }
    bursts
}

/// Sends the chords through `emit`, each burst as one piece. `other_held` says
/// whether a modifier is down that isn't VOCO's; it is asked just before each
/// burst, and then the rest isn't sent: Super would make Shift+Page Up move a
/// window. It gets the modifiers of the burst before, which the desktop may not
/// have seen go up yet. True when every key went out.
pub(crate) fn send(
    chords: &[Chord],
    mut emit: impl FnMut(&[Press]) -> Result<(), String>,
    other_held: impl Fn(&[KeyCode]) -> Option<bool>,
    gap: impl Fn(),
) -> bool {
    let mut before: &[KeyCode] = &[];
    for (modifiers, burst) in bursts(chords) {
        if other_held(before) == Some(true) || emit(&burst).is_err() {
            return false;
        }
        before = modifiers;
        gap();
    }
    true
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::{Cell, RefCell};

    fn sent(chords: &[Chord], held_at: usize) -> (bool, Vec<Vec<Press>>) {
        let (keys, asked) = (RefCell::new(Vec::new()), Cell::new(0));
        let all = send(
            chords,
            |burst| {
                keys.borrow_mut().push(burst.to_vec());
                Ok(())
            },
            |_| {
                asked.set(asked.get() + 1);
                Some(asked.get() == held_at)
            },
            || {},
        );
        (all, keys.into_inner())
    }

    #[test]
    fn each_chord_presses_and_releases_only_its_own_keys() {
        for chord in [
            Chord::Up(2),
            Chord::Down(1),
            Chord::Home,
            Chord::Copy,
            Chord::Right,
            Chord::Words(3),
            Chord::Back(2),
            Chord::Forth(1),
        ] {
            let (modifiers, key, times) = chord.keys();
            let (all, bursts) = sent(&[chord], 0);
            assert!(all && bursts.len() == 1);
            let keys = &bursts[0];
            assert_eq!(keys.len(), 2 * (modifiers.len() + times));
            for (index, (code, value)) in keys.iter().enumerate() {
                assert!(KEYS.contains(code));
                let down = keys[..=index]
                    .iter()
                    .filter(|(other, _)| other == code)
                    .map(|(_, value)| 2 * value - 1)
                    .sum::<i32>();
                assert_eq!(down, *value, "{chord:?} leaves {code:?} down");
            }
            assert!(keys.contains(&(key, 1)));
        }
        // Never a key that submits, deletes or cuts.
        for key in [
            KeyCode::KEY_ENTER,
            KeyCode::KEY_DELETE,
            KeyCode::KEY_BACKSPACE,
            KeyCode::KEY_C,
        ] {
            assert!(!KEYS.contains(&key));
        }
    }

    #[test]
    fn the_companion_is_asked_for_no_more_than_it_presses() {
        assert_eq!(Chord::Back(200).wire(), "back*200");
        assert_eq!(Chord::Back(450).wire(), "back*200 back*200 back*50");
        assert_eq!(Chord::Forth(201).wire(), "forth*200 forth*1");
    }

    /// What selects a page also lets go of it in one piece, so no key of the
    /// person's can come between.
    #[test]
    fn a_page_is_selected_copied_and_let_go_of_in_one_piece() {
        for (up, end) in [
            (Chord::Up(1), Chord::Down(1)),
            (Chord::Up(4), Chord::Down(4)),
            (Chord::Up(8), Chord::Right),
        ] {
            let (all, bursts) = sent(&[up, Chord::Copy, end], 0);
            assert!(all && bursts.len() == 1, "{up:?} {end:?}");
        }
        // As an editor that follows late is asked.
        let copies = [Chord::Copy; 3];
        for (up, end) in [(Chord::Up(4), Chord::Down(4)), (Chord::Up(9), Chord::Right)] {
            assert_eq!(sent(&[&[up], &copies[..], &[end]].concat(), 0).1.len(), 1);
        }
        let qt = [Chord::Up(2), Chord::Home, Chord::Copy, Chord::Right];
        assert_eq!(sent(&qt, 0).1.len(), 1);
    }

    #[test]
    fn a_long_run_goes_out_in_bursts_the_kernel_keeps() {
        for chord in [Chord::Back(300), Chord::Words(40), Chord::Up(16)] {
            let (modifiers, key, times) = chord.keys();
            let (all, bursts) = sent(&[chord, Chord::Copy], 0);
            assert!(all);
            let presses = bursts.iter().flatten().filter(|press| **press == (key, 1));
            assert_eq!(presses.count(), times);
            for burst in &bursts {
                assert!(burst.len() <= BURST);
                // Between bursts every key is up.
                for modifier in modifiers {
                    let sum = |value| {
                        burst
                            .iter()
                            .filter(|press| **press == (*modifier, value))
                            .count()
                    };
                    assert_eq!(sum(0), sum(1));
                }
            }
        }
    }

    #[test]
    fn a_modifier_that_goes_down_stops_the_rest() {
        let run = [Chord::Back(20), Chord::Copy];
        let (all, bursts) = sent(&run, 1);
        assert!(!all && bursts.is_empty());
        let (all, bursts) = sent(&run, 2);
        assert!(!all && bursts.len() == 1);
    }
}
