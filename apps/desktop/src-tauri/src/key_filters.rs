//! Slow Keys and Bounce Keys, two accessibility settings under which a desktop
//! ignores key presses, whichever keyboard they come from.
//!
//! Slow Keys ignores a key until it has been held for a while, 300 ms unless
//! the person changes it, and VOCO holds Insert for 12 ms, or for no time at all
//! on X11 and through the GNOME companion: none of a paste's keys reached the
//! app, though every one was sent, and VOCO counted the words as typed. So VOCO
//! refuses to paste, before it copies, and says why. Holding its keys that long
//! would leave Shift down under whatever the person presses.
//!
//! Bounce Keys ignores a key pressed again too soon after it came up, 300 ms
//! as well. A paste close behind another lost its Shift, and the app got a
//! plain Insert, and so did one close behind the person's own Shift. VOCO can't
//! tell when that one came up, so each paste waits that long before its keys
//! (insertion.rs). A delay too long to wait for is refused like Slow Keys.
//! Beside a screen reader that keeps Insert (screen_reader.rs) VOCO presses it
//! twice and waits between the two as well. The second must come within the
//! keyboard's repeat delay, 500 ms on GNOME, so a longer one is refused too.
//!
//! On X11 the server ignores the keys, and says itself what is set
//! (x11_keyboard.rs). On GNOME Wayland Mutter does, by GNOME's settings, which
//! are read here. Either is read before a paste's copy: the keys themselves
//! tell nothing, since each counts as sent.

use std::time::Duration;

#[cfg(target_os = "linux")]
use webkit2gtk::gio::{self, prelude::SettingsExt};

/// How long each of VOCO's own Wayland keyboards holds Insert.
pub const KEY_HELD: Duration = Duration::from_millis(12);

/// The longest Bounce Keys delay that VOCO waits out. Stop can wait for it
/// several times over: for the paste in flight, for the last words and for the
/// space after them.
const BOUNCE_WAIT_MAX: Duration = Duration::from_secs(1);

/// Added to Bounce Keys' delay before a key that must come after it.
pub const BOUNCE_MARGIN: Duration = Duration::from_millis(20);

const BOUNCE_KEYS_BESIDE_READER: &str = "Your desktop's Bounce Keys ignores Insert for so long after it comes up that VOCO can't paste beside your screen reader. Shorten its delay in your desktop's accessibility settings and try again.";

const SLOW_KEYS: &str = "With Slow Keys on, your desktop ignores key presses as short as VOCO's, so VOCO can't paste. Turn it off in your desktop's accessibility settings and try again.";

const LONG_BOUNCE_KEYS: &str = "Your desktop's Bounce Keys ignores a key for more than a second after it comes up, so VOCO can't paste. Shorten its delay in your desktop's accessibility settings and try again.";

/// What the desktop asks of a key press.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct KeyFilters {
    /// With Slow Keys on, how long a key must be held.
    pub slow: Option<Duration>,
    /// With Bounce Keys on, how long after it came up a key is ignored.
    pub bounce: Option<Duration>,
    /// Beside a screen reader that keeps Insert, how soon after it came up it must
    /// be pressed again for the app to get it.
    pub again: Option<Duration>,
}

impl KeyFilters {
    /// Whether VOCO's keys get through, each down for `held`, after a wait that
    /// is never a long one.
    pub fn check(self, held: Duration) -> Result<(), String> {
        if self.slow.is_some_and(|slow| slow >= held) {
            return Err(SLOW_KEYS.into());
        }
        if self.bounce.is_some_and(|bounce| bounce > BOUNCE_WAIT_MAX) {
            return Err(LONG_BOUNCE_KEYS.into());
        }
        if let (Some(bounce), Some(again)) = (self.bounce, self.again) {
            if bounce + BOUNCE_MARGIN + KEY_HELD >= again {
                return Err(BOUNCE_KEYS_BESIDE_READER.into());
            }
        }
        Ok(())
    }
}

/// GNOME's, read anew each time. None on where they can't be read.
#[cfg(target_os = "linux")]
pub fn gnome() -> KeyFilters {
    settings(None).map_or_else(KeyFilters::default, |settings| read(&settings))
}

/// The same for a paste that `keeps_insert` says goes beside a screen reader that
/// keeps Insert, asked only where that matters.
#[cfg(target_os = "linux")]
pub fn gnome_beside(keeps_insert: impl FnOnce() -> bool) -> KeyFilters {
    let filters = gnome();
    KeyFilters {
        again: filters
            .bounce
            .filter(|_| keeps_insert())
            .and_then(|_| repeat_delay(None)),
        ..filters
    }
}

#[cfg(target_os = "linux")]
fn settings(backend: Option<&gio::SettingsBackend>) -> Option<gio::Settings> {
    settings_with(
        "org.gnome.desktop.a11y.keyboard",
        &[
            "slowkeys-enable",
            "slowkeys-delay",
            "bouncekeys-enable",
            "bouncekeys-delay",
        ],
        backend,
    )
}

/// GNOME's settings `schema`, where it has all of `keys`: asking for one that
/// isn't there would end VOCO.
#[cfg(target_os = "linux")]
fn settings_with(
    schema: &str,
    keys: &[&str],
    backend: Option<&gio::SettingsBackend>,
) -> Option<gio::Settings> {
    let schema = gio::SettingsSchemaSource::default()
        .and_then(|source| source.lookup(schema, true))
        .filter(|schema| keys.iter().all(|key| schema.has_key(key)))?;
    Some(gio::Settings::new_full(&schema, backend, None))
}

/// How long a key is held on GNOME before it repeats.
#[cfg(target_os = "linux")]
fn repeat_delay(backend: Option<&gio::SettingsBackend>) -> Option<Duration> {
    let settings = settings_with(
        "org.gnome.desktop.peripherals.keyboard",
        &["delay"],
        backend,
    )?;
    Some(Duration::from_millis(settings.uint("delay").into()))
}

#[cfg(target_os = "linux")]
fn read(settings: &gio::Settings) -> KeyFilters {
    let delay = |on: &str, delay: &str| {
        settings
            .boolean(on)
            .then(|| Duration::from_millis(settings.int(delay).max(0) as u64))
    };
    KeyFilters {
        slow: delay("slowkeys-enable", "slowkeys-delay"),
        bounce: delay("bouncekeys-enable", "bouncekeys-delay"),
        again: None,
    }
}

#[cfg(all(test, target_os = "linux"))]
mod tests {
    use super::*;

    #[test]
    fn slow_keys_in_gnome_settings_is_named_before_a_paste_and_bounce_keys_gives_its_delay() {
        // GNOME's own schema, which GTK's packages bring, on a backend of this
        // test's: nothing of the machine's settings is read or written.
        let settings =
            settings(Some(&gio::memory_settings_backend_new())).expect("GNOME's keyboard settings");
        assert_eq!(read(&settings), KeyFilters::default());
        assert_eq!(read(&settings).check(KEY_HELD), Ok(()));
        // The switches in GNOME Settings, under Accessibility, Typing.
        settings.set_boolean("slowkeys-enable", true).unwrap();
        let slow = read(&settings);
        assert_eq!(slow.slow, Some(Duration::from_millis(300)));
        assert_eq!(slow.check(KEY_HELD), Err(SLOW_KEYS.into()));
        // A delay that VOCO's keys outlast takes no paste away. On X11 they go down
        // and up at once.
        settings.set_int("slowkeys-delay", 5).unwrap();
        assert_eq!(read(&settings).check(KEY_HELD), Ok(()));
        assert!(read(&settings).check(Duration::ZERO).is_err());
        settings.set_boolean("slowkeys-enable", false).unwrap();
        settings.set_boolean("bouncekeys-enable", true).unwrap();
        settings.set_int("bouncekeys-delay", 500).unwrap();
        let bounce = read(&settings);
        assert_eq!(bounce.bounce, Some(Duration::from_millis(500)));
        assert_eq!((bounce.slow, bounce.check(KEY_HELD)), (None, Ok(())));
        // Every paste would wait that long, and Stop for several of them.
        settings.set_int("bouncekeys-delay", 1000).unwrap();
        assert_eq!(read(&settings).check(KEY_HELD), Ok(()));
        settings.set_int("bouncekeys-delay", 1001).unwrap();
        assert_eq!(
            read(&settings).check(KEY_HELD),
            Err(LONG_BOUNCE_KEYS.into())
        );
    }

    #[test]
    fn bounce_keys_beside_a_screen_reader_must_end_before_the_key_repeats() {
        let again = repeat_delay(Some(&gio::memory_settings_backend_new()));
        assert_eq!(again, Some(Duration::from_millis(500)));
        let filters = |bounce, again| KeyFilters {
            bounce: Some(Duration::from_millis(bounce)),
            again,
            ..KeyFilters::default()
        };
        assert_eq!(filters(300, again).check(KEY_HELD), Ok(()));
        assert_eq!(filters(460, again).check(KEY_HELD), Ok(()));
        for bounce in [470, 500, 900] {
            assert_eq!(
                filters(bounce, again).check(KEY_HELD),
                Err(BOUNCE_KEYS_BESIDE_READER.into())
            );
            // No screen reader, or one that leaves Insert to the apps.
            assert_eq!(filters(bounce, None).check(KEY_HELD), Ok(()));
        }
    }
}
