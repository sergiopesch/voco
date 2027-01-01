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
//! the keyboard, as KWin and xfwm4 did when VOCO started, and a window that had
//! the keyboard when VOCO hid it, at Hide to tray, Escape or setup's Done,
//! kept it: what the person typed next went nowhere, and a dictation pasted
//! into VOCO's own hidden window, until they clicked in another window. Only
//! the window manager knows which window had the keyboard before, so the
//! hidden window gives it back the one way every window manager understands:
//! it is unmapped, which passes the keyboard on by the window manager's own
//! rules, and mapped again with a user time of zero, which EWMH defines as a
//! window that asks for no keyboard. It asks for none from its first map
//! ([`before_first_map`]): given back only once VOCO had started, the keyboard
//! was away for up to half a second at every start.
//!
//! It gives the keyboard back every time, not only as it hides. When the window
//! in front closes, Marco and Muffin give the keyboard to the window on top,
//! which the hidden one is, and Mutter and KWin to the next in line, which it is
//! once it was mapped that way. Only a window manager that insists is left alone
//! ([`REMEMBERED_AT_MOST`]).
//!
//! A window manager may forget the state of a window that is unmapped, as
//! Mutter does. The window is to be in no list of windows while it is hidden,
//! so each time it is mapped again it asks to be left out of the taskbar and
//! the pager.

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
    /// Hidden: it gives the keyboard back when it has it. The time is when
    /// every hand-back since it hid is forgotten ([`FORGOTTEN_IN`]).
    Hidden(Instant),
}

/// With this many hand-backs remembered the hidden window is left alone. A
/// window manager that focuses every window it maps answers each hand-back
/// with the keyboard, and the two would never stop. This many, because an app
/// that closes several windows at once, or a person who closes one after
/// another, gives VOCO the keyboard as many times on Marco and Muffin.
const REMEMBERED_AT_MOST: u32 = 8;

/// Hand-backs are forgotten one after another, each in this time: longer than
/// a window manager takes to answer a map, and no longer than it takes a
/// person who closes one window after another to close the next.
const FORGOTTEN_IN: Duration = Duration::from_secs(2);

static SURFACE: Mutex<Surface> = Mutex::new(Surface::Shown);

/// What the window is after this, and whether it gives the keyboard back
/// now. Never while it records: the microphone needs the window mapped.
fn step(surface: Surface, has_keyboard: bool, recording: bool, now: Instant) -> (Surface, bool) {
    match surface {
        Surface::Hidden(forgotten) if has_keyboard && !recording => {
            let remembered = forgotten.saturating_duration_since(now);
            if remembered > FORGOTTEN_IN * (REMEMBERED_AT_MOST - 1) {
                return (surface, false);
            }
            (Surface::Hidden(now + remembered + FORGOTTEN_IN), true)
        }
        other => (other, false),
    }
}

fn x11_window(gtk_window: &gtk::ApplicationWindow) -> Option<gdkx11::X11Window> {
    gtk_window
        .window()
        .and_then(|surface| surface.downcast::<gdkx11::X11Window>().ok())
}

/// VOCO begins to show the window: whoever gives it the keyboard from here on,
/// it keeps it. It takes its size and its place before it is presented, and a
/// window manager whose focus follows the pointer can give it the keyboard as
/// it gets there. Taken for the hidden window still, a popover was unmapped and
/// mapped again, up to three times, while it opened.
pub(crate) fn showing() {
    if let Ok(mut surface) = SURFACE.lock() {
        *surface = Surface::Shown;
    }
}

/// Main thread only, like every GTK call.
pub(crate) fn present(window: &tauri::WebviewWindow<tauri::Wry>) -> Result<(), String> {
    let gtk_window = window
        .gtk_window()
        .map_err(|e| format!("Failed to reach VOCO's window: {e}"))?;
    match x11_window(&gtk_window) {
        Some(x11_window) => {
            showing();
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
            *surface = Surface::Hidden(Instant::now());
        }
    }
    give_back(window, gtk_window.is_active());
}

/// A dictation ended. The keyboard may have arrived at the hidden window
/// while it recorded and had to stay mapped, and nothing more arrives that
/// would tell VOCO so.
pub(crate) fn dictation_ended(app: &tauri::AppHandle) {
    let handle = app.clone();
    if let Err(error) = app.run_on_main_thread(move || {
        let Some(window) = handle.get_webview_window("main") else {
            return;
        };
        if let Ok(gtk_window) = window.gtk_window() {
            give_back(&window, gtk_window.is_active());
        }
    }) {
        log::error!("Failed to look for the keyboard after a dictation: {error}");
    }
}

/// What the window tells the window manager before it is mapped. GTK writes the
/// zero only when focus-on-map changes, and a present leaves its own time
/// there, so VOCO writes it before each map.
fn ask_for_no_keyboard(gtk_window: &gtk::ApplicationWindow, x11_window: &gdkx11::X11Window) {
    gtk_window.set_focus_on_map(false);
    x11_window.set_user_time(0);
}

/// Before VOCO's window is first mapped, at startup, when the person may be
/// typing in another window.
pub(crate) fn before_first_map(window: &tauri::WebviewWindow<tauri::Wry>) {
    let Ok(gtk_window) = window.gtk_window() else {
        return;
    };
    // Unrealized, the window has no X11 window to say it on.
    gtk_window.realize();
    if let Some(x11_window) = x11_window(&gtk_window) {
        ask_for_no_keyboard(&gtk_window, &x11_window);
    }
}

fn give_back(window: &tauri::WebviewWindow<tauri::Wry>, has_keyboard: bool) {
    let Ok(gtk_window) = window.gtk_window() else {
        return;
    };
    let Some(x11_window) = x11_window(&gtk_window) else {
        return;
    };
    // Where VOCO's own recorder captures, a dictation needs no window mapped,
    // and its next words would go to the hidden one.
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
    ask_for_no_keyboard(&gtk_window, &x11_window);
    // A window mapped again is placed anew unless it asks for a place.
    gtk_window.move_(crate::HIDDEN_WINDOW_POS_X, crate::HIDDEN_WINDOW_POS_Y);
    gtk_window.show();
    // GDK writes this state before the map, and Mutter, which clears it when
    // it handles the unmap, clears that too. On the GDK window, since
    // GtkWindow asks for nothing it believes is set.
    let surface: &gtk::gdk::Window = x11_window.upcast_ref();
    surface.set_skip_taskbar_hint(gtk_window.skips_taskbar_hint());
    surface.set_skip_pager_hint(gtk_window.skips_pager_hint());
}

#[cfg(test)]
mod tests {
    use super::{step, Surface};
    use std::time::{Duration, Instant};

    /// Which of these arrivals of the keyboard, in milliseconds after the
    /// window hid, the hidden window gives back.
    fn given_back(arrivals: &[u64]) -> Vec<bool> {
        let hid = Instant::now();
        let mut surface = Surface::Hidden(hid);
        arrivals
            .iter()
            .map(|at| {
                let (next, give) = step(surface, true, false, hid + Duration::from_millis(*at));
                surface = next;
                give
            })
            .collect()
    }

    /// How many hand-backs a window manager gets that answers each map with
    /// the keyboard after this long, until the window is left alone.
    fn hand_backs_until_left_alone(answers_in: u64) -> usize {
        let arrivals: Vec<u64> = (0..1_000).map(|n| n * answers_in).collect();
        let given = given_back(&arrivals);
        let left_alone = given.iter().position(|given| !given);
        left_alone.expect("the window and the window manager never stop")
    }

    #[test]
    fn the_hidden_window_gives_the_keyboard_back_and_never_while_it_records() {
        let now = Instant::now();
        // Shown, the keyboard is the person's choice.
        assert_eq!(
            step(Surface::Shown, true, false, now),
            (Surface::Shown, false)
        );
        // Hidden without the keyboard, there is nothing to give back.
        let hidden = Surface::Hidden(now);
        assert_eq!(step(hidden, false, false, now), (hidden, false));
        assert!(step(hidden, true, false, now).1);
        // Unmapped, the window would capture no microphone. Once the dictation
        // it records has ended, the keyboard is given back.
        assert_eq!(step(hidden, true, true, now), (hidden, false));
        assert!(step(hidden, true, false, now).1);
    }

    #[test]
    fn the_hidden_window_gives_the_keyboard_back_each_time_a_window_in_front_closes() {
        // The windows of one app that closes, all at once.
        assert_eq!(given_back(&[0, 1, 2, 3, 4, 5, 6, 7]), [true; 8]);
        // Windows closed one by one, hours apart and seconds apart.
        assert_eq!(given_back(&[0, 3_600_000, 7_200_000]), [true; 3]);
        assert_eq!(given_back(&[0, 2_000, 4_000, 6_000, 8_000]), [true; 5]);
        // One a second, for as long as anyone does that.
        let each_second: Vec<u64> = (0..15).map(|n| n * 1_000).collect();
        assert_eq!(given_back(&each_second), [true; 15]);
    }

    #[test]
    fn a_window_manager_that_insists_is_left_alone() {
        assert_eq!(hand_backs_until_left_alone(0), 8);
        assert_eq!(hand_backs_until_left_alone(300), 9);
        assert!(hand_backs_until_left_alone(700) <= 11);
        assert!(hand_backs_until_left_alone(1_500) <= 29);
    }
}
