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

use gtk::glib::Cast;
use gtk::prelude::{GtkWindowExt, WidgetExt};

/// Main thread only, like every GTK call.
pub(crate) fn present(window: &tauri::WebviewWindow<tauri::Wry>) -> Result<(), String> {
    let gtk_window = window
        .gtk_window()
        .map_err(|e| format!("Failed to reach VOCO's window: {e}"))?;
    let x11_window = gtk_window
        .window()
        .and_then(|surface| surface.downcast::<gdkx11::X11Window>().ok());
    match x11_window {
        Some(x11_window) => {
            gtk_window.present_with_time(gdkx11::functions::x11_get_server_time(&x11_window));
            Ok(())
        }
        // A Wayland compositor decides by its own activation rules, without a time.
        None => window
            .set_focus()
            .map_err(|e| format!("Failed to focus VOCO's window: {e}")),
    }
}
