//! Which part of VOCO's window takes the pointer, and is on the screen at all.
//!
//! Hidden, the window lets every click through. On X11 it stays mapped for
//! WebKit's capture, off-screen, but a window manager keeps it at least a few
//! hundred pixels square, so part of it lies over a corner of the screen.
//! Shown, all of it takes the pointer.
//!
//! Hidden on X11, no more than one pixel of it is on the screen where that
//! corner would suffer: its bounding shape is that pixel. The window's own
//! pixels are see-through only where a compositor blends them, and without one
//! a black box lay there. Nor does the input shape let every click through in a
//! window manager's frame: when the window gives the keyboard back it is mapped
//! again (`window_focus.rs`), and xfwm4, Openbox and i3 put it in a new frame,
//! which takes the bounding shape from it and not the input shape. From the
//! first Escape on, the app under that corner got no clicks there.
//!
//! Everywhere else the window keeps its shape. Mutter and Muffin always blend,
//! and put VOCO's window in no frame, and they go on masking a window whose
//! shape was removed until its size changes: one popover in ten stayed
//! invisible under Muffin. The shape is a pixel and not empty, since a window
//! manager may count an empty shape as none, as those two do.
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
use x11rb::protocol::xproto::ConnectionExt as _;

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

    fn x11_shape(self) -> cairo::Region {
        let (width, height) = self.x11_input_size();
        cairo::Region::create_rectangle(&cairo::RectangleInt::new(0, 0, width, height))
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

fn gdk_window(window: &tauri::WebviewWindow<tauri::Wry>) -> Result<gtk::gdk::Window, String> {
    window
        .gtk_window()
        .map_err(|e| format!("Failed to reach VOCO's window: {e}"))?
        .window()
        .ok_or_else(|| "VOCO's window has no surface yet".to_string())
}

/// Main thread only, like every GTK call.
pub(crate) fn apply(
    window: &tauri::WebviewWindow<tauri::Wry>,
    region: PointerRegion,
) -> Result<(), String> {
    let gdk_window = gdk_window(window)?;
    if !gdk_window.display().backend().is_x11() {
        // A Wayland surface's input region belongs to the surface, with no frame to copy it.
        return window
            .set_ignore_cursor_events(region == PointerRegion::ClickThrough)
            .map_err(|e| format!("Failed to set VOCO's pointer region: {e}"));
    }
    if region == PointerRegion::WholeWindow {
        gdk_window.shape_combine_region(None, 0, 0);
    }
    gdk_window.input_shape_combine_region(&region.x11_shape(), 0, 0);
    Ok(())
}

/// Takes the hidden window off the screen, until the next
/// [`PointerRegion::WholeWindow`], where no compositor blends it or a window
/// manager has it in a frame. Main thread only, like every GTK call.
pub(crate) fn conceal(window: &tauri::WebviewWindow<tauri::Wry>) -> Result<(), String> {
    let gdk_window = gdk_window(window)?;
    let Some(x11_window) = gdk_window.downcast_ref::<gdkx11::X11Window>() else {
        return Ok(());
    };
    let blended = gdk_window.screen().is_composited();
    if !blended || in_a_frame(x11_window.xid() as u32) {
        gdk_window.shape_combine_region(Some(&PointerRegion::ClickThrough.x11_shape()), 0, 0);
    }
    Ok(())
}

/// Whether a window manager has put the window in a window of its own, which it
/// does as it maps it, decorated or not.
fn in_a_frame(window: u32) -> bool {
    let Ok((connection, _)) = x11rb::connect(None) else {
        return false;
    };
    let Ok(tree) = connection.query_tree(window) else {
        return false;
    };
    tree.reply().is_ok_and(|tree| tree.parent != tree.root)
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
