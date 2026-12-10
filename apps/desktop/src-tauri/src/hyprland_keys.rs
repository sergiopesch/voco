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

use std::io::{Read, Write};
use std::os::unix::net::UnixStream;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, MutexGuard};
use std::time::{Duration, Instant};

/// Insert's xkb key code: evdev's 110 and the 8 every evdev keymap adds.
const INSERT_CODE: u32 = 118;
/// Hyprland answers a dispatcher within a frame; this only bounds a hang.
const ANSWER_TIMEOUT: Duration = Duration::from_secs(1);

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

/// The one thing VOCO asks: Shift+Insert to the window with the keyboard.
fn request(form: Form) -> String {
    match form {
        // The third argument, which names a window, is a space: Hyprland
        // reads it as none given and sends to the window with the keyboard.
        // Left out after its comma, a Hyprland from 0.55 counts two
        // arguments and refuses, where an earlier one counted three.
        Form::Words => format!("dispatch sendshortcut SHIFT,code:{INSERT_CODE}, "),
        // Without a space, so a Hyprland that reads words takes all of it
        // for a dispatcher's name, which it doesn't have.
        Form::Lua => {
            format!("dispatch hl.dsp.send_shortcut({{mods=\"SHIFT\",key=\"code:{INSERT_CODE}\"}})")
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

/// Send one paste gesture. Returns when Hyprland answered, which it does
/// after it has sent the keys.
pub fn paste() -> Result<Instant, PasteError> {
    let path = socket()
        .filter(|path| is_own_socket(path))
        .ok_or_else(|| PasteError::NoMutation("Hyprland's command socket is gone.".into()))?;
    let mut learnt = learnt();
    let (now, sent) = paste_at(&path, *learnt, ANSWER_TIMEOUT);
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
    timeout: Duration,
) -> (Learnt, Result<Instant, PasteError>) {
    let forms = match learnt {
        Learnt::Takes(Form::Lua) => [Form::Lua, Form::Words],
        _ => [Form::Words, Form::Lua],
    };
    let mut refusal = None;
    for form in forms {
        match ask(path, &request(form), timeout) {
            Err(unsent) => return (learnt, Err(unsent)),
            Ok(Ok(sent)) => return (Learnt::Takes(form), Ok(sent)),
            Ok(Err(silent @ PasteError::Uncertain(_))) => return (learnt, Err(silent)),
            Ok(Err(refused)) => refusal = Some(refused),
        }
    }
    let refused = refusal.unwrap_or_else(|| PasteError::NoMutation(String::new()));
    (Learnt::Refuses, Err(refused))
}

/// One request on a connection of its own. The outer error is a request that
/// never went out; the inner result is Hyprland's answer.
fn ask(
    path: &Path,
    request: &str,
    timeout: Duration,
) -> Result<Result<Instant, PasteError>, PasteError> {
    let unsent = |error: std::io::Error| {
        PasteError::NoMutation(format!(
            "Hyprland's command socket is unavailable: {error}."
        ))
    };
    let mut stream = UnixStream::connect(path).map_err(unsent)?;
    stream
        .set_read_timeout(Some(timeout))
        .and_then(|()| stream.set_write_timeout(Some(timeout)))
        .map_err(unsent)?;
    stream.write_all(request.as_bytes()).map_err(unsent)?;
    let mut answer = Vec::new();
    // Hyprland answers and closes; an answer is a few bytes.
    let read = (&mut stream).take(4096).read_to_end(&mut answer);
    let sent = Instant::now();
    Ok(match (read, answer.as_slice()) {
        (Ok(_), b"ok") => Ok(sent),
        (Ok(_), []) | (Err(_), _) => Err(PasteError::Uncertain(
            "Hyprland didn't say whether it sent the paste keys. Automatic typing stopped.".into(),
        )),
        // Its text names a dispatcher it doesn't have, a key it can't send
        // or words it can't read.
        (Ok(_), _) => Err(PasteError::NoMutation(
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
        assert_eq!(request(Form::Words), WORDS);
        assert_eq!(request(Form::Lua), LUA);
        // A Hyprland that reads words takes a dispatcher's name up to the
        // first space: the Lua form must be one it can't have.
        assert!(!LUA["dispatch ".len()..].contains(' '));
    }

    #[test]
    fn an_ok_is_a_paste_and_hyprland_was_asked_exactly_that() {
        let (path, served) = hyprland(1, reads_words);
        let before = Instant::now();
        let (learnt, sent) = paste_at(&path, Learnt::Nothing, ANSWER_TIMEOUT);
        assert!(sent.unwrap() >= before);
        assert_eq!(learnt, Learnt::Takes(Form::Words));
        assert_eq!(served.join().unwrap(), [WORDS]);
    }

    #[test]
    fn a_hyprland_configured_in_lua_is_asked_in_lua_from_its_first_refusal_on() {
        let (path, served) = hyprland(3, reads_lua);
        let (learnt, sent) = paste_at(&path, Learnt::Nothing, ANSWER_TIMEOUT);
        assert!(sent.is_ok());
        assert_eq!(learnt, Learnt::Takes(Form::Lua));
        let (learnt, sent) = paste_at(&path, learnt, ANSWER_TIMEOUT);
        assert!(sent.is_ok());
        assert_eq!(learnt, Learnt::Takes(Form::Lua));
        assert_eq!(served.join().unwrap(), [WORDS, LUA, LUA]);
    }

    #[test]
    fn a_form_refused_after_it_was_taken_is_asked_in_the_other() {
        let (path, served) = hyprland(2, reads_words);
        let (learnt, sent) = paste_at(&path, Learnt::Takes(Form::Lua), ANSWER_TIMEOUT);
        assert!(sent.is_ok());
        assert_eq!(learnt, Learnt::Takes(Form::Words));
        assert_eq!(served.join().unwrap(), [LUA, WORDS]);
    }

    #[test]
    fn a_hyprland_that_refuses_both_forms_typed_nothing_and_is_asked_no_more() {
        let (path, served) = hyprland(2, |_| Some("sendshortcut: no kb"));
        let (learnt, sent) = paste_at(&path, Learnt::Nothing, ANSWER_TIMEOUT);
        assert!(matches!(sent, Err(PasteError::NoMutation(_))));
        assert_eq!(learnt, Learnt::Refuses);
        assert_eq!(served.join().unwrap(), [WORDS, LUA]);
    }

    #[test]
    fn no_answer_is_uncertain_and_asks_no_second_time() {
        let (path, served) = hyprland(1, |_| None);
        let (learnt, sent) = paste_at(&path, Learnt::Nothing, ANSWER_TIMEOUT);
        assert!(matches!(sent, Err(PasteError::Uncertain(_))));
        assert_eq!(learnt, Learnt::Nothing);
        assert_eq!(served.join().unwrap(), [WORDS]);
        // The same after the first form was refused: the second may have typed.
        let (path, served) = hyprland(2, |request| (request == WORDS).then_some(NOT_LUA));
        let (learnt, sent) = paste_at(&path, Learnt::Nothing, ANSWER_TIMEOUT);
        assert!(matches!(sent, Err(PasteError::Uncertain(_))));
        assert_eq!(learnt, Learnt::Nothing);
        assert_eq!(served.join().unwrap(), [WORDS, LUA]);
    }

    #[test]
    fn no_socket_typed_nothing_and_teaches_nothing() {
        let nowhere = Path::new("/nonexistent/.socket.sock");
        for known in [Learnt::Nothing, Learnt::Takes(Form::Lua)] {
            let (learnt, sent) = paste_at(nowhere, known, ANSWER_TIMEOUT);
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
        let _ = paste_at(&path, Learnt::Nothing, ANSWER_TIMEOUT);
        served.join().unwrap();
    }
}
