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
//! And giving the keyboard back when nobody asked. Where the window captures
//! the microphone, on X11, the hidden window stays mapped (`hide_overlay_window`),
//! an ordinary window nobody can see. A window manager gives a window it maps
//! the keyboard, as KWin and xfwm4 do when VOCO starts, and a window that had
//! the keyboard when VOCO hid it, at Hide to tray, Escape or setup's Done,
//! kept it: what the person typed next went nowhere, and a dictation pasted
//! into VOCO's own hidden window, until they clicked in another window. Only
//! the window manager knows which window had the keyboard before, so the
//! hidden window gives it back the one way every window manager understands:
//! it is unmapped, which passes the keyboard on by the window manager's own
//! rules, and mapped again with a user time of zero, which EWMH defines as a
//! window that asks for no keyboard.

use std::sync::Mutex;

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
    /// Hidden, and it has given the keyboard back since it hid. A window
    /// manager that gives it the keyboard all the same is left alone: mapping
    /// the window again would only get it the keyboard again.
    GaveBack,
}

static SURFACE: Mutex<Surface> = Mutex::new(Surface::Shown);

/// What the window is after this, and whether it gives the keyboard back
/// now. Never during a dictation: the microphone needs the window mapped.
fn step(surface: Surface, has_keyboard: bool, dictating: bool) -> (Surface, bool) {
    match surface {
        Surface::Hidden if has_keyboard && !dictating => (Surface::GaveBack, true),
        other => (other, false),
    }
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

fn give_back(window: &tauri::WebviewWindow<tauri::Wry>, has_keyboard: bool) {
    let Ok(gtk_window) = window.gtk_window() else {
        return;
    };
    let Some(x11_window) = x11_window(&gtk_window) else {
        return;
    };
    let dictating = crate::tray::dictation_active(window.app_handle());
    let give = SURFACE.lock().is_ok_and(|mut surface| {
        let (next, give) = step(*surface, has_keyboard, dictating);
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
    use super::{step, Surface};

    #[test]
    fn the_hidden_window_gives_the_keyboard_back_once_and_never_while_dictating() {
        // Shown, the keyboard is the person's choice.
        assert_eq!(step(Surface::Shown, true, false), (Surface::Shown, false));
        // Hidden without the keyboard, there is nothing to give back.
        assert_eq!(
            step(Surface::Hidden, false, false),
            (Surface::Hidden, false)
        );
        assert_eq!(
            step(Surface::Hidden, true, false),
            (Surface::GaveBack, true)
        );
        // Unmapped, the window would capture no microphone.
        assert_eq!(step(Surface::Hidden, true, true), (Surface::Hidden, false));
        // A window manager that gives it the keyboard again is left alone.
        assert_eq!(
            step(Surface::GaveBack, true, false),
            (Surface::GaveBack, false)
        );
    }
}
