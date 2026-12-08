//! Which part of VOCO's window takes the pointer.
//!
//! Hidden, the window lets every click through. On X11 it stays mapped for
//! WebKit's capture, off-screen, but a window manager keeps it at least a few
//! hundred pixels square, so part of it lies over a corner of the screen.
//! Shown, all of it takes the pointer.
//!
//! On X11 "all of it" is a region larger than any window, never the removal
//! of the window's input shape. A window manager that puts VOCO's window in a
//! frame copies the window's input shape onto that frame, and xfwm4 does so
//! only when the shape changes, for the size the window has then. VOCO made
//! its window interactive while it was still the hidden size and resized it
//! afterwards, so on Xfce every VOCO window took clicks only in its top-left
//! 200 px square: setup's buttons did nothing. A removed shape reads back as
//! the window's size at that moment; this region reads back as itself, and
//! the X server clips it to the window at every later size.

use gtk::cairo;
use gtk::gdk::prelude::*;
use gtk::prelude::WidgetExt;

/// The side of the region a shown window takes the pointer in. X11 sizes are
/// 16 bits; half that range is larger than any window and leaves the X server
/// room to offset the region by a frame's borders.
const WHOLE_WINDOW_SIDE: i32 = 16_384;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum PointerRegion {
    /// Clicks reach whatever lies behind the window.
    ClickThrough,
    /// The whole window takes the pointer, whatever size it has or gets.
    WholeWindow,
}

impl PointerRegion {
    pub(crate) fn from_click_through(click_through: bool) -> Self {
        if click_through {
            Self::ClickThrough
        } else {
            Self::WholeWindow
        }
    }

    /// The width and height of the X11 input shape, from the window's origin.
    /// Click-through is one pixel, as tao sets it: an empty region reads back
    /// from the X server like a window that has no shape.
    fn x11_input_size(self) -> (i32, i32) {
        match self {
            Self::ClickThrough => (1, 1),
            Self::WholeWindow => (WHOLE_WINDOW_SIDE, WHOLE_WINDOW_SIDE),
        }
    }
}

/// Main thread only, like every GTK call.
pub(crate) fn apply(
    window: &tauri::WebviewWindow<tauri::Wry>,
    region: PointerRegion,
) -> Result<(), String> {
    let gdk_window = window
        .gtk_window()
        .map_err(|e| format!("Failed to reach VOCO's window: {e}"))?
        .window()
        .ok_or_else(|| "VOCO's window has no surface yet".to_string())?;
    if !gdk_window.display().backend().is_x11() {
        // A Wayland surface's input region belongs to the surface, with no frame to copy it.
        return window
            .set_ignore_cursor_events(region == PointerRegion::ClickThrough)
            .map_err(|e| format!("Failed to set VOCO's pointer region: {e}"));
    }
    let (width, height) = region.x11_input_size();
    let rectangle = cairo::RectangleInt::new(0, 0, width, height);
    gdk_window.input_shape_combine_region(&cairo::Region::create_rectangle(&rectangle), 0, 0);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_shown_window_takes_the_pointer_at_every_size_it_can_get() {
        // Never the removal of the shape, which a frame copies at the window's size of the
        // moment: a region no window outgrows. X11 windows are at most 32767 px a side, and
        // no screen VOCO runs on comes near half of that.
        let (width, height) = PointerRegion::WholeWindow.x11_input_size();
        assert!(width >= 16_384 && height >= 16_384);
        // The region and a frame's offset of it still fit the X server's 16-bit boxes.
        assert!(width + 4_096 <= i32::from(i16::MAX) && height + 4_096 <= i32::from(i16::MAX));
    }

    #[test]
    fn a_hidden_window_keeps_one_pixel() {
        assert_eq!(PointerRegion::ClickThrough.x11_input_size(), (1, 1));
    }

    #[test]
    fn the_renderer_names_click_through_and_nothing_else() {
        assert_eq!(
            PointerRegion::from_click_through(true),
            PointerRegion::ClickThrough
        );
        assert_eq!(
            PointerRegion::from_click_through(false),
            PointerRegion::WholeWindow
        );
    }
}
