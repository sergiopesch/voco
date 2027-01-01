//! VOCO's side of a connection to the Wayland compositor.
//!
//! VOCO's window speaks to the compositor through GTK. The three things VOCO
//! asks a compositor for itself, a keyboard of its own in Sway
//! (wayland_keyboard.rs), the modifiers held on KDE Plasma (kwin_keystate.rs)
//! and the selections for a paste (wayland_selection.rs), are a handful of
//! requests each, on connections of their own. So this speaks the wire protocol directly: an object is a
//! number, a message is its object, its opcode and size, then its arguments
//! in 32-bit words of the machine's byte order, and a file descriptor
//! travels beside the bytes. Every exchange ends with `wl_display.sync`,
//! whose answer says the compositor has handled everything sent before it.

use std::collections::VecDeque;
use std::io::{self, Write};
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd, RawFd};
use std::os::unix::net::UnixStream;
use std::path::PathBuf;
use std::time::{Duration, Instant};

/// The compositor answers within an event-loop turn; this only bounds a hang.
const ANSWER_TIMEOUT: Duration = Duration::from_secs(1);

/// `wl_display`, the object every connection starts with.
pub(crate) const DISPLAY: u32 = 1;
const REGISTRY: u32 = 2;
/// The id of each sync's callback: the compositor frees it after each answer.
const CALLBACK: u32 = 3;
/// The first id for a caller's own objects.
pub(crate) const FIRST_OBJECT: u32 = 4;

/// One argument of a request.
pub(crate) enum Arg<'a> {
    Uint(u32),
    Text(&'a str),
}

/// A message's bytes: the object, the opcode with the message's size above
/// it, then each argument in 32-bit words, a text with its length and a NUL.
pub(crate) fn message(object: u32, opcode: u16, args: &[Arg]) -> Vec<u8> {
    let mut body = Vec::new();
    for arg in args {
        match arg {
            Arg::Uint(value) => body.extend_from_slice(&value.to_ne_bytes()),
            Arg::Text(text) => {
                let length = text.len() as u32 + 1;
                body.extend_from_slice(&length.to_ne_bytes());
                body.extend_from_slice(text.as_bytes());
                body.resize(body.len() + 1 + (4 - length as usize % 4) % 4, 0);
            }
        }
    }
    let size = 8 + body.len() as u32;
    let mut message = Vec::with_capacity(size as usize);
    message.extend_from_slice(&object.to_ne_bytes());
    message.extend_from_slice(&((size << 16) | u32::from(opcode)).to_ne_bytes());
    message.extend_from_slice(&body);
    message
}

/// An event as it arrived: its object, its opcode and its arguments' bytes.
#[derive(Debug)]
pub(crate) struct Event {
    pub(crate) object: u32,
    pub(crate) opcode: u16,
    body: Vec<u8>,
}

impl Event {
    /// An event of whole numbers, for the tests of what reads them.
    #[cfg(test)]
    pub(crate) fn of(object: u32, opcode: u16, words: &[u32]) -> Self {
        Self {
            object,
            opcode,
            body: words.iter().flat_map(|word| word.to_ne_bytes()).collect(),
        }
    }

    pub(crate) fn uint(&self, word: usize) -> Option<u32> {
        let bytes = self.body.get(word * 4..word * 4 + 4)?;
        Some(u32::from_ne_bytes(bytes.try_into().ok()?))
    }

    /// The text that starts at `word`, and the word after it.
    pub(crate) fn text(&self, word: usize) -> Option<(String, usize)> {
        let length = self.uint(word)? as usize;
        let start = (word + 1) * 4;
        let bytes = self.body.get(start..start + length.checked_sub(1)?)?;
        Some((
            String::from_utf8_lossy(bytes).into_owned(),
            word + 1 + length.div_ceil(4),
        ))
    }
}

/// The first whole message in `incoming`, taken out of it.
fn next_message(incoming: &mut Vec<u8>) -> io::Result<Option<Event>> {
    if incoming.len() < 8 {
        return Ok(None);
    }
    let word = |at: usize| u32::from_ne_bytes(incoming[at..at + 4].try_into().unwrap());
    let (object, second) = (word(0), word(4));
    let size = (second >> 16) as usize;
    if size < 8 || !size.is_multiple_of(4) {
        return Err(invalid("a Wayland message of an impossible size"));
    }
    if incoming.len() < size {
        return Ok(None);
    }
    let body = incoming[8..size].to_vec();
    incoming.drain(..size);
    Ok(Some(Event {
        object,
        opcode: second as u16,
        body,
    }))
}

pub(crate) fn invalid(what: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, what.to_string())
}

/// The compositor's socket, as `WAYLAND_DISPLAY` names it: a path, or a name
/// in the runtime directory.
fn socket_path(display: Option<String>, runtime: Option<PathBuf>) -> Option<PathBuf> {
    let display = display.filter(|name| !name.is_empty())?;
    if display.starts_with('/') {
        Some(PathBuf::from(display))
    } else {
        Some(runtime?.join(display))
    }
}

/// How far the compositor's answer to a `wl_display.sync` has come.
#[derive(Default)]
struct Answer {
    done: bool,
    /// The callback's id is VOCO's to use again.
    freed: bool,
}

/// VOCO's side of one connection to the compositor.
pub(crate) struct Wire {
    stream: UnixStream,
    incoming: Vec<u8>,
    /// File descriptors that arrived beside the bytes, in order.
    files: VecDeque<OwnedFd>,
    /// What the compositor offers: each global's name, interface and version.
    globals: Vec<(u32, String, u32)>,
    /// A send that found the connection closed. A compositor that refuses a
    /// request says why and closes, so the reason is still to be read, and
    /// the next `settle` reports it, or this.
    closed: Option<io::Error>,
    /// How long `settle` waits for its answer.
    timeout: Duration,
}

/// The session's compositor, at its socket.
pub(crate) fn open() -> io::Result<UnixStream> {
    let path = socket_path(
        std::env::var("WAYLAND_DISPLAY").ok(),
        std::env::var_os("XDG_RUNTIME_DIR").map(PathBuf::from),
    )
    .ok_or_else(|| io::Error::new(io::ErrorKind::NotFound, "no Wayland display is named"))?;
    UnixStream::connect(path)
}

impl Wire {
    /// A new connection to the session's compositor.
    pub(crate) fn connect() -> io::Result<Self> {
        Self::new(open()?)
    }

    pub(crate) fn new(stream: UnixStream) -> io::Result<Self> {
        let mut wire = Self {
            stream,
            incoming: Vec::new(),
            files: VecDeque::new(),
            globals: Vec::new(),
            closed: None,
            timeout: ANSWER_TIMEOUT,
        };
        wire.answer_within(ANSWER_TIMEOUT)?;
        Ok(wire)
    }

    /// Gives the compositor `timeout` for each answer from now on.
    pub(crate) fn answer_within(&mut self, timeout: Duration) -> io::Result<()> {
        self.stream.set_read_timeout(Some(timeout))?;
        self.stream.set_write_timeout(Some(timeout))?;
        self.timeout = timeout;
        Ok(())
    }

    /// Keeps a send's failure on a closed connection for the next `settle`.
    fn sent(&mut self, result: io::Result<()>) -> io::Result<()> {
        match result {
            Err(error)
                if matches!(
                    error.kind(),
                    io::ErrorKind::BrokenPipe | io::ErrorKind::ConnectionReset
                ) =>
            {
                self.closed.get_or_insert(error);
                Ok(())
            }
            other => other,
        }
    }

    pub(crate) fn send(&mut self, object: u32, opcode: u16, args: &[Arg]) -> io::Result<()> {
        let result = self.stream.write_all(&message(object, opcode, args));
        self.sent(result)
    }

    /// A message that carries a file descriptor beside its bytes.
    pub(crate) fn send_with_file(
        &mut self,
        object: u32,
        opcode: u16,
        args: &[Arg],
        file: RawFd,
    ) -> io::Result<()> {
        let bytes = message(object, opcode, args);
        let mut part = libc::iovec {
            iov_base: bytes.as_ptr() as *mut libc::c_void,
            iov_len: bytes.len(),
        };
        // Room for one descriptor's control message, aligned for its header.
        let mut control = [0u64; 4];
        let space = unsafe { libc::CMSG_SPACE(size_of::<RawFd>() as u32) } as usize;
        debug_assert!(space <= size_of_val(&control));
        // SAFETY: the header points at `part` and `control`, which outlive
        // the call, and the one control message fits in `control`.
        let sent = unsafe {
            let mut header: libc::msghdr = std::mem::zeroed();
            header.msg_iov = &mut part;
            header.msg_iovlen = 1;
            header.msg_control = control.as_mut_ptr().cast();
            header.msg_controllen = space as _;
            let first = libc::CMSG_FIRSTHDR(&header);
            (*first).cmsg_level = libc::SOL_SOCKET;
            (*first).cmsg_type = libc::SCM_RIGHTS;
            (*first).cmsg_len = libc::CMSG_LEN(size_of::<RawFd>() as u32) as _;
            std::ptr::write_unaligned(libc::CMSG_DATA(first).cast::<RawFd>(), file);
            libc::sendmsg(self.stream.as_raw_fd(), &header, libc::MSG_NOSIGNAL)
        };
        let result = match sent {
            sent if sent < 0 => Err(io::Error::last_os_error()),
            sent if sent as usize == bytes.len() => Ok(()),
            _ => Err(io::Error::new(
                io::ErrorKind::WriteZero,
                "a Wayland message went out in part",
            )),
        };
        self.sent(result)
    }

    /// Reads what the other side sent, with the descriptors beside it.
    fn receive(&mut self) -> io::Result<()> {
        let mut bytes = [0u8; 4096];
        let mut part = libc::iovec {
            iov_base: bytes.as_mut_ptr().cast(),
            iov_len: bytes.len(),
        };
        let mut control = [0u64; 32];
        // SAFETY: the header points at `part` and `control`, which outlive
        // the call; each control message is read within the length the
        // kernel reports for it.
        let received = unsafe {
            let mut header: libc::msghdr = std::mem::zeroed();
            header.msg_iov = &mut part;
            header.msg_iovlen = 1;
            header.msg_control = control.as_mut_ptr().cast();
            header.msg_controllen = size_of_val(&control) as _;
            let received =
                libc::recvmsg(self.stream.as_raw_fd(), &mut header, libc::MSG_CMSG_CLOEXEC);
            if received >= 0 {
                let mut next = libc::CMSG_FIRSTHDR(&header);
                while !next.is_null() {
                    if (*next).cmsg_level == libc::SOL_SOCKET
                        && (*next).cmsg_type == libc::SCM_RIGHTS
                    {
                        let data = libc::CMSG_DATA(next);
                        let length = (*next).cmsg_len as usize - libc::CMSG_LEN(0) as usize;
                        for index in 0..length / size_of::<RawFd>() {
                            let file = std::ptr::read_unaligned(data.cast::<RawFd>().add(index));
                            self.files.push_back(OwnedFd::from_raw_fd(file));
                        }
                    }
                    next = libc::CMSG_NXTHDR(&header, next);
                }
            }
            received
        };
        match received {
            received if received < 0 => Err(io::Error::last_os_error()),
            0 => Err(io::Error::new(
                io::ErrorKind::UnexpectedEof,
                "the compositor closed VOCO's connection",
            )),
            received => {
                self.incoming.extend_from_slice(&bytes[..received as usize]);
                Ok(())
            }
        }
    }

    /// Asks the compositor to answer once it has handled everything sent so
    /// far, and returns the events of the caller's objects up to that
    /// answer. An error the compositor reports ends the exchange with
    /// `PermissionDenied` and its reason. The callback's id is free again
    /// when the compositor says so, which it does right after its answer.
    pub(crate) fn settle(&mut self) -> io::Result<Vec<Event>> {
        // wl_display.sync
        self.send(DISPLAY, 0, &[Arg::Uint(CALLBACK)])?;
        let deadline = Instant::now() + self.timeout;
        let mut events = Vec::new();
        let mut answer = Answer::default();
        loop {
            self.take_messages(&mut events, &mut answer)?;
            if answer.done && answer.freed {
                return Ok(events);
            }
            if Instant::now() >= deadline {
                return Err(io::Error::new(
                    io::ErrorKind::TimedOut,
                    "the compositor didn't answer",
                ));
            }
            match self.receive() {
                Ok(()) => {}
                Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
                // Nothing more to read: a send's own failure says more than
                // the end of the stream.
                Err(error) => return Err(self.closed.take().unwrap_or(error)),
            }
        }
    }

    /// Takes the whole messages read so far: the registry's and the
    /// display's are handled here, and those of the caller's objects join
    /// `events`.
    fn take_messages(&mut self, events: &mut Vec<Event>, answer: &mut Answer) -> io::Result<()> {
        while let Some(event) = next_message(&mut self.incoming)? {
            match (event.object, event.opcode) {
                // wl_callback.done
                (CALLBACK, 0) => answer.done = true,
                // wl_display.error
                (DISPLAY, 0) => {
                    let reason = event.text(2).map(|(text, _)| text).unwrap_or_default();
                    return Err(io::Error::new(
                        io::ErrorKind::PermissionDenied,
                        format!("the compositor refused: {reason}"),
                    ));
                }
                // wl_display.delete_id
                (DISPLAY, 1) => answer.freed |= event.uint(0) == Some(CALLBACK),
                // wl_registry.global
                (REGISTRY, 0) => {
                    let global =
                        event
                            .uint(0)
                            .zip(event.text(1))
                            .and_then(|(name, (interface, next))| {
                                Some((name, interface, event.uint(next)?))
                            });
                    self.globals
                        .push(global.ok_or_else(|| invalid("a global without its name"))?);
                }
                // wl_registry.global_remove
                (REGISTRY, 1) => {
                    let gone = event.uint(0);
                    self.globals.retain(|(name, _, _)| Some(*name) != gone);
                }
                _ => events.push(event),
            }
        }
        Ok(())
    }

    /// What arrived for the caller's objects, once the connection is readable:
    /// a caller that watches it beside other descriptors asks for no answer.
    pub(crate) fn arrived(&mut self) -> io::Result<Vec<Event>> {
        self.receive()?;
        let mut events = Vec::new();
        self.take_messages(&mut events, &mut Answer::default())?;
        Ok(events)
    }

    /// Reads what the compositor sends for as long as the connection lasts,
    /// however long it sends nothing, and gives `each` the events of the
    /// caller's objects as they arrive. Returns why the connection ended.
    pub(crate) fn listen(mut self, mut each: impl FnMut(&[Event])) -> io::Error {
        if let Err(error) = self.stream.set_read_timeout(None) {
            return error;
        }
        let mut events = Vec::new();
        loop {
            if let Err(error) = self.take_messages(&mut events, &mut Answer::default()) {
                return error;
            }
            if !events.is_empty() {
                each(&events);
                events.clear();
            }
            // No event of these objects comes with a file.
            self.drop_files();
            match self.receive() {
                Ok(()) => {}
                Err(error) if error.kind() == io::ErrorKind::Interrupted => {}
                Err(error) => return error,
            }
        }
    }

    /// Asks what the compositor offers. Once for a connection.
    pub(crate) fn list_globals(&mut self) -> io::Result<()> {
        // wl_display.get_registry
        self.send(DISPLAY, 1, &[Arg::Uint(REGISTRY)])?;
        self.settle().map(|_| ())
    }

    /// The name and version of the first global of `interface`.
    pub(crate) fn global(&self, interface: &str) -> Option<(u32, u32)> {
        self.globals
            .iter()
            .find(|(_, name, _)| name == interface)
            .map(|(name, _, version)| (*name, *version))
    }

    /// wl_registry.bind: makes object `id` of the global `name`.
    pub(crate) fn bind(
        &mut self,
        name: u32,
        interface: &str,
        version: u32,
        id: u32,
    ) -> io::Result<()> {
        self.send(
            REGISTRY,
            0,
            &[
                Arg::Uint(name),
                Arg::Text(interface),
                Arg::Uint(version),
                Arg::Uint(id),
            ],
        )
    }

    /// The next file descriptor that arrived, in the order of the events
    /// that carried them.
    pub(crate) fn take_file(&mut self) -> Option<OwnedFd> {
        self.files.pop_front()
    }

    /// Closes the descriptors nothing took.
    pub(crate) fn drop_files(&mut self) {
        self.files.clear();
    }
}

impl AsRawFd for Wire {
    fn as_raw_fd(&self) -> RawFd {
        self.stream.as_raw_fd()
    }
}

/// The compositor's side of a connection, for the stand-ins of the tests.
#[cfg(test)]
pub(crate) mod stand_in {
    use super::*;

    /// What a stand-in does about the requests every client sends.
    pub(crate) struct Served {
        pub(crate) wire: Wire,
        /// The globals it offers: name, interface, version.
        pub(crate) globals: Vec<(u32, &'static str, u32)>,
    }

    impl Served {
        pub(crate) fn event(&mut self, object: u32, opcode: u16, args: &[Arg]) {
            // A client that has gone reads nothing: the test's own asserts say why.
            let _ = self.wire.stream.write_all(&message(object, opcode, args));
        }

        /// How long `next_request` waits for a request before it gives up.
        pub(crate) fn wait_at_most(&mut self, limit: std::time::Duration) {
            self.wire.stream.set_read_timeout(Some(limit)).unwrap();
        }

        /// Whether the client has closed its end.
        pub(crate) fn closed(&self) -> bool {
            let mut byte = 0u8;
            // SAFETY: `byte` has room for the one byte looked at.
            let peeked = unsafe {
                libc::recv(
                    self.wire.as_raw_fd(),
                    (&raw mut byte).cast(),
                    1,
                    libc::MSG_PEEK | libc::MSG_DONTWAIT,
                )
            };
            peeked == 0
        }

        /// The next request that isn't a sync or the registry's, which this
        /// answers itself; `None` once the client has closed, or sent
        /// nothing for as long as this waits.
        pub(crate) fn next_request(&mut self) -> Option<Event> {
            loop {
                let Some(request) = next_message(&mut self.wire.incoming).unwrap() else {
                    self.wire.receive().ok()?;
                    continue;
                };
                match (request.object, request.opcode) {
                    (DISPLAY, 0) => {
                        let callback = request.uint(0).unwrap();
                        self.event(callback, 0, &[Arg::Uint(0)]);
                        self.event(DISPLAY, 1, &[Arg::Uint(callback)]);
                    }
                    (DISPLAY, 1) => {
                        assert_eq!(request.uint(0), Some(REGISTRY));
                        for (name, interface, version) in self.globals.clone() {
                            self.event(
                                REGISTRY,
                                0,
                                &[Arg::Uint(name), Arg::Text(interface), Arg::Uint(version)],
                            );
                        }
                    }
                    _ => return Some(request),
                }
            }
        }

        /// What a `wl_registry.bind` asked for: the global's name, the
        /// interface, the version and the new object's id.
        pub(crate) fn bound(request: &Event) -> Option<(u32, String, u32, u32)> {
            if (request.object, request.opcode) != (REGISTRY, 0) {
                return None;
            }
            let (interface, next) = request.text(1)?;
            Some((
                request.uint(0)?,
                interface,
                request.uint(next)?,
                request.uint(next + 1)?,
            ))
        }

        /// Ends the connection with `wl_display.error`, as a compositor does.
        pub(crate) fn refuse(mut self, object: u32, reason: &str) {
            self.event(
                DISPLAY,
                0,
                &[Arg::Uint(object), Arg::Uint(0), Arg::Text(reason)],
            );
        }
    }

    /// A stand-in compositor on one end of a socket pair, run by `serve` on
    /// a thread of its own, and VOCO's end.
    pub(crate) fn compositor<T: Send + 'static>(
        globals: Vec<(u32, &'static str, u32)>,
        serve: impl FnOnce(Served) -> T + Send + 'static,
    ) -> (Wire, std::thread::JoinHandle<T>) {
        let (ours, theirs) = UnixStream::pair().unwrap();
        let served = std::thread::spawn(move || {
            serve(Served {
                wire: Wire::new(theirs).unwrap(),
                globals,
            })
        });
        (Wire::new(ours).unwrap(), served)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn messages_are_the_wire_formats_bytes() {
        // wl_display.get_registry(2): object 1, opcode 1, 12 bytes.
        let mut wanted = Vec::new();
        for word in [1u32, (12 << 16) | 1, 2] {
            wanted.extend_from_slice(&word.to_ne_bytes());
        }
        assert_eq!(message(DISPLAY, 1, &[Arg::Uint(REGISTRY)]), wanted);
        // A text goes with its length, its NUL and padding to a whole word:
        // "wl_seat" is 7 bytes and a NUL, 8 with none to pad; "ab" pads one.
        let seat = message(2, 0, &[Arg::Text("wl_seat")]);
        assert_eq!(seat.len(), 8 + 4 + 8);
        assert_eq!(&seat[8..12], &8u32.to_ne_bytes());
        assert_eq!(&seat[12..20], b"wl_seat\0");
        let short = message(2, 0, &[Arg::Text("ab")]);
        assert_eq!(&short[12..], &[b'a', b'b', 0, 0]);
        assert_eq!(&short[8..12], &3u32.to_ne_bytes());
        assert_eq!(
            u32::from_ne_bytes(short[4..8].try_into().unwrap()) >> 16,
            16
        );
    }

    #[test]
    fn messages_come_out_whole_and_one_at_a_time() {
        let mut incoming = message(7, 3, &[Arg::Uint(5), Arg::Text("abcde"), Arg::Uint(9)]);
        let second = message(8, 1, &[]);
        incoming.extend_from_slice(&second[..6]);
        let first = next_message(&mut incoming).unwrap().unwrap();
        assert_eq!((first.object, first.opcode, first.uint(0)), (7, 3, Some(5)));
        assert_eq!(first.text(1), Some(("abcde".to_string(), 4)));
        assert_eq!(first.uint(4), Some(9));
        // The rest of the second message hasn't arrived.
        assert!(next_message(&mut incoming).unwrap().is_none());
        incoming.extend_from_slice(&second[6..]);
        assert_eq!(next_message(&mut incoming).unwrap().unwrap().object, 8);
        let mut impossible = Vec::new();
        for word in [1u32, 4 << 16] {
            impossible.extend_from_slice(&word.to_ne_bytes());
        }
        assert!(next_message(&mut impossible).is_err());
    }

    #[test]
    fn the_globals_are_the_ones_the_compositor_still_offers() {
        let (mut wire, served) = stand_in::compositor(
            vec![(11, "wl_seat", 9), (12, "wl_output", 4)],
            |mut served| {
                while let Some(request) = served.next_request() {
                    // Any request of the client's own takes an output away.
                    assert_eq!((request.object, request.opcode), (FIRST_OBJECT, 0));
                    served.event(REGISTRY, 1, &[Arg::Uint(12)]);
                }
            },
        );
        wire.list_globals().unwrap();
        assert_eq!(wire.global("wl_seat"), Some((11, 9)));
        assert_eq!(wire.global("wl_output"), Some((12, 4)));
        assert_eq!(wire.global("wl_shm"), None);
        wire.send(FIRST_OBJECT, 0, &[]).unwrap();
        assert!(wire.settle().unwrap().is_empty());
        assert_eq!(wire.global("wl_output"), None);
        drop(wire);
        served.join().unwrap();
    }

    #[test]
    fn a_compositors_error_ends_the_exchange_with_its_reason() {
        let (mut wire, served) = stand_in::compositor(Vec::new(), |mut served| {
            let request = served.next_request().unwrap();
            served.refuse(request.object, "not for you");
        });
        wire.send(FIRST_OBJECT, 0, &[]).unwrap();
        let refused = wire.settle().unwrap_err();
        assert_eq!(refused.kind(), io::ErrorKind::PermissionDenied);
        assert!(refused.to_string().contains("not for you"), "{refused}");
        served.join().unwrap();
    }

    #[test]
    fn the_reason_is_read_even_when_later_requests_found_the_connection_closed() {
        let (mut wire, served) = stand_in::compositor(Vec::new(), |mut served| {
            let request = served.next_request().unwrap();
            served.refuse(request.object, "not for you");
        });
        wire.send(FIRST_OBJECT, 0, &[]).unwrap();
        // The compositor has said why and closed before these go out.
        served.join().unwrap();
        for _ in 0..3 {
            wire.send(FIRST_OBJECT, 1, &[]).unwrap();
        }
        let refused = wire.settle().unwrap_err();
        assert_eq!(refused.kind(), io::ErrorKind::PermissionDenied);
        assert!(refused.to_string().contains("not for you"), "{refused}");
        // With no reason to read, the closed connection is the failure.
        let (mut wire, served) = stand_in::compositor(Vec::new(), drop);
        served.join().unwrap();
        wire.send(FIRST_OBJECT, 0, &[]).unwrap();
        let closed = wire.settle().unwrap_err();
        assert_ne!(closed.kind(), io::ErrorKind::PermissionDenied);
    }

    #[test]
    fn a_listener_gets_each_event_as_it_arrives_until_the_connection_ends() {
        let (go, wait) = std::sync::mpsc::channel::<()>();
        let (wire, served) = stand_in::compositor(Vec::new(), move |mut served| {
            for value in [7, 8] {
                wait.recv().unwrap();
                served.event(FIRST_OBJECT, 0, &[Arg::Uint(value)]);
            }
            wait.recv().unwrap();
        });
        let (seen, arrived) = std::sync::mpsc::channel();
        let listener = std::thread::spawn(move || {
            wire.listen(|events| {
                for event in events {
                    seen.send((event.object, event.uint(0))).unwrap();
                }
            })
        });
        let patience = std::time::Duration::from_secs(5);
        for value in [7, 8] {
            go.send(()).unwrap();
            assert_eq!(
                arrived.recv_timeout(patience).unwrap(),
                (FIRST_OBJECT, Some(value))
            );
        }
        // The stand-in returns, and its side of the connection closes.
        go.send(()).unwrap();
        served.join().unwrap();
        assert_eq!(
            listener.join().unwrap().kind(),
            io::ErrorKind::UnexpectedEof
        );
    }

    #[test]
    fn the_display_is_a_path_or_a_name_in_the_runtime_directory() {
        let runtime = || Some(PathBuf::from("/run/user/1000"));
        assert_eq!(
            socket_path(Some("wayland-1".into()), runtime()),
            Some(PathBuf::from("/run/user/1000/wayland-1"))
        );
        assert_eq!(
            socket_path(Some("/tmp/own-socket".into()), None),
            Some(PathBuf::from("/tmp/own-socket"))
        );
        assert_eq!(socket_path(None, runtime()), None);
        assert_eq!(socket_path(Some(String::new()), runtime()), None);
        assert_eq!(socket_path(Some("wayland-1".into()), None), None);
    }
}
