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
//!   selecting the words through the interface and pasting over them, as in
//!   every Qt field (`edits_through_interface`).
//! - Report a change only when the whole text reads back as asked, the caret
//!   stands at the end of the changed text and nothing is selected.
//!
//! Terminals are refused: their only rung is Backspace and paste, and VOCO's
//! keyboards send no key but Shift and Insert. Password fields are refused.
//! The interface's calls block, so this runs off the main thread.

use std::time::{Duration, Instant};

use glib::variant::{ObjectPath, ToVariant};
use glib::{Variant, VariantTy};
use webkit2gtk::gio;

const CALL_TIMEOUT_MS: i32 = 600;
/// How long finding the focused field may take, LibreOffice's large trees
/// included (the research measured 377 ms there by walking).
const FIND_DEADLINE: Duration = Duration::from_millis(2500);
/// How long the field may take to show a change.
const SETTLE_DEADLINE: Duration = Duration::from_secs(3);
const MAX_NODES: usize = 20_000;
/// The most children a list or table may have and still be walked into.
const MAX_MANAGED_CHILDREN: i32 = 1_000;

const STATE_ACTIVE: u32 = 1;
const STATE_EDITABLE: u32 = 7;
const STATE_FOCUSED: u32 = 12;
const STATE_SHOWING: u32 = 25;
const STATE_MANAGES_DESCENDANTS: u32 = 31;
const ROLE_PASSWORD_TEXT: u32 = 40;
const ROLE_TERMINAL: u32 = 60;
const ROLE_APPLICATION: u32 = 75;
const ROLE_DESKTOP_FRAME: u32 = 14;
const ROLE_FILLER: u32 = 20;
const ROLE_DIALOG: u32 = 16;
const ROLE_FRAME: u32 = 23;
const ROLE_WINDOW: u32 = 69;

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
    /// There is no word beside a removal to paste over.
    CantRemove,
    /// The paste that would have made the change sent no keys.
    PasteHeldBack,
}

impl Refusal {
    /// What the person reads, after "VOCO didn't change anything: ".
    pub fn message(self) -> &'static str {
        match self {
            Self::Unreadable => "it couldn't read the field you're typing in",
            Self::NoField => "it couldn't find the field you're typing in",
            Self::Terminal => "it can't fix text in a terminal yet",
            Self::Password => "it never changes a password field",
            Self::NotActiveWindow => "the window you dictated into isn't the active one",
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

struct Bus(gio::DBusConnection);

fn path(value: &str) -> Option<ObjectPath> {
    ObjectPath::try_from(value).ok()
}

impl Bus {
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
        .map(Self)
    }

    fn call(
        &self,
        obj: &Obj,
        interface: &str,
        method: &str,
        args: Option<Variant>,
    ) -> Option<Variant> {
        self.0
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
        self.accessible(obj, "GetChildren")
            .and_then(|reply| reply.child_value(0).get::<Vec<(String, ObjectPath)>>())
            .unwrap_or_default()
            .into_iter()
            .filter(|(name, path)| !name.is_empty() && path.as_str() != "/org/a11y/atspi/null")
            .collect()
    }

    /// The children of an object in these states to look for a field in. A
    /// Calc sheet has two billion cells for children, and LibreOffice answers
    /// nothing, the keyboard included, while it lists them: it was still
    /// frozen after 20 s. The text being edited in a cell is no child of the
    /// sheet.
    fn walkable_children(&self, obj: &Obj, states: u64) -> Vec<Obj> {
        if states & (1 << STATE_MANAGES_DESCENDANTS) != 0
            && !self
                .property(obj, "org.a11y.atspi.Accessible", "ChildCount")
                .and_then(|count| count.get::<i32>())
                .is_some_and(|count| (0..=MAX_MANAGED_CHILDREN).contains(&count))
        {
            return Vec::new();
        }
        self.children(obj)
    }

    fn states(&self, obj: &Obj) -> u64 {
        self.accessible(obj, "GetState")
            .and_then(|reply| reply.child_value(0).get::<Vec<u32>>())
            .map(|words| {
                words
                    .iter()
                    .take(2)
                    .enumerate()
                    .fold(0, |all, (i, word)| all | (u64::from(*word) << (32 * i)))
            })
            .unwrap_or(0)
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

    fn toolkit(&self, obj: &Obj) -> Option<String> {
        let app = self
            .accessible(obj, "GetApplication")
            .and_then(|reply| reply.child_value(0).get::<(String, ObjectPath)>());
        app.and_then(|app| self.property(&app, "org.a11y.atspi.Application", "ToolkitName"))
            .and_then(|name| name.get::<String>())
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

/// The focused, editable object with a Text interface in an active window.
fn find_field(bus: &Bus) -> Result<Obj, Refusal> {
    let started = Instant::now();
    let root = (
        "org.a11y.atspi.Registry".to_string(),
        path("/org/a11y/atspi/accessible/root").ok_or(Refusal::Unreadable)?,
    );
    let apps = bus.children(&root);
    if apps.is_empty() {
        return Err(Refusal::Unreadable);
    }
    let mut walk = Walk {
        bus,
        started,
        nodes: 0,
    };
    for app in &apps {
        for top in bus.children(app) {
            if bus.states(&top) & (1 << STATE_ACTIVE) != 0 {
                if let Some(field) = walk.focused_field(top)? {
                    return Ok(field);
                }
            }
        }
    }
    Err(Refusal::NoField)
}

struct Walk<'a> {
    bus: &'a Bus,
    started: Instant,
    nodes: usize,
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
                        stack = bus
                            .walkable_children(&node, states)
                            .into_iter()
                            .rev()
                            .collect();
                        found = Some(node);
                        continue;
                    }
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
            stack.extend(bus.walkable_children(&node, states).into_iter().rev());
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
            // LibreOffice's window now and then names no application as its
            // parent (3 of 16 Calc windows).
            return matches!(
                bus.role(&node),
                Some(ROLE_FRAME | ROLE_WINDOW | ROLE_DIALOG)
            ) && bus.states(&node) & (1 << STATE_ACTIVE) != 0;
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

/// Polls until the field's whole text is `expected`, nothing is selected and
/// the caret stands at `caret` (a char index of `expected`).
fn verified(bus: &Bus, obj: &Obj, expected: &[char], caret: usize, unit: Unit) -> bool {
    let want_text = fold(&expected.iter().collect::<String>());
    let want_caret = to_unit(expected, caret, unit);
    let deadline = Instant::now() + SETTLE_DEADLINE;
    loop {
        let ok = read(bus, obj)
            .is_some_and(|now| fold(&now.text) == want_text && now.caret == want_caret)
            && bus
                .selections(obj)
                .is_some_and(|ranges| ranges.iter().all(|(a, b)| a == b));
        if ok || Instant::now() >= deadline {
            return ok;
        }
        std::thread::sleep(Duration::from_millis(50));
    }
}

/// Waits until the text reads as `expected`, then leaves nothing selected
/// and the caret at the end of the change, as the next paste needs them.
fn settle(bus: &Bus, obj: &Obj, expected: &[char], caret: usize, unit: Unit) -> bool {
    let want_text = fold(&expected.iter().collect::<String>());
    let deadline = Instant::now() + SETTLE_DEADLINE;
    while !read(bus, obj).is_some_and(|now| fold(&now.text) == want_text) {
        if Instant::now() >= deadline {
            return false;
        }
        std::thread::sleep(Duration::from_millis(50));
    }
    bus.remove_selections(obj);
    let want = to_unit(expected, caret, unit);
    if bus.caret(obj) != Some(want) {
        bus.set_caret(obj, want);
    }
    verified(bus, obj, expected, caret, unit)
}

/// Whether the words change through EditableText. Qt makes that change behind
/// the app's back: a line edit's text is set anew, twice, which clears its undo
/// history and never tells the app that the person edited it (`textEdited`),
/// and a text edit takes two undo steps with the words missing in between. A
/// paste is one edit and one undo step there. Qt also takes InsertText's length
/// in UTF-16 code units and pads a longer one with NUL, where the rest take
/// bytes, so a field that doesn't say its toolkit gets a paste too.
fn edits_through_interface(toolkit: Option<&str>) -> bool {
    toolkit.is_some_and(|name| !name.is_empty() && !name.eq_ignore_ascii_case("qt"))
}

/// Where a paste for the edit starts in the pasted text, a char index, and
/// what it pastes. A paste can't remove words, and one with a space at its
/// edge loses it in some fields and gets a no-break space in others. The rule
/// removes and inserts words right after another word: that word goes along.
fn paste_over(pasted: &[char], start: usize, replacement: &str) -> (usize, String) {
    if !replacement.is_empty() && replacement.trim() == replacement {
        return (start, replacement.to_string());
    }
    let word = pasted[..start]
        .iter()
        .rposition(|c| c.is_whitespace())
        .map_or(0, |space| space + 1);
    let before: String = pasted[word..start].iter().collect();
    (word, before + replacement)
}

/// Makes `edit` to `pasted`, the text VOCO pasted last, in the focused field.
/// `paste` pastes text through VOCO's desktop paste, running its argument
/// between the copy and the keys.
pub fn change(
    pasted: &str,
    edit: &crate::correction::Edit,
    paste: impl FnOnce(&str, &mut dyn FnMut() -> bool) -> Result<(), String>,
) -> FieldOutcome {
    let refused = |reason| FieldOutcome::Refused { reason };
    let Some(bus) = Bus::connect() else {
        return refused(Refusal::Unreadable);
    };
    let field = match find_field(&bus) {
        Ok(field) => field,
        Err(reason) => return refused(reason),
    };
    if !window_active(&bus, &field) {
        return refused(Refusal::NotActiveWindow);
    }
    match bus.selections(&field) {
        None => return refused(Refusal::Unreadable),
        Some(ranges) if ranges.iter().any(|(a, b)| a != b) => return refused(Refusal::Selection),
        Some(_) => {}
    }
    let Some(now) = read(&bus, &field) else {
        return refused(Refusal::Unreadable);
    };
    let chars: Vec<char> = now.text.chars().collect();
    let pasted_chars: Vec<char> = pasted.chars().collect();
    // The edit's byte offsets in the pasted text, as char indices.
    let start = pasted[..edit.start].chars().count();
    let end = pasted[..edit.end].chars().count();
    let located = match locate(&bus, &field, &chars, now.caret, &pasted_chars, (start, end)) {
        Ok(located) => located,
        Err(reason) => return refused(reason),
    };
    let (c, unit) = (located.caret, located.unit);
    let base = c - pasted_chars.len();
    let replacement: Vec<char> = edit.replacement.chars().collect();
    let expected: Vec<char> = chars[..base + start]
        .iter()
        .chain(&replacement)
        .chain(&chars[base + end..])
        .copied()
        .collect();
    let new_caret = c - (end - start) + replacement.len();
    let at = |index: usize| to_unit(&chars, index, unit);

    if bus
        .interfaces(&field)
        .iter()
        .any(|name| name == "org.a11y.atspi.EditableText")
        && edits_through_interface(bus.toolkit(&field).as_deref())
    {
        // EditableText counts in the unit its Text interface reads back in:
        // code points in GTK, UTF-16 in LibreOffice, an emoji before the
        // change included (research/voice-correction-checked-2026-11).
        let mut acted = false;
        if end > start {
            acted |= bus.edit(
                &field,
                "DeleteText",
                (at(base + start), at(base + end)).to_variant(),
            );
        }
        if !replacement.is_empty() {
            let text = edit.replacement.as_str();
            // The length is in bytes, as libatspi documents and ATK and GTK take it.
            acted |= bus.edit(
                &field,
                "InsertText",
                (at(base + start), text, text.len() as i32).to_variant(),
            );
        }
        let after = read(&bus, &field);
        if !acted
            && after
                .as_ref()
                .is_some_and(|after| after.text == now.text && after.caret == now.caret)
        {
            // The interface is there but does nothing: fall through to paste.
        } else {
            return if settle(&bus, &field, &expected, new_caret, unit) {
                FieldOutcome::Changed {
                    method: Method::EditableText,
                }
            } else {
                FieldOutcome::Uncertain {
                    detail: "the field didn't read back as fixed".into(),
                }
            };
        }
    }

    let (paste_start, paste_text) = paste_over(&pasted_chars, start, &edit.replacement);
    if paste_text.is_empty() {
        return refused(Refusal::CantRemove);
    }
    let words = &chars[base + paste_start..base + end];
    let (from, to) = (at(base + paste_start), at(base + end));
    let mut placed = false;
    let mut place = || {
        placed = if from == to {
            bus.set_caret(&field, from)
                && bus.caret(&field) == Some(from)
                && bus
                    .selections(&field)
                    .is_some_and(|ranges| ranges.iter().all(|(a, b)| a == b))
        } else {
            // Three reads must agree: the selection's offsets, the text between
            // them and the caret at one of its ends. Chromium reads a selection
            // back one lower for each character outside the Basic Multilingual
            // Plane before it, which this refuses.
            let selected = || {
                bus.select(&field, from, to)
                    && bus
                        .selections(&field)
                        .is_some_and(|ranges| ranges == [(from, to)])
                    && bus
                        .text(&field, from, to)
                        .is_some_and(|text| fold(&text) == fold(&words.iter().collect::<String>()))
            };
            let caret_at_an_end = || {
                bus.caret(&field)
                    .is_some_and(|caret| caret == from || caret == to)
            };
            // KTextEditor, Kate's and KWrite's, selects and leaves the caret
            // where it was: put it at the words' end and select them again.
            selected()
                && (caret_at_an_end()
                    || (bus.set_caret(&field, to) && selected() && caret_at_an_end()))
        };
        placed
    };
    match paste(&paste_text, &mut place) {
        Ok(()) if settle(&bus, &field, &expected, new_caret, unit) => FieldOutcome::Changed {
            method: Method::SelectAndPaste,
        },
        Ok(()) => FieldOutcome::Uncertain {
            detail: "the field didn't read back as fixed after the paste".into(),
        },
        Err(_) if !placed => {
            // Nothing was sent. The attempt may have left a selection or moved
            // the caret, where the next paste would land: put both back.
            let back = settle(&bus, &field, &chars, c, unit);
            if back {
                refused(Refusal::NotPlaced)
            } else {
                FieldOutcome::Uncertain {
                    detail: "the selection couldn't be put back".into(),
                }
            }
        }
        Err(error) => {
            if settle(&bus, &field, &chars, c, unit) {
                refused(Refusal::PasteHeldBack)
            } else {
                FieldOutcome::Uncertain { detail: error }
            }
        }
    }
}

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
        let outcome = change(&pasted, &edit, |text, between| {
            asked = true;
            put(dir, "copy", text);
            if wait(&dir.join("copied")).as_deref() != Some("ok") {
                return Err("the harness couldn't copy".into());
            }
            if !between() {
                put(dir, "keys", "no");
                return Err("the field changed before the keys".into());
            }
            put(dir, "keys", "yes");
            match wait(&dir.join("sent")).as_deref() {
                Some("ok") => Ok(()),
                _ => Err("the harness couldn't send the keys".into()),
            }
        });
        println!(
            "VOCO_FIX_E2E {}",
            serde_json::json!({"outcome": outcome, "pasteAsked": asked})
        );
    }

    #[test]
    fn a_paste_takes_the_word_before_where_it_has_no_word_of_its_own() {
        let pasted: Vec<char> = "meet at the the café on Friday".chars().collect();
        let over = |start, replacement| paste_over(&pasted, start, replacement);
        assert_eq!(over(16, "pier"), (16, "pier".into()));
        // The words after "the" go, or more come after it.
        assert_eq!(over(11, ""), (8, "the".into()));
        assert_eq!(over(11, " north"), (8, "the north".into()));
        assert_eq!(over(4, ""), (0, "meet".into()));
        assert_eq!(over(0, ""), (0, String::new()));
    }

    #[test]
    fn qt_and_a_silent_toolkit_get_a_paste() {
        assert!(edits_through_interface(Some("gtk")));
        assert!(edits_through_interface(Some("GTK")));
        assert!(!edits_through_interface(Some("Qt")));
        assert!(!edits_through_interface(Some("")));
        assert!(!edits_through_interface(None));
    }
}
