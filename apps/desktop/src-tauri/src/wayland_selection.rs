//! A paste's copy held by VOCO itself, where a Wayland compositor lets a
//! program set the selections without a window: KDE Plasma, Sway, Hyprland and
//! the others that offer a data-control protocol.
//!
//! wl-copy uses the same protocol, but says nothing of what becomes of the
//! text. VOCO then couldn't tell that an app was still busy, copied the next
//! words, and the app pasted those for both pastes' keys: one stop of half a
//! second cost the words of a paste and typed another's twice. A source of its
//! own gets `send` for each read and `cancelled` when somebody else copies, so
//! a paste here keeps the rules it has with xclip on X11 (selection_owner.rs,
//! Delivery in insertion.rs). `send` doesn't say who reads, as xclip doesn't.
//!
//! Each copy has a connection to the compositor (wayland_wire.rs) and a thread
//! of its own, both of which end once other copies have taken the selections it
//! set and every read has its text. The thread never waits for a reader: one
//! that stopped halfway keeps its own pipe and nothing else. It offers the
//! types wl-copy does for the same text.
//!
//! The text goes with this process, so at VOCO's exit wl-copy takes it over
//! (`end`); after a crash the last paste's words are off the clipboard. While no
//! app has read them, Stop leaves the copy where it is and changes what it gives
//! out (`SelectionOwners::change_text`): a busy foot or kitty pastes from the copy
//! its keys came with, and nothing once another has its place. wl-copy makes
//! every other copy the person is to paste for themselves, and the pastes' where
//! the compositor offers neither protocol or refuses VOCO.

use std::fs::File;
use std::io::{self, Write};
use std::os::fd::AsRawFd;
use std::sync::{Arc, Mutex, MutexGuard, TryLockError};
use std::time::{Duration, Instant};

use crate::selection_owner::{Selection, SelectionNotes, SelectionOwners};
use crate::wayland_wire::{invalid, Arg, Event, Wire, FIRST_OBJECT};

/// The protocol and the older one it was made from, with the version VOCO uses
/// of each, the first that has PRIMARY. Their requests and events are the same.
const MANAGERS: [(&str, u32); 2] = [
    ("ext_data_control_manager_v1", 1),
    ("zwlr_data_control_manager_v1", 2),
];
/// The types wl-copy offers for VOCO's text.
const TYPES: [&str; 5] = [
    "text/plain;charset=utf-8",
    "text/plain",
    "TEXT",
    "STRING",
    "UTF8_STRING",
];

/// A pipe with room takes this much without a wait (PIPE_BUF). It isn't made
/// non-blocking instead: the reader can share what it gave with others.
const PIECE: usize = 4096;

// The objects VOCO makes, in the order it makes them.
const SEAT: u32 = FIRST_OBJECT;
const MANAGER: u32 = FIRST_OBJECT + 1;
const DEVICE: u32 = FIRST_OBJECT + 2;
/// Each selection's source, CLIPBOARD's first.
const SOURCES: [u32; 2] = [FIRST_OBJECT + 3, FIRST_OBJECT + 4];
/// The selections, in the order of `SOURCES`, with the device's request that
/// sets each.
const SELECTIONS: [(Selection, u16); 2] = [(Selection::Clipboard, 0), (Selection::Primary, 2)];

/// Whether this process's compositor offers the protocol, once it has said.
static OFFERED: Mutex<Option<bool>> = Mutex::new(None);

/// The latest copy, for VOCO's exit.
enum Latest {
    None,
    Made(SelectionNotes),
    /// VOCO ends: nothing is copied here any more.
    Ended,
}

static LATEST: Mutex<Latest> = Mutex::new(Latest::None);
/// The longest VOCO's exit waits for a copy on its way, which takes a few
/// milliseconds: a compositor that no longer answers must not keep VOCO from
/// quitting.
const EXIT_WAIT: Duration = Duration::from_millis(500);

fn lock<T>(mutex: &Mutex<T>) -> MutexGuard<'_, T> {
    mutex
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// Whether VOCO can hold a copy itself here. The compositor is asked once,
/// unless it didn't answer. A strict snap types through GNOME alone, which has
/// no such protocol, and asks no other compositor.
pub(crate) fn available() -> bool {
    if crate::confinement::is_snap() {
        return false;
    }
    let mut offered = lock(&OFFERED);
    if offered.is_none() {
        let asked = Wire::connect().and_then(|mut wire| {
            wire.list_globals()?;
            Ok(manager(&wire).is_some())
        });
        match asked {
            Ok(offers) => *offered = Some(offers),
            Err(error) => log::warn!("The compositor didn't say how VOCO may copy: {error}"),
        }
    }
    *offered == Some(true)
}

/// Copies `text` to CLIPBOARD and PRIMARY, and returns once the compositor has
/// both: the keys VOCO sends next reach an app after the new text. It waits at
/// most `timeout` for each of two answers. After an error the compositor took no
/// copy, unless it was late (`may_still_take`). One that refuses VOCO the
/// protocol is asked no more.
pub(crate) fn own(text: &str, timeout: Duration) -> io::Result<SelectionOwners> {
    let connect = || {
        let mut wire = Wire::connect()?;
        wire.answer_within(timeout)?;
        Ok(wire)
    };
    own_on(connect, text)
}

/// Whether `own` failed because the compositor didn't answer in time: it may take
/// the copy once it does, also in place of one made since, and then clears it.
pub(crate) fn may_still_take(error: &io::Error) -> bool {
    matches!(
        error.kind(),
        io::ErrorKind::TimedOut | io::ErrorKind::WouldBlock
    )
}

fn own_on(connect: impl FnOnce() -> io::Result<Wire>, text: &str) -> io::Result<SelectionOwners> {
    let mut latest = lock(&LATEST);
    if matches!(*latest, Latest::Ended) {
        return Err(io::Error::other("VOCO is ending"));
    }
    let copied = connect().and_then(|wire| copy(wire, text));
    if copied
        .as_ref()
        .is_err_and(|error| error.kind() == io::ErrorKind::PermissionDenied)
    {
        *lock(&OFFERED) = Some(false);
    }
    let (owners, notes) = copied?;
    *latest = Latest::Made(notes);
    Ok(owners)
}

/// For VOCO's exit: the text of the latest copy and the selections that still
/// hold it, which need another owner then. Nothing is copied here afterwards.
pub(crate) fn end() -> Option<(Arc<str>, Vec<Selection>)> {
    let deadline = Instant::now() + EXIT_WAIT;
    let mut latest = loop {
        match LATEST.try_lock() {
            Ok(latest) => break latest,
            Err(TryLockError::Poisoned(poisoned)) => break poisoned.into_inner(),
            Err(TryLockError::WouldBlock) if Instant::now() >= deadline => return None,
            Err(TryLockError::WouldBlock) => std::thread::sleep(Duration::from_millis(2)),
        }
    };
    let Latest::Made(notes) = std::mem::replace(&mut *latest, Latest::Ended) else {
        return None;
    };
    let held = notes.held();
    (!held.is_empty()).then(|| (notes.text(), held))
}

/// The protocol's global in the compositor `wire` leads to: its name, its
/// interface and the version VOCO uses.
fn manager(wire: &Wire) -> Option<(u32, &'static str, u32)> {
    MANAGERS.iter().find_map(|&(interface, version)| {
        let (name, offered) = wire.global(interface)?;
        (offered >= version).then_some((name, interface, version))
    })
}

/// Sets both selections over `wire`, and leaves the connection to a thread that
/// serves their readers.
fn copy(mut wire: Wire, text: &str) -> io::Result<(SelectionOwners, SelectionNotes)> {
    wire.list_globals()?;
    let (Some((manager, interface, version)), Some((seat, _))) =
        (manager(&wire), wire.global("wl_seat"))
    else {
        return Err(invalid("the compositor offers no data control any more"));
    };
    wire.bind(seat, "wl_seat", 1, SEAT)?;
    wire.bind(manager, interface, version, MANAGER)?;
    // manager.get_data_device
    wire.send(MANAGER, 1, &[Arg::Uint(DEVICE), Arg::Uint(SEAT)])?;
    for (source, (_, set)) in SOURCES.into_iter().zip(SELECTIONS) {
        // manager.create_data_source
        wire.send(MANAGER, 0, &[Arg::Uint(source)])?;
        for kind in TYPES {
            // source.offer
            wire.send(source, 0, &[Arg::Text(kind)])?;
        }
        // device.set_selection or device.set_primary_selection
        wire.send(DEVICE, set, &[Arg::Uint(source)])?;
    }
    let events = wire.settle()?;
    let (owners, notes) = SelectionOwners::voco(SELECTIONS.map(|(selection, _)| selection), text);
    let mut server = Server {
        wire,
        notes: notes.clone(),
        transfers: Vec::new(),
    };
    server.take(events)?;
    std::thread::Builder::new()
        .name("voco-selection".into())
        .spawn(move || server.serve())?;
    Ok((owners, notes))
}

/// One reader's pipe, the text it gets, and how much of that is in it.
struct Transfer {
    source: usize,
    pipe: File,
    text: Arc<str>,
    written: usize,
}

struct Server {
    wire: Wire,
    notes: SelectionNotes,
    transfers: Vec<Transfer>,
}

impl Server {
    /// Serves the readers until other copies have both selections and the last
    /// reader has its text, or the compositor is gone.
    fn serve(mut self) {
        if let Err(error) = self.serve_until_done() {
            log::warn!("The compositor no longer holds VOCO's copy: {error}");
        }
        for source in 0..SOURCES.len() {
            self.notes.gone(source);
        }
    }

    fn serve_until_done(&mut self) -> io::Result<()> {
        loop {
            for source in 0..SOURCES.len() {
                let read_now = self.transfers.iter().any(|read| read.source == source);
                if !self.notes.holds(source) && !read_now {
                    self.notes.gone(source);
                }
            }
            if self.transfers.is_empty() && self.notes.held().is_empty() {
                return Ok(());
            }
            let wire = libc::pollfd {
                fd: self.wire.as_raw_fd(),
                events: libc::POLLIN,
                revents: 0,
            };
            let readers = self.transfers.iter().map(|transfer| libc::pollfd {
                fd: transfer.pipe.as_raw_fd(),
                events: libc::POLLOUT,
                revents: 0,
            });
            let mut watched: Vec<_> = std::iter::once(wire).chain(readers).collect();
            // SAFETY: `watched` holds that many descriptors, all open here.
            let ready = unsafe { libc::poll(watched.as_mut_ptr(), watched.len() as _, -1) };
            if ready < 0 {
                let error = io::Error::last_os_error();
                if error.kind() == io::ErrorKind::Interrupted {
                    continue;
                }
                return Err(error);
            }
            self.write_texts(&watched[1..]);
            if watched[0].revents != 0 {
                let events = self.wire.arrived()?;
                self.take(events)?;
            }
        }
    }

    /// Takes in what the compositor sent: readers, copies that took a selection
    /// over, and the offers it makes VOCO of every copy, which it gives back.
    fn take(&mut self, events: Vec<Event>) -> io::Result<()> {
        for event in events {
            let source = SOURCES.iter().position(|&id| id == event.object);
            match (source, event.object, event.opcode) {
                // source.send
                (Some(source), _, 0) => {
                    let pipe = self
                        .wire
                        .take_file()
                        .ok_or_else(|| invalid("a read without its file"))?;
                    self.transfers.push(Transfer {
                        source,
                        pipe: File::from(pipe),
                        text: self.notes.text(),
                        written: 0,
                    });
                }
                // source.cancelled, then source.destroy
                (Some(source), id, 1) => {
                    self.notes.lost(source);
                    self.wire.send(id, 1, &[])?;
                }
                // device.data_offer, then offer.destroy
                (None, DEVICE, 0) => {
                    let offer = event
                        .uint(0)
                        .ok_or_else(|| invalid("an offer without its name"))?;
                    self.wire.send(offer, 1, &[])?;
                }
                _ => {}
            }
        }
        Ok(())
    }

    /// Writes a piece of the text to each reader whose pipe `ready` shows room.
    /// The read counts once all of the text is in the pipe, as an app that stops
    /// then still has it, or once the reader has closed it.
    fn write_texts(&mut self, ready: &[libc::pollfd]) {
        let notes = &self.notes;
        let mut ready = ready.iter();
        self.transfers.retain_mut(|read| {
            if ready.next().is_none_or(|pipe| pipe.revents == 0) {
                return true;
            }
            let text = read.text.as_bytes();
            let rest = &text[read.written..];
            match read.pipe.write(&rest[..rest.len().min(PIECE)]) {
                Ok(written) if read.written + written < text.len() => {
                    read.written += written;
                    return true;
                }
                Err(error) if error.kind() == io::ErrorKind::Interrupted => return true,
                _ => notes.served(read.source),
            }
            false
        });
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::wayland_wire::stand_in::{self, Served};
    use std::io::Read;
    use std::os::fd::OwnedFd;
    use std::sync::mpsc;

    const PATIENCE: Duration = Duration::from_secs(5);
    const EXT: (u32, &str, u32) = (21, MANAGERS[0].0, 1);
    const SEAT_GLOBAL: (u32, &str, u32) = (11, "wl_seat", 9);

    /// What the stand-in's other programs do.
    enum Ask {
        /// One reads a selection as `kind`, through this pipe.
        Read(Selection, &'static str, OwnedFd),
        /// One copies, so that VOCO's copy is cancelled.
        Copy(Selection),
    }

    /// A stand-in compositor with a data-control protocol. It offers VOCO each
    /// copy, as it does every program, and takes those offers back; it ends once
    /// VOCO closes, or the test has no more to ask, and returns the types VOCO
    /// offered for each selection, CLIPBOARD's first.
    fn serve(mut served: Served, asked: mpsc::Receiver<Ask>) -> [Vec<String>; 2] {
        let mut types = [Vec::new(), Vec::new()];
        let (mut set, mut offers) = ([false; 2], 0u32);
        served.wait_at_most(Duration::from_millis(5));
        loop {
            let place = |selection| usize::from(selection == Selection::Primary);
            match asked.try_recv() {
                Ok(Ask::Read(selection, kind, pipe)) => {
                    assert!(set[place(selection)], "{selection:?} isn't VOCO's");
                    let source = SOURCES[place(selection)];
                    let _ =
                        served
                            .wire
                            .send_with_file(source, 0, &[Arg::Text(kind)], pipe.as_raw_fd());
                }
                Ok(Ask::Copy(selection)) => {
                    set[place(selection)] = false;
                    served.event(SOURCES[place(selection)], 1, &[]);
                }
                Err(mpsc::TryRecvError::Empty) => {}
                Err(mpsc::TryRecvError::Disconnected) => return types,
            }
            let request = match served.next_request() {
                Some(request) => request,
                None if served.closed() => break,
                None => continue,
            };
            let uint = |word| request.uint(word).unwrap();
            if let Some((name, interface, version, id)) = Served::bound(&request) {
                match interface.as_str() {
                    "wl_seat" => assert_eq!((name, version, id), (11, 1, SEAT)),
                    _ => assert_eq!(
                        (name, interface.as_str(), version, id),
                        (21, EXT.1, 1, MANAGER)
                    ),
                }
                continue;
            }
            match (request.object, request.opcode) {
                (MANAGER, 1) => assert_eq!((uint(0), uint(1)), (DEVICE, SEAT)),
                (MANAGER, 0) => assert!(SOURCES.contains(&uint(0))),
                (DEVICE, which @ (0 | 2)) => {
                    let place = usize::from(which == 2);
                    assert_eq!(uint(0), SOURCES[place]);
                    set[place] = true;
                    offers += 1;
                    // device.data_offer
                    served.event(DEVICE, 0, &[Arg::Uint(0xff00_0000 + offers)]);
                }
                (source, 0) if SOURCES.contains(&source) => {
                    types[usize::from(source == SOURCES[1])].push(request.text(0).unwrap().0);
                }
                // source.destroy, once it was cancelled
                (source, 1) if SOURCES.contains(&source) => {
                    assert!(!set[usize::from(source == SOURCES[1])]);
                }
                (offer, 1) if offer >= 0xff00_0000 => offers -= 1,
                other => panic!("an unexpected request: {other:?}"),
            }
        }
        assert_eq!(offers, 0, "offers VOCO didn't give back");
        types
    }

    type StandIn = std::thread::JoinHandle<[Vec<String>; 2]>;

    fn compositor(globals: Vec<(u32, &'static str, u32)>) -> (Wire, mpsc::Sender<Ask>, StandIn) {
        let (ask, asked) = mpsc::channel();
        let (wire, served) = stand_in::compositor(globals, move |served| serve(served, asked));
        (wire, ask, served)
    }

    fn copied(text: &str) -> (SelectionOwners, mpsc::Sender<Ask>, StandIn) {
        let (wire, ask, served) = compositor(vec![SEAT_GLOBAL, EXT]);
        let (owners, _) = copy(wire, text).unwrap();
        (owners, ask, served)
    }

    /// A program asks for a selection; what it gets comes out of the pipe.
    fn read(ask: &mpsc::Sender<Ask>, selection: Selection) -> std::io::PipeReader {
        let (reader, writer) = std::io::pipe().unwrap();
        ask.send(Ask::Read(selection, TYPES[0], writer.into()))
            .unwrap();
        reader
    }

    fn all_of(mut pipe: std::io::PipeReader) -> String {
        let mut text = String::new();
        pipe.read_to_string(&mut text).unwrap();
        text
    }

    fn until(what: &str, happened: impl Fn() -> bool) {
        let deadline = Instant::now() + PATIENCE;
        while !happened() {
            assert!(Instant::now() < deadline, "never {what}");
            std::thread::sleep(Duration::from_millis(2));
        }
    }

    #[test]
    fn a_copy_of_vocos_own_tells_of_each_read_and_of_the_copy_that_ends_it() {
        let (owners, ask, served) = copied("naïve words");
        assert_eq!(owners.reads(), Some(0));
        assert!(!owners.lost_a_selection());
        assert_eq!(all_of(read(&ask, Selection::Primary)), "naïve words");
        until("read", || owners.reads() == Some(1));
        // The app's read after the keys ends the wait, as on X11.
        let keys = Instant::now();
        assert_eq!(owners.clipboard_served_by(keys), 0);
        assert_eq!(all_of(read(&ask, Selection::Clipboard)), "naïve words");
        let read = owners.read_after(keys, PATIENCE).unwrap();
        assert_eq!((read.selection, read.earlier), (Selection::Clipboard, 1));

        ask.send(Ask::Copy(Selection::Clipboard)).unwrap();
        until("lost", || owners.lost_a_selection());
        // PRIMARY still has the words.
        assert!(!owners.all_gone());
        assert_eq!(all_of(self::read(&ask, Selection::Primary)), "naïve words");
        ask.send(Ask::Copy(Selection::Primary)).unwrap();
        until("gone", || owners.all_gone());
        // Nothing is left to serve, so VOCO has closed its connection.
        let types = served.join().unwrap();
        assert_eq!(types, [TYPES.map(str::to_owned), TYPES.map(str::to_owned)]);
    }

    #[test]
    fn a_reader_that_stopped_halfway_holds_up_nobody_and_hasnt_read() {
        // More than a pipe holds, as a whole dictation copied in one go can be.
        let text = "word ".repeat(20_000);
        let (owners, ask, served) = copied(&text);
        let mut stopped = read(&ask, Selection::Clipboard);
        let mut first = [0; 5];
        stopped.read_exact(&mut first).unwrap();
        let others: Vec<_> = (0..12)
            .map(|_| {
                let pipe = read(&ask, Selection::Clipboard);
                std::thread::spawn(move || all_of(pipe))
            })
            .collect();
        for other in others {
            assert!(other.join().unwrap() == text);
        }
        until("read", || owners.reads() == Some(12));
        // It still gets the rest, even once somebody else has copied.
        for selection in [Selection::Clipboard, Selection::Primary] {
            ask.send(Ask::Copy(selection)).unwrap();
        }
        until("lost", || owners.lost_a_selection());
        std::thread::sleep(Duration::from_millis(50));
        assert!(!owners.all_gone());
        assert!(all_of(stopped) == text[first.len()..]);
        until("gone", || owners.all_gone());
        assert_eq!(owners.reads(), Some(13));
        served.join().unwrap();
    }

    #[test]
    fn a_copy_gives_out_a_changed_text_as_the_same_copy() {
        let text = "word ".repeat(20_000);
        let (owners, ask, served) = copied(&text);
        let mut early = read(&ask, Selection::Primary);
        let mut first = [0; 5];
        early.read_exact(&mut first).unwrap();
        let both = [Selection::Clipboard, Selection::Primary];
        assert_eq!(owners.change_text("the words, and more"), both);
        for selection in both {
            assert_eq!(all_of(read(&ask, selection)), "the words, and more");
        }
        // Who had begun to read gets the rest of what was there then.
        assert!(all_of(early) == text[first.len()..]);
        assert!(!owners.lost_a_selection());

        ask.send(Ask::Copy(Selection::Clipboard)).unwrap();
        until("lost", || owners.lost_a_selection());
        assert_eq!(owners.change_text("more yet"), [Selection::Primary]);
        assert_eq!(all_of(read(&ask, Selection::Primary)), "more yet");
        // Each selection was set once: another copy would offer its types again.
        drop(ask);
        let types = served.join().unwrap();
        assert_eq!(types, [TYPES.map(str::to_owned), TYPES.map(str::to_owned)]);
    }

    #[test]
    fn a_reader_that_goes_away_early_ends_only_its_own_read() {
        let (owners, ask, served) = copied(&"word ".repeat(20_000));
        drop(read(&ask, Selection::Clipboard));
        until("read", || owners.reads() == Some(1));
        assert!(!owners.all_gone() && !owners.lost_a_selection());
        assert_eq!(all_of(read(&ask, Selection::Clipboard)).len(), 100_000);
        drop(ask);
        served.join().unwrap();
    }

    #[test]
    fn a_compositor_that_goes_away_takes_the_copy_but_nobody_copied_over_it() {
        let (owners, ask, served) = copied("words");
        drop(ask);
        served.join().unwrap();
        until("gone", || owners.all_gone());
        assert!(!owners.lost_a_selection());
        assert_eq!(owners.reads(), Some(0));
    }

    #[test]
    fn voco_copies_itself_only_over_a_protocol_with_both_selections() {
        let (ext, wlr) = (MANAGERS[0].0, MANAGERS[1].0);
        for (globals, chosen) in [
            (vec![(31, ext, 1)], Some((31, ext, 1))),
            (vec![(32, wlr, 2)], Some((32, wlr, 2))),
            // Both, as Sway and Hyprland offer them, in either order.
            (vec![(32, wlr, 2), (31, ext, 1)], Some((31, ext, 1))),
            // The older protocol's first version has no PRIMARY.
            (vec![(32, wlr, 1)], None),
            (vec![], None),
        ] {
            let (mut wire, ask, served) = compositor(globals);
            wire.list_globals().unwrap();
            assert_eq!(manager(&wire), chosen);
            if chosen.is_none() {
                assert!(copy(wire, "words").is_err());
            } else {
                drop(wire);
            }
            served.join().unwrap();
            drop(ask);
        }
    }

    #[test]
    fn a_compositor_that_refuses_the_protocol_took_no_copy() {
        let (wire, served) = stand_in::compositor(vec![SEAT_GLOBAL, EXT], |mut served| {
            while let Some(request) = served.next_request() {
                if request.object == MANAGER {
                    return served.refuse(MANAGER, "not for you");
                }
            }
        });
        let refused = copy(wire, "words").err().unwrap();
        assert_eq!(refused.kind(), io::ErrorKind::PermissionDenied);
        served.join().unwrap();
    }

    #[test]
    fn a_compositor_that_answers_late_may_still_take_the_copy() {
        let (wake, asleep) = mpsc::channel::<()>();
        let (mut wire, served) =
            stand_in::compositor(vec![SEAT_GLOBAL, EXT], move |_| asleep.recv().ok());
        wire.answer_within(Duration::from_millis(30)).unwrap();
        let late = copy(wire, "words").err().unwrap();
        assert!(may_still_take(&late), "{late:?}");
        assert!(!may_still_take(&invalid("no such protocol")));
        drop(wake);
        served.join().unwrap();
    }

    /// Against the compositor `WAYLAND_DISPLAY` names, run by hand where one
    /// offers a data-control protocol (scripts/test-sway-keyboard.sh), with
    /// wl-clipboard's programs as the others that read and copy.
    #[test]
    #[ignore = "needs a running compositor with a data-control protocol"]
    fn a_real_compositor_lets_voco_hold_its_copy() {
        let run = |program: &str, arguments: &[&str]| {
            let output = std::process::Command::new(program)
                .args(arguments)
                .stdin(std::process::Stdio::null())
                .stderr(std::process::Stdio::inherit())
                .output()
                .unwrap();
            assert!(output.status.success(), "{program}");
            String::from_utf8(output.stdout).unwrap()
        };
        let pasted = |which| run("wl-paste", &["--no-newline", which]);
        // More than a pipe holds.
        let text = "naïve words ".repeat(7_500);
        let owners = own(&text, PATIENCE).unwrap();
        assert_eq!(owners.reads(), Some(0));
        assert!(pasted("--") == text && pasted("--primary") == text);
        until("read", || owners.reads() == Some(2));
        assert!(!owners.lost_a_selection());
        let _ = std::process::Command::new("wl-copy").arg("theirs").status();
        until("lost", || owners.lost_a_selection());
        assert_eq!(pasted("--"), "theirs");
        assert!(!owners.all_gone() && pasted("--primary") == text);
        // VOCO's own next copy takes the last one's place the same way.
        let next = own("next words", PATIENCE).unwrap();
        until("gone", || owners.all_gone());
        assert_eq!(pasted("--"), "next words");
        assert!(!next.lost_a_selection());
    }

    /// The only test that ends the copies of this process.
    #[test]
    fn what_voco_still_holds_as_it_ends_is_handed_on_once() {
        let (wire, ask, served) = compositor(vec![SEAT_GLOBAL, EXT]);
        let owners = own_on(|| Ok(wire), "the last words").unwrap();
        ask.send(Ask::Copy(Selection::Primary)).unwrap();
        until("lost", || owners.lost_a_selection());
        owners.change_text("the last words, and more");
        let (text, held) = end().unwrap();
        assert_eq!(&*text, "the last words, and more");
        assert_eq!(held, [Selection::Clipboard]);
        // A paste still on its way copies with wl-copy from then on.
        assert!(own_on(|| panic!("connected again"), "more").is_err());
        assert!(end().is_none());
        drop(ask);
        served.join().unwrap();
    }
}
