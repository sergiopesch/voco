//! The chords that fix a text by keys (fix_keys.rs), as key events, for each
//! of VOCO's keyboards. A paste is Shift+Insert and has its own gesture
//! (virtual_keyboard.rs); these are the only other keys VOCO ever sends, and
//! only for a fix.

use evdev::KeyCode;

use crate::fix_keys::Chord;

/// After a run, and within a long one. A key the person presses while VOCO
/// holds Control would be a shortcut, such as Ctrl+W, and one pressed while a
/// page is selected would replace the page, so a run goes out as one burst. A
/// long one still needs pauses, longer on the kernel's keyboard
/// (virtual_keyboard.rs).
pub(crate) const GAP: std::time::Duration = std::time::Duration::from_millis(1);

/// So many presses without a pause: half of what the kernel keeps for a
/// compositor that hasn't read them.
pub(crate) const AT_ONCE: usize = 8;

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

/// Sends the chords through `emit`, each modifier down only for its own chord.
/// `other_held` says whether a modifier is down that isn't this chord's own;
/// it is asked with the chord's modifiers down, just before its key, and then
/// the rest isn't sent: Super would make Shift+Page Up move a window. True
/// when every key went out.
pub(crate) fn send(
    chords: &[Chord],
    mut emit: impl FnMut(KeyCode, i32) -> Result<(), String>,
    other_held: impl Fn(&[KeyCode]) -> Option<bool>,
    gap: impl Fn(),
) -> bool {
    let mut presses = 0;
    for chord in chords {
        let (modifiers, key, times) = chord.keys();
        let mut sent = true;
        for modifier in modifiers {
            sent = sent && emit(*modifier, 1).is_ok();
        }
        sent = sent && other_held(modifiers) != Some(true);
        for _ in 0..times {
            sent = sent && emit(key, 1).is_ok() && emit(key, 0).is_ok();
            presses += 1;
            if sent && presses % AT_ONCE == 0 {
                gap();
            }
        }
        for modifier in modifiers.iter().rev() {
            sent = emit(*modifier, 0).is_ok() && sent;
        }
        if !sent {
            gap();
            return false;
        }
    }
    gap();
    true
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::cell::{Cell, RefCell};

    fn sent(chords: &[Chord], held_at: usize) -> (bool, Vec<(KeyCode, i32)>) {
        let (keys, asked) = (RefCell::new(Vec::new()), Cell::new(0));
        let all = send(
            chords,
            |key, value| {
                keys.borrow_mut().push((key, value));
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
            let (all, keys) = sent(&[chord], 0);
            assert!(all);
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

    #[test]
    fn a_modifier_that_goes_down_stops_the_rest() {
        let (all, keys) = sent(&[Chord::Up(1), Chord::Copy, Chord::Right], 2);
        assert!(!all);
        assert_eq!(
            keys[4..],
            [(KeyCode::KEY_LEFTCTRL, 1), (KeyCode::KEY_LEFTCTRL, 0)]
        );
    }
}
