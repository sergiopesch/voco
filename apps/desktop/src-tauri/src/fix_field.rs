//! Fixing text by voice: the checked change in the focused field.
//!
//! VOCO pastes blind. To change words it pasted a moment ago it reads the
//! focused field through the Linux accessibility interface (AT-SPI2, over its
//! own D-Bus bus), checks that the field still holds what VOCO pasted where
//! VOCO left it, makes the change, and reads the whole text back. This is the
//! second field ladder of `research/voice-correction-checked-2026-11`, which
//! changed or refused correctly in 684 runs over 18 fields on GNOME Wayland
//! and damaged none. Its rules hold here:
//!
//! - Act only on a focused, editable field whose window is the active one,
//!   with nothing selected, whose text before the caret ends with exactly what
//!   VOCO pasted, and whose offsets are sure. Anything else refuses, and a
//!   refusal leaves the field untouched.
//! - Change it through EditableText where the field offers it, otherwise by
//!   selecting the words through the interface and pasting over them.
//! - Report a change only when the whole text reads back as asked, the caret
//!   stands at the end of the changed text and nothing is selected.
//!
//! Terminals are refused: their only rung is Backspace and paste, and VOCO's
//! keyboards send no key but Shift and Insert. Password fields are refused.
//! The interface's calls block, so this runs off the main thread.

use std::cell::Cell;
use std::time::{Duration, Instant};

use glib::variant::{ObjectPath, ToVariant};
use glib::{Variant, VariantTy};
use webkit2gtk::gio;

const CALL_TIMEOUT_MS: i32 = 600;
/// How long finding the focused field in one window may take, LibreOffice's
/// large trees included (the research measured 377 ms there by walking).
const FIND_DEADLINE: Duration = Duration::from_millis(2500);
/// How long looking through every app may take. An app that doesn't answer
/// costs one CALL_TIMEOUT_MS, and must not keep VOCO from the one that does.
const LOOK_DEADLINE: Duration = Duration::from_secs(6);
/// How long the field may take to show a change.
const SETTLE_DEADLINE: Duration = Duration::from_secs(3);
/// How long VOCO waits for an app that stops answering halfway. It does what
/// it was asked once it wakes, so giving up between the removal and the new
/// words would lose the old ones.
const WAKE_DEADLINE: Duration = Duration::from_secs(if cfg!(test) { 4 } else { 10 });
/// How long a removal may take to show before EditableText counts as inert.
const REMOVE_DEADLINE: Duration = Duration::from_millis(1500);
/// A change counts only when it still reads back this much later: an app may
/// rewrite its text in answer to one, as completion and formatting do.
const STEADY: Duration = Duration::from_millis(150);
const MAX_NODES: usize = 20_000;

const STATE_ACTIVE: u32 = 1;
const STATE_EDITABLE: u32 = 7;
const STATE_FOCUSED: u32 = 12;
const STATE_SHOWING: u32 = 25;
const ROLE_PASSWORD_TEXT: u32 = 40;
const ROLE_TERMINAL: u32 = 60;
const ROLE_APPLICATION: u32 = 75;
const ROLE_DESKTOP_FRAME: u32 = 14;
const ROLE_FILLER: u32 = 20;
const ROLE_TEXT: u32 = 61;
const ROLE_ENTRY: u32 = 79;

/// What became of a fix in the field.
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize)]
#[serde(tag = "outcome", rename_all = "camelCase")]
pub enum FieldOutcome {
    /// Changed, and the whole text read back as asked.
    Changed { method: Method },
    /// Nothing was changed; the field is as it was.
    Refused { reason: Refusal },
    /// A change was attempted and the text didn't read back as asked. The
    /// field may hold the change, part of it or the text as it was.
    Uncertain { detail: String },
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub enum Method {
    EditableText,
    SelectAndPaste,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub enum Refusal {
    /// No accessibility bus, or the field couldn't be read.
    Unreadable,
    /// No focused editable field was found in the active window.
    NoField,
    /// The accessibility bus's policy keeps VOCO from other apps' text.
    Denied,
    /// None was found, and an app didn't answer while VOCO looked.
    NoAnswer,
    /// The focused text can't be edited.
    ReadOnly,
    /// More than one window says it is active and holds the focused field.
    ManyFields,
    Terminal,
    Password,
    NotActiveWindow,
    Selection,
    /// The text before the caret doesn't end with what VOCO pasted.
    Moved,
    /// The field's offsets couldn't be settled.
    OffsetsUnsure,
    /// The selection or caret didn't read back as asked; nothing was sent.
    NotPlaced,
    /// A removal needs EditableText, which this field doesn't offer.
    CantRemove,
    /// The paste that would have made the change sent no keys.
    PasteHeldBack,
}

/// Why a paste failed: whether its keys may have reached the field.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PasteFailure {
    NotSent,
    Unknown,
}

impl Refusal {
    /// What the person reads, after "VOCO didn't change anything: ".
    pub fn message(self) -> &'static str {
        match self {
            Self::Unreadable => "it couldn't read the field you're typing in",
            Self::NoField => "it couldn't find the field you're typing in",
            Self::Denied => "VOCO isn't allowed to read text in other apps here, as in its snap",
            Self::NoAnswer => {
                "it couldn't find the field you're typing in, and an app isn't answering"
            }
            Self::ReadOnly => "the text you're in is read-only",
            Self::ManyFields => "more than one window says you're typing in it",
            Self::Terminal => "it can't fix text in a terminal yet",
            Self::Password => "it never changes a password field",
            Self::NotActiveWindow => "you moved to another window or field",
            Self::Selection => "text is selected in the field",
            Self::Moved => "the text before the cursor isn't what VOCO typed",
            Self::OffsetsUnsure => "it couldn't be sure where each character is",
            Self::NotPlaced => "the field didn't select the words as asked",
            Self::CantRemove => "this field can't remove words without typing over them",
            Self::PasteHeldBack => "the paste couldn't go out",
        }
    }
}

type Obj = (String, ObjectPath);

struct Bus {
    connection: gio::DBusConnection,
    /// A call was refused by policy, as strict confinement refuses the snap's.
    denied: Cell<bool>,
}

fn path(value: &str) -> Option<ObjectPath> {
    ObjectPath::try_from(value).ok()
}

impl Bus {
    fn new(connection: gio::DBusConnection) -> Self {
        Self {
            connection,
            denied: Cell::new(false),
        }
    }

    /// The accessibility bus of this session, from the session bus.
    fn connect() -> Option<Self> {
        let session = gio::bus_get_sync(gio::BusType::Session, gio::Cancellable::NONE).ok()?;
        let address = session
            .call_sync(
                Some("org.a11y.Bus"),
                "/org/a11y/bus",
                "org.a11y.Bus",
                "GetAddress",
                None,
                Some(VariantTy::new("(s)").ok()?),
                gio::DBusCallFlags::NONE,
                CALL_TIMEOUT_MS,
                gio::Cancellable::NONE,
            )
            .ok()?
            .get::<(String,)>()?
            .0;
        gio::DBusConnection::for_address_sync(
            &address,
            gio::DBusConnectionFlags::AUTHENTICATION_CLIENT
                | gio::DBusConnectionFlags::MESSAGE_BUS_CONNECTION,
            None::<&gio::DBusAuthObserver>,
            gio::Cancellable::NONE,
        )
        .ok()
        .map(Self::new)
    }

    fn call(
        &self,
        obj: &Obj,
        interface: &str,
        method: &str,
        args: Option<Variant>,
    ) -> Option<Variant> {
        self.connection
            .call_sync(
                Some(&obj.0),
                obj.1.as_str(),
                interface,
                method,
                args.as_ref(),
                None,
                gio::DBusCallFlags::NO_AUTO_START,
                CALL_TIMEOUT_MS,
                gio::Cancellable::NONE,
            )
            .map_err(|error| {
                // GDBus names the peer's error in its message; gio-rs binds no
                // domain for it.
                if error
                    .message()
                    .contains("org.freedesktop.DBus.Error.AccessDenied")
                {
                    self.denied.set(true);
                }
            })
            .ok()
    }

    fn property(&self, obj: &Obj, interface: &str, name: &str) -> Option<Variant> {
        let reply = self.call(
            obj,
            "org.freedesktop.DBus.Properties",
            "Get",
            Some((interface, name).to_variant()),
        )?;
        reply.child_value(0).as_variant()
    }

    fn accessible(&self, obj: &Obj, method: &str) -> Option<Variant> {
        self.call(obj, "org.a11y.atspi.Accessible", method, None)
    }

    fn children(&self, obj: &Obj) -> Vec<Obj> {
        self.children_told(obj).unwrap_or_default()
    }

    /// None when the object didn't answer.
    fn children_told(&self, obj: &Obj) -> Option<Vec<Obj>> {
        let children = self
            .accessible(obj, "GetChildren")?
            .child_value(0)
            .get::<Vec<(String, ObjectPath)>>()?;
        Some(
            children
                .into_iter()
                .filter(|(name, path)| !name.is_empty() && path.as_str() != "/org/a11y/atspi/null")
                .collect(),
        )
    }

    fn states(&self, obj: &Obj) -> u64 {
        self.states_told(obj).unwrap_or(0)
    }

    /// None when the object didn't answer.
    fn states_told(&self, obj: &Obj) -> Option<u64> {
        self.accessible(obj, "GetState")
            .and_then(|reply| reply.child_value(0).get::<Vec<u32>>())
            .map(|words| {
                words
                    .iter()
                    .take(2)
                    .enumerate()
                    .fold(0, |all, (i, word)| all | (u64::from(*word) << (32 * i)))
            })
    }

    fn role(&self, obj: &Obj) -> Option<u32> {
        self.accessible(obj, "GetRole")?
            .get::<(u32,)>()
            .map(|(role,)| role)
    }

    fn interfaces(&self, obj: &Obj) -> Vec<String> {
        self.accessible(obj, "GetInterfaces")
            .and_then(|reply| reply.get::<(Vec<String>,)>())
            .map(|(names,)| names)
            .unwrap_or_default()
    }

    fn parent(&self, obj: &Obj) -> Option<Obj> {
        let parent = self.property(obj, "org.a11y.atspi.Accessible", "Parent")?;
        let (name, path) = parent.get::<(String, ObjectPath)>()?;
        (!name.is_empty() && path.as_str() != "/org/a11y/atspi/null").then_some((name, path))
    }

    fn toolkit(&self, obj: &Obj) -> String {
        let app = self
            .accessible(obj, "GetApplication")
            .and_then(|reply| reply.child_value(0).get::<(String, ObjectPath)>());
        app.and_then(|app| self.property(&app, "org.a11y.atspi.Application", "ToolkitName"))
            .and_then(|name| name.get::<String>())
            .unwrap_or_default()
    }

    fn text_call(&self, obj: &Obj, method: &str, args: Option<Variant>) -> Option<Variant> {
        self.call(obj, "org.a11y.atspi.Text", method, args)
    }

    fn character_count(&self, obj: &Obj) -> Option<i32> {
        self.property(obj, "org.a11y.atspi.Text", "CharacterCount")?
            .get::<i32>()
    }

    fn caret(&self, obj: &Obj) -> Option<i32> {
        self.property(obj, "org.a11y.atspi.Text", "CaretOffset")?
            .get::<i32>()
    }

    fn text(&self, obj: &Obj, start: i32, end: i32) -> Option<String> {
        self.text_call(obj, "GetText", Some((start, end).to_variant()))?
            .get::<(String,)>()
            .map(|(text,)| text)
    }

    fn selections(&self, obj: &Obj) -> Option<Vec<(i32, i32)>> {
        let count = self
            .text_call(obj, "GetNSelections", None)?
            .get::<(i32,)>()?
            .0;
        (0..count.clamp(0, 16))
            .map(|index| {
                self.text_call(obj, "GetSelection", Some((index,).to_variant()))?
                    .get::<(i32, i32)>()
            })
            .collect()
    }

    fn set_caret(&self, obj: &Obj, offset: i32) -> bool {
        self.text_call(obj, "SetCaretOffset", Some((offset,).to_variant()))
            .and_then(|reply| reply.get::<(bool,)>())
            .is_some_and(|(done,)| done)
    }

    fn select(&self, obj: &Obj, start: i32, end: i32) -> bool {
        let existing = self
            .text_call(obj, "GetNSelections", None)
            .and_then(|reply| reply.get::<(i32,)>())
            .map_or(0, |(count,)| count);
        let set = |method: &str, args: Variant| {
            self.text_call(obj, method, Some(args))
                .and_then(|reply| reply.get::<(bool,)>())
                .is_some_and(|(done,)| done)
        };
        if existing > 0 {
            set("SetSelection", (0i32, start, end).to_variant())
        } else {
            set("AddSelection", (start, end).to_variant())
                || set("SetSelection", (0i32, start, end).to_variant())
        }
    }

    fn remove_selections(&self, obj: &Obj) {
        for (index, (start, end)) in self
            .selections(obj)
            .unwrap_or_default()
            .into_iter()
            .enumerate()
            .rev()
        {
            if start != end {
                self.text_call(obj, "RemoveSelection", Some((index as i32,).to_variant()));
            }
        }
    }

    fn edit(&self, obj: &Obj, method: &str, args: Variant) -> bool {
        self.call(obj, "org.a11y.atspi.EditableText", method, Some(args))
            .and_then(|reply| reply.get::<(bool,)>())
            .is_some_and(|(done,)| done)
    }
}

/// A field's text and caret, read whole.
struct Read {
    text: String,
    caret: i32,
}

fn read(bus: &Bus, obj: &Obj) -> Option<Read> {
    let count = bus.character_count(obj)?;
    // VTE counts characters in bytes, and asking for the rest of the text
    // (-1) reads it whole there; GTK 4's entry reads nothing for -1. The
    // longer of the two is the whole text.
    let text = match (bus.text(obj, 0, count), bus.text(obj, 0, -1)) {
        (Some(counted), Some(rest)) if rest.len() > counted.len() => rest,
        (Some(counted), _) => counted,
        (None, rest) => rest?,
    };
    let caret = bus.caret(obj)?;
    (caret >= 0).then_some(Read { text, caret })
}

/// Rich-text fields store a space at a paste's edge as a no-break space.
fn fold(text: &str) -> String {
    text.replace('\u{a0}', " ")
}

/// What an offset counts. The interface says nowhere: GTK, VTE, WebKitGTK and
/// Chromium count code points, Qt and LibreOffice UTF-16 code units.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Unit {
    CodePoints,
    Utf16,
}

const UNITS: [Unit; 2] = [Unit::CodePoints, Unit::Utf16];

impl Unit {
    fn width(self, c: char) -> i32 {
        match self {
            Self::CodePoints => 1,
            Self::Utf16 => c.len_utf16() as i32,
        }
    }
}

/// The offset, in `unit`, of the character at char index `index`.
fn to_unit(chars: &[char], index: usize, unit: Unit) -> i32 {
    chars[..index].iter().map(|c| unit.width(*c)).sum()
}

/// The char index an offset in `unit` points at, or None inside a character.
fn from_unit(chars: &[char], offset: i32, unit: Unit) -> Option<usize> {
    let mut at = 0;
    for (index, c) in chars.iter().enumerate() {
        if at == offset {
            return Some(index);
        }
        if at > offset {
            return None;
        }
        at += unit.width(*c);
    }
    (at == offset).then_some(chars.len())
}

/// The focused, editable object with a Text interface in an active window. A
/// window can go on calling itself active after focus left it, so every
/// active window is looked at, and two that hold a focused field refuse.
fn find_field(bus: &Bus) -> Result<Obj, Refusal> {
    let started = Instant::now();
    let root = (
        "org.a11y.atspi.Registry".to_string(),
        path("/org/a11y/atspi/accessible/root").ok_or(Refusal::Unreadable)?,
    );
    let apps = bus.children(&root);
    if apps.is_empty() {
        return Err(if bus.denied.get() {
            Refusal::Denied
        } else {
            Refusal::Unreadable
        });
    }
    let mut found: Vec<Result<Obj, Refusal>> = Vec::new();
    let (mut read_only, mut unanswered) = (false, false);
    for app in &apps {
        if started.elapsed() > LOOK_DEADLINE {
            unanswered = true;
            break;
        }
        let Some(windows) = bus.children_told(app) else {
            unanswered = true;
            continue;
        };
        for top in windows {
            if bus.states(&top) & (1 << STATE_ACTIVE) == 0 {
                continue;
            }
            let mut walk = Walk {
                bus,
                started: Instant::now(),
                nodes: 0,
                read_only: false,
            };
            match walk.focused_field(top) {
                Ok(Some(field)) => found.push(Ok(field)),
                Ok(None) => read_only |= walk.read_only,
                Err(reason) => found.push(Err(reason)),
            }
        }
    }
    if found.len() > 1 {
        return Err(Refusal::ManyFields);
    }
    found.pop().unwrap_or(Err(if bus.denied.get() {
        Refusal::Denied
    } else if read_only {
        Refusal::ReadOnly
    } else if unanswered {
        Refusal::NoAnswer
    } else {
        Refusal::NoField
    }))
}

struct Walk<'a> {
    bus: &'a Bus,
    started: Instant,
    nodes: usize,
    /// A focused text that can't be edited was passed.
    read_only: bool,
}

impl Walk<'_> {
    /// The innermost focused, editable text under `top`. GTK 4's entry
    /// reports itself focused and editable around the text that holds the
    /// caret.
    fn focused_field(&mut self, top: Obj) -> Result<Option<Obj>, Refusal> {
        let bus = self.bus;
        let mut stack = vec![top];
        let mut found = None;
        while let Some(node) = stack.pop() {
            self.nodes += 1;
            if self.nodes > MAX_NODES || self.started.elapsed() > FIND_DEADLINE {
                return found.map(Some).ok_or(Refusal::NoField);
            }
            let states = bus.states(&node);
            if states & (1 << STATE_FOCUSED) != 0
                && bus
                    .interfaces(&node)
                    .iter()
                    .any(|name| name == "org.a11y.atspi.Text")
            {
                match bus.role(&node) {
                    Some(ROLE_TERMINAL) => return Err(Refusal::Terminal),
                    Some(ROLE_PASSWORD_TEXT) => return Err(Refusal::Password),
                    _ if states & (1 << STATE_EDITABLE) != 0 => {
                        // Only its own children can hold a deeper one.
                        stack = bus.children(&node).into_iter().rev().collect();
                        found = Some(node);
                        continue;
                    }
                    Some(ROLE_TEXT | ROLE_ENTRY) => self.read_only = true,
                    _ => {}
                }
            }
            // A focused field shows; a container that doesn't show holds none.
            // WebKitGTK's fillers around its page, the socket in the window
            // and the plug in the web process, never say they show.
            if states & (1 << STATE_SHOWING) == 0
                && states & (1 << STATE_FOCUSED) == 0
                && bus.role(&node) != Some(ROLE_FILLER)
            {
                continue;
            }
            stack.extend(bus.children(&node).into_iter().rev());
        }
        Ok(found)
    }
}

/// Whether the field's top-level window, the child of its application, is
/// the active one. A field can report itself focused after focus has moved
/// to a window the interface doesn't expose: the first research ladder
/// damaged other windows there until it checked this.
fn window_active(bus: &Bus, field: &Obj) -> bool {
    let mut node = field.clone();
    for _ in 0..60 {
        let Some(parent) = bus.parent(&node) else {
            return false;
        };
        if matches!(
            bus.role(&parent),
            Some(ROLE_APPLICATION | ROLE_DESKTOP_FRAME)
        ) {
            return bus.states(&node) & (1 << STATE_ACTIVE) != 0;
        }
        node = parent;
    }
    false
}

/// Where VOCO's pasted text sits in the field, in the one unit whose offsets
/// read it back: the caret's char index and the unit.
struct Located {
    caret: usize,
    unit: Unit,
}

fn locate(
    bus: &Bus,
    obj: &Obj,
    chars: &[char],
    caret: i32,
    pasted: &[char],
    span: (usize, usize),
) -> Result<Located, Refusal> {
    let pasted_text: String = pasted.iter().collect();
    let mut answers: Vec<(Vec<i32>, Unit, usize)> = Vec::new();
    let mut ends_with_pasted = false;
    for unit in UNITS {
        let Some(c) = from_unit(chars, caret, unit) else {
            continue;
        };
        if c < pasted.len()
            || fold(&chars[c - pasted.len()..c].iter().collect::<String>()) != fold(&pasted_text)
        {
            continue;
        }
        ends_with_pasted = true;
        let base = c - pasted.len();
        let offsets: Vec<i32> = [base, base + span.0, base + span.1, c]
            .iter()
            .map(|i| to_unit(chars, *i, unit))
            .collect();
        let span_text: String = pasted[span.0..span.1].iter().collect();
        let reads_back = bus
            .text(obj, offsets[0], offsets[3])
            .is_some_and(|read| fold(&read) == fold(&pasted_text))
            && bus
                .text(obj, offsets[1], offsets[2])
                .is_some_and(|read| fold(&read) == fold(&span_text));
        if reads_back && !answers.iter().any(|(found, _, _)| *found == offsets) {
            answers.push((offsets, unit, c));
        }
    }
    if !ends_with_pasted {
        return Err(Refusal::Moved);
    }
    match answers.as_slice() {
        [(_, unit, c)] => Ok(Located {
            caret: *c,
            unit: *unit,
        }),
        _ => Err(Refusal::OffsetsUnsure),
    }
}

/// The field's text as it reads now, against the texts it may hold.
fn reads_as(now: &Read, text: &[char]) -> bool {
    fold(&now.text) == fold(&text.iter().collect::<String>())
}

/// Whether the field's whole text is `expected`, nothing is selected and the
/// caret stands at `caret` (a char index of `expected`).
fn stands(bus: &Bus, obj: &Obj, expected: &[char], caret: usize, unit: Unit) -> bool {
    read(bus, obj)
        .is_some_and(|now| reads_as(&now, expected) && now.caret == to_unit(expected, caret, unit))
        && unselected(bus, obj)
}

fn unselected(bus: &Bus, obj: &Obj) -> bool {
    bus.selections(obj)
        .is_some_and(|ranges| ranges.iter().all(|(a, b)| a == b))
}

/// Polls the field until `done`, for `limit` where it answers.
fn wait_for(bus: &Bus, obj: &Obj, limit: Duration, done: impl Fn(&Read) -> bool) -> bool {
    let started = Instant::now();
    let mut limit = started + limit;
    loop {
        match read(bus, obj) {
            Some(now) if done(&now) => return true,
            Some(_) if Instant::now() >= limit => return false,
            None if started.elapsed() >= WAKE_DEADLINE => return false,
            Some(_) => {}
            // Asleep: what it was asked to do comes after it wakes.
            None => limit = limit.max(Instant::now() + REMOVE_DEADLINE),
        }
        std::thread::sleep(Duration::from_millis(10));
    }
}

/// Waits until the text reads as `expected`, then leaves nothing selected
/// and the caret at the end of the change, as the next paste needs them, and
/// checks that it stays so.
fn settle(bus: &Bus, obj: &Obj, expected: &[char], caret: usize, unit: Unit) -> bool {
    if !wait_for(bus, obj, SETTLE_DEADLINE, |now| reads_as(now, expected)) {
        return false;
    }
    bus.remove_selections(obj);
    let want = to_unit(expected, caret, unit);
    if bus.caret(obj) != Some(want) {
        bus.set_caret(obj, want);
    }
    let deadline = Instant::now() + SETTLE_DEADLINE;
    loop {
        if stands(bus, obj, expected, caret, unit) {
            std::thread::sleep(STEADY);
            if stands(bus, obj, expected, caret, unit) {
                return true;
            }
        }
        if Instant::now() >= deadline {
            return false;
        }
        std::thread::sleep(Duration::from_millis(50));
    }
}

/// Why keys wouldn't reach `field` now: it isn't focused, its window isn't
/// the active one, or it doesn't say.
fn keyboard_elsewhere(bus: &Bus, field: &Obj) -> Option<Refusal> {
    match bus.states_told(field) {
        None => Some(Refusal::Unreadable),
        Some(states) if states & (1 << STATE_FOCUSED) == 0 => Some(Refusal::NotActiveWindow),
        Some(_) => (!window_active(bus, field)).then_some(Refusal::NotActiveWindow),
    }
}

/// The length InsertText takes beside its text: bytes, as libatspi documents
/// and ATK and GTK take it, but UTF-16 code units for Qt, which resizes the
/// text to it and pads a longer one with NUL.
fn insert_length(toolkit: &str, text: &str) -> i32 {
    if toolkit.eq_ignore_ascii_case("qt") {
        text.encode_utf16().count() as i32
    } else {
        text.len() as i32
    }
}

/// Makes `edit` to `pasted`, the text VOCO pasted last, in the focused field.
/// `paste` pastes text through VOCO's desktop paste, running its argument
/// between the copy and the keys, which go out only when that says yes.
pub fn change(
    pasted: &str,
    edit: &crate::correction::Edit,
    paste: impl FnOnce(&str, &mut dyn FnMut() -> bool) -> Result<(), PasteFailure>,
) -> FieldOutcome {
    match Bus::connect() {
        Some(bus) => change_on(&bus, pasted, edit, paste),
        None => FieldOutcome::Refused {
            reason: Refusal::Unreadable,
        },
    }
}

/// The field as VOCO found it, and the change asked for: char indices of
/// `chars`, offsets in `unit`.
struct Plan<'a> {
    chars: Vec<char>,
    /// The caret, after the pasted text.
    caret: usize,
    unit: Unit,
    /// The words to replace, `from == to` for words only added.
    from: usize,
    to: usize,
    replacement: &'a str,
    /// EditableText already removed the old words and added nothing.
    removed: bool,
    toolkit: &'a str,
}

impl Plan<'_> {
    fn at(&self, index: usize) -> i32 {
        to_unit(&self.chars, index, self.unit)
    }

    /// The whole text and the caret once `from..to` holds `text`.
    fn with(&self, text: &str) -> (Vec<char>, usize) {
        let new: Vec<char> = text.chars().collect();
        let caret = self.caret - (self.to - self.from) + new.len();
        let chars = self.chars[..self.from]
            .iter()
            .chain(&new)
            .chain(&self.chars[self.to..])
            .copied()
            .collect();
        (chars, caret)
    }

    fn fixed(&self) -> (Vec<char>, usize) {
        self.with(self.replacement)
    }

    /// Where the pasted text ends now, if `now` holds the new words in their
    /// place with something typed beside them, and all the text around them.
    fn typed_into(&self, now: &Read) -> Option<i32> {
        let fold = |c: &char| if *c == '\u{a0}' { ' ' } else { *c };
        let text: Vec<char> = now.text.chars().collect();
        let (head, tail) = (&self.chars[..self.from], &self.chars[self.to..]);
        let end = text.len().checked_sub(tail.len())?;
        let place = text.get(head.len()..end)?;
        let same = |a: &[char], b: &[char]| a.iter().map(fold).eq(b.iter().map(fold));
        let new: Vec<char> = self.replacement.chars().collect();
        (place.len() > new.len()
            && same(&text[..head.len()], head)
            && same(&text[end..], tail)
            && place.windows(new.len()).any(|run| same(run, &new)))
        .then(|| to_unit(&text, end + (self.caret - self.to), self.unit))
    }
}

fn uncertain(detail: &str) -> FieldOutcome {
    FieldOutcome::Uncertain {
        detail: detail.into(),
    }
}

fn change_on(
    bus: &Bus,
    pasted: &str,
    edit: &crate::correction::Edit,
    paste: impl FnOnce(&str, &mut dyn FnMut() -> bool) -> Result<(), PasteFailure>,
) -> FieldOutcome {
    let refused = |reason| FieldOutcome::Refused { reason };
    let field = match find_field(bus) {
        Ok(field) => field,
        Err(reason) => return refused(reason),
    };
    if !window_active(bus, &field) {
        return refused(Refusal::NotActiveWindow);
    }
    match bus.selections(&field) {
        None => return refused(Refusal::Unreadable),
        Some(ranges) if ranges.iter().any(|(a, b)| a != b) => return refused(Refusal::Selection),
        Some(_) => {}
    }
    let toolkit = bus.toolkit(&field);
    let editable_text = bus
        .interfaces(&field)
        .iter()
        .any(|name| name == "org.a11y.atspi.EditableText");
    let Some(now) = read(bus, &field) else {
        return refused(Refusal::Unreadable);
    };
    let chars: Vec<char> = now.text.chars().collect();
    let pasted_chars: Vec<char> = pasted.chars().collect();
    // The edit's byte offsets in the pasted text, as char indices.
    let start = pasted[..edit.start].chars().count();
    let end = pasted[..edit.end].chars().count();
    let located = match locate(bus, &field, &chars, now.caret, &pasted_chars, (start, end)) {
        Ok(located) => located,
        Err(reason) => return refused(reason),
    };
    let base = located.caret - pasted_chars.len();
    let mut plan = Plan {
        chars,
        caret: located.caret,
        unit: located.unit,
        from: base + start,
        to: base + end,
        replacement: &edit.replacement,
        removed: false,
        toolkit: &toolkit,
    };
    let mut removed = None;
    // Nothing comes between `locate`, which read the words at their offsets,
    // and the removal there.
    if editable_text {
        match edit_text(bus, &field, &plan) {
            Edited::Done(outcome) => return outcome,
            // The interface is there but does nothing: paste instead.
            Edited::Untouched => {}
            // The old words went and the new ones didn't come: paste them
            // where the old ones stood.
            Edited::Removed => {
                let words: String = plan.chars[plan.from..plan.to].iter().collect();
                let (chars, caret) = plan.with("");
                plan = Plan {
                    chars,
                    caret,
                    to: plan.from,
                    removed: true,
                    ..plan
                };
                removed = Some(words);
            }
        }
    }
    // Nothing can be pasted over words that only go: the word before them is
    // pasted over itself and them.
    let widened: String;
    if plan.replacement.is_empty() {
        let kept = plan.chars[base..plan.from]
            .iter()
            .rposition(|c| c.is_whitespace())
            .map_or(base, |at| base + at + 1);
        if kept == plan.from {
            return refused(Refusal::CantRemove);
        }
        widened = plan.chars[kept..plan.from].iter().collect();
        plan.from = kept;
        plan.replacement = &widened;
    }
    let outcome = select_and_paste(bus, &field, &plan, paste);
    match (outcome, removed) {
        // Nothing took their place, so the old words go back.
        (FieldOutcome::Refused { reason }, Some(words)) => {
            insert(bus, &field, &plan, &words);
            let (chars, caret) = plan.with(&words);
            if settle(bus, &field, &chars, caret, plan.unit) {
                refused(reason)
            } else {
                uncertain("the old words couldn't be put back")
            }
        }
        (outcome, _) => outcome,
    }
}

fn insert(bus: &Bus, field: &Obj, plan: &Plan, text: &str) -> bool {
    bus.edit(
        field,
        "InsertText",
        (plan.at(plan.from), text, insert_length(plan.toolkit, text)).to_variant(),
    )
}

/// How far EditableText got.
enum Edited {
    Done(FieldOutcome),
    /// It changed nothing.
    Untouched,
    /// It removed the old words and added nothing.
    Removed,
}

/// The change through EditableText. It counts in the unit its Text interface
/// reads back in: code points in GTK, UTF-16 in Qt and LibreOffice, an emoji
/// before the change included (research/voice-correction-checked-2026-11).
/// What each step answers is never trusted, nor sent again: the text says
/// what it did, and words go in only once the old ones read back as gone, so
/// a removal that did nothing never leaves both.
fn edit_text(bus: &Bus, field: &Obj, plan: &Plan) -> Edited {
    let (without, _) = plan.with("");
    if plan.to > plan.from {
        let range = (plan.at(plan.from), plan.at(plan.to));
        bus.edit(field, "DeleteText", range.to_variant());
        // Typing goes in at the caret, after the pasted text: the text before
        // it still says whether the removal is done.
        let upto = plan.caret - (plan.to - plan.from);
        let head = fold(&without[..upto].iter().collect::<String>());
        let removed = wait_for(bus, field, REMOVE_DEADLINE, |now| {
            fold(&now.text).starts_with(&head) && !reads_as(now, &plan.chars)
        });
        if !removed {
            return if read(bus, field).is_some_and(|now| reads_as(&now, &plan.chars)) {
                Edited::Untouched
            } else {
                Edited::Done(uncertain("the field didn't read back without the words"))
            };
        }
    }
    if !plan.replacement.is_empty() {
        insert(bus, field, plan, plan.replacement);
    }
    let (fixed, caret) = plan.fixed();
    if settle(bus, field, &fixed, caret, plan.unit) {
        return Edited::Done(FieldOutcome::Changed {
            method: Method::EditableText,
        });
    }
    match read(bus, field) {
        Some(now) if reads_as(&now, &without) && !plan.replacement.is_empty() => {
            if plan.to > plan.from {
                Edited::Removed
            } else {
                Edited::Untouched
            }
        }
        _ => Edited::Done(uncertain("the field didn't read back as fixed")),
    }
}

/// How far the paste's check of the field got.
#[derive(Clone, Copy, PartialEq, Eq)]
enum Placing {
    NotAsked,
    Refused(Refusal),
    /// It selected the words or moved the caret, then refused.
    Failed(Refusal),
    Ready,
}

/// A paste leaves the caret after the new words, in the middle of the text,
/// where the keys of someone typing on would go. Moves it after the pasted
/// text, and again while keys that were on their way still land beside the new
/// words. True when any did.
fn keep_typing_apart(bus: &Bus, field: &Obj, plan: &Plan) -> bool {
    let (fixed, caret) = plan.fixed();
    let want = to_unit(&fixed, caret, plan.unit);
    let mut typed = false;
    let until = Instant::now() + STEADY;
    while Instant::now() < until {
        let Some(now) = read(bus, field) else { break };
        let at = plan.typed_into(&now);
        typed |= at.is_some();
        let at = at.or_else(|| reads_as(&now, &fixed).then_some(want));
        if at.is_some_and(|at| at != now.caret) {
            bus.set_caret(field, at.unwrap_or(want));
        }
        std::thread::sleep(Duration::from_millis(5));
    }
    typed
}

/// The change by selecting the words and one paste over them.
fn select_and_paste(
    bus: &Bus,
    field: &Obj,
    plan: &Plan,
    paste: impl FnOnce(&str, &mut dyn FnMut() -> bool) -> Result<(), PasteFailure>,
) -> FieldOutcome {
    let refused = |reason| FieldOutcome::Refused { reason };
    let (from, to) = (plan.at(plan.from), plan.at(plan.to));
    let mut placing = Placing::NotAsked;
    // The copy and the wait for the shortcut's modifiers can take seconds, in
    // which the person may type or turn to another window: the field is
    // looked at again here, just before the keys.
    let mut place = || {
        let refusal = keyboard_elsewhere(bus, field).or_else(|| match read(bus, field) {
            Some(now) if !reads_as(&now, &plan.chars) => Some(Refusal::Moved),
            // Where a removal leaves the caret is the app's affair.
            Some(now) if !plan.removed && now.caret != plan.at(plan.caret) => Some(Refusal::Moved),
            Some(_) if !unselected(bus, field) => Some(Refusal::Selection),
            Some(_) => None,
            None => Some(Refusal::Unreadable),
        });
        placing = refusal.map_or(Placing::Ready, Placing::Refused);
        if placing != Placing::Ready {
            return false;
        }
        let placed = if from == to {
            bus.set_caret(field, from) && bus.caret(field) == Some(from) && unselected(bus, field)
        } else {
            // Three reads must agree: the selection's offsets, the text between
            // them and the caret at one of its ends. Chromium reads a selection
            // back one lower for each character outside the Basic Multilingual
            // Plane before it, which this refuses.
            bus.select(field, from, to)
                && bus
                    .selections(field)
                    .is_some_and(|ranges| ranges.first() == Some(&(from, to)))
                && bus.text(field, from, to).is_some_and(|text| {
                    fold(&text) == fold(&plan.chars[plan.from..plan.to].iter().collect::<String>())
                })
                && bus
                    .caret(field)
                    .is_some_and(|caret| caret == from || caret == to)
        };
        // Last of all: keys go to the window that has the keyboard, whatever
        // this field holds.
        let elsewhere = keyboard_elsewhere(bus, field);
        if let Some(reason) = elsewhere.or((!placed).then_some(Refusal::NotPlaced)) {
            placing = Placing::Failed(reason);
        }
        placing == Placing::Ready
    };
    let sent = paste(plan.replacement, &mut place);
    // Puts back the selection and the caret this left, where the next paste
    // or the person's next key would land.
    let put_back = || settle(bus, field, &plan.chars, plan.caret, plan.unit);
    let reason = match (sent, placing) {
        (Ok(()) | Err(PasteFailure::Unknown), Placing::Ready) => {
            let (fixed, caret) = plan.fixed();
            wait_for(bus, field, SETTLE_DEADLINE, |now| {
                reads_as(now, &fixed) || plan.typed_into(now).is_some()
            });
            if keep_typing_apart(bus, field, plan) {
                return uncertain("something was typed as the paste went in");
            }
            if settle(bus, field, &fixed, caret, plan.unit) {
                return FieldOutcome::Changed {
                    method: Method::SelectAndPaste,
                };
            }
            if read(bus, field).is_some_and(|now| reads_as(&now, &plan.chars)) {
                put_back();
            }
            return uncertain("the field didn't read back as fixed after the paste");
        }
        (_, Placing::NotAsked) => return refused(Refusal::PasteHeldBack),
        (_, Placing::Refused(reason)) => return refused(reason),
        (_, Placing::Failed(reason)) => reason,
        (Err(PasteFailure::NotSent), Placing::Ready) => Refusal::PasteHeldBack,
    };
    if put_back() {
        refused(reason)
    } else {
        uncertain("the selection couldn't be put back")
    }
}

#[cfg(test)]
#[path = "fix_field_tests.rs"]
mod adversarial;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn units_convert_both_ways() {
        let chars: Vec<char> = "a🙂é b".chars().collect();
        assert_eq!(to_unit(&chars, 2, Unit::CodePoints), 2);
        assert_eq!(to_unit(&chars, 2, Unit::Utf16), 3);
        assert_eq!(from_unit(&chars, 3, Unit::Utf16), Some(2));
        assert_eq!(from_unit(&chars, 2, Unit::Utf16), None);
        assert_eq!(from_unit(&chars, 5, Unit::CodePoints), Some(5));
        assert_eq!(from_unit(&chars, 6, Unit::Utf16), Some(5));
        assert_eq!(from_unit(&chars, 7, Unit::Utf16), None);
    }

    /// One fix in the focused field of a real desktop session, which
    /// `scripts/test-fix-text.py` sets up: the field ends with
    /// `VOCO_FIX_E2E_PASTED` and the person said `VOCO_FIX_E2E_HEARD`. A
    /// paste goes through the harness, in `VOCO_FIX_E2E_PASTE_DIR`: it copies
    /// the text, this checks the field as `desktop_paste_after` does between
    /// the copy and the keys, and the harness sends Shift+Insert. Prints the
    /// outcome as one JSON line for the harness to check.
    #[test]
    #[ignore = "needs a desktop session with a focused field (scripts/test-fix-text.py)"]
    fn fix_in_a_real_field() {
        use std::path::Path;
        use std::time::{Duration, Instant};
        fn wait(path: &Path) -> Option<String> {
            let deadline = Instant::now() + Duration::from_secs(5);
            while Instant::now() < deadline {
                if let Ok(text) = std::fs::read_to_string(path) {
                    return Some(text);
                }
                std::thread::sleep(Duration::from_millis(10));
            }
            None
        }
        fn put(dir: &Path, name: &str, text: &str) {
            let part = dir.join(format!("{name}.part"));
            std::fs::write(&part, text).unwrap();
            std::fs::rename(part, dir.join(name)).unwrap();
        }
        let pasted = std::env::var("VOCO_FIX_E2E_PASTED").expect("VOCO_FIX_E2E_PASTED");
        let heard = std::env::var("VOCO_FIX_E2E_HEARD").expect("VOCO_FIX_E2E_HEARD");
        let dir = std::env::var("VOCO_FIX_E2E_PASTE_DIR").expect("VOCO_FIX_E2E_PASTE_DIR");
        let dir = Path::new(&dir);
        let edit = crate::correction::fix(&pasted, &heard).expect("the rule fixes the case");
        let mut asked = false;
        let started = Instant::now();
        let outcome = change(&pasted, &edit, |text, between| {
            asked = true;
            put(dir, "copy", text);
            if wait(&dir.join("copied")).as_deref() != Some("ok") {
                return Err(PasteFailure::NotSent);
            }
            if !between() {
                put(dir, "keys", "no");
                return Err(PasteFailure::NotSent);
            }
            put(dir, "keys", "yes");
            match wait(&dir.join("sent")).as_deref() {
                Some("ok") => Ok(()),
                _ => Err(PasteFailure::Unknown),
            }
        });
        println!(
            "VOCO_FIX_E2E {}",
            serde_json::json!({
                "outcome": outcome,
                "pasteAsked": asked,
                "ms": started.elapsed().as_millis() as u64,
            })
        );
    }

    #[test]
    fn qt_takes_utf16_lengths_and_the_rest_bytes() {
        assert_eq!(insert_length("Qt", "café🙂"), 6);
        assert_eq!(insert_length("GTK", "café🙂"), 9);
    }
}
