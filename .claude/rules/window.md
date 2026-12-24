---
paths:
  - "apps/desktop/src-tauri/src/{pointer_region,window_focus,window_size,activation,single_instance,login_start}.rs"
  - "apps/desktop/src/App.tsx"
  - "apps/desktop/src/lib/{popoverPlacement,windowRemap}*.ts"
  - "apps/desktop/src/components/StartByHand.tsx"
  - "apps/desktop/src-tauri/tauri.conf.json"
  - "packaging/tauri/VOCO.desktop"
---

# Window, launcher and login start

VOCO's one window, the popover, and how VOCO starts. Most of these rules exist
because a window manager did something surprising.

## Hidden and shown

- A hidden window really hides on Wayland. On X11 it stays mapped, a 1 px window
  off-screen, whichever recorder runs (`hidden_window_unmaps`): WebKit capture
  needs a mapped webview, the recorder is chosen after the window exists, and
  what follows about VOCO's windows on X11 was measured with the window mapped.
  Unmapped, the first popover of GNOME's X11 session stayed open when the person
  clicked elsewhere.
- Hidden, the window lets clicks through; shown, all of it takes the pointer.
  Rust sets that (`pointer_region.rs`), never the window's own
  `setIgnoreCursorEvents`: on X11 a shown window gets an input region larger
  than any window, not a removed shape. xfwm4 copies the window's input shape to
  its frame only when the shape changes, at the size the window has then, and
  VOCO resizes afterwards: with the shape removed, every VOCO window on Xfce
  took clicks only in its top-left 200 px square.

## Giving the keyboard back

- Hidden and still mapped, the window gives the keyboard back
  (`window_focus.rs`).
  - A window manager gives a window it maps the keyboard, and a window that had
    the keyboard when VOCO hid it kept it: after a start, Hide to tray, Escape
    or setup's Done, on KWin, xfwm4, Muffin, Marco and Mutter alike, what the
    person typed went nowhere and a dictation pasted into VOCO's own hidden
    window, until they clicked in another window.
  - Only the window manager knows which window had the keyboard before, so the
    hidden window is unmapped, which passes the keyboard on by the window
    manager's own rules, and mapped again with a user time of zero, which EWMH
    defines as a window that asks for no keyboard: when it has the keyboard as
    it hides, and when the keyboard arrives while it is hidden. GTK writes that
    zero only when focus-on-map changes and a present leaves its own time there,
    so VOCO writes it before each map, and asks for the hidden place again,
    since a window mapped again is placed anew.
  - Never during a dictation, which needs the window mapped, and once for each
    time it hides (`Surface`): a window manager that gives it the keyboard all
    the same is left alone.
  - Never refuse the keyboard instead (`accept_focus`): KWin counts a window it
    asked to take the keyboard as the last one activated and ignores that
    window's own request after it, so a popover opened next got no keyboard and
    never closed when the person turned away.
  - The full-app `launcher` case covers the hand-back at Escape, where no window
    manager runs and the X server passes the keyboard on.

## The window's size on X11

- On X11 the size VOCO asks for is also the window's GTK size request
  (`window_size.rs`): the popover's for as long as it shows, Settings' for a
  second while its resize settles, after which the person may make Settings
  smaller. Hiding the window removes it.
  - A resize alone can be lost: VOCO moves the window right after it resizes it,
    and GTK takes the window manager's answer to that move, which carries the
    old size, for the answer to the resize. A window that isn't resizable and
    has no size request then tells the window manager to keep the size it has:
    about one popover in twenty under KWin, and one in three under Mutter,
    appeared squeezed into the hidden window's 200 px square. A resizable one
    asks for its minimum where the old size is smaller: about one Settings
    window in forty under KWin opened large and shrank to its minimum, and
    stayed so until VOCO was restarted.
  - The renderer places Settings from the size it asks for (`placePanel`), never
    with the window's own `center()`, which reads the size the window still has:
    from the popover, Settings stood 310 px right of the centre.
  - The renderer reads the size to ask for before it changes the window, and for
    that second takes no size the window reports for the person's choice: made
    resizable, the popover's window first grows to Settings' minimum, and that
    size, remembered as chosen, was now and then the one Settings asked for.
  - The full-app `launcher` case covers the window, with the harness sending the
    window manager's answers, and the native-capture renderer suite what the
    renderer remembers.

## The launcher and the popover

- A click on VOCO's launcher opens the popover whether or not VOCO was running:
  `activation.rs` counts a start as a launcher click only when GIO names
  `VOCO.desktop` and this process, or when the process came with a startup ID
  and runs in the systemd scope KDE Plasma's launchers give a program,
  `app-VOCO-<32 hex digits>.scope`: Plasma starts programs through KIO, which
  names no entry. It reads the environment before GTK removes
  `DESKTOP_AUTOSTART_ID` and `DESKTOP_STARTUP_ID`, and the scope only when the
  renderer asks: Plasma moves a program into its scope some tens of milliseconds
  after it started it, and read at the start, a launcher click now and then
  started VOCO in the tray.
- A start from a terminal or a login autostart stays in the tray, and so does a
  click in a menu that gives VOCO neither sign, such as Xfce's: a second click
  opens the popover.
- On X11 the popover closes when it loses focus, as when the person clicks
  elsewhere, but not within 600 ms of being shown: X11 can report focus gained
  and lost again while a just-shown window settles, which closed a launcher
  start's popover about 70 ms after it opened. On X11 VOCO presents a window
  with the X server's current time (`window_focus.rs`): the click that asked for
  it, on the launcher or a menu, never reaches VOCO as an X event, and GTK left
  to itself sends the time of the last click in a VOCO window. xfwm4 gives no
  keyboard focus for a time that old, so the popover never closed when the
  person turned away.
- The desktop entry keeps `StartupNotify=false`: a tray start shows no window,
  so it can't complete a launcher's startup sequence, and GNOME would show its
  busy cursor until a 15 s timeout.

## Starting at login

- VOCO starts at login unless the user turns it off, and only once setup is
  complete.
  - It keeps one XDG autostart entry in `$XDG_CONFIG_HOME/autostart` in step
    with that setting, with `TryExec` so a removed package leaves no failing
    entry.
  - In the snap `XDG_CONFIG_HOME` is the snap's own folder, where snapd's
    `autostart:` app key finds the entry. A login start stays in the tray.
  - Sway and Hyprland, which VOCO tells by the variable each sets for the
    programs it starts, run no startup entries unless a session manager has
    started systemd's `xdg-desktop-autostart.target`: there
    (`login_start_by_hand`) Settings shows no switch, and it and setup's last
    screen give the line to add to the compositor's configuration and never say
    VOCO starts by itself. The entry is kept all the same.
