//! Insert beside a screen reader, on Wayland.
//!
//! Orca has keys of its own that it is used with, and in its desktop layout
//! those are the two Inserts. On Wayland it has the compositor keep them for it
//! (`org.freedesktop.a11y.KeyboardMonitor`, in GNOME 48, Plasma 6.4 and later):
//! every Insert then goes to Orca and to no app, whoever pressed it and with
//! whatever Shift does, so a Shift+Insert types nothing. Only one that comes
//! again within the keyboard's repeat delay is the app's, as Orca's users press
//! it. VOCO's own keyboard (virtual_keyboard.rs) does the same, but only where
//! Orca really keeps Insert: in Orca's laptop layout the app gets both, which is
//! the words twice on GNOME and a plain Insert before them on Plasma. The
//! compositor tells nobody which keys it keeps, so VOCO asks
//! Orca, from Orca 50, where programs may. One that can't say is taken to have
//! the layout Orca comes with. While Orca sleeps for an app, or its keys are
//! off, it keeps none and doesn't say so either.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Mutex, MutexGuard};

use gtk::gio::prelude::*;
use gtk::{gio, glib};

/// The name Orca must own before a compositor gives it any key.
const KEYS_NAME: &str = "org.gnome.Orca.KeyboardMonitor";
const INSERT: &str = "Insert";
/// Orca answers between two things it says: 20 to 650 ms, measured.
const ANSWER_MS: i32 = 1_000;

/// What the Orca that was asked last has said, if anything, and which it is:
/// its name on the bus.
#[derive(Debug, Default)]
struct Last {
    reader: String,
    insert: Option<bool>,
}

static LAST: Mutex<Option<Last>> = Mutex::new(None);
static ASKING: AtomicBool = AtomicBool::new(false);

fn last() -> MutexGuard<'static, Option<Last>> {
    LAST.lock().unwrap_or_else(|poisoned| poisoned.into_inner())
}

impl Last {
    /// Takes in what `reader` answered. Orca can be too busy to answer, with the
    /// words just pasted among others: what it said before then still holds.
    fn take(known: &mut Option<Self>, reader: &str, answer: Option<bool>) -> bool {
        let before = known.take().filter(|last| last.reader == reader);
        let last = known.insert(Self {
            reader: reader.to_owned(),
            insert: answer.or(before.and_then(|last| last.insert)),
        });
        last.keeps_insert()
    }

    fn keeps_insert(&self) -> bool {
        self.insert.unwrap_or(true)
    }
}

fn call<T: glib::variant::FromVariant>(
    bus: &gio::DBusConnection,
    (service, path, interface, method): (&str, &str, &str, &str),
    parameters: glib::Variant,
) -> Option<T> {
    bus.call_sync(
        Some(service),
        path,
        interface,
        method,
        Some(&parameters),
        None,
        gio::DBusCallFlags::NO_AUTO_START,
        ANSWER_MS,
        gio::Cancellable::NONE,
    )
    .ok()?
    .get::<(T,)>()
    .map(|(value,)| value)
}

/// One of Orca's settings, as Orca 51 and later tell them, or as Orca 50 does.
fn setting(bus: &gio::DBusConnection, name: &str) -> Option<glib::Variant> {
    const PROPERTIES: &str = "org.freedesktop.DBus.Properties";
    call(
        bus,
        (
            "org.gnome.Orca1.Service",
            "/org/gnome/Orca1/Service/CommandManager",
            PROPERTIES,
            "Get",
        ),
        ("org.gnome.Orca1.CommandManager", name).to_variant(),
    )
    .or_else(|| {
        call(
            bus,
            (
                "org.gnome.Orca.Service",
                "/org/gnome/Orca/Service/CommandManager",
                "org.gnome.Orca.Module",
                "ExecuteRuntimeGetter",
            ),
            (name,).to_variant(),
        )
    })
}

/// Whether Insert is among the keys of the layout Orca is in, or `None` where it
/// doesn't say.
fn says_insert(setting: impl Fn(&str) -> Option<glib::Variant>) -> Option<bool> {
    let keys = if setting("KeyboardLayoutIsDesktop")?.get::<bool>()? {
        "DesktopModifierKeys"
    } else {
        "LaptopModifierKeys"
    };
    let keys = setting(keys)?.get::<Vec<String>>()?;
    Some(keys.iter().any(|key| key == INSERT))
}

/// Asks the Orca that is `reader` and keeps its answer.
fn ask(bus: &gio::DBusConnection, reader: &str) -> bool {
    let answer = says_insert(|name| setting(bus, name));
    Last::take(&mut last(), reader, answer)
}

/// The same without waiting for it, unless one is being asked already.
fn ask_aside(bus: gio::DBusConnection, reader: String) {
    if ASKING.swap(true, Ordering::SeqCst) {
        return;
    }
    let asked = std::thread::Builder::new()
        .name("voco-screen-reader".into())
        .spawn(move || {
            ask(&bus, &reader);
            ASKING.store(false, Ordering::SeqCst);
        });
    if asked.is_err() {
        ASKING.store(false, Ordering::SeqCst);
    }
}

fn reader() -> Option<(gio::DBusConnection, String)> {
    if crate::session_type_from_environment() != crate::SessionType::Wayland {
        return None;
    }
    let bus = gio::bus_get_sync(gio::BusType::Session, gio::Cancellable::NONE).ok()?;
    let owner = call::<String>(
        &bus,
        (
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "GetNameOwner",
        ),
        (KEYS_NAME,).to_variant(),
    )?;
    Some((bus, owner))
}

/// Asks as a dictation starts, so that its first paste doesn't wait for Orca.
pub fn dictation_started() {
    std::thread::spawn(|| {
        if let Some((bus, reader)) = reader() {
            ask_aside(bus, reader);
        }
    });
}

/// Whether a screen reader has the compositor keep Insert for it now. A paste
/// takes what this Orca last said and has it asked again for the next one, since
/// its layout can change at any time.
pub fn keeps_insert() -> bool {
    let Some((bus, reader)) = reader() else {
        return false;
    };
    let known = last()
        .as_ref()
        .filter(|last| last.reader == reader)
        .map(Last::keeps_insert);
    match known {
        Some(insert) => {
            ask_aside(bus, reader);
            insert
        }
        None => ask(&bus, &reader),
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn answers(desktop: Option<bool>, keys: [&[&str]; 2]) -> Option<bool> {
        says_insert(|name| match name {
            "KeyboardLayoutIsDesktop" => desktop.map(|desktop| desktop.to_variant()),
            "DesktopModifierKeys" => Some(keys[0].to_variant()),
            "LaptopModifierKeys" => Some(keys[1].to_variant()),
            _ => None,
        })
    }

    #[test]
    fn insert_is_orcas_only_in_the_layout_it_is_in() {
        let own: [&[&str]; 2] = [&["Insert", "KP_Insert"], &["Caps_Lock", "Shift_Lock"]];
        assert_eq!(answers(Some(true), own), Some(true));
        assert_eq!(answers(Some(false), own), Some(false));
        // Either layout can be given other keys, the keypad's Insert alone too.
        assert_eq!(answers(Some(false), [&[], &["Insert"]]), Some(true));
        assert_eq!(
            answers(Some(true), [&["KP_Insert"], &["Insert"]]),
            Some(false)
        );
        // One that doesn't say, as before Orca 50.
        assert_eq!(answers(None, own), None);
        assert_eq!(says_insert(|_| None), None);
    }

    #[test]
    fn an_orca_too_busy_to_answer_has_the_layout_it_last_said() {
        let mut known = None;
        for (reader, answer, keeps) in [
            // Never answered: the layout Orca comes with.
            (":1.5", None, true),
            (":1.5", Some(false), false),
            (":1.5", None, false),
            (":1.5", None, false),
            (":1.5", Some(true), true),
            (":1.5", Some(false), false),
            // Another Orca, started since.
            (":1.9", None, true),
        ] {
            assert_eq!(Last::take(&mut known, reader, answer), keeps);
            assert_eq!(known.as_ref().unwrap().keeps_insert(), keeps);
        }
    }
}
