//! Bringing VOCO's window to the person who asked for it.
//!
//! VOCO shows a window only on request: a click on its launcher or on an item
//! of its tray or panel menu, and setup at the first start. None of those
//! reaches VOCO as an X11 event, so GTK has no time to send with the request
//! for the keyboard. Asked to present without one, GTK sends the time of the
//! last click or key VOCO's own window received, which may be minutes old.
//! xfwm4 hands that time to the X server with the focus, and the server
//! ignores a focus request older than the last focus change: once the person
//! had clicked in a VOCO window, the next one VOCO showed never got the
//! keyboard, and a popover without it never closes when the person turns
//! away. So on X11 VOCO presents with the X server's current time, which is
//! when the person asked.
//!
//! And giving the keyboard back when nobody asked. On X11 the hidden window
//! stays mapped (`hide_overlay_window`), an ordinary window nobody can see. A window manager gives a window it maps
//! the keyboard, as KWin and xfwm4 do when VOCO starts, and a window that had
//! the keyboard when VOCO hid it, at Hide to tray, Escape or setup's Done,
//! kept it: what the person typed next went nowhere, and a dictation pasted
//! into VOCO's own hidden window, until they clicked in another window. Only
//! the window manager knows which window had the keyboard before, so the
//! hidden window gives it back the one way every window manager understands:
//! it is unmapped, which passes the keyboard on by the window manager's own
//! rules, and mapped again with a user time of zero, which EWMH defines as a
//! window that asks for no keyboard. It does so each time the keyboard
//! arrives: when the window the person was in closes, Marco and Muffin give
//! the keyboard to the window on top, which the hidden one is, and KWin and
//! Mutter to the one next in line, which it is right after it was mapped.

use std::sync::Mutex;
use std::time::{Duration, Instant};

use gtk::glib::Cast;
use gtk::prelude::{GtkWindowExt, WidgetExt};
use tauri::Manager;

/// What VOCO's window is to the person, where it stays mapped while hidden.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Surface {
    /// The popover, setup or Settings: the keyboard is the person's choice.
    Shown,
    /// Hidden: it gives the keyboard back when it has it.
    Hidden,
    /// Hidden, and it last gave the keyboard back `at` this time, the
    /// `in_a_row`th time with less than `IN_A_ROW` between two.
    GaveBack { at: Instant, in_a_row: u8 },
}

/// A window manager that gives the window the keyboard whenever it is mapped
/// is left alone after `MOST_IN_A_ROW`: mapping the window again would only
/// get it the keyboard again. An app that closes several windows at once
/// can pass the keyboard to VOCO's after each, so one is too few.
const IN_A_ROW: Duration = Duration::from_secs(1);
const MOST_IN_A_ROW: u8 = 5;

static SURFACE: Mutex<Surface> = Mutex::new(Surface::Shown);

/// What the window is after this, and whether it gives the keyboard back
/// now. Never while it records: the microphone needs the window mapped.
fn step(surface: Surface, has_keyboard: bool, recording: bool, now: Instant) -> (Surface, bool) {
    let in_a_row = match surface {
        Surface::Shown => return (surface, false),
        Surface::GaveBack { at, in_a_row } if now.duration_since(at) < IN_A_ROW => in_a_row,
        Surface::Hidden | Surface::GaveBack { .. } => 0,
    };
    if !has_keyboard || recording || in_a_row == MOST_IN_A_ROW {
        return (surface, false);
    }
    let in_a_row = in_a_row + 1;
    (Surface::GaveBack { at: now, in_a_row }, true)
}

fn x11_window(gtk_window: &gtk::ApplicationWindow) -> Option<gdkx11::X11Window> {
    gtk_window
        .window()
        .and_then(|surface| surface.downcast::<gdkx11::X11Window>().ok())
}

/// Main thread only, like every GTK call.
pub(crate) fn present(window: &tauri::WebviewWindow<tauri::Wry>) -> Result<(), String> {
    let gtk_window = window
        .gtk_window()
        .map_err(|e| format!("Failed to reach VOCO's window: {e}"))?;
    match x11_window(&gtk_window) {
        Some(x11_window) => {
            if let Ok(mut surface) = SURFACE.lock() {
                *surface = Surface::Shown;
            }
            gtk_window.present_with_time(gdkx11::functions::x11_get_server_time(&x11_window));
            Ok(())
        }
        // A Wayland compositor decides by its own activation rules, without a time.
        None => window
            .set_focus()
            .map_err(|e| format!("Failed to focus VOCO's window: {e}")),
    }
}

/// Follows the keyboard arriving at the window that stays mapped while
/// hidden. Once, at startup, before the window first hides: the window
/// manager gives a window it has just mapped the keyboard only after that.
pub(crate) fn watch(window: &tauri::WebviewWindow<tauri::Wry>) {
    let Ok(gtk_window) = window.gtk_window() else {
        return;
    };
    if x11_window(&gtk_window).is_none() {
        return;
    }
    let window = window.clone();
    gtk_window.connect_focus_in_event(move |_, _| {
        // After GTK's own handling of the event, and never inside it.
        let window = window.clone();
        gtk::glib::idle_add_local_once(move || give_back(&window, true));
        gtk::glib::Propagation::Proceed
    });
}

/// The window just became the hidden surface, and stays mapped.
pub(crate) fn hidden(window: &tauri::WebviewWindow<tauri::Wry>) {
    let Ok(gtk_window) = window.gtk_window() else {
        return;
    };
    if x11_window(&gtk_window).is_none() {
        return;
    }
    if let Ok(mut surface) = SURFACE.lock() {
        if *surface == Surface::Shown {
            *surface = Surface::Hidden;
        }
    }
    give_back(window, gtk_window.is_active());
}

/// A dictation is over. The keyboard may have arrived while the window
/// recorded it, and no other event says so again.
pub(crate) fn dictation_over(app: &tauri::AppHandle) {
    let handle = app.clone();
    let asked = app.run_on_main_thread(move || {
        let Ok(window) = crate::main_window(&handle) else {
            return;
        };
        let has_keyboard = window.gtk_window().is_ok_and(|window| window.is_active());
        give_back(&window, has_keyboard);
    });
    if let Err(error) = asked {
        log::warn!("Could not look at the keyboard after a dictation: {error}");
    }
}

fn give_back(window: &tauri::WebviewWindow<tauri::Wry>, has_keyboard: bool) {
    let Ok(gtk_window) = window.gtk_window() else {
        return;
    };
    let Some(x11_window) = x11_window(&gtk_window) else {
        return;
    };
    // Where VOCO's own recorder captures, a dictation needs no window mapped.
    let recording = crate::tray::dictation_active(window.app_handle())
        && !crate::native_capture_commands::own_recorder_chosen();
    let give = SURFACE.lock().is_ok_and(|mut surface| {
        let (next, give) = step(*surface, has_keyboard, recording, Instant::now());
        *surface = next;
        give
    });
    if !give {
        return;
    }
    gtk_window.hide();
    // GTK writes the zero only when focus-on-map changes, and a present
    // leaves its own time there, so VOCO writes it before each map.
    gtk_window.set_focus_on_map(false);
    x11_window.set_user_time(0);
    // A window mapped again is placed anew unless it asks for a place.
    gtk_window.move_(crate::HIDDEN_WINDOW_POS_X, crate::HIDDEN_WINDOW_POS_Y);
    gtk_window.show();
}

#[cfg(test)]
mod tests {
    use super::{step, Surface, IN_A_ROW, MOST_IN_A_ROW};
    use std::time::{Duration, Instant};

    #[test]
    fn the_hidden_window_gives_the_keyboard_back_and_never_while_it_records() {
        let now = Instant::now();
        // Shown, the keyboard is the person's choice.
        assert_eq!(
            step(Surface::Shown, true, false, now),
            (Surface::Shown, false)
        );
        // Hidden without the keyboard, there is nothing to give back.
        assert_eq!(
            step(Surface::Hidden, false, false, now),
            (Surface::Hidden, false)
        );
        let gave_back = Surface::GaveBack {
            at: now,
            in_a_row: 1,
        };
        assert_eq!(step(Surface::Hidden, true, false, now), (gave_back, true));
        // Unmapped, the window would capture no microphone. Once it is over,
        // the keyboard that arrived meanwhile is given back.
        assert_eq!(
            step(Surface::Hidden, true, true, now),
            (Surface::Hidden, false)
        );
        assert_eq!(step(gave_back, true, true, now), (gave_back, false));
    }

    #[test]
    fn the_keyboard_is_given_back_again_whenever_another_window_closes() {
        let mut surface = Surface::Hidden;
        let mut now = Instant::now();
        // For as long as the person works without opening VOCO's window.
        for _ in 0..3 * MOST_IN_A_ROW {
            let (next, gave) = step(surface, true, false, now);
            assert!(gave, "a window closed and the keyboard stayed with VOCO");
            surface = next;
            now += IN_A_ROW;
        }
    }

    #[test]
    fn a_window_manager_that_insists_is_left_alone() {
        let mut surface = Surface::Hidden;
        let mut now = Instant::now();
        let mut given = 0;
        // Each time the window is mapped, it gets the keyboard at once.
        loop {
            let (next, gave) = step(surface, true, false, now);
            if !gave {
                break;
            }
            given += 1;
            surface = next;
            now += Duration::from_millis(20);
        }
        assert_eq!(given, MOST_IN_A_ROW);
        // A later arrival is another window's closing, and is given back.
        assert!(step(surface, true, false, now + IN_A_ROW).1);
    }
}
