//! `fix_field::change` against an app that misbehaves: a scripted AT-SPI app
//! on a private D-Bus connection, which can fail, lie, hang, type or lose the
//! focus at any call. Real fields are `scripts/test-fix-text.py`'s; these are
//! the moments a real field can't be made to have on demand. Every outcome
//! must be a fix the text shows, or an untouched field with the true reason,
//! or uncertain.

use super::*;
use crate::correction;
use std::sync::{mpsc, Arc, Mutex, MutexGuard};

const PASTED: &str = "meet me at the beach on Friday";
const HEARD: &str = "at the pier on";
const FIXED: &str = "meet me at the pier on Friday";

/// AT-SPI's role of a paragraph, which these pages are edited by.
const ROLE_PARAGRAPH: u32 = 73;

/// What a scripted call does instead of the ordinary thing.
#[derive(Clone, Copy, PartialEq)]
enum Act {
    Do,
    /// Answers no and does nothing.
    Fail,
    /// Answers yes and does nothing.
    Lie,
    /// Blocks the whole app this long, then does it.
    Hang(u64),
}

#[derive(Clone)]
struct Field {
    text: Vec<char>,
    caret: usize,
    selection: Option<(usize, usize)>,
    focused: bool,
    editable: bool,
    role: u32,
    editable_text: bool,
    window_active: bool,
    /// The field it is part of, or none for one in an app of its own.
    within: Option<usize>,
    /// The app took it away: it answers nothing but errors.
    gone: bool,
    /// Its text is a copy of this editor's, which takes the keys.
    editor: Option<Editor>,
}

/// What a Chromium page's editor says of the element that has the focus.
#[derive(Clone, Copy, Default, PartialEq)]
enum Look {
    /// VS Code's editor, beside its status bar.
    #[default]
    VsCode,
    /// The same without its text: a point, for a person without a screen reader.
    VsCodeHidden,
    /// Monaco before `EditContext`: a sliver drawn at the editor's caret.
    Sliver,
    /// MarkText's.
    MarkText,
    /// An ordinary field.
    Plain,
}

/// An editor behind its copy: where its own caret and selection are.
#[derive(Clone, Default)]
struct Editor {
    look: Look,
    caret: usize,
    selection: Option<(usize, usize)>,
    /// How many places made in the copy it passes over before it hears one.
    deaf: usize,
}

impl Field {
    fn new(text: &str) -> Self {
        let text: Vec<char> = text.chars().collect();
        Self {
            caret: text.len(),
            text,
            selection: None,
            focused: true,
            editable: true,
            role: ROLE_TEXT,
            editable_text: true,
            window_active: true,
            within: None,
            gone: false,
            editor: None,
        }
    }

    fn inside(field: usize, text: &str) -> Self {
        Self {
            within: Some(field),
            focused: false,
            ..Self::new(text)
        }
    }

    fn mirror(text: &str, deaf: usize) -> Self {
        Self::page(Look::VsCode, text, deaf)
    }

    fn page(look: Look, text: &str, deaf: usize) -> Self {
        let field = Self::new(text);
        Self {
            editable_text: look == Look::VsCode,
            editor: Some(Editor {
                look,
                caret: field.caret,
                selection: None,
                deaf,
            }),
            ..field
        }
    }

    /// The editor follows the copy, unless it passes over it.
    fn heard(&mut self) {
        let Some(editor) = &mut self.editor else {
            return;
        };
        if editor.deaf > 0 {
            editor.deaf -= 1;
        } else {
            (editor.caret, editor.selection) = (self.caret, self.selection);
        }
    }

    fn paste_only(text: &str) -> Self {
        Self {
            editable_text: false,
            ..Self::new(text)
        }
    }

    fn string(&self) -> String {
        self.text.iter().collect()
    }

    fn remove(&mut self, from: usize, to: usize) {
        self.text.drain(from..to);
        if self.caret >= to {
            self.caret -= to - from;
        } else if self.caret > from {
            self.caret = from;
        }
    }

    fn insert(&mut self, at: usize, text: &str) {
        let new: Vec<char> = text.chars().collect();
        if self.caret >= at {
            self.caret += new.len();
        }
        self.text.splice(at..at, new);
    }

    /// Typing or a paste: over the selection, else at the caret.
    fn enter(&mut self, text: &str) {
        if let Some(editor) = &self.editor {
            (self.caret, self.selection) = (editor.caret, editor.selection);
        }
        if let Some((from, to)) = self.selection.take() {
            self.remove(from, to);
            self.caret = from;
        }
        self.insert(self.caret, text);
        if let Some(editor) = &mut self.editor {
            (editor.caret, editor.selection) = (self.caret, None);
        }
    }
}

type Script = Box<dyn FnMut(&str, &mut Vec<Field>) -> Act + Send>;

struct World {
    fields: Vec<Field>,
    script: Option<Script>,
    calls: Vec<String>,
    /// The bus's policy lets VOCO read only each app's root, as snapd's
    /// desktop-legacy interface does.
    confined: bool,
}

type Shared = Arc<Mutex<World>>;

fn lock(world: &Shared) -> MutexGuard<'_, World> {
    world
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

fn reference(of: &str) -> (String, ObjectPath) {
    ("org.voco.Fake".into(), path(of).unwrap())
}

/// The object's kind and which app it is in: `/app0`, `/window0`, `/field0`.
fn kind(at: &str) -> (&str, usize) {
    let split = at.find(|c: char| c.is_ascii_digit()).unwrap_or(at.len());
    (&at[..split], at[split..].parse().unwrap_or(0))
}

fn answer(world: &Shared, at: &str, method: &str, args: &Variant) -> Variant {
    let (kind, index) = kind(at);
    if method == "RegisterEvent" {
        return ().to_variant();
    }
    let mut act = Act::Do;
    if kind == "/field" {
        let mut now = lock(world);
        now.calls.push(method.to_string());
        if let Some(mut script) = now.script.take() {
            act = script(method, &mut now.fields);
            now.script = Some(script);
        }
    }
    if let Act::Hang(ms) = act {
        std::thread::sleep(Duration::from_millis(ms));
    }
    let mut now = lock(world);
    let parts = |of: Option<usize>| -> Vec<usize> {
        let part = |i: &usize| now.fields[*i].within == of && !now.fields[*i].gone;
        (0..now.fields.len()).filter(part).collect()
    };
    let (apps, inside) = (parts(None), parts(Some(index)));
    let field = &mut now.fields[index];
    let states = |set: &[u32]| {
        let all = set.iter().fold(0_u64, |all, state| all | 1 << state);
        (vec![all as u32, (all >> 32) as u32],).to_variant()
    };
    let fields = |all: &[usize]| {
        all.iter()
            .map(|i| reference(&format!("/field{i}")))
            .collect()
    };
    match method {
        // A page edited as a whole says so of its parts here alone.
        "GetDefaultAttributes" => {
            let all = [("editable", (field.role == ROLE_PARAGRAPH).to_string())];
            let all = all.map(|(name, value)| (name.to_string(), value));
            return (std::collections::HashMap::from(all),).to_variant();
        }
        "GetLinkIndex" => return (if inside.is_empty() { -1 } else { 0 },).to_variant(),
        "GetLink" => return (reference(&format!("/field{}", inside[0])),).to_variant(),
        "GetObject" => return (reference(at),).to_variant(),
        "GetChildren" => {
            let children: Vec<(String, ObjectPath)> = match kind {
                "/app" => vec![reference(&format!("/window{index}"))],
                "/window" if field.editor.is_some() => vec![reference(&format!("/page{index}"))],
                "/window" => vec![reference(&format!("/field{index}"))],
                "/page" => vec![
                    reference(&format!("/field{index}")),
                    reference(&format!("/bar{index}")),
                ],
                "/bar" => vec![reference(&format!("/item{index}"))],
                "/item" => vec![],
                "/field" => fields(&inside),
                _ => apps
                    .iter()
                    .map(|i| reference(&format!("/app{i}")))
                    .collect(),
            };
            return (children,).to_variant();
        }
        "GetState" => {
            let mut set = vec![STATE_SHOWING];
            if kind == "/window" && field.window_active {
                set.push(STATE_ACTIVE);
            }
            if kind == "/field" {
                set.extend(field.focused.then_some(STATE_FOCUSED));
                set.extend(field.editable.then_some(STATE_EDITABLE));
            }
            return states(&set);
        }
        "GetRole" => {
            return (match kind {
                "/app" => ROLE_APPLICATION,
                "/window" => 23,
                "/page" => ROLE_DOCUMENT_WEB,
                "/bar" => ROLE_STATUS_BAR,
                "/item" => ROLE_FILLER,
                _ => field.role,
            },)
                .to_variant()
        }
        "GetInterfaces" => {
            let mut names = vec!["org.a11y.atspi.Accessible".to_string()];
            if kind == "/field" {
                if field.role != ROLE_DOCUMENT_WEB {
                    names.push("org.a11y.atspi.Text".into());
                }
                if field.editable_text {
                    names.push("org.a11y.atspi.EditableText".into());
                }
            }
            return (names,).to_variant();
        }
        "GetApplication" => return (reference(&format!("/app{index}")),).to_variant(),
        "Parent" => {
            return match kind {
                "/field" if field.editor.is_some() => reference(&format!("/page{index}")),
                "/field" => match field.within {
                    Some(outer) => reference(&format!("/field{outer}")),
                    None => reference(&format!("/window{index}")),
                },
                "/page" => reference(&format!("/window{index}")),
                "/window" => reference(&format!("/app{index}")),
                _ => reference("/org/a11y/atspi/accessible/root"),
            }
            .to_variant()
        }
        "ToolkitName" if field.editor.is_some() => return CHROMIUM.to_variant(),
        "ToolkitName" => return "GTK".to_variant(),
        "ChildCount" => return 1_i32.to_variant(),
        "GetSize" => {
            return match field.editor.as_ref().map(|editor| editor.look) {
                Some(Look::Sliver) => (1_i32, 20_i32),
                Some(Look::VsCodeHidden) => (1, 1),
                _ => (500, 20),
            }
            .to_variant()
        }
        "GetExtents" => {
            let at = field.editor.as_ref().map_or(0, |editor| editor.caret);
            return ((8 * at as i32, 0_i32, 1_i32, 20_i32),).to_variant();
        }
        "GetAttributes" => {
            let look = field.editor.as_ref().map(|editor| editor.look);
            let attribute = match kind {
                "/field" => match look {
                    Some(Look::Sliver) => ("class", "inputarea monaco-mouse-cursor-text"),
                    Some(Look::MarkText) => ("id", "ag-editor-id"),
                    Some(Look::Plain) => ("tag", "textarea"),
                    _ => ("class", "native-edit-context"),
                },
                "/item" => ("id", "status.editor.selection"),
                _ => ("tag", "div"),
            };
            let all = std::collections::HashMap::from([attribute]);
            return (all,).to_variant();
        }
        "Name" => {
            let editor = field.editor.as_ref().unwrap();
            let selected = editor.selection.filter(|(from, to)| from < to);
            let selected = selected.map(|(from, to)| format!(" ({} selected)", to - from));
            let at = editor.caret + 1;
            return format!("Ln 1, Col {at}{}", selected.unwrap_or_default()).to_variant();
        }
        "CharacterCount" => return (field.text.len() as i32).to_variant(),
        "CaretOffset" if field.role == ROLE_DOCUMENT_WEB => return (-1).to_variant(),
        "CaretOffset" => return (field.caret as i32).to_variant(),
        "GetText" => {
            let (from, to) = args.get::<(i32, i32)>().unwrap();
            let to = if to < 0 {
                field.text.len()
            } else {
                to as usize
            };
            let text: String = field.text[from as usize..to.min(field.text.len())]
                .iter()
                .collect();
            return (text,).to_variant();
        }
        "GetNSelections" => return (i32::from(field.selection.is_some()),).to_variant(),
        "GetSelection" => {
            let (from, to) = field.selection.unwrap_or_default();
            return (from as i32, to as i32).to_variant();
        }
        _ => {}
    }
    if matches!(act, Act::Fail | Act::Lie) {
        return (act == Act::Lie,).to_variant();
    }
    match method {
        "AddSelection" => {
            let (from, to) = args.get::<(i32, i32)>().unwrap();
            field.selection = Some((from as usize, to as usize));
            field.caret = to as usize;
        }
        "SetSelection" => {
            let (_, from, to) = args.get::<(i32, i32, i32)>().unwrap();
            field.selection = Some((from as usize, to as usize));
            field.caret = to as usize;
        }
        "RemoveSelection" => field.selection = None,
        "SetCaretOffset" => {
            field.caret = args.get::<(i32,)>().unwrap().0 as usize;
            field.selection = None;
        }
        "DeleteText" => {
            let (from, to) = args.get::<(i32, i32)>().unwrap();
            field.remove(from as usize, to as usize);
        }
        "InsertText" => {
            let (at, text, length) = args.get::<(i32, String, i32)>().unwrap();
            assert_eq!(length as usize, text.len());
            field.insert(at as usize, &text);
        }
        _ => unreachable!("{method}"),
    }
    if matches!(method, "AddSelection" | "SetSelection" | "SetCaretOffset") {
        field.heard();
    }
    (true,).to_variant()
}

/// Serves `fields`, each in an app of its own, and returns VOCO's end.
fn serve(fields: Vec<Field>, script: Option<Script>) -> (Bus, Shared) {
    use webkit2gtk::gio::prelude::*;
    let world: Shared = Arc::new(Mutex::new(World {
        fields,
        script,
        calls: Vec::new(),
        confined: false,
    }));
    let (ours, theirs) = std::os::unix::net::UnixStream::pair().unwrap();
    fn stream(end: std::os::unix::net::UnixStream) -> gio::SocketConnection {
        use std::os::fd::IntoRawFd;
        // SAFETY: the descriptor is this end's own, handed over once.
        unsafe { gio::Socket::from_fd(end.into_raw_fd()) }
            .unwrap()
            .connection_factory_create_connection()
    }
    /// A call on its way from GDBus's thread to the app's.
    struct Call(gio::DBusMessage);
    // SAFETY: GDBusMessage counts its references atomically, and only the
    // app's thread uses the message once the filter has handed it over.
    unsafe impl Send for Call {}
    let shared = world.clone();
    let (ready, wait) = mpsc::channel();
    std::thread::spawn(move || {
        let connection = gio::DBusConnection::new_sync(
            &stream(theirs),
            Some(&gio::dbus_generate_guid()),
            gio::DBusConnectionFlags::AUTHENTICATION_SERVER,
            None,
            gio::Cancellable::NONE,
        )
        .unwrap();
        // GDBus has one thread for every connection of the process, so a
        // hanging app hangs in its own.
        let (calls, incoming) = mpsc::channel();
        connection.add_filter(move |_, message, coming| {
            if coming && message.message_type() == gio::DBusMessageType::MethodCall {
                let _ = calls.send(Call(message.clone()));
                None
            } else {
                Some(message.clone())
            }
        });
        ready.send(()).unwrap();
        while let Ok(Call(message)) = incoming.recv() {
            let at = message.path().unwrap();
            let args = message.body().unwrap_or_else(|| ().to_variant());
            let method = message.member().unwrap();
            let root = at.ends_with("/root") || at.starts_with("/app");
            if lock(&shared).confined && !root {
                let denied = message.new_method_error_literal(
                    "org.freedesktop.DBus.Error.AccessDenied",
                    "An AppArmor policy prevents this sender from sending this message",
                );
                let _ = connection.send_message(&denied, gio::DBusSendMessageFlags::NONE);
                continue;
            }
            let (of, index) = kind(&at);
            if of == "/field" && lock(&shared).fields[index].gone {
                let gone = message.new_method_error_literal(
                    "org.freedesktop.DBus.Error.UnknownObject",
                    "No such object",
                );
                let _ = connection.send_message(&gone, gio::DBusSendMessageFlags::NONE);
                continue;
            }
            let body = if method == "Get" {
                let (_, name) = args.get::<(String, String)>().unwrap();
                let value = answer(&shared, &at, &name, &().to_variant());
                Variant::tuple_from_iter([Variant::from_variant(&value)])
            } else {
                answer(&shared, &at, &method, &args)
            };
            let reply = message.new_method_reply();
            reply.set_body(&body);
            if connection
                .send_message(&reply, gio::DBusSendMessageFlags::NONE)
                .is_err()
            {
                return;
            }
        }
    });
    let connection = gio::DBusConnection::new_sync(
        &stream(ours),
        None,
        gio::DBusConnectionFlags::AUTHENTICATION_CLIENT,
        None,
        gio::Cancellable::NONE,
    )
    .unwrap();
    wait.recv_timeout(Duration::from_secs(5)).unwrap();
    (Bus::new(connection), world)
}

/// Fixes with a paste that goes where a person's keys would: to the focused
/// field of the active window.
fn fix(bus: &Bus, world: &Shared, heard: &str) -> FieldOutcome {
    fix_pasting(bus, world, heard, |_| {}, |_| Ok(()))
}

fn enter(fields: &mut [Field], text: &str) {
    if let Some(field) = fields.iter_mut().find(|f| f.focused && f.window_active) {
        field.enter(text);
    }
}

fn fix_pasting(
    bus: &Bus,
    world: &Shared,
    heard: &str,
    during_copy: impl FnOnce(&mut Vec<Field>),
    after_keys: impl FnOnce(&mut Vec<Field>) -> Result<(), PasteFailure>,
) -> FieldOutcome {
    let edit = correction::fix(PASTED, heard).unwrap();
    change_on(
        bus,
        Seen::default(),
        PASTED,
        &edit,
        &|| true,
        |text, between| {
            during_copy(&mut lock(world).fields);
            if !between() {
                return Err(PasteFailure::NotSent);
            }
            let mut now = lock(world);
            enter(&mut now.fields, text);
            after_keys(&mut now.fields)
        },
    )
}

fn refused(reason: Refusal) -> FieldOutcome {
    FieldOutcome::Refused { reason }
}

fn changed(method: Method) -> FieldOutcome {
    FieldOutcome::Changed { method }
}

/// The field is as it was: its text, its caret and nothing selected.
fn untouched(world: &Shared, text: &str) {
    let field = lock(world).fields[0].clone();
    assert_eq!(field.string(), text);
    assert_eq!(field.caret, field.text.len());
    assert!(field.selection.is_none_or(|(a, b)| a == b));
}

fn text(world: &Shared) -> String {
    lock(world).fields[0].string()
}

/// Runs the script at the `nth` call of `method`.
fn at_call(
    method: &'static str,
    nth: usize,
    mut act: impl FnMut(&mut Vec<Field>) -> Act + Send + 'static,
) -> Option<Script> {
    let mut seen = 0;
    Some(Box::new(move |called, fields| {
        if called == method {
            seen += 1;
            if seen == nth {
                return act(fields);
            }
        }
        Act::Do
    }))
}

/// Answers every call of `methods` with `act`.
fn always(methods: &'static [&'static str], act: Act) -> Option<Script> {
    Some(Box::new(move |called, _| {
        if methods.contains(&called) {
            act
        } else {
            Act::Do
        }
    }))
}

#[test]
fn both_rungs_fix_an_ordinary_field() {
    let (bus, world) = serve(vec![Field::new(&format!("Hi, {PASTED}"))], None);
    assert_eq!(fix(&bus, &world, HEARD), changed(Method::EditableText));
    untouched(&world, &format!("Hi, {FIXED}"));
    let (bus, world) = serve(vec![Field::paste_only(&format!("Hi, {PASTED}"))], None);
    assert_eq!(fix(&bus, &world, HEARD), changed(Method::SelectAndPaste));
    untouched(&world, &format!("Hi, {FIXED}"));
}

#[test]
fn a_removal_that_fails_never_leaves_both_words() {
    // DeleteText refuses while InsertText works.
    for act in [Act::Fail, Act::Lie] {
        let (bus, world) = serve(vec![Field::new(PASTED)], always(&["DeleteText"], act));
        assert_eq!(fix(&bus, &world, HEARD), changed(Method::SelectAndPaste));
        untouched(&world, FIXED);
        assert!(!lock(&world).calls.iter().any(|call| call == "InsertText"));
    }
}

#[test]
fn words_removed_with_none_inserted_are_pasted_or_put_back() {
    // InsertText does nothing: the paste makes the change.
    for act in [Act::Fail, Act::Lie] {
        let (bus, world) = serve(vec![Field::new(PASTED)], always(&["InsertText"], act));
        assert_eq!(fix(&bus, &world, HEARD), changed(Method::SelectAndPaste));
        untouched(&world, FIXED);
        // It fails once and the paste is held back: the old word goes back.
        let (bus, world) = serve(
            vec![Field::new(PASTED)],
            at_call("InsertText", 1, move |_| act),
        );
        let edit = correction::fix(PASTED, HEARD).unwrap();
        assert_eq!(
            change_on(&bus, Seen::default(), PASTED, &edit, &|| true, |_, _| Err(
                PasteFailure::NotSent
            )),
            refused(Refusal::PasteHeldBack)
        );
        untouched(&world, PASTED);
    }
    // Neither works: the word is gone, and VOCO says it can't be sure.
    let (bus, _world) = serve(vec![Field::new(PASTED)], always(&["InsertText"], Act::Fail));
    let edit = correction::fix(PASTED, HEARD).unwrap();
    assert!(matches!(
        change_on(&bus, Seen::default(), PASTED, &edit, &|| true, |_, _| Err(
            PasteFailure::NotSent
        )),
        FieldOutcome::Uncertain { .. }
    ));
}

#[test]
fn a_removal_works_by_paste_too() {
    // Said without a word: the word before it is pasted over both.
    let pasted = "meet me at at the pier on Friday";
    let edit = correction::fix(pasted, "me at the pier").unwrap();
    let inert = || (Field::new(pasted), always(&["DeleteText"], Act::Lie));
    for (field, script) in [(Field::paste_only(pasted), None), inert()] {
        let (bus, world) = serve(vec![field], script);
        let shared = world.clone();
        let outcome = change_on(
            &bus,
            Seen::default(),
            pasted,
            &edit,
            &|| true,
            move |text, between| {
                assert!(between());
                enter(&mut lock(&shared).fields, text);
                Ok(())
            },
        );
        assert_eq!(outcome, changed(Method::SelectAndPaste));
        untouched(&world, "meet me at the pier on Friday");
    }
}

#[test]
fn keys_never_go_to_another_window_or_field() {
    let other = || Field {
        window_active: false,
        ..Field::paste_only("another window")
    };
    let away = |fields: &mut Vec<Field>| {
        fields[0].window_active = false;
        fields[1].window_active = true;
    };
    // The person turned away during the copy or the wait for the modifiers.
    let (bus, world) = serve(vec![Field::paste_only(PASTED), other()], None);
    assert_eq!(
        fix_pasting(&bus, &world, HEARD, away, |_| Ok(())),
        refused(Refusal::NotActiveWindow)
    );
    untouched(&world, PASTED);
    assert_eq!(lock(&world).fields[1].string(), "another window");
    // Or as the words were selected.
    let script: Option<Script> = at_call("AddSelection", 1, move |fields| {
        away(fields);
        Act::Do
    });
    let (bus, world) = serve(vec![Field::paste_only(PASTED), other()], script);
    assert_eq!(fix(&bus, &world, HEARD), refused(Refusal::NotActiveWindow));
    untouched(&world, PASTED);
    assert_eq!(lock(&world).fields[1].string(), "another window");
    // Or to another field of the same window.
    let (bus, world) = serve(vec![Field::paste_only(PASTED)], None);
    assert_eq!(
        fix_pasting(&bus, &world, HEARD, |f| f[0].focused = false, |_| Ok(())),
        refused(Refusal::NotActiveWindow)
    );
    untouched(&world, PASTED);
}

#[test]
fn typing_during_the_copy_is_kept_and_refused() {
    let (bus, world) = serve(vec![Field::paste_only(PASTED)], None);
    assert_eq!(
        fix_pasting(&bus, &world, HEARD, |f| f[0].enter(" ok"), |_| Ok(())),
        refused(Refusal::Moved)
    );
    untouched(&world, &format!("{PASTED} ok"));
    // The person's own selection stays theirs.
    let (bus, world) = serve(vec![Field::paste_only(PASTED)], None);
    let select = |fields: &mut Vec<Field>| fields[0].selection = Some((0, 4));
    assert_eq!(
        fix_pasting(&bus, &world, HEARD, select, |_| Ok(())),
        refused(Refusal::Selection)
    );
    assert_eq!(lock(&world).fields[0].selection, Some((0, 4)));
    assert_eq!(text(&world), PASTED);
}

#[test]
fn typing_between_the_removal_and_the_new_word_lands_after_the_fix() {
    let script = at_call("InsertText", 1, |fields| {
        fields[0].enter("!");
        Act::Do
    });
    let (bus, world) = serve(vec![Field::new(PASTED)], script);
    assert!(matches!(
        fix(&bus, &world, HEARD),
        FieldOutcome::Uncertain { .. }
    ));
    assert_eq!(text(&world), format!("{FIXED}!"));
}

#[test]
fn typing_as_the_paste_goes_in_never_keeps_the_caret_there() {
    let (bus, world) = serve(vec![Field::paste_only(PASTED)], None);
    let typed = |fields: &mut Vec<Field>| {
        fields[0].enter("x");
        Ok(())
    };
    let outcome = fix_pasting(&bus, &world, HEARD, |_| {}, typed);
    assert!(matches!(outcome, FieldOutcome::Uncertain { .. }));
    // The one key stays where it fell; the next goes to the end again.
    untouched(&world, "meet me at the pierx on Friday");
}

#[test]
fn an_app_that_rewrites_the_text_is_never_reported_fixed() {
    // Completion adds to the paste a moment after it.
    let (bus, world) = serve(vec![Field::paste_only(PASTED)], None);
    let later = world.clone();
    let outcome = fix_pasting(
        &bus,
        &world,
        HEARD,
        |_| {},
        move |_| {
            std::thread::spawn(move || {
                std::thread::sleep(Duration::from_millis(60));
                lock(&later).fields[0].insert(0, "- ");
            });
            Ok(())
        },
    );
    assert!(
        matches!(outcome, FieldOutcome::Uncertain { .. }),
        "{outcome:?}"
    );
}

#[test]
fn a_paste_that_never_arrives_leaves_no_selection_behind() {
    // An app that ignores Shift+Insert: a selection left there would go with
    // the person's next key.
    for sent in [Ok(()), Err(PasteFailure::Unknown)] {
        let (bus, world) = serve(vec![Field::paste_only(PASTED)], None);
        let edit = correction::fix(PASTED, HEARD).unwrap();
        let outcome = change_on(
            &bus,
            Seen::default(),
            PASTED,
            &edit,
            &|| true,
            |_, between| {
                assert!(between());
                sent
            },
        );
        assert!(matches!(outcome, FieldOutcome::Uncertain { .. }));
        untouched(&world, PASTED);
    }
}

#[test]
fn a_paste_that_may_have_gone_out_is_waited_for() {
    // The keyboard failed after Insert and the app is slow: the word lands
    // 200 ms later, on the selection that is still there.
    let (bus, world) = serve(vec![Field::paste_only(PASTED)], None);
    let later = world.clone();
    let edit = correction::fix(PASTED, HEARD).unwrap();
    let outcome = change_on(
        &bus,
        Seen::default(),
        PASTED,
        &edit,
        &|| true,
        |text, between| {
            assert!(between());
            let text = text.to_string();
            std::thread::spawn(move || {
                std::thread::sleep(Duration::from_millis(200));
                enter(&mut lock(&later).fields, &text);
            });
            Err(PasteFailure::Unknown)
        },
    );
    assert_eq!(outcome, changed(Method::SelectAndPaste));
    untouched(&world, FIXED);
}

#[test]
fn a_paste_that_never_reached_the_field_touches_nothing() {
    // No clipboard helper, a locked screen, a held modifier: the field was
    // never asked, and the reason is the paste's, not the field's.
    let (bus, world) = serve(vec![Field::paste_only(PASTED)], None);
    let edit = correction::fix(PASTED, HEARD).unwrap();
    assert_eq!(
        change_on(&bus, Seen::default(), PASTED, &edit, &|| true, |_, _| Err(
            PasteFailure::NotSent
        )),
        refused(Refusal::PasteHeldBack)
    );
    assert!(!lock(&world)
        .calls
        .iter()
        .any(|call| call.starts_with("Set") || call.contains("eSelection")));
    untouched(&world, PASTED);
}

#[test]
fn a_field_that_selects_something_else_is_put_back() {
    let (bus, world) = serve(
        vec![Field::paste_only(PASTED)],
        always(&["AddSelection", "SetSelection"], Act::Lie),
    );
    assert_eq!(fix(&bus, &world, HEARD), refused(Refusal::NotPlaced));
    untouched(&world, PASTED);
}

#[test]
fn an_app_that_stops_answering_is_never_guessed_at() {
    // It hangs in the removal and does it on waking, past VOCO's deadline.
    let script = at_call("DeleteText", 1, |_| Act::Hang(6_500));
    let (bus, world) = serve(vec![Field::new(PASTED)], script);
    let outcome = fix(&bus, &world, HEARD);
    assert!(
        matches!(outcome, FieldOutcome::Uncertain { .. }),
        "{outcome:?}"
    );
    // Back within the deadline, the text says the removal was done.
    for ms in [900, 2_600] {
        let script = at_call("DeleteText", 1, move |_| Act::Hang(ms));
        let (bus, world) = serve(vec![Field::new(PASTED)], script);
        assert_eq!(fix(&bus, &world, HEARD), changed(Method::EditableText));
        untouched(&world, FIXED);
    }
    // Asleep before the change: nothing is asked of it, and VOCO says so.
    let script = at_call("CaretOffset", 2, |_| Act::Hang(1_500));
    let (bus, world) = serve(vec![Field::paste_only(PASTED)], script);
    assert_eq!(fix(&bus, &world, HEARD), refused(Refusal::Unreadable));
    std::thread::sleep(Duration::from_millis(1_500));
    untouched(&world, PASTED);
    // It hangs in the insertion: asked once, never twice.
    let script = at_call("InsertText", 1, |_| Act::Hang(900));
    let (bus, world) = serve(vec![Field::new(PASTED)], script);
    assert_eq!(fix(&bus, &world, HEARD), changed(Method::EditableText));
    untouched(&world, FIXED);
}

#[test]
fn two_active_windows_with_a_focused_field_refuse() {
    // Both end with the dictation's text: the last to be active isn't told.
    let (bus, world) = serve(vec![Field::new(PASTED), Field::new(PASTED)], None);
    assert_eq!(fix(&bus, &world, HEARD), refused(Refusal::ManyFields));
    untouched(&world, PASTED);
    // One whose field isn't focused is no candidate.
    let idle = Field {
        focused: false,
        ..Field::new(PASTED)
    };
    let (bus, world) = serve(vec![Field::new(PASTED), idle], None);
    assert_eq!(fix(&bus, &world, HEARD), changed(Method::EditableText));
    assert_eq!(lock(&world).fields[1].string(), PASTED);
}

#[test]
fn a_field_voco_must_not_change_says_why() {
    for (field, reason) in [
        (
            Field {
                editable: false,
                ..Field::new(PASTED)
            },
            Refusal::ReadOnly,
        ),
        (
            Field {
                role: ROLE_TERMINAL,
                ..Field::new(PASTED)
            },
            Refusal::Terminal,
        ),
        (
            Field {
                role: ROLE_PASSWORD_TEXT,
                ..Field::new(PASTED)
            },
            Refusal::Password,
        ),
        (
            Field {
                focused: false,
                ..Field::new(PASTED)
            },
            Refusal::NoField,
        ),
    ] {
        let (bus, world) = serve(vec![field], None);
        assert_eq!(fix(&bus, &world, HEARD), refused(reason));
        untouched(&world, PASTED);
    }
}

#[test]
fn a_confined_voco_says_it_isnt_allowed() {
    let (bus, world) = serve(vec![Field::new(PASTED)], None);
    lock(&world).confined = true;
    assert_eq!(fix(&bus, &world, HEARD), refused(Refusal::Denied));
    untouched(&world, PASTED);
}

#[test]
fn a_lock_during_the_fix_changes_nothing() {
    // Finding the field can take seconds, and EditableText asks no paste.
    let (bus, world) = serve(vec![Field::new(PASTED)], None);
    let edit = correction::fix(PASTED, HEARD).unwrap();
    let outcome = change_on(
        &bus,
        Seen::default(),
        PASTED,
        &edit,
        &|| false,
        |_, _| unreachable!(),
    );
    assert_eq!(outcome, refused(Refusal::Locked));
    untouched(&world, PASTED);
    // Or it locks as the words are selected, just before the keys.
    let (bus, world) = serve(vec![Field::paste_only(PASTED)], None);
    let asked = Cell::new(0);
    let allowed = || {
        asked.set(asked.get() + 1);
        asked.get() < 3
    };
    let outcome = change_on(
        &bus,
        Seen::default(),
        PASTED,
        &edit,
        &allowed,
        |_, between| {
            assert!(!between());
            Err(PasteFailure::NotSent)
        },
    );
    assert_eq!(outcome, refused(Refusal::Locked));
    untouched(&world, PASTED);
}

#[test]
fn a_person_who_turns_away_or_types_as_voco_reads_changes_nothing() {
    // Each at a later moment of the reading, up to VOCO's last look.
    let other = || Field {
        window_active: false,
        ..Field::new("another window")
    };
    let mut reads = 0;
    for nth in 1.. {
        let script = at_call("GetText", nth, |fields| {
            fields[0].window_active = false;
            fields[1].window_active = true;
            Act::Do
        });
        let (bus, world) = serve(vec![Field::new(PASTED), other()], script);
        match fix(&bus, &world, HEARD) {
            // The look at the window came first by then.
            FieldOutcome::Changed { .. } => break,
            outcome => assert_eq!(outcome, refused(Refusal::NotActiveWindow)),
        }
        untouched(&world, PASTED);
        reads = nth;
    }
    // The first whole read, and the four that settle the offsets.
    assert!(reads >= 4, "{reads}");
    let script = at_call("GetText", 3, |fields| {
        fields[0].enter(" ok");
        Act::Do
    });
    let (bus, world) = serve(vec![Field::new(PASTED)], script);
    assert_eq!(fix(&bus, &world, HEARD), refused(Refusal::Moved));
    untouched(&world, &format!("{PASTED} ok"));
}

/// On a busy machine an app answers late: VOCO goes on looking for a while.
#[test]
fn an_app_that_answers_late_is_still_fixed() {
    let mut calls = 0;
    let script: Script = Box::new(move |called, _| {
        calls += usize::from(called == "GetState");
        match called == "GetState" && calls <= 2 {
            true => Act::Hang(900),
            false => Act::Do,
        }
    });
    let (bus, world) = serve(vec![Field::new(PASTED)], Some(script));
    assert_eq!(fix(&bus, &world, HEARD), changed(Method::EditableText));
    untouched(&world, FIXED);
}

#[test]
fn a_password_field_is_never_missed_in_a_slow_app() {
    // The field that holds it answers first, and the look runs out of time
    // before it reaches the password's.
    let mut fields = vec![Field::new(PASTED)];
    fields.extend((0..8).map(|_| Field::inside(0, "")));
    fields.push(Field {
        focused: true,
        role: ROLE_PASSWORD_TEXT,
        ..Field::inside(0, PASTED)
    });
    let slow = always(&["GetState"], Act::Hang(400));
    let (bus, world) = serve(fields.clone(), slow);
    assert_eq!(fix(&bus, &world, HEARD), refused(Refusal::NoField));
    untouched(&world, PASTED);
    // In time, it is found.
    let (bus, world) = serve(fields, None);
    assert_eq!(fix(&bus, &world, HEARD), refused(Refusal::Password));
    untouched(&world, PASTED);
    // A field that doesn't say what it is may be one.
    let script = at_call("GetRole", 1, |_| Act::Hang(900));
    let (bus, world) = serve(vec![Field::new(PASTED)], script);
    assert_eq!(fix(&bus, &world, HEARD), refused(Refusal::NoAnswer));
    std::thread::sleep(Duration::from_millis(900));
    untouched(&world, PASTED);
}

#[test]
fn a_paste_that_lands_late_goes_where_the_old_words_were() {
    // The new words are part of the old ones, so the field reads as if they
    // had landed with something beside them until the paste does.
    for (pasted, heard, fixed) in [
        (
            "meet me at the beaches on Friday",
            "at the beach on",
            "meet me at the beach on Friday",
        ),
        (
            "meet me at at the pier on Friday",
            "me at the pier",
            "meet me at the pier on Friday",
        ),
    ] {
        let (bus, world) = serve(vec![Field::paste_only(pasted)], None);
        let later = world.clone();
        let edit = correction::fix(pasted, heard).unwrap();
        let outcome = change_on(
            &bus,
            Seen::default(),
            pasted,
            &edit,
            &|| true,
            |text, between| {
                assert!(between());
                let text = text.to_string();
                std::thread::spawn(move || {
                    std::thread::sleep(Duration::from_millis(300));
                    enter(&mut lock(&later).fields, &text);
                });
                Ok(())
            },
        );
        assert_eq!(outcome, changed(Method::SelectAndPaste));
        untouched(&world, fixed);
    }
}

#[test]
fn new_words_follow_an_editor_that_replaces_its_paragraph() {
    // As Trix does in answer to a change: the old paragraph answers nothing.
    let script = at_call("DeleteText", 1, |fields| {
        fields[2].text = "meet me at the  on Friday".chars().collect();
        fields[2].caret = fields[2].text.len();
        fields[1].gone = true;
        fields[2].gone = false;
        Act::Lie
    });
    let next = Field {
        gone: true,
        ..Field::inside(0, "")
    };
    let editor = vec![Field::new("\u{fffc}"), Field::inside(0, PASTED), next];
    let (bus, world) = serve(editor, script);
    assert_eq!(fix(&bus, &world, HEARD), changed(Method::EditableText));
    assert_eq!(lock(&world).fields[2].string(), FIXED);
}

#[test]
fn a_second_look_finds_the_window_another_claims_to_be() {
    // A window can go on calling itself active after the focus left it, and
    // the one that has it now say so only once VOCO listens.
    let stale = Field {
        focused: false,
        ..Field::new("another window")
    };
    let late = Field {
        window_active: false,
        ..Field::new(PASTED)
    };
    let (bus, world) = serve(vec![late, stale], None);
    let shared = world.clone();
    std::thread::spawn(move || {
        std::thread::sleep(Duration::from_millis(150));
        lock(&shared).fields[0].window_active = true;
    });
    assert_eq!(fix(&bus, &world, HEARD), changed(Method::EditableText));
    untouched(&world, FIXED);
}

#[test]
fn a_page_edited_as_a_whole_is_fixed_in_the_text_with_the_caret() {
    // As Evolution's mails are: the document has the focus and no text, and
    // its parts have neither the focus nor the state of an editable one.
    let page = |part| {
        let document = Field {
            editable: false,
            role: ROLE_DOCUMENT_WEB,
            ..Field::paste_only("")
        };
        let text = Field {
            within: Some(0),
            focused: false,
            editable: false,
            role: part,
            ..Field::paste_only(PASTED)
        };
        vec![document, text]
    };
    let edit = correction::fix(PASTED, HEARD).unwrap();
    let (bus, world) = serve(page(ROLE_PARAGRAPH), None);
    let shared = world.clone();
    let outcome = change_on(
        &bus,
        Seen::default(),
        PASTED,
        &edit,
        &|| true,
        |text, between| {
            assert!(between());
            lock(&shared).fields[1].enter(text);
            Ok(())
        },
    );
    assert_eq!(outcome, changed(Method::SelectAndPaste));
    assert_eq!(lock(&world).fields[1].string(), FIXED);
    // A page that is only read holds no field.
    let (bus, world) = serve(page(ROLE_TEXT), None);
    let outcome = change_on(
        &bus,
        Seen::default(),
        PASTED,
        &edit,
        &|| true,
        |_, _| unreachable!(),
    );
    assert_eq!(outcome, refused(Refusal::NoField));
    assert_eq!(lock(&world).fields[1].string(), PASTED);
}

#[test]
fn an_editor_behind_a_copy_is_pasted_into_only_once_it_heard() {
    // Two places it passes over still leave it time to hear the words.
    for deaf in [0, 1, 2] {
        let (bus, world) = serve(vec![Field::mirror(&format!("Hi, {PASTED}"), deaf)], None);
        assert_eq!(fix(&bus, &world, HEARD), changed(Method::SelectAndPaste));
        untouched(&world, &format!("Hi, {FIXED}"));
        let editor = lock(&world).fields[0].editor.clone().unwrap();
        assert_eq!(editor.caret, FIXED.len() + 4);
    }
    // One that never does gets no paste, however well the copy reads.
    let (bus, world) = serve(vec![Field::mirror(PASTED, 1000)], None);
    let outcome = fix(&bus, &world, HEARD);
    assert!(!matches!(outcome, FieldOutcome::Changed { .. }));
    assert_eq!(text(&world), PASTED);
}

#[test]
fn an_editor_that_draws_its_copy_at_its_caret_proves_what_it_heard() {
    for deaf in [0, 1, 3] {
        let field = Field::page(Look::Sliver, &format!("Hi, {PASTED}"), deaf);
        let (bus, world) = serve(vec![field], None);
        assert_eq!(fix(&bus, &world, HEARD), changed(Method::SelectAndPaste));
        untouched(&world, &format!("Hi, {FIXED}"));
        let editor = lock(&world).fields[0].editor.clone().unwrap();
        assert_eq!(editor.caret, FIXED.len() + 4);
    }
    // One that hears nothing, or shows a place that says nothing, as where it
    // wraps its lines, gets no paste.
    let (bus, world) = serve(vec![Field::page(Look::Sliver, PASTED, 1000)], None);
    let outcome = fix(&bus, &world, HEARD);
    assert!(!matches!(outcome, FieldOutcome::Changed { .. }));
    assert_eq!(text(&world), PASTED);
    // Nor does a copy so long that it moves along with the caret.
    let long = format!("{}{PASTED}", "Hi ".repeat(200));
    let (bus, world) = serve(vec![Field::page(Look::Sliver, &long, 0)], None);
    assert_eq!(fix(&bus, &world, HEARD), refused(Refusal::HiddenField));
    untouched(&world, &long);
}

#[test]
fn an_editor_that_hides_its_text_is_told_apart() {
    for (look, reason) in [
        (Look::VsCodeHidden, Refusal::HiddenInVsCode),
        (Look::MarkText, Refusal::HiddenField),
    ] {
        let (bus, world) = serve(vec![Field::page(look, PASTED, 0)], None);
        assert_eq!(fix(&bus, &world, HEARD), refused(reason));
        untouched(&world, PASTED);
    }
}

#[test]
fn a_space_the_editor_dropped_and_the_paste_brought_back_is_a_fix() {
    let (bus, world) = serve(vec![Field::page(Look::Plain, PASTED, 0)], None);
    let edit = correction::fix(PASTED, HEARD).unwrap();
    let shared = world.clone();
    let outcome = change_on(
        &bus,
        Seen::default(),
        &format!("{PASTED} "),
        &edit,
        &|| true,
        |text, between| {
            assert!(between());
            assert_eq!(text, "pier on Friday ");
            enter(&mut lock(&shared).fields, text);
            Ok(())
        },
    );
    assert_eq!(outcome, changed(Method::SelectAndPaste));
    untouched(&world, &format!("{FIXED} "));
}

#[test]
fn a_line_break_the_page_never_draws_is_no_part_of_the_text() {
    let field = Field {
        text: format!("{PASTED}\n").chars().collect(),
        ..Field::paste_only(PASTED)
    };
    let (bus, world) = serve(vec![field], None);
    // The editor drops it with the paste.
    let outcome = fix_pasting(
        &bus,
        &world,
        HEARD,
        |_| {},
        |fields| {
            fields[0].text.pop();
            Ok(())
        },
    );
    assert_eq!(outcome, changed(Method::SelectAndPaste));
    untouched(&world, FIXED);
    // One the person typed moves the caret, and the text no longer ends there.
    let (bus, world) = serve(vec![Field::paste_only(&format!("{PASTED}\n"))], None);
    assert_eq!(fix(&bus, &world, HEARD), refused(Refusal::Moved));
    untouched(&world, &format!("{PASTED}\n"));
}

/// Looks for the field as `prepare` does while the person speaks.
fn seen(bus: &Bus) -> Seen {
    let mut seen = Seen::default();
    let field = find_field(bus, &mut seen).unwrap();
    seen.field = Some(field);
    seen
}

#[test]
fn a_field_found_while_the_person_speaks_is_checked_again() {
    let edit = correction::fix(PASTED, HEARD).unwrap();
    let after = |meanwhile: fn(&mut Vec<Field>)| {
        let other = Field {
            window_active: false,
            ..Field::new("another window")
        };
        let inner = Field::inside(0, "a dialog's own field");
        let (bus, world) = serve(vec![Field::new(PASTED), other, inner], None);
        let seen = seen(&bus);
        meanwhile(&mut lock(&world).fields);
        let nothing = |_: &str, _: &mut dyn FnMut() -> bool| Err(PasteFailure::NotSent);
        let outcome = change_on(&bus, seen, PASTED, &edit, &|| true, nothing);
        let texts: Vec<String> = lock(&world).fields.iter().map(Field::string).collect();
        (outcome, texts)
    };
    let (outcome, texts) = after(|_| {});
    assert_eq!(outcome, changed(Method::EditableText));
    assert_eq!(texts[0], FIXED);
    // The person turned to another window, or to another field of this one,
    // typed, or began to type a password.
    let away = |fields: &mut Vec<Field>| {
        fields[0].window_active = false;
        fields[1].window_active = true;
    };
    let within = |fields: &mut Vec<Field>| {
        fields[0].focused = false;
        fields[2].focused = true;
    };
    let typed = |fields: &mut Vec<Field>| fields[0].enter(" and");
    let secret = |fields: &mut Vec<Field>| fields[0].role = ROLE_PASSWORD_TEXT;
    let both = |fields: &mut Vec<Field>| fields[1].window_active = true;
    for (meanwhile, reason) in [
        (away as fn(&mut Vec<Field>), Refusal::Moved),
        (within, Refusal::Moved),
        (typed, Refusal::Moved),
        (secret, Refusal::Password),
        (both, Refusal::ManyFields),
    ] {
        let (outcome, texts) = after(meanwhile);
        assert_eq!(outcome, refused(reason));
        assert!(texts[0].starts_with(PASTED));
        assert_eq!(texts[1], "another window");
        assert_eq!(texts[2], "a dialog's own field");
    }
}
