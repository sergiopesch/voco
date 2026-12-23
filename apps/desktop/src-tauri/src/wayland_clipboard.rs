//! The clipboard on a compositor that wl-clipboard can't reach.
//!
//! VOCO copies through `wl-copy` on Wayland, which holds the text without a
//! window where the compositor lets it: through wlroots' data-control
//! protocol. KDE Plasma from 6.4 offers only that protocol's successor,
//! `ext_data_control_v1`, which wl-clipboard knows from 2.3 on. An earlier
//! one, as Ubuntu 26.04's, opens a window for every copy and every read, to
//! have the keyboard focus for a moment: VOCO's keys then went to it, or the
//! app's selection was gone. So there VOCO holds and reads the clipboard
//! itself, with the few requests this takes.
//!
//! A thread serves the text for as long as it is the clipboard's, so it is
//! gone when VOCO quits; Plasma's own clipboard keeps the last one.

use std::io::{self, Read};
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::sync::{Arc, Condvar, Mutex, MutexGuard, OnceLock};
use std::time::{Duration, Instant};

use crate::wayland_wire::{invalid, Arg, Event, Wire, FIRST_OBJECT};

const MANAGER: &str = "ext_data_control_manager_v1";
const EARLIER_MANAGER: &str = "zwlr_data_control_manager_v1";
const SEAT: &str = "wl_seat";

const MANAGER_ID: u32 = FIRST_OBJECT;
const SEAT_ID: u32 = FIRST_OBJECT + 1;
const DEVICE: u32 = FIRST_OBJECT + 2;
/// The text offered to each selection, clipboard first.
const SOURCES: [u32; 2] = [FIRST_OBJECT + 3, FIRST_OBJECT + 4];

// ext_data_control_manager_v1's requests.
const CREATE_SOURCE: u16 = 0;
const GET_DEVICE: u16 = 1;
// ext_data_control_device_v1's requests, clipboard first, and its events.
const SET_SELECTION: [u16; 2] = [0, 2];
const DATA_OFFER: u16 = 0;
const SELECTION: u16 = 1;
const FINISHED: u16 = 2;
// ext_data_control_source_v1's request and events.
const OFFER_TYPE: u16 = 0;
const SEND: u16 = 0;
const CANCELLED: u16 = 1;
// ext_data_control_offer_v1's requests and event.
const RECEIVE: u16 = 0;
const DESTROY_OFFER: u16 = 1;
const OFFERED_TYPE: u16 = 0;

/// The names apps ask for text by, the best first, as wl-copy offers them.
const TYPES: [&str; 5] = [
    "text/plain;charset=utf-8",
    "text/plain",
    "UTF8_STRING",
    "STRING",
    "TEXT",
];
/// How long an app may take to read the text, or to write its own.
const TRANSFER_TIMEOUT: Duration = Duration::from_secs(5);

/// Whether this compositor's clipboard is VOCO's to hold and read itself.
pub(crate) fn needed() -> bool {
    static NEEDED: OnceLock<bool> = OnceLock::new();
    if let Some(needed) = NEEDED.get() {
        return *needed;
    }
    // A strict snap asks no compositor but GNOME's.
    if crate::confinement::is_snap()
        || !matches!(
            crate::session_type_from_environment(),
            crate::SessionType::Wayland
        )
    {
        return false;
    }
    let asked = Wire::connect().and_then(|mut wire| wire.list_globals().map(|()| wire));
    // One that doesn't answer now may the next time.
    asked.is_ok_and(|wire| *NEEDED.get_or_init(|| offers_only_the_later(&wire)))
}

fn offers_only_the_later(wire: &Wire) -> bool {
    wire.global(MANAGER).is_some() && wire.global(EARLIER_MANAGER).is_none()
}

/// VOCO's side of the seat's selections, on a connection of its own.
fn open_device(wire: &mut Wire) -> io::Result<()> {
    let name = |wire: &Wire, interface: &str| {
        wire.global(interface)
            .map(|(name, _)| name)
            .ok_or_else(|| invalid("the compositor offers no clipboard"))
    };
    let (manager, seat) = (name(wire, MANAGER)?, name(wire, SEAT)?);
    wire.bind(manager, MANAGER, 1, MANAGER_ID)?;
    wire.bind(seat, SEAT, 1, SEAT_ID)?;
    wire.send(
        MANAGER_ID,
        GET_DEVICE,
        &[Arg::Uint(DEVICE), Arg::Uint(SEAT_ID)],
    )
}

fn connect() -> io::Result<Wire> {
    let mut wire = Wire::connect()?;
    wire.list_globals()?;
    Ok(wire)
}

/// When a program last asked for a text VOCO holds. A desktop's clipboard
/// history asks too, and nothing says which one it was.
#[derive(Clone, Default)]
pub(crate) struct Asked(Arc<(Mutex<Option<Instant>>, Condvar)>);

impl Asked {
    pub(crate) fn note(&self) {
        *self.last() = Some(Instant::now());
        self.0 .1.notify_all();
    }

    fn last(&self) -> MutexGuard<'_, Option<Instant>> {
        self.0
             .0
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    /// Waits until one has asked since `keys`, for `timeout` from then at most.
    pub(crate) fn since(&self, keys: Instant, timeout: Duration) -> bool {
        let left = (keys + timeout).saturating_duration_since(Instant::now());
        let not_yet = |last: &mut Option<Instant>| last.is_none_or(|last| last < keys);
        let last = self
            .0
             .1
            .wait_timeout_while(self.last(), left, not_yet)
            .unwrap_or_else(|poisoned| poisoned.into_inner())
            .0;
        last.is_some_and(|last| last >= keys)
    }
}

/// Puts `text` on the clipboard, and with `primary` in the primary selection
/// too. Returns once the compositor has taken it.
pub(crate) fn hold(text: &str, primary: bool) -> io::Result<Asked> {
    let asked = Asked::default();
    hold_on(connect()?, text, primary, asked.clone()).map(|_| asked)
}

fn hold_on(
    mut wire: Wire,
    text: &str,
    primary: bool,
    asked: Asked,
) -> io::Result<std::thread::JoinHandle<()>> {
    open_device(&mut wire)?;
    let mut held = Held {
        text: Arc::from(text),
        sources: SOURCES[..1 + usize::from(primary)].to_vec(),
        asked,
    };
    for (index, source) in held.sources.iter().enumerate() {
        wire.send(MANAGER_ID, CREATE_SOURCE, &[Arg::Uint(*source)])?;
        for name in TYPES {
            wire.send(*source, OFFER_TYPE, &[Arg::Text(name)])?;
        }
        wire.send(DEVICE, SET_SELECTION[index], &[Arg::Uint(*source)])?;
    }
    let events = wire.settle()?;
    let goes_on = held.serve(&mut wire, &events);
    std::thread::Builder::new()
        .name("voco-clipboard".into())
        .spawn(move || {
            if goes_on {
                wire.listen(|wire, events| held.serve(wire, events));
            }
        })
}

/// The text while it is the clipboard's.
struct Held {
    text: Arc<str>,
    /// The ones no later copy has replaced.
    sources: Vec<u32>,
    asked: Asked,
}

impl Held {
    /// Answers the apps that read the text. False once nothing holds it.
    fn serve(&mut self, wire: &mut Wire, events: &[Event]) -> bool {
        for event in events {
            match (event.object, event.opcode) {
                (source, SEND) if SOURCES.contains(&source) => {
                    let Some(file) = wire.take_file() else {
                        continue;
                    };
                    self.asked.note();
                    let text = Arc::clone(&self.text);
                    // Each in a thread: one that never reads holds up no other.
                    let _ = std::thread::Builder::new()
                        .name("voco-clipboard-read".into())
                        .spawn(move || write(file, text.as_bytes()));
                }
                (source, CANCELLED) if SOURCES.contains(&source) => {
                    self.sources.retain(|held| *held != source);
                }
                // Every selection is offered to VOCO too, and VOCO takes none.
                (DEVICE, DATA_OFFER) => {
                    if let Some(offer) = event.uint(0) {
                        let _ = wire.send(offer, DESTROY_OFFER, &[]);
                    }
                }
                (DEVICE, FINISHED) => return false,
                _ => {}
            }
        }
        !self.sources.is_empty()
    }
}

/// Waits until the pipe can be read or written, for as long as is left.
fn wait(file: &OwnedFd, event: libc::c_short, deadline: Instant) -> io::Result<()> {
    let left = deadline.saturating_duration_since(Instant::now());
    let mut asked = libc::pollfd {
        fd: file.as_raw_fd(),
        events: event,
        revents: 0,
    };
    // SAFETY: one pollfd, which outlives the call.
    match unsafe { libc::poll(&mut asked, 1, left.as_millis() as libc::c_int) } {
        0 => Err(io::ErrorKind::TimedOut.into()),
        ready if ready < 0 => match io::Error::last_os_error() {
            error if error.kind() == io::ErrorKind::Interrupted => Ok(()),
            error => Err(error),
        },
        _ => Ok(()),
    }
}

fn never_block(file: &OwnedFd) -> io::Result<()> {
    // SAFETY: flags of a descriptor this process owns.
    unsafe {
        let flags = libc::fcntl(file.as_raw_fd(), libc::F_GETFL);
        if flags < 0 || libc::fcntl(file.as_raw_fd(), libc::F_SETFL, flags | libc::O_NONBLOCK) < 0 {
            return Err(io::Error::last_os_error());
        }
    }
    Ok(())
}

/// Writes the text for the app that asked for it. One that stops reading
/// leaves the rest unwritten.
fn write(file: OwnedFd, mut text: &[u8]) {
    let deadline = Instant::now() + TRANSFER_TIMEOUT;
    if never_block(&file).is_err() {
        return;
    }
    while !text.is_empty() && wait(&file, libc::POLLOUT, deadline).is_ok() {
        // SAFETY: the bytes outlive the call.
        let wrote = unsafe { libc::write(file.as_raw_fd(), text.as_ptr().cast(), text.len()) };
        match wrote {
            wrote if wrote >= 0 => text = &text[wrote as usize..],
            _ => match io::Error::last_os_error().kind() {
                io::ErrorKind::WouldBlock | io::ErrorKind::Interrupted => {}
                _ => return,
            },
        }
    }
}

/// The clipboard's text, up to `limit` bytes; `None` where it holds none.
pub(crate) fn read(limit: usize) -> Option<String> {
    read_on(connect().ok()?, limit).ok().flatten()
}

fn read_on(mut wire: Wire, limit: usize) -> io::Result<Option<String>> {
    open_device(&mut wire)?;
    let events = wire.settle()?;
    let Some((offer, kind)) = offered(&events) else {
        return Ok(None);
    };
    let mut ends = [0; 2];
    // SAFETY: two descriptors, each owned from here on.
    let (from, to) = unsafe {
        if libc::pipe2(ends.as_mut_ptr(), libc::O_CLOEXEC) < 0 {
            return Err(io::Error::last_os_error());
        }
        (OwnedFd::from_raw_fd(ends[0]), OwnedFd::from_raw_fd(ends[1]))
    };
    wire.send_with_file(offer, RECEIVE, &[Arg::Text(kind)], to.as_raw_fd())?;
    drop(to);
    // The app that holds the clipboard writes once the compositor asked it.
    wire.settle()?;
    let deadline = Instant::now() + TRANSFER_TIMEOUT;
    never_block(&from)?;
    let mut text = Vec::new();
    let mut file = std::fs::File::from(from.try_clone()?);
    loop {
        wait(&from, libc::POLLIN, deadline)?;
        let mut part = [0u8; 4096];
        match file.read(&mut part) {
            Ok(0) => break,
            Ok(length) => text.extend_from_slice(&part[..length]),
            Err(error)
                if matches!(
                    error.kind(),
                    io::ErrorKind::WouldBlock | io::ErrorKind::Interrupted
                ) => {}
            Err(error) => return Err(error),
        }
        if text.len() > limit {
            return Ok(None);
        }
    }
    Ok(String::from_utf8(text).ok())
}

/// The offer that is the clipboard now, and the name to ask its text by.
fn offered(events: &[Event]) -> Option<(u32, &'static str)> {
    let offer = events
        .iter()
        .rev()
        .find(|event| (event.object, event.opcode) == (DEVICE, SELECTION))?
        .uint(0)
        // No object: an empty clipboard.
        .filter(|offer| *offer != 0)?;
    let types: Vec<String> = events
        .iter()
        .filter(|event| (event.object, event.opcode) == (offer, OFFERED_TYPE))
        .filter_map(|event| Some(event.text(0)?.0))
        .collect();
    let kind = TYPES
        .into_iter()
        .find(|kind| types.iter().any(|offered| offered == kind))?;
    Some((offer, kind))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::wayland_wire::stand_in::{self, Served};

    /// Apart from any object VOCO makes, as a compositor's own ids are.
    const OFFER: u32 = 0xff00_0001;

    fn globals() -> Vec<(u32, &'static str, u32)> {
        vec![(3, SEAT, 9), (8, MANAGER, 1)]
    }

    /// Takes VOCO's requests for its device on the seat, and nothing else.
    fn device_asked(served: &mut Served) {
        for (interface, id) in [(MANAGER, MANAGER_ID), (SEAT, SEAT_ID)] {
            let bound = Served::bound(&served.next_request().unwrap()).unwrap();
            assert_eq!((bound.1.as_str(), bound.3), (interface, id));
        }
        let device = served.next_request().unwrap();
        assert_eq!((device.object, device.opcode), (MANAGER_ID, GET_DEVICE));
        assert_eq!(
            (device.uint(0), device.uint(1)),
            (Some(DEVICE), Some(SEAT_ID))
        );
    }

    fn pipe() -> (OwnedFd, OwnedFd) {
        let mut ends = [0; 2];
        // SAFETY: two descriptors, each owned from here on.
        unsafe {
            assert_eq!(libc::pipe2(ends.as_mut_ptr(), libc::O_CLOEXEC), 0);
            (OwnedFd::from_raw_fd(ends[0]), OwnedFd::from_raw_fd(ends[1]))
        }
    }

    #[test]
    fn it_is_voco_s_only_where_the_earlier_protocol_is_gone() {
        let later = (8, MANAGER, 1);
        let earlier = (9, EARLIER_MANAGER, 2);
        for (offered, ours) in [
            (vec![later], true),
            (vec![later, earlier], false),
            (vec![earlier], false),
            (vec![], false),
        ] {
            let (mut wire, served) = stand_in::compositor(offered, |mut served| {
                assert!(served.next_request().is_none());
            });
            wire.list_globals().unwrap();
            assert_eq!(offers_only_the_later(&wire), ours);
            drop(wire);
            served.join().unwrap();
        }
    }

    #[test]
    fn the_text_is_served_to_each_reader_until_another_copy_takes_both_selections() {
        // More than a pipe holds at once.
        let text = "a synthetic phrase ".repeat(9000);
        let wanted = text.clone();
        let (mut wire, served) = stand_in::compositor(globals(), move |mut served| {
            device_asked(&mut served);
            for (index, source) in SOURCES.into_iter().enumerate() {
                let made = served.next_request().unwrap();
                assert_eq!((made.object, made.opcode), (MANAGER_ID, CREATE_SOURCE));
                assert_eq!(made.uint(0), Some(source));
                for kind in TYPES {
                    let offered = served.next_request().unwrap();
                    assert_eq!((offered.object, offered.opcode), (source, OFFER_TYPE));
                    assert_eq!(offered.text(0).unwrap().0, kind);
                }
                let set = served.next_request().unwrap();
                assert_eq!((set.object, set.opcode), (DEVICE, SET_SELECTION[index]));
                assert_eq!(set.uint(0), Some(source));
            }
            // The compositor tells every client of the new selection.
            served.event(DEVICE, DATA_OFFER, &[Arg::Uint(OFFER)]);
            let destroyed = served.next_request().unwrap();
            assert_eq!((destroyed.object, destroyed.opcode), (OFFER, DESTROY_OFFER));
            for source in [SOURCES[1], SOURCES[0]] {
                let (from, to) = pipe();
                let kind = [Arg::Text(TYPES[0])];
                served
                    .wire
                    .send_with_file(source, SEND, &kind, to.as_raw_fd())
                    .unwrap();
                drop(to);
                let mut read = String::new();
                std::fs::File::from(from).read_to_string(&mut read).unwrap();
                assert_eq!(read, wanted);
                served.event(source, CANCELLED, &[]);
            }
            // Nothing is held any more: VOCO closes the connection.
            assert!(served.next_request().is_none());
        });
        wire.list_globals().unwrap();
        let (asked, began) = (Asked::default(), Instant::now());
        assert!(!asked.since(began, Duration::from_millis(1)));
        let holder = hold_on(wire, &text, true, asked.clone()).unwrap();
        served.join().unwrap();
        // The next copy knows by that that the app has the text.
        assert!(asked.since(began, Duration::ZERO));
        assert!(!asked.since(Instant::now(), Duration::from_millis(1)));
        holder.join().unwrap();
    }

    /// What VOCO reads where the clipboard offers `kinds`, or is empty.
    fn read_from(kinds: Option<&'static [&'static str]>) -> (Option<String>, Option<String>) {
        let (mut wire, served) = stand_in::compositor(globals(), move |mut served| {
            device_asked(&mut served);
            let offer = kinds.map_or(0, |_| OFFER);
            if let Some(kinds) = kinds {
                served.event(DEVICE, DATA_OFFER, &[Arg::Uint(OFFER)]);
                for kind in kinds {
                    served.event(OFFER, OFFERED_TYPE, &[Arg::Text(kind)]);
                }
            }
            served.event(DEVICE, SELECTION, &[Arg::Uint(offer)]);
            let receive = served.next_request()?;
            assert_eq!((receive.object, receive.opcode), (OFFER, RECEIVE));
            let mut file = std::fs::File::from(served.wire.take_file().unwrap());
            std::io::Write::write_all(&mut file, "gr\u{fc}n".as_bytes()).unwrap();
            drop(file);
            assert!(served.next_request().is_none());
            Some(receive.text(0)?.0)
        });
        wire.list_globals().unwrap();
        let read = read_on(wire, 1 << 20).unwrap();
        (read, served.join().unwrap())
    }

    #[test]
    fn the_clipboard_is_read_as_the_best_text_it_offers() {
        let both: &[&str] = &["text/html", "STRING", "text/plain;charset=utf-8"];
        let (read, asked) = read_from(Some(both));
        assert_eq!(read.as_deref(), Some("gr\u{fc}n"));
        assert_eq!(asked.as_deref(), Some("text/plain;charset=utf-8"));
        // A picture, or nothing at all.
        assert_eq!(read_from(Some(&["image/png"])), (None, None));
        assert_eq!(read_from(None), (None, None));
    }

    #[test]
    fn a_compositor_without_a_clipboard_is_an_error_not_a_copy() {
        let (mut wire, served) = stand_in::compositor(vec![(3, SEAT, 9)], |mut served| {
            assert!(served.next_request().is_none());
        });
        wire.list_globals().unwrap();
        assert!(hold_on(wire, "text", true, Asked::default()).is_err());
        served.join().unwrap();
    }
}
