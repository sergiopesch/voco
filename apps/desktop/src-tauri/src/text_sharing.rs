//! The desktop's accessibility support (`org.a11y.Status` IsEnabled): off, the
//! apps that ask it, Firefox and most Qt apps on Wayland among them, keep their
//! text to themselves and VOCO can't fix it there. It is the desktop's setting,
//! not VOCO's: VOCO keeps no copy, and changes it only when the person moves the
//! switch in Settings. The accessibility service stores it in the desktop's
//! settings, so it lasts, also after VOCO is removed.

/// What the desktop says.
#[derive(Clone, Copy, Debug, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TextSharing {
    pub on: bool,
    /// A screen reader is on, which needs the support: VOCO never turns it off
    /// from under one.
    pub screen_reader: bool,
}

/// Whether the switch may move to `on`.
fn may_set(on: bool, now: TextSharing) -> Result<(), String> {
    if !on && now.screen_reader {
        return Err("Your screen reader needs this, so VOCO leaves it on.".into());
    }
    Ok(())
}

#[cfg(target_os = "linux")]
mod desktop {
    use super::TextSharing;
    use glib::variant::ToVariant;
    use glib::{Variant, VariantTy};
    use std::time::{Duration, Instant};
    use webkit2gtk::gio;

    const STATUS: &str = "org.a11y.Status";
    const CALL_TIMEOUT_MS: i32 = 3000;

    fn call(method: &str, args: Variant, reply: Option<&VariantTy>) -> Option<Variant> {
        gio::bus_get_sync(gio::BusType::Session, gio::Cancellable::NONE)
            .ok()?
            .call_sync(
                Some("org.a11y.Bus"),
                "/org/a11y/bus",
                "org.freedesktop.DBus.Properties",
                method,
                Some(&args),
                reply,
                gio::DBusCallFlags::NONE,
                CALL_TIMEOUT_MS,
                gio::Cancellable::NONE,
            )
            .ok()
    }

    fn property(name: &str) -> Option<bool> {
        call(
            "Get",
            (STATUS, name).to_variant(),
            VariantTy::new("(v)").ok(),
        )?
        .child_value(0)
        .as_variant()?
        .get::<bool>()
    }

    pub fn read() -> Option<TextSharing> {
        Some(TextSharing {
            on: property("IsEnabled")?,
            screen_reader: property("ScreenReaderEnabled").unwrap_or(false),
        })
    }

    /// Asks for `on` and answers what the desktop then says.
    pub fn write(on: bool) -> Option<TextSharing> {
        call(
            "Set",
            (STATUS, "IsEnabled", on.to_variant()).to_variant(),
            None,
        )?;
        let deadline = Instant::now() + Duration::from_secs(1);
        loop {
            let now = read()?;
            if now.on == on || Instant::now() >= deadline {
                return Some(now);
            }
            std::thread::sleep(Duration::from_millis(20));
        }
    }
}

#[cfg(not(target_os = "linux"))]
mod desktop {
    pub fn read() -> Option<super::TextSharing> {
        None
    }
    pub fn write(_on: bool) -> Option<super::TextSharing> {
        None
    }
}

/// Null where there is nothing to switch: no accessibility service answers, or
/// VOCO is the snap, which may not read other apps' text either way. Blocks.
pub fn now() -> Option<TextSharing> {
    (!crate::confinement::is_snap())
        .then(desktop::read)
        .flatten()
}

#[tauri::command(async)]
pub fn text_sharing() -> Option<TextSharing> {
    now()
}

#[tauri::command(async)]
pub fn set_text_sharing(on: bool) -> Result<TextSharing, String> {
    const FAILED: &str = "Your desktop didn't change its accessibility support. Try again.";
    let before = now().ok_or(FAILED)?;
    if before.on == on {
        return Ok(before);
    }
    may_set(on, before)?;
    let after = desktop::write(on).ok_or(FAILED)?;
    if after.on != on {
        return Err(FAILED.into());
    }
    log::info!(
        "The person turned the desktop's accessibility support {}",
        if on { "on" } else { "off" }
    );
    Ok(after)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn support_a_screen_reader_uses_stays_on() {
        let with = |screen_reader| TextSharing {
            on: true,
            screen_reader,
        };
        assert!(may_set(false, with(true)).is_err());
        assert!(may_set(false, with(false)).is_ok());
        assert!(may_set(true, with(true)).is_ok());
    }

    /// Run by scripts/test-text-sharing.sh on a session bus of its own: it
    /// changes that session's setting.
    #[test]
    #[ignore = "needs a private session bus and home"]
    fn the_desktops_own_setting_follows_the_switch() {
        assert_eq!(std::env::var("VOCO_PRIVATE_SESSION").as_deref(), Ok("1"));
        let stored = || {
            let output = std::process::Command::new("gsettings")
                .args([
                    "get",
                    "org.gnome.desktop.interface",
                    "toolkit-accessibility",
                ])
                .output()
                .unwrap();
            String::from_utf8(output.stdout).unwrap().trim().to_string()
        };
        assert_eq!(
            (text_sharing().unwrap().on, stored().as_str()),
            (false, "false")
        );
        assert!(set_text_sharing(true).unwrap().on);
        assert_eq!(
            (text_sharing().unwrap().on, stored().as_str()),
            (true, "true")
        );
        assert!(!set_text_sharing(false).unwrap().on);
        assert_eq!(
            (text_sharing().unwrap().on, stored().as_str()),
            (false, "false")
        );
    }
}
