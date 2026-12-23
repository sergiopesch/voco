//! Paste keys on Hyprland, sent by Hyprland itself.
//!
//! Hyprland tells the focused window the modifiers of every keyboard added
//! together (`accumulateModsFromAllKBs`), VOCO's virtual one among them. So
//! a modifier held on the person's keyboard while VOCO types makes its
//! Shift+Insert another chord, which pastes nothing while VOCO counts the
//! words as typed, and where VOCO can read no keyboard it can't see that
//! coming (#390). Hyprland's `sendshortcut` dispatcher sends the focused
//! window one key under exactly the modifiers it is given, whatever is held:
//! it tells the window Shift is down, sends Insert's press and release, and
//! tells it no modifier is down. So this route waits for no modifier and
//! reads none.
//!
//! VOCO asks over Hyprland's command socket,
//! `$XDG_RUNTIME_DIR/hypr/$HYPRLAND_INSTANCE_SIGNATURE/.socket.sock`, with a
//! connection for each request, as the socket expects. Insert goes by its key
//! code, which every evdev keymap shares, so no keymap is searched for its
//! name. A Hyprland configured in Lua, as from 0.55, reads a dispatch as Lua
//! and refuses the words an earlier one takes, and the other way round; a
//! refused request typed nothing. So VOCO asks in the form this Hyprland
//! took last, the words first, and in the other when that is refused. A
//! Hyprland that refuses both is asked no more by this process: its pastes
//! go through VOCO's virtual keyboard, as before.
//!
//! A fix in an app that shares no text (fix_keys.rs) asks over the same socket
//! which window is active, and has Hyprland send that fix's chords and its
//! paste to that window by its address, never to whatever has the keyboard:
//! Hyprland calls a window active also while a launcher in front of it, which
//! is a layer and no window, takes the keys. Chords go as one `[[BATCH]]`,
//! which Hyprland carries out before it reads the next key anyone presses.

use std::io::{Read, Write};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, MutexGuard};
use std::time::{Duration, Instant};

use evdev::KeyCode;

use crate::fix_keys::Chord;
use crate::focused_window::Window;

/// Insert's xkb key code: evdev's 110 and the 8 every evdev keymap adds.
const INSERT_CODE: u32 = 118;
/// Hyprland answers a dispatcher within a frame; this only bounds a hang.
const ANSWER_TIMEOUT: Duration = Duration::from_secs(1);
/// The most of an answer VOCO reads: a window's holds its title.
const WINDOW_LIMIT: u64 = 1 << 20;
/// So many keys in one request. The kernel hands over 32 KiB written at once in
/// one piece, and an earlier Hyprland takes a shorter read for the end.
const KEYS_AT_ONCE: usize = 200;
/// Hyprland before 0.56 reads by so many bytes, and after a request of exactly
/// that many waits for one more.
const READ_AT_ONCE: usize = 1023;

/// The two ways a Hyprland reads a dispatch.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Form {
    /// The dispatcher's name and its arguments, as hyprlang configures it.
    Words,
    /// A Lua call, where Hyprland is configured in Lua.
    Lua,
}

/// What this process has learnt of its Hyprland.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Learnt {
    Nothing,
    /// It sent the keys when asked in this form.
    Takes(Form),
    /// It refused both forms: for the rest of the process.
    Refuses,
}

impl Learnt {
    /// The form it took last, or the words, and then the other.
    fn forms(self) -> [Form; 2] {
        match self {
            Self::Takes(Form::Lua) => [Form::Lua, Form::Words],
            _ => [Form::Words, Form::Lua],
        }
    }
}

fn learnt() -> MutexGuard<'static, Learnt> {
    static LEARNT: Mutex<Learnt> = Mutex::new(Learnt::Nothing);
    LEARNT
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// Why a paste typed nothing, or may have typed something.
#[derive(Debug, PartialEq, Eq)]
pub enum PasteError {
    /// Hyprland wasn't asked, or refused: no key went out.
    NoMutation(String),
    /// The request went out and no answer came back.
    Uncertain(String),
}

/// A window's address as Hyprland writes one, and nothing that could add to a
/// request.
fn is_address(text: &str) -> bool {
    text.strip_prefix("0x")
        .is_some_and(|digits| (1..=16).contains(&digits.len()) && digits.bytes().all(is_hex))
}

fn is_hex(byte: u8) -> bool {
    byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte)
}

/// One key under exactly these modifiers, to the window `to` names, or else to
/// the one with the keyboard.
fn request(form: Form, modifiers: &str, code: u32, to: Option<&str>) -> String {
    match form {
        // The third argument, which names a window, is a space: Hyprland
        // reads it as none given and sends to the window with the keyboard.
        // Left out after its comma, a Hyprland from 0.55 counts two
        // arguments and refuses, where an earlier one counted three.
        Form::Words => {
            let window = to.map_or(String::new(), |to| format!("address:{to}"));
            format!("dispatch sendshortcut {modifiers},code:{code},{window}")
                + if to.is_none() { " " } else { "" }
        }
        // Without a space, so a Hyprland that reads words takes all of it
        // for a dispatcher's name, which it doesn't have.
        Form::Lua => {
            let window = to.map_or(String::new(), |to| format!(",window=\"address:{to}\""));
            let modifiers = modifiers.replace(' ', "_");
            format!(
                "dispatch hl.dsp.send_shortcut({{mods=\"{modifiers}\",key=\"code:{code}\"{window}}})"
            )
        }
    }
}

/// Hyprland's command socket for the instance that started VOCO, when its
/// signature names a folder and nothing else.
fn socket_path(runtime: Option<PathBuf>, signature: Option<String>) -> Option<PathBuf> {
    let signature = signature
        .filter(|name| !name.is_empty() && !name.contains('/') && name != "." && name != "..")?;
    Some(runtime?.join("hypr").join(signature).join(".socket.sock"))
}

fn socket() -> Option<PathBuf> {
    socket_path(
        std::env::var_os("XDG_RUNTIME_DIR").map(PathBuf::from),
        std::env::var("HYPRLAND_INSTANCE_SIGNATURE").ok(),
    )
}

/// A socket of this user's, so the request reaches their own compositor.
fn is_own_socket(path: &Path) -> bool {
    use std::os::unix::fs::{FileTypeExt, MetadataExt};
    std::fs::symlink_metadata(path)
        .is_ok_and(|meta| meta.file_type().is_socket() && meta.uid() == unsafe { libc::getuid() })
}

/// Whether Hyprland types this process's pastes: VOCO runs in a Hyprland
/// whose command socket is there, and it hasn't refused the dispatcher.
pub fn available() -> bool {
    *learnt() != Learnt::Refuses && socket().is_some_and(|path| is_own_socket(&path))
}

/// The command socket, where VOCO runs in a Hyprland.
fn own_socket() -> Option<PathBuf> {
    socket().filter(|path| is_own_socket(path))
}

/// Whether VOCO runs in a Hyprland that can be asked, for keys or not.
pub(crate) fn here() -> bool {
    own_socket().is_some()
}

/// The active window. Its title is in the answer too, and goes nowhere.
pub(crate) fn window() -> Option<Window> {
    let answer = exchange(
        &own_socket()?,
        "j/activewindow",
        ANSWER_TIMEOUT,
        WINDOW_LIMIT,
    )
    .ok()?
    .ok()?;
    of_answer(&answer)
}

fn of_answer(answer: &[u8]) -> Option<Window> {
    let window: serde_json::Value = serde_json::from_slice(answer).ok()?;
    Some(Window {
        id: window["address"]
            .as_str()
            .filter(|address| is_address(address))?
            .to_owned(),
        class: window["class"].as_str()?.to_owned(),
        // An X11 window that names no process says -1.
        process: window["pid"].as_u64().and_then(|pid| pid.try_into().ok()),
    })
}

/// Sends a fix's chords to the window at the address `to`, each run of them at
/// once. True when Hyprland says that all went out.
pub(crate) fn chords(chords: &[Chord], to: &str) -> bool {
    let Some(path) = own_socket().filter(|_| is_address(to)) else {
        return false;
    };
    let mut learnt = learnt();
    let (now, sent) = chords_at(&path, *learnt, chords, to, ANSWER_TIMEOUT);
    *learnt = now;
    sent
}

/// Each press of the chords: its modifiers, by Hyprland's names, and its key.
fn presses(chords: &[Chord]) -> Vec<(String, u32)> {
    let mut presses = Vec::new();
    for chord in chords {
        let (modifiers, key, times) = chord.keys();
        let names: Vec<&str> = modifiers
            .iter()
            .map(|modifier| match *modifier {
                KeyCode::KEY_LEFTCTRL => "CTRL",
                _ => "SHIFT",
            })
            .collect();
        // Every evdev keymap adds 8 to the kernel's code.
        let press = (names.join(" "), u32::from(key.0) + 8);
        presses.extend(std::iter::repeat_n(press, times));
    }
    presses
}

/// One request for all of them.
fn batch(form: Form, presses: &[(String, u32)], to: &str) -> String {
    let requests: Vec<_> = presses
        .iter()
        .map(|(modifiers, code)| request(form, modifiers, *code, Some(to)))
        .collect();
    let mut batch = format!("[[BATCH]]{}", requests.join(";"));
    if batch.len() % READ_AT_ONCE == 0 {
        batch.push(' ');
    }
    batch
}

fn chords_at(
    path: &Path,
    mut learnt: Learnt,
    chords: &[Chord],
    to: &str,
    timeout: Duration,
) -> (Learnt, bool) {
    for run in presses(chords).chunks(KEYS_AT_ONCE) {
        let mut sent = false;
        for form in learnt.forms() {
            let batch = batch(form, run, to);
            let Ok(Ok(answer)) = exchange(path, &batch, timeout, WINDOW_LIMIT) else {
                return (learnt, false);
            };
            // One answer for each, with blank lines between.
            let answer = String::from_utf8_lossy(&answer);
            let mut took = answer.split("\n\n\n").map(|answer| answer.trim() == "ok");
            if took.clone().count() == run.len() && took.all(|ok| ok) {
                learnt = Learnt::Takes(form);
                sent = true;
                break;
            }
            // A form Hyprland can't read is refused as a whole. Some of it sent
            // is a window that went away.
            if answer.split("\n\n\n").any(|answer| answer.trim() == "ok") {
                return (learnt, false);
            }
        }
        if !sent {
            return (learnt, false);
        }
    }
    (learnt, true)
}

/// Send one paste gesture, to the window at the address `to` or to the one
/// with the keyboard. Returns when Hyprland answered, which it does after it
/// has sent the keys.
pub fn paste(to: Option<&str>) -> Result<Instant, PasteError> {
    let path = own_socket()
        .filter(|_| to.is_none_or(is_address))
        .ok_or_else(|| PasteError::NoMutation("Hyprland's command socket is gone.".into()))?;
    let mut learnt = learnt();
    let (now, sent) = paste_at(&path, *learnt, to, ANSWER_TIMEOUT);
    if now == Learnt::Refuses {
        log::warn!("Hyprland refused to send the paste keys; VOCO's own keyboard types");
    }
    *learnt = now;
    sent
}

/// Asks in the form this Hyprland takes, and in the other when it refuses
/// that one. Returns what is known of it afterwards with the paste's
/// outcome. A request that couldn't be sent, or wasn't answered, teaches
/// nothing.
fn paste_at(
    path: &Path,
    learnt: Learnt,
    to: Option<&str>,
    timeout: Duration,
) -> (Learnt, Result<Instant, PasteError>) {
    let mut refusal = None;
    for form in learnt.forms() {
        match ask(path, &request(form, "SHIFT", INSERT_CODE, to), timeout) {
            Err(unsent) => return (learnt, Err(unsent)),
            Ok(Ok(sent)) => return (Learnt::Takes(form), Ok(sent)),
            Ok(Err(silent @ PasteError::Uncertain(_))) => return (learnt, Err(silent)),
            Ok(Err(refused)) => refusal = Some(refused),
        }
    }
    let refused = refusal.unwrap_or_else(|| PasteError::NoMutation(String::new()));
    match to {
        None => (Learnt::Refuses, Err(refused)),
        // That window may be gone, which says nothing of the dispatcher.
        Some(_) => (learnt, Err(refused)),
    }
}

/// One request on a connection of its own. The outer error is a request that
/// never went out; the inner result is all of Hyprland's answer, or none.
fn exchange(
    path: &Path,
    request: &str,
    timeout: Duration,
    limit: u64,
) -> Result<Result<Vec<u8>, ()>, std::io::Error> {
    let mut stream = UnixStream::connect(path)?;
    stream
        .set_read_timeout(Some(timeout))
        .and_then(|()| stream.set_write_timeout(Some(timeout)))?;
    stream.write_all(request.as_bytes())?;
    let mut answer = Vec::new();
    // Hyprland answers and closes.
    let read = (&mut stream).take(limit).read_to_end(&mut answer);
    Ok(read
        .map_err(|_| ())
        .and_then(|_| (!answer.is_empty()).then_some(answer).ok_or(())))
}

/// One paste. The outer error is a request that never went out; the inner
/// result is Hyprland's answer.
fn ask(
    path: &Path,
    request: &str,
    timeout: Duration,
) -> Result<Result<Instant, PasteError>, PasteError> {
    let answer = exchange(path, request, timeout, 4096).map_err(|error| {
        PasteError::NoMutation(format!(
            "Hyprland's command socket is unavailable: {error}."
        ))
    })?;
    let sent = Instant::now();
    Ok(match answer.as_deref() {
        Ok(b"ok") => Ok(sent),
        Err(()) => Err(PasteError::Uncertain(
            "Hyprland didn't say whether it sent the paste keys. Automatic typing stopped.".into(),
        )),
        // Its text names a dispatcher it doesn't have, a key it can't send
        // or words it can't read.
        Ok(_) => Err(PasteError::NoMutation(
            "This Hyprland can't send the paste keys itself, so VOCO's own keyboard types from now on."
                .into(),
        )),
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::net::UnixListener;
    use std::sync::atomic::{AtomicU32, Ordering};

    const WORDS: &str = "dispatch sendshortcut SHIFT,code:118, ";
    const LUA: &str = "dispatch hl.dsp.send_shortcut({mods=\"SHIFT\",key=\"code:118\"})";
    /// What a Hyprland configured in Lua answers to the words.
    const NOT_LUA: &str =
        "error: [string \"return hl.dispatch(sendshortcut SHIFT,code:118, )\"]:1: \
        ')' expected near 'SHIFT'\n\n → Note: dispatch in lua is a shorthand for hl.dispatch(...), \
        your syntax might need to be updated.";

    /// A stand-in for Hyprland's socket that answers each of `requests`
    /// connections as `answer` says; `None` reads and closes without a word.
    /// Returns the requests it got.
    fn hyprland(
        requests: usize,
        answer: fn(&str) -> Option<&'static str>,
    ) -> (PathBuf, std::thread::JoinHandle<Vec<String>>) {
        static NEXT: AtomicU32 = AtomicU32::new(0);
        let folder = std::env::temp_dir().join(format!(
            "voco-hypr-{}-{}",
            std::process::id(),
            NEXT.fetch_add(1, Ordering::Relaxed)
        ));
        std::fs::create_dir_all(&folder).unwrap();
        let path = folder.join(".socket.sock");
        let listener = UnixListener::bind(&path).unwrap();
        let served = std::thread::spawn(move || {
            (0..requests)
                .map(|_| {
                    let (mut stream, _) = listener.accept().unwrap();
                    let mut request = [0u8; 1024];
                    let read = stream.read(&mut request).unwrap();
                    let request = String::from_utf8_lossy(&request[..read]).into_owned();
                    if let Some(answer) = answer(&request) {
                        stream.write_all(answer.as_bytes()).unwrap();
                    }
                    request
                })
                .collect()
        });
        (path, served)
    }

    /// A Hyprland configured with hyprlang, or one from before Lua.
    fn reads_words(request: &str) -> Option<&'static str> {
        Some(if request == WORDS {
            "ok"
        } else {
            "Invalid dispatcher"
        })
    }

    /// A Hyprland configured in Lua.
    fn reads_lua(request: &str) -> Option<&'static str> {
        Some(if request == LUA { "ok" } else { NOT_LUA })
    }

    #[test]
    fn the_request_is_shift_insert_by_key_code_for_the_focused_window() {
        assert_eq!(request(Form::Words, "SHIFT", INSERT_CODE, None), WORDS);
        assert_eq!(request(Form::Lua, "SHIFT", INSERT_CODE, None), LUA);
        // A Hyprland that reads words takes a dispatcher's name up to the
        // first space: the Lua form must be one it can't have.
        assert!(!LUA["dispatch ".len()..].contains(' '));
    }

    #[test]
    fn an_ok_is_a_paste_and_hyprland_was_asked_exactly_that() {
        let (path, served) = hyprland(1, reads_words);
        let before = Instant::now();
        let (learnt, sent) = paste_at(&path, Learnt::Nothing, None, ANSWER_TIMEOUT);
        assert!(sent.unwrap() >= before);
        assert_eq!(learnt, Learnt::Takes(Form::Words));
        assert_eq!(served.join().unwrap(), [WORDS]);
    }

    #[test]
    fn a_hyprland_configured_in_lua_is_asked_in_lua_from_its_first_refusal_on() {
        let (path, served) = hyprland(3, reads_lua);
        let (learnt, sent) = paste_at(&path, Learnt::Nothing, None, ANSWER_TIMEOUT);
        assert!(sent.is_ok());
        assert_eq!(learnt, Learnt::Takes(Form::Lua));
        let (learnt, sent) = paste_at(&path, learnt, None, ANSWER_TIMEOUT);
        assert!(sent.is_ok());
        assert_eq!(learnt, Learnt::Takes(Form::Lua));
        assert_eq!(served.join().unwrap(), [WORDS, LUA, LUA]);
    }

    #[test]
    fn a_form_refused_after_it_was_taken_is_asked_in_the_other() {
        let (path, served) = hyprland(2, reads_words);
        let (learnt, sent) = paste_at(&path, Learnt::Takes(Form::Lua), None, ANSWER_TIMEOUT);
        assert!(sent.is_ok());
        assert_eq!(learnt, Learnt::Takes(Form::Words));
        assert_eq!(served.join().unwrap(), [LUA, WORDS]);
    }

    #[test]
    fn a_hyprland_that_refuses_both_forms_typed_nothing_and_is_asked_no_more() {
        let (path, served) = hyprland(2, |_| Some("sendshortcut: no kb"));
        let (learnt, sent) = paste_at(&path, Learnt::Nothing, None, ANSWER_TIMEOUT);
        assert!(matches!(sent, Err(PasteError::NoMutation(_))));
        assert_eq!(learnt, Learnt::Refuses);
        assert_eq!(served.join().unwrap(), [WORDS, LUA]);
    }

    #[test]
    fn no_answer_is_uncertain_and_asks_no_second_time() {
        let (path, served) = hyprland(1, |_| None);
        let (learnt, sent) = paste_at(&path, Learnt::Nothing, None, ANSWER_TIMEOUT);
        assert!(matches!(sent, Err(PasteError::Uncertain(_))));
        assert_eq!(learnt, Learnt::Nothing);
        assert_eq!(served.join().unwrap(), [WORDS]);
        // The same after the first form was refused: the second may have typed.
        let (path, served) = hyprland(2, |request| (request == WORDS).then_some(NOT_LUA));
        let (learnt, sent) = paste_at(&path, Learnt::Nothing, None, ANSWER_TIMEOUT);
        assert!(matches!(sent, Err(PasteError::Uncertain(_))));
        assert_eq!(learnt, Learnt::Nothing);
        assert_eq!(served.join().unwrap(), [WORDS, LUA]);
    }

    #[test]
    fn no_socket_typed_nothing_and_teaches_nothing() {
        let nowhere = Path::new("/nonexistent/.socket.sock");
        for known in [Learnt::Nothing, Learnt::Takes(Form::Lua)] {
            let (learnt, sent) = paste_at(nowhere, known, None, ANSWER_TIMEOUT);
            assert!(matches!(sent, Err(PasteError::NoMutation(_))));
            assert_eq!(learnt, known);
        }
    }

    #[test]
    fn the_socket_is_the_instances_own_folder_under_the_runtime_directory() {
        let runtime = || Some(PathBuf::from("/run/user/1000"));
        assert_eq!(
            socket_path(runtime(), Some("abc_123".into())),
            Some(PathBuf::from("/run/user/1000/hypr/abc_123/.socket.sock"))
        );
        for signature in [None, Some(""), Some("a/b"), Some(".."), Some(".")] {
            assert_eq!(socket_path(runtime(), signature.map(String::from)), None);
        }
        assert_eq!(socket_path(None, Some("abc".into())), None);
    }

    #[test]
    fn only_a_socket_of_this_user_is_asked() {
        let (path, served) = hyprland(1, reads_words);
        assert!(is_own_socket(&path));
        assert!(!is_own_socket(path.parent().unwrap()));
        assert!(!is_own_socket(Path::new("/nonexistent/.socket.sock")));
        // Let the stand-in finish.
        let _ = paste_at(&path, Learnt::Nothing, None, ANSWER_TIMEOUT);
        served.join().unwrap();
    }

    #[test]
    fn a_fix_names_its_window_and_only_by_an_address() {
        let to = Some("0x55d0c8a7f3b0");
        assert_eq!(
            request(Form::Words, "CTRL SHIFT", 113, to),
            "dispatch sendshortcut CTRL SHIFT,code:113,address:0x55d0c8a7f3b0"
        );
        let lua = request(Form::Lua, "CTRL SHIFT", 113, to);
        assert_eq!(
            lua,
            "dispatch hl.dsp.send_shortcut({mods=\"CTRL_SHIFT\",key=\"code:113\",window=\"address:0x55d0c8a7f3b0\"})"
        );
        assert!(!lua["dispatch ".len()..].contains(' '));
        assert!(is_address("0x55d0c8a7f3b0"));
        for other in [
            "",
            "0x",
            "55d0",
            "0x5;exit",
            "0x5\"",
            "0X5",
            "0x55d0c8a7f3b055d0c",
        ] {
            assert!(!is_address(other), "{other}");
        }
    }

    #[test]
    fn a_run_of_chords_is_one_request_with_only_its_own_keys() {
        let (path, served) = hyprland(1, |_| Some("ok\n\n\nok\n\n\nok\n\n\nok"));
        let run = [Chord::Up(2), Chord::Copy, Chord::Right];
        let (learnt, sent) = chords_at(&path, Learnt::Nothing, &run, "0x5", ANSWER_TIMEOUT);
        assert!(sent);
        assert_eq!(learnt, Learnt::Takes(Form::Words));
        assert_eq!(
            served.join().unwrap(),
            ["[[BATCH]]dispatch sendshortcut SHIFT,code:112,address:0x5;\
              dispatch sendshortcut SHIFT,code:112,address:0x5;\
              dispatch sendshortcut CTRL,code:118,address:0x5;\
              dispatch sendshortcut ,code:114,address:0x5"]
        );
    }

    #[test]
    fn chords_hyprland_cant_read_are_asked_in_lua() {
        let answer: fn(&str) -> Option<&'static str> = |request| {
            Some(match request.contains("hl.dsp") {
                true => "ok\n\n\nok",
                false => "error: 1\n\n → Note\n\n\nerror: 1\n\n → Note",
            })
        };
        let (path, served) = hyprland(2, answer);
        let run = [Chord::Copy, Chord::Right];
        let (learnt, sent) = chords_at(&path, Learnt::Nothing, &run, "0x5", ANSWER_TIMEOUT);
        assert!(sent);
        assert_eq!(learnt, Learnt::Takes(Form::Lua));
        assert_eq!(served.join().unwrap().len(), 2);
    }

    #[test]
    fn chords_that_didnt_all_go_out_are_never_sent_again() {
        let half = "ok\n\n\nsendshortcut: window not found";
        for (answer, asked) in [(Some(half), 1), (None, 1), (Some("ok"), 1)] {
            static ANSWER: Mutex<Option<&'static str>> = Mutex::new(None);
            *ANSWER.lock().unwrap() = answer;
            let (path, served) = hyprland(asked, |_| *ANSWER.lock().unwrap());
            let run = [Chord::Copy, Chord::Right];
            let (_, sent) = chords_at(&path, Learnt::Nothing, &run, "0x5", ANSWER_TIMEOUT);
            assert!(!sent, "{answer:?}");
            assert_eq!(served.join().unwrap().len(), asked);
        }
    }

    #[test]
    fn a_request_is_never_as_long_as_one_read() {
        // Of every length of a run, so one that would be is among them.
        let (mut padded, to) = (0, "0x55d0c8a7f3b0");
        for times in 1..=KEYS_AT_ONCE {
            for steps in [Chord::Back(times), Chord::Words(times)] {
                let batch = batch(Form::Words, &presses(&[steps]), to);
                assert!(!batch.len().is_multiple_of(READ_AT_ONCE) && batch.len() < 32 << 10);
                padded += usize::from(batch.ends_with(' '));
            }
        }
        assert!(padded > 0, "no run needed the space");
    }

    #[test]
    fn the_active_window_is_named_without_its_title() {
        let answer = br#"{"address": "0x5", "title": "a private \"title\"", "class": "org.kde.kate", "pid": 42}"#;
        let window = of_answer(answer).unwrap();
        assert_eq!(
            (window.id.as_str(), window.class.as_str(), window.process),
            ("0x5", "org.kde.kate", Some(42))
        );
        assert!(!format!("{window:?}").contains("private"));
        // No window has the keys, an X11 one with no process, and no address.
        assert_eq!(of_answer(b"{}"), None);
        assert_eq!(of_answer(b"Invalid"), None);
        let nobody = br#"{"address": "0x5", "class": "x", "pid": -1}"#;
        assert_eq!(of_answer(nobody).unwrap().process, None);
        assert_eq!(
            of_answer(br#"{"address": "5;exit", "class": "x", "pid": 1}"#),
            None
        );
    }
}
