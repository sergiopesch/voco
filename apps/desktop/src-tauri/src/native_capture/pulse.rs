use super::protocol::{Block, Source, BATCH_BLOCKS, BLOCK_BYTES};
use super::CaptureBackend;
use std::{
    ffi::{c_char, c_int, CString},
    fs::File,
    os::fd::AsRawFd,
    ptr::NonNull,
    time::Duration,
};

#[repr(C)]
#[derive(Clone, Copy)]
struct RawSource {
    name: [c_char; 512],
    label: [c_char; 512],
    serial: [c_char; 128],
    index: u32,
    monitor: c_int,
}
#[repr(C)]
struct Catalog {
    revision: u64,
    count: u32,
    default_name: [c_char; 512],
    sources: [RawSource; 128],
}

fn empty_catalog() -> Box<Catalog> {
    let mut catalog = Box::<Catalog>::new_uninit();
    // SAFETY: Catalog contains only integer fields/arrays, for which zero is
    // valid. Initialize in place instead of creating a large stack temporary.
    unsafe {
        catalog.as_mut_ptr().write_bytes(0, 1);
        catalog.assume_init()
    }
}
#[repr(C)]
struct RawStatus {
    frames: u64,
    blocks: u64,
    ready: c_int,
    stopped: c_int,
    cork_ack: c_int,
    barrier_ack: c_int,
    limit_reached: c_int,
    error: [c_char; 128],
}
// Only the opaque VOCO-owned shim ABI crosses this boundary; libpulse types stay in C.
unsafe extern "C" {
    fn vc_new(socket: *const c_char) -> *mut std::ffi::c_void;
    fn vc_free(p: *mut std::ffi::c_void);
    fn vc_enumerate(p: *mut std::ffi::c_void, out: *mut Catalog) -> c_int;
    fn vc_default_name(socket: *const c_char, out: *mut c_char, size: usize) -> c_int;
    fn vc_begin(p: *mut std::ffi::c_void, source: *const RawSource) -> c_int;
    fn vc_tick(p: *mut std::ffi::c_void);
    fn vc_wait(p: *mut std::ffi::c_void, wake_fd: c_int, limit_ms: c_int) -> c_int;
    fn vc_stop(p: *mut std::ffi::c_void);
    fn vc_cancel(p: *mut std::ffi::c_void);
    fn vc_get_status(p: *mut std::ffi::c_void, out: *mut RawStatus);
    fn vc_peek(
        p: *mut std::ffi::c_void,
        offset: u32,
        bytes: *mut *const u8,
        length: *mut usize,
        sequence: *mut u64,
        frame_start: *mut u64,
    ) -> c_int;
    fn vc_ack(p: *mut std::ffi::c_void, count: u32) -> c_int;
}
#[derive(Clone, Debug, Default)]
pub struct Status {
    pub frames: u64,
    pub blocks: u64,
    pub ready: bool,
    pub stopped: bool,
    pub cork_ack: bool,
    pub barrier_ack: bool,
    pub limit_reached: bool,
    pub error: Option<String>,
}
fn text(bytes: &[c_char]) -> Result<String, String> {
    let end = bytes
        .iter()
        .position(|c| *c == 0)
        .ok_or("Unterminated native source metadata")?;
    String::from_utf8(bytes[..end].iter().map(|c| *c as u8).collect())
        .map_err(|_| "Native source metadata is not UTF-8".into())
}
// Catalog revision reports changes; consent identifies one concrete source for this connection.
pub(super) fn source_token(epoch: u64, index: u32, name: &str, serial: Option<&str>) -> String {
    serde_json::to_string(&(epoch, index, name, serial)).expect("Source identity tuple serializes")
}

fn raw_matches(raw: &RawSource, source: &Source) -> bool {
    raw.index == source.index
        && text(&raw.name).is_ok_and(|name| name == source.name)
        && text(&raw.serial).is_ok_and(|serial| {
            !serial.is_empty() && source.object_serial.as_deref() == Some(serial.as_str())
        })
}

pub struct Pulse {
    ptr: NonNull<std::ffi::c_void>,
    // Keep the bounded device table out of the capture worker's stack frames.
    catalog: Option<Box<Catalog>>,
}
impl Pulse {
    /// PipeWire settles what a snap may record when it connects, so a
    /// connection opened before audio-record was connected records only
    /// silence for as long as it lasts. The snap connects once it may record.
    fn connect_after(
        access: impl FnOnce() -> crate::confinement::MicrophoneAccess,
    ) -> Result<Self, String> {
        let access = access();
        if !access.allowed {
            return Err(access
                .detail
                .unwrap_or(crate::confinement::MICROPHONE_DETAIL)
                .into());
        }
        let socket = Self::socket()?;
        let ptr = NonNull::new(unsafe { vc_new(socket.as_ptr()) })
            .ok_or("Native Pulse allocation failed")?;
        Ok(Self { ptr, catalog: None })
    }
    /// The sound server's address for libpulse.
    fn socket() -> Result<CString, String> {
        // Never consult PULSE_SERVER or autospawn: use this process user's existing socket.
        let uid = unsafe { libc::getuid() };
        let path = format!("/run/user/{uid}/pulse/native");
        use std::os::unix::fs::{FileTypeExt, MetadataExt};
        let meta = std::fs::symlink_metadata(&path)
            .map_err(|_| "Existing per-user Pulse socket unavailable")?;
        if !meta.file_type().is_socket() || meta.uid() != uid {
            return Err("Pulse socket identity is invalid".into());
        }
        CString::new(format!("unix:{path}")).map_err(|e| e.to_string())
    }
}
impl CaptureBackend for Pulse {
    fn connect() -> Result<Self, String> {
        Self::connect_after(crate::confinement::microphone_access)
    }
    /// Asks nothing about what the snap may record: this connection exists,
    /// and the look-up's own records nothing.
    fn default_lookup(&self) -> super::DefaultLookup {
        let socket = Self::socket();
        Box::new(move || {
            let socket = socket?;
            let mut name = [0 as c_char; 512];
            if unsafe { vc_default_name(socket.as_ptr(), name.as_mut_ptr(), name.len()) } != 0 {
                return Err("Default source look-up unavailable".into());
            }
            text(&name)
        })
    }
    fn enumerate(&mut self, epoch: u64) -> Result<(u64, Vec<Source>, Option<String>), String> {
        let mut catalog = empty_catalog();
        if unsafe { vc_enumerate(self.ptr.as_ptr(), &mut *catalog) } != 0 {
            return Err(self
                .status()
                .error
                .unwrap_or("Source enumeration unavailable".into()));
        }
        if catalog.count > 128 {
            return Err("Invalid source count".into());
        }
        let revision = catalog.revision;
        let default = text(&catalog.default_name)?;
        let mut sources = Vec::new();
        let mut default_token = None;
        for raw in &catalog.sources[..catalog.count as usize] {
            let name = text(&raw.name)?;
            let serial = text(&raw.serial)?;
            let token = source_token(
                epoch,
                raw.index,
                &name,
                (!serial.is_empty()).then_some(serial.as_str()),
            );
            if name == default && !serial.is_empty() {
                default_token = Some(token.clone());
            }
            sources.push(Source {
                selection_token: token,
                name,
                label: text(&raw.label)?,
                index: raw.index,
                object_serial: if serial.is_empty() {
                    None
                } else {
                    Some(serial)
                },
                is_monitor: raw.monitor != 0,
            });
        }
        self.catalog = Some(catalog);
        Ok((revision, sources, default_token))
    }
    fn begin(&mut self, source: &Source) -> Result<(), String> {
        let catalog = self.catalog.as_ref().ok_or("No native catalog")?;
        let raw = catalog.sources[..catalog.count as usize]
            .iter()
            .find(|s| raw_matches(s, source))
            .ok_or("Source not in catalog")?;
        if unsafe { vc_begin(self.ptr.as_ptr(), raw) } != 0 {
            return Err(self
                .status()
                .error
                .unwrap_or("Selected source became stale; select it again".into()));
        }
        Ok(())
    }
    fn tick(&mut self) {
        unsafe { vc_tick(self.ptr.as_ptr()) }
    }
    fn wait(&mut self, wake: &File, limit: Option<Duration>) -> bool {
        // Rounded up, so that a limit has passed when its wait ends.
        let limit = limit.map_or(-1, |limit| limit.as_millis().min(60_000) as c_int + 1);
        unsafe { vc_wait(self.ptr.as_ptr(), wake.as_raw_fd(), limit) == 0 }
    }
    fn stop(&mut self) {
        unsafe { vc_stop(self.ptr.as_ptr()) }
    }
    fn cancel(&mut self) {
        unsafe { vc_cancel(self.ptr.as_ptr()) }
    }
    fn status(&self) -> Status {
        let mut raw: RawStatus = unsafe { std::mem::zeroed() };
        unsafe { vc_get_status(self.ptr.as_ptr(), &mut raw) };
        let error = text(&raw.error).unwrap_or_else(|_| "Invalid native error metadata".into());
        Status {
            frames: raw.frames,
            blocks: raw.blocks,
            ready: raw.ready != 0,
            stopped: raw.stopped != 0,
            cork_ack: raw.cork_ack != 0,
            barrier_ack: raw.barrier_ack != 0,
            limit_reached: raw.limit_reached != 0,
            error: if error.is_empty() { None } else { Some(error) },
        }
    }
    fn blocks(&self) -> Result<Vec<Block>, String> {
        let mut blocks = Vec::new();
        for offset in 0..BATCH_BLOCKS {
            let (mut data, mut len, mut sequence, mut frame_start) = (std::ptr::null(), 0, 0, 0);
            let found = unsafe {
                vc_peek(
                    self.ptr.as_ptr(),
                    offset as u32,
                    &mut data,
                    &mut len,
                    &mut sequence,
                    &mut frame_start,
                )
            };
            if found == 0 {
                break;
            }
            if found != 1 || data.is_null() || len == 0 || len > BLOCK_BYTES || len % 4 != 0 {
                return Err("Invalid native block ABI".into());
            }
            // Worker is sole caller: no callback runs concurrently with this copy.
            blocks.push(Block {
                sequence,
                frame_start,
                bytes: unsafe { std::slice::from_raw_parts(data, len) }.to_vec(),
            });
        }
        Ok(blocks)
    }
    fn ack(&mut self, count: usize) -> Result<(), String> {
        if count > BATCH_BLOCKS || unsafe { vc_ack(self.ptr.as_ptr(), count as u32) } != 0 {
            return Err("Native ACK extent invalid".into());
        }
        Ok(())
    }
}
impl Drop for Pulse {
    fn drop(&mut self) {
        unsafe { vc_free(self.ptr.as_ptr()) }
    }
}

/// The label of the source named `default_name` among `sources`, each a name,
/// a label and whether it is a monitor, which no microphone list offers.
fn default_label(default_name: &str, sources: Vec<(String, String, bool)>) -> Option<String> {
    sources
        .into_iter()
        .find(|(name, _, monitor)| !default_name.is_empty() && name == default_name && !monitor)
        .map(|(_, label, _)| label)
}

/// The sources a connection lists, once.
fn listed(pulse: &Pulse) -> Result<Box<Catalog>, String> {
    let mut catalog = empty_catalog();
    if unsafe { vc_enumerate(pulse.ptr.as_ptr(), &mut *catalog) } != 0 {
        return Err(pulse
            .status()
            .error
            .unwrap_or("Source enumeration unavailable".into()));
    }
    if catalog.count > 128 {
        return Err("Invalid source count".into());
    }
    Ok(catalog)
}

/// The label of the sound server's default source, through one short-lived
/// connection of its own. The window's capture opens the device with this
/// label when no microphone is chosen: left to itself, WebKit opens the first
/// device it lists, whichever the system's default is. Found by name: a
/// source needs no PipeWire serial here, as it does to be recorded natively.
pub(super) fn default_source_label() -> Result<Option<String>, String> {
    let catalog = listed(&Pulse::connect()?)?;
    let sources = catalog.sources[..catalog.count as usize]
        .iter()
        .map(|raw| Ok((text(&raw.name)?, text(&raw.label)?, raw.monitor != 0)))
        .collect::<Result<Vec<_>, String>>()?;
    Ok(default_label(&text(&catalog.default_name)?, sources))
}

/// Whether the sound server gives its sources the PipeWire serial that native
/// capture records by: PipeWire's PulseAudio service gives every source one,
/// monitors included, and PulseAudio itself gives none. None while it lists
/// no source at all. Through one short-lived connection of its own, which
/// records nothing; `access` is asked first, as before any connection.
pub(super) fn sources_carry_serials(
    access: impl FnOnce() -> crate::confinement::MicrophoneAccess,
) -> Result<Option<bool>, String> {
    let catalog = listed(&Pulse::connect_after(access)?)?;
    Ok(serials_among(
        catalog.sources[..catalog.count as usize]
            .iter()
            .map(|raw| raw.serial[0] != 0),
    ))
}

/// One source with a serial is a server that gives them; none listed says
/// nothing of the server.
fn serials_among(sources: impl IntoIterator<Item = bool>) -> Option<bool> {
    sources
        .into_iter()
        .fold(None, |any, serial| Some(any.unwrap_or(false) || serial))
}

#[cfg(test)]
mod identity_tests {
    use super::*;
    use crate::confinement::{MicrophoneAccess, MICROPHONE_DETAIL};

    #[test]
    fn the_snap_opens_no_connection_before_it_may_record() {
        let refused = Pulse::connect_after(|| MicrophoneAccess {
            allowed: false,
            detail: Some(MICROPHONE_DETAIL),
        });
        assert_eq!(refused.err().as_deref(), Some(MICROPHONE_DETAIL));
    }

    #[test]
    fn a_server_gives_serials_when_any_source_has_one_and_none_listed_says_nothing() {
        assert_eq!(serials_among([]), None);
        assert_eq!(serials_among([false, false]), Some(false));
        assert_eq!(serials_among([false, true, false]), Some(true));
    }

    #[test]
    fn the_snap_asks_the_server_nothing_before_it_may_record() {
        let refused = sources_carry_serials(|| MicrophoneAccess {
            allowed: false,
            detail: Some(MICROPHONE_DETAIL),
        });
        assert_eq!(refused.err().as_deref(), Some(MICROPHONE_DETAIL));
    }

    #[test]
    fn the_default_label_is_the_default_sources_and_never_a_monitors() {
        let sources = || {
            vec![
                ("built-in".to_string(), "Built-in Audio".to_string(), false),
                ("headset".to_string(), "Headset".to_string(), false),
                (
                    "speakers.monitor".to_string(),
                    "Monitor of Speakers".to_string(),
                    true,
                ),
            ]
        };
        assert_eq!(
            default_label("headset", sources()).as_deref(),
            Some("Headset")
        );
        assert_eq!(default_label("speakers.monitor", sources()), None);
        assert_eq!(default_label("gone", sources()), None);
        assert_eq!(default_label("", sources()), None);
    }

    /// With libpulse's own main loop, whose connection fails at once.
    #[test]
    fn a_wait_ends_at_its_limit_or_at_a_wake_up_and_not_before() {
        use std::{io::Write, os::fd::FromRawFd, time::Instant};
        let socket = CString::new("unix:/nonexistent/voco-test").unwrap();
        let mut pulse = Pulse {
            ptr: NonNull::new(unsafe { vc_new(socket.as_ptr()) }).unwrap(),
            catalog: None,
        };
        let eventfd = unsafe { libc::eventfd(0, libc::EFD_CLOEXEC | libc::EFD_NONBLOCK) };
        assert!(eventfd >= 0);
        let wake = unsafe { File::from_raw_fd(eventfd) };
        // Whatever the failed connection left to do is done first.
        for _ in 0..3 {
            pulse.tick();
            assert!(pulse.wait(&wake, Some(Duration::ZERO)));
        }
        let started = Instant::now();
        assert!(pulse.wait(&wake, Some(Duration::from_millis(80))));
        let waited = started.elapsed();
        assert!(waited >= Duration::from_millis(80) && waited < Duration::from_secs(5));
        let mut waker = wake.try_clone().unwrap();
        let sender = std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(80));
            waker.write_all(&1u64.to_ne_bytes()).unwrap();
        });
        let started = Instant::now();
        assert!(pulse.wait(&wake, None));
        assert!(started.elapsed() >= Duration::from_millis(40));
        sender.join().unwrap();
        // One wake-up ends one wait.
        let started = Instant::now();
        assert!(pulse.wait(&wake, Some(Duration::from_millis(40))));
        assert!(started.elapsed() >= Duration::from_millis(40));
    }

    #[test]
    fn device_catalog_initializes_on_a_small_worker_stack() {
        let catalog = std::thread::Builder::new()
            .stack_size(64 * 1024)
            .spawn(empty_catalog)
            .unwrap()
            .join()
            .unwrap();
        assert_eq!(catalog.count, 0);
        assert_eq!(catalog.revision, 0);
        assert!(catalog
            .sources
            .iter()
            .all(|source| source.name.iter().all(|c| *c == 0)));
    }

    #[test]
    fn raw_begin_lookup_rejects_index_reuse_and_missing_serial() {
        let mut raw: RawSource = unsafe { std::mem::zeroed() };
        raw.index = 4;
        raw.name[0] = b'a' as c_char;
        raw.serial[0] = b'5' as c_char;
        let mut selected = Source {
            selection_token: source_token(1, 4, "a", Some("5")),
            name: "a".into(),
            label: "Microphone".into(),
            index: 4,
            object_serial: Some("5".into()),
            is_monitor: false,
        };
        assert!(raw_matches(&raw, &selected));
        raw.serial[0] = b'6' as c_char;
        assert!(!raw_matches(&raw, &selected));
        raw.serial[0] = b'5' as c_char;
        raw.name[0] = b'b' as c_char;
        assert!(!raw_matches(&raw, &selected));
        raw.name[0] = b'a' as c_char;
        selected.object_serial = None;
        assert!(!raw_matches(&raw, &selected));
    }
}
