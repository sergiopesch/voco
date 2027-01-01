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
//! ([`REMEMBERED_AT_MOST`]), after one more look: many windows closed in a row
//! are the same to VOCO at first. And only while the window itself records does
//! it keep the keyboard, until the dictation ends: unmapped, it would record
//! nothing.
//!
//! While it has the keyboard, for whichever of these reasons, a paste would go
//! into it and be lost, so none is sent ([`nobody_would_see_a_paste`]). Nor is
//! one sent while no app's window has the keyboard, as before the first one
//! opens or once the only one has closed, whether or not the hidden window had
//! it in between: on another workspace it never does. A desktop that shows
//! icons gets it then, and counts as no app, also a text box on it: the X
//! server can't tell that from the icons, among which a paste would be lost.
//!
//! A window manager may forget the state of a window that is unmapped, as
//! Mutter does. The window is to be in no list of windows while it is hidden,
//! so each time it is mapped again it asks to be left out of the taskbar and
//! the pager.

use std::sync::{Mutex, OnceLock};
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
    Hidden {
        /// When every hand-back since it hid is forgotten ([`FORGOTTEN_IN`]).
        forgotten: Instant,
        /// It was left alone, and the one look after that is planned or done.
        looked_again: bool,
    },
}

/// What the hidden window does about the keyboard.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Answer {
    Nothing,
    GiveBack,
    /// Nothing now, and one look in [`LOOKS_AGAIN_IN`].
    LookAgain,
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

/// An app that quits and closes more windows than [`REMEMBERED_AT_MOST`], one
/// right after another, looks like a window manager that insists, but nothing
/// more arrives after it, and the keyboard would stay with the hidden window.
/// So a window left alone looks once more, when it has forgotten enough to give
/// the keyboard back, and not again until it has forgotten every hand-back: a
/// window manager that insists still ends it.
const LOOKS_AGAIN_IN: Duration = Duration::from_millis(2_500);

static SURFACE: Mutex<Surface> = Mutex::new(Surface::Shown);

/// The X server's number for the window that stays mapped while hidden.
static WINDOW: OnceLock<u32> = OnceLock::new();

/// What the window is after this, and what it does about the keyboard now.
/// Never anything while it records: the microphone needs the window mapped.
fn step(surface: Surface, has_keyboard: bool, recording: bool, now: Instant) -> (Surface, Answer) {
    let Surface::Hidden {
        forgotten,
        looked_again,
    } = surface
    else {
        return (surface, Answer::Nothing);
    };
    if !has_keyboard || recording {
        return (surface, Answer::Nothing);
    }
    let remembered = forgotten.saturating_duration_since(now);
    if remembered > FORGOTTEN_IN * (REMEMBERED_AT_MOST - 1) {
        let left_alone = Surface::Hidden {
            forgotten,
            looked_again: true,
        };
        let answer = if looked_again {
            Answer::Nothing
        } else {
            Answer::LookAgain
        };
        return (left_alone, answer);
    }
    let gave_back = Surface::Hidden {
        forgotten: now + remembered + FORGOTTEN_IN,
        looked_again: looked_again && !remembered.is_zero(),
    };
    (gave_back, Answer::GiveBack)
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
    let Some(x11_window) = x11_window(&gtk_window) else {
        return;
    };
    if let Ok(number) = u32::try_from(x11_window.xid()) {
        let _ = WINDOW.set(number);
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
            *surface = Surface::Hidden {
                forgotten: Instant::now(),
                looked_again: false,
            };
        }
    }
    look(window);
}

/// Whether a paste would be lost where the keyboard is: at the hidden window,
/// or at no window of any app. Shown, VOCO's window takes a paste as any other
/// does. The X server says who has the keyboard, since it sends the keys: GTK
/// hears of a change later.
pub(crate) fn nobody_would_see_a_paste() -> bool {
    use crate::x11_keyboard::{keyboard, Keyboard};
    match WINDOW.get().and_then(|window| keyboard(*window)) {
        Some(Keyboard::Own) => SURFACE
            .lock()
            .is_ok_and(|surface| *surface != Surface::Shown),
        Some(Keyboard::Nobody) => true,
        Some(Keyboard::Another) | None => false,
    }
}

/// Gives the keyboard back if the window has it now.
fn look(window: &tauri::WebviewWindow<tauri::Wry>) {
    if let Ok(gtk_window) = window.gtk_window() {
        give_back(window, gtk_window.is_active());
    }
}

/// A dictation ended. The keyboard may have arrived at the hidden window
/// while it recorded and had to stay mapped, and nothing more arrives that
/// would tell VOCO so.
pub(crate) fn dictation_ended(app: &tauri::AppHandle) {
    let handle = app.clone();
    if let Err(error) = app.run_on_main_thread(move || {
        if let Some(window) = handle.get_webview_window("main") {
            look(&window);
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
        // tao lets the window be resized until it is mapped, and GTK names one
        // size only for a window that can't be. i3 tiled it, over half the
        // screen, until VOCO was first used.
        gtk_window.set_resizable(false);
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
        && crate::native_capture_commands::window_may_record();
    let answer = SURFACE.lock().map_or(Answer::Nothing, |mut surface| {
        let (next, answer) = step(*surface, has_keyboard, recording, Instant::now());
        *surface = next;
        answer
    });
    match answer {
        Answer::Nothing => return,
        Answer::LookAgain => {
            let window = window.clone();
            gtk::glib::timeout_add_local_once(LOOKS_AGAIN_IN, move || look(&window));
            return;
        }
        Answer::GiveBack => {}
    }
    gtk_window.hide();
    ask_for_no_keyboard(&gtk_window, &x11_window);
    // A window mapped again is placed anew unless it asks for a place.
    gtk_window.move_(crate::HIDDEN_WINDOW_POS_X, crate::HIDDEN_WINDOW_POS_Y);
    // GTK maps a window maximized again when it was so as it was unmapped.
    gtk_window.unmaximize();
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
    use super::{step, Answer, Surface, LOOKS_AGAIN_IN};
    use std::time::{Duration, Instant};

    fn hidden(at: Instant) -> Surface {
        Surface::Hidden {
            forgotten: at,
            looked_again: false,
        }
    }

    /// What the hidden window does at these arrivals of the keyboard, in
    /// milliseconds after it hid.
    fn answers(arrivals: &[u64]) -> Vec<Answer> {
        let hid = Instant::now();
        let mut surface = hidden(hid);
        arrivals
            .iter()
            .map(|at| {
                let (next, answer) = step(surface, true, false, hid + Duration::from_millis(*at));
                surface = next;
                answer
            })
            .collect()
    }

    /// How many hand-backs a window manager gets that answers each map with
    /// the keyboard after this long, until the window is left alone for good.
    fn hand_backs_to_one_that_insists(answers_in: u64) -> usize {
        let mut now = Instant::now();
        let mut surface = hidden(now);
        let mut hand_backs = 0;
        while hand_backs < 1_000 {
            let (next, answer) = step(surface, true, false, now);
            surface = next;
            match answer {
                Answer::GiveBack => {
                    hand_backs += 1;
                    now += Duration::from_millis(answers_in);
                }
                // The keyboard is still there at the look.
                Answer::LookAgain => now += LOOKS_AGAIN_IN,
                Answer::Nothing => return hand_backs,
            }
        }
        panic!("the window and the window manager never stop");
    }

    #[test]
    fn the_hidden_window_gives_the_keyboard_back_and_never_while_it_records() {
        let now = Instant::now();
        // Shown, the keyboard is the person's choice.
        assert_eq!(
            step(Surface::Shown, true, false, now),
            (Surface::Shown, Answer::Nothing)
        );
        // Hidden without the keyboard, there is nothing to give back.
        let surface = hidden(now);
        assert_eq!(step(surface, false, false, now), (surface, Answer::Nothing));
        assert_eq!(step(surface, true, false, now).1, Answer::GiveBack);
        // Unmapped, the window would capture no microphone. Once the dictation
        // it records has ended, the keyboard is given back.
        assert_eq!(step(surface, true, true, now), (surface, Answer::Nothing));
        assert_eq!(step(surface, true, false, now).1, Answer::GiveBack);
    }

    #[test]
    fn the_hidden_window_gives_the_keyboard_back_each_time_a_window_in_front_closes() {
        // The windows of one app that closes, all at once.
        assert_eq!(answers(&[0, 1, 2, 3, 4, 5, 6, 7]), [Answer::GiveBack; 8]);
        // Windows closed one by one, hours apart and seconds apart.
        assert_eq!(answers(&[0, 3_600_000, 7_200_000]), [Answer::GiveBack; 3]);
        assert_eq!(
            answers(&[0, 2_000, 4_000, 6_000, 8_000]),
            [Answer::GiveBack; 5]
        );
        // One a second, for as long as anyone does that.
        let each_second: Vec<u64> = (0..15).map(|n| n * 1_000).collect();
        assert_eq!(answers(&each_second), [Answer::GiveBack; 15]);
    }

    #[test]
    fn a_window_left_alone_gives_the_keyboard_back_a_little_later() {
        // The ninth of nine windows closed eighty milliseconds apart, or
        // sooner, and the look after it.
        let look = LOOKS_AGAIN_IN.as_millis() as u64;
        for gap in [0, 80] {
            let mut times: Vec<u64> = (0..9).map(|n| n * gap).collect();
            times.push(8 * gap + look);
            let given = answers(&times);
            assert_eq!(given[..8], [Answer::GiveBack; 8]);
            assert_eq!(given[8..], [Answer::LookAgain, Answer::GiveBack]);
        }
        // An hour later it is free to look again.
        let hour = 3_600_000;
        let mut times = vec![0; 9];
        times.push(look);
        times.extend([hour; 9]);
        let later = answers(&times);
        assert_eq!(later[10..18], [Answer::GiveBack; 8]);
        assert_eq!(later[18], Answer::LookAgain);
    }

    #[test]
    fn a_window_manager_that_insists_is_left_alone() {
        assert_eq!(hand_backs_to_one_that_insists(0), 9);
        assert_eq!(hand_backs_to_one_that_insists(300), 10);
        assert_eq!(hand_backs_to_one_that_insists(700), 13);
        assert_eq!(hand_backs_to_one_that_insists(1_500), 34);
    }
}
