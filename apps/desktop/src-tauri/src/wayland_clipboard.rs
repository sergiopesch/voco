//! The clipboard on Wayland, held and read by VOCO itself.
//!
//! A program without a window reaches it through a data-control protocol:
//! wlroots' first one, as in Sway, Hyprland and earlier KDE Plasma, or its
//! successor `ext_data_control_v1`, the only one Plasma offers from 6.4. The
//! requests VOCO needs are the same in both. GNOME has neither. Plasma before
//! 6.4 keeps `wl-copy`: its KWin takes about 0.1 s over each new connection,
//! and more the larger the program, where VOCO opens one for every copy.
//!
//! `wl-copy` would hold the text too, but it doesn't say when an app has read
//! it: where the app was slow, the next piece took the last one's place before
//! that, so one was lost and the other typed twice. And it knows the successor
//! only from 2.3 on. An earlier one, as Ubuntu 26.04's, opens a window there
//! for every copy and every read, to have the keyboard focus for a moment:
//! VOCO's keys then went to it, or the app's selection was gone.
//!
//! A thread serves the text for as long as it is the clipboard's. When VOCO
//! quits, `wl-copy` takes it over where it knows the protocol
//! (`take_what_stays`); elsewhere it is gone, but for the desktop's own
//! clipboard, which on Plasma keeps the last one.

use std::io::{self, Read};
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
use std::sync::{Arc, Condvar, Mutex, MutexGuard, OnceLock};
use std::time::{Duration, Instant};

use crate::wayland_wire::{invalid, Arg, Event, Wire, FIRST_OBJECT};

const MANAGER: &str = "ext_data_control_manager_v1";
const EARLIER_MANAGER: &str = "zwlr_data_control_manager_v1";
/// Only KWin offers it.
const PLASMA: &str = "org_kde_plasma_shell";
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
pub(crate) fn offered_here() -> bool {
    static OFFERED: OnceLock<bool> = OnceLock::new();
    if let Some(offered) = OFFERED.get() {
        return *offered;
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
    asked.is_ok_and(|wire| *OFFERED.get_or_init(|| manager(&wire).is_some()))
}

/// The protocol to use here, and its version. The successor, where there are
/// both; of the earlier one, only a version that has the primary selection,
/// and none on KWin.
fn manager(wire: &Wire) -> Option<(u32, &'static str, u32)> {
    [(MANAGER, 1), (EARLIER_MANAGER, 2)]
        .into_iter()
        .find_map(|(interface, version)| {
            if interface == EARLIER_MANAGER && wire.global(PLASMA).is_some() {
                return None;
            }
            let (name, offered) = wire.global(interface)?;
            (offered >= version).then_some((name, interface, version))
        })
}

/// VOCO's side of the seat's selections, on a connection of its own.
fn open_device(wire: &mut Wire) -> io::Result<()> {
    let none = || invalid("the compositor offers no clipboard");
    let (manager, interface, version) = manager(wire).ok_or_else(none)?;
    let (seat, _) = wire.global(SEAT).ok_or_else(none)?;
    wire.bind(manager, interface, version, MANAGER_ID)?;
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
pub(crate) struct Asked(Arc<(Mutex<Reads>, Condvar)>);

#[derive(Default)]
struct Reads {
    last: Option<Instant>,
    /// Another program holds the clipboard now, and answers the app itself.
    lost: bool,
}

impl Asked {
    pub(crate) fn note(&self) {
        self.reads().last = Some(Instant::now());
        self.0 .1.notify_all();
    }

    pub(crate) fn lost(&self) {
        self.reads().lost = true;
        self.0 .1.notify_all();
    }

    fn reads(&self) -> MutexGuard<'_, Reads> {
        let (reads, _) = &*self.0;
        reads
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    /// Waits until one has asked since `keys`, for `timeout` from then at most,
    /// and only while VOCO would hear of it. When the last one did.
    pub(crate) fn since(&self, keys: Instant, timeout: Duration) -> Option<Instant> {
        let asked = |reads: &Reads| reads.last.filter(|last| *last >= keys);
        let left = (keys + timeout).saturating_duration_since(Instant::now());
        let (_, told) = &*self.0;
        let (reads, _) = told
            .wait_timeout_while(self.reads(), left, |reads| {
                !reads.lost && asked(reads).is_none()
            })
            .unwrap_or_else(|poisoned| poisoned.into_inner());
        asked(&reads)
    }

    /// Whether another program holds the clipboard now.
    pub(crate) fn is_lost(&self) -> bool {
        self.reads().lost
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
    for source in &held.sources {
        what_stays()[usize::from(*source == SOURCES[1])] = Some(Arc::clone(&held.text));
    }
    let goes_on = held.serve(&mut wire, &events);
    std::thread::Builder::new()
        .name("voco-clipboard".into())
        .spawn(move || {
            if goes_on {
                wire.listen(|wire, events| held.serve(wire, events));
            }
        })
}

/// What VOCO holds now in the clipboard and in the primary selection.
fn what_stays() -> MutexGuard<'static, [Option<Arc<str>>; 2]> {
    static STAYS: Mutex<[Option<Arc<str>>; 2]> = Mutex::new([None, None]);
    STAYS
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// The same, once, when VOCO quits and `wl-copy` can hold it instead: nothing
/// where only the successor is offered, which it may not know.
pub(crate) fn take_what_stays() -> [Option<Arc<str>>; 2] {
    let stays = std::mem::take(&mut *what_stays());
    let known = || connect().is_ok_and(|wire| wire.global(EARLIER_MANAGER).is_some());
    if stays.iter().any(Option::is_some) && known() {
        return stays;
    }
    [None, None]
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
                    if source == SOURCES[0] {
                        self.asked.lost();
                    }
                    // Unless a later copy of VOCO's own is there.
                    let mut stays = what_stays();
                    let stays = &mut stays[usize::from(source == SOURCES[1])];
                    if stays
                        .as_ref()
                        .is_some_and(|text| Arc::ptr_eq(text, &self.text))
                    {
                        *stays = None;
                    }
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
    fn it_is_voco_s_where_a_protocol_offers_both_selections() {
        let later = (8, MANAGER, 1);
        let earlier = (9, EARLIER_MANAGER, 2);
        for (offered, ours) in [
            (vec![later], Some((8, MANAGER, 1))),
            (vec![earlier, later], Some((8, MANAGER, 1))),
            (vec![earlier], Some((9, EARLIER_MANAGER, 2))),
            (vec![(9, EARLIER_MANAGER, 1)], None),
            (vec![earlier, (4, PLASMA, 8)], None),
            (vec![later, (4, PLASMA, 8)], Some((8, MANAGER, 1))),
            (vec![], None),
        ] {
            let (mut wire, served) = stand_in::compositor(offered, |mut served| {
                assert!(served.next_request().is_none());
            });
            wire.list_globals().unwrap();
            assert_eq!(manager(&wire), ours);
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
        assert!(asked.since(began, Duration::from_millis(1)).is_none());
        let holder = hold_on(wire, &text, true, asked.clone()).unwrap();
        served.join().unwrap();
        // The next copy knows by that that the app has the text.
        assert!(asked.since(began, Duration::ZERO).is_some());
        assert!(asked
            .since(Instant::now(), Duration::from_millis(1))
            .is_none());
        holder.join().unwrap();
        // Other copies have both selections: quitting leaves them alone.
        assert_eq!(*what_stays(), [None, None]);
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
