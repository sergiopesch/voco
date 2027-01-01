//! Slow Keys and Bounce Keys, two accessibility settings under which a desktop
//! ignores key presses, whichever keyboard they come from.
//!
//! Slow Keys ignores a key until it has been held for a while, 300 ms unless
//! the person changes it, and VOCO holds Insert for 12 ms, or on X11 for no time
//! at all: none of a paste's keys reached the app, though every one was sent,
//! and VOCO counted the words as typed. So VOCO refuses to paste, before it copies, and says why. Holding
//! its keys that long would leave Shift down under whatever the person presses.
//!
//! Bounce Keys ignores a key pressed again too soon after it came up, 300 ms
//! as well. A paste close behind another lost its Shift, and the app got a
//! plain Insert, and so did one close behind the person's own Shift. VOCO can't
//! tell when that one came up, so each paste waits that long before its keys
//! (insertion.rs). A delay too long to wait for is refused like Slow Keys.
//!
//! On X11 the server ignores the keys, and says itself what is set
//! (x11_keyboard.rs). On GNOME Wayland Mutter does, by GNOME's settings, which
//! are read here. Either is read before a paste's copy: the keys themselves
//! tell nothing, since each counts as sent.

use std::time::Duration;

#[cfg(target_os = "linux")]
use webkit2gtk::gio::{self, prelude::SettingsExt};

/// How long each of VOCO's Wayland keyboards holds Insert, the companion's too.
pub const KEY_HELD: Duration = Duration::from_millis(12);

/// The longest Bounce Keys delay that VOCO waits out. Stop can wait for it
/// several times over: for the paste in flight, for the last words and for the
/// space after them.
const BOUNCE_WAIT_MAX: Duration = Duration::from_secs(1);

const SLOW_KEYS: &str = "With Slow Keys on, your desktop ignores key presses as short as VOCO's, so VOCO can't paste. Turn it off in your desktop's accessibility settings and try again.";

const LONG_BOUNCE_KEYS: &str = "Your desktop's Bounce Keys ignores a key for more than a second after it comes up, so VOCO can't paste. Shorten its delay in your desktop's accessibility settings and try again.";

/// What the desktop asks of a key press.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct KeyFilters {
    /// With Slow Keys on, how long a key must be held.
    pub slow: Option<Duration>,
    /// With Bounce Keys on, how long after it came up a key is ignored.
    pub bounce: Option<Duration>,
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
        Ok(())
    }
}

/// GNOME's, read anew each time. None on where they can't be read.
#[cfg(target_os = "linux")]
pub fn gnome() -> KeyFilters {
    settings(None).map_or_else(KeyFilters::default, |settings| read(&settings))
}

#[cfg(target_os = "linux")]
fn settings(backend: Option<&gio::SettingsBackend>) -> Option<gio::Settings> {
    let schema = gio::SettingsSchemaSource::default()
        .and_then(|source| source.lookup("org.gnome.desktop.a11y.keyboard", true))
        .filter(|schema| {
            [
                "slowkeys-enable",
                "slowkeys-delay",
                "bouncekeys-enable",
                "bouncekeys-delay",
            ]
            .iter()
            .all(|key| schema.has_key(key))
        })?;
    Some(gio::Settings::new_full(&schema, backend, None))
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
}
