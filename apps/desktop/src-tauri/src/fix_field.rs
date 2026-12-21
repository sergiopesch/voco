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
//! - Browsers show a page's text only to a client that asks for it, and Chromium
//!   says which window is active only once one listens. VOCO does both, for the
//!   active window alone, and changes no setting of the session or the app.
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
/// How long a browser may take to build its page's tree once asked (at most
/// 123 ms in the runs of `scripts/test-fix-text.py`; large pages take longer).
const WAKE_DEADLINE: Duration = Duration::from_millis(2500);
/// How long an app may take to say which window is active, once a client
/// listens (at most 11 ms measured).
const ACTIVE_DEADLINE: Duration = Duration::from_millis(400);
/// How long a selection may take to read back: browsers make it in the page's
/// own process.
const PLACE_DEADLINE: Duration = Duration::from_millis(1500);
/// The narrowest and lowest page field VOCO takes for one a person types in.
/// Editors that draw their text themselves put a hidden one at their caret, 0
/// to 10 wide where measured (Ace, Monaco, xterm.js), whose text is a copy: a
/// paste there goes to the editor's own caret, or into a terminal.
const MIN_PAGE_FIELD: (i32, i32) = (64, 8);
const POLL: Duration = Duration::from_millis(15);
/// How long the field may take to show a change.
const SETTLE_DEADLINE: Duration = Duration::from_secs(3);
const MAX_NODES: usize = 20_000;
/// The most children asked of a Chromium object at once. Its answer takes
/// time with the square of their number, on the thread that draws its windows:
/// 0.1 s for 2,000 and 8 s for 20,000, whether or not the caller still waits.
const MAX_CHILDREN: i32 = 1000;

const STATE_ACTIVE: u32 = 1;
const STATE_EDITABLE: u32 = 7;
const STATE_FOCUSED: u32 = 12;
const STATE_SHOWING: u32 = 25;
const ROLE_PASSWORD_TEXT: u32 = 40;
const ROLE_TERMINAL: u32 = 60;
const ROLE_APPLICATION: u32 = 75;
const ROLE_DESKTOP_FRAME: u32 = 14;
const ROLE_FILLER: u32 = 20;
const ROLE_DOCUMENT_WEB: u32 = 95;

/// The toolkit names Chromium (Electron included) and Firefox give.
const CHROMIUM: &str = "Chromium";
const GECKO: &str = "Gecko";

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
    /// The field is a page editor's hidden one, not the text a person sees.
    HiddenField,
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
            Self::HiddenField => "this editor doesn't share its text",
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

    /// Asks to hear of window activation, as any reader does, for as long as
    /// this connection lasts. Chromium says which of its windows is active
    /// only once a client listens. It changes no setting of the session, and
    /// no events are delivered here: the states are read instead.
    fn listen(&self) {
        let registry = path("/org/a11y/atspi/registry")
            .map(|path| ("org.a11y.atspi.Registry".to_string(), path));
        if let Some(registry) = registry {
            self.call(
                &registry,
                "org.a11y.atspi.Registry",
                "RegisterEvent",
                Some(("window:activate", Vec::<String>::new(), "").to_variant()),
            );
        }
    }

    /// Asks a Chromium window for its attributes. Chromium keeps its pages'
    /// text to itself until a client asks for something only a reader wants,
    /// and builds their tree then (`AtkGetAttributes` in its
    /// `ax_platform_node_auralinux.cc`).
    fn wake(&self, window: &Obj) {
        self.accessible(window, "GetAttributes");
    }

    fn attribute(&self, obj: &Obj, name: &str) -> Option<String> {
        self.accessible(obj, "GetAttributes")?
            .get::<(std::collections::HashMap<String, String>,)>()?
            .0
            .remove(name)
    }

    fn is_page_root(&self, obj: &Obj) -> bool {
        self.attribute(obj, "tag").as_deref() == Some("#document")
    }

    fn size(&self, obj: &Obj) -> Option<(i32, i32)> {
        self.call(obj, "org.a11y.atspi.Component", "GetSize", None)?
            .get::<(i32, i32)>()
    }

    fn has(&self, obj: &Obj, state: u32) -> bool {
        self.states(obj) & (1 << state) != 0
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

    /// The children of an object of `toolkit`, none where asking is too dear.
    fn some_children(&self, obj: &Obj, toolkit: &str) -> Vec<Obj> {
        let count = || {
            self.property(obj, "org.a11y.atspi.Accessible", "ChildCount")
                .and_then(|count| count.get::<i32>())
        };
        if toolkit == CHROMIUM && count().is_none_or(|count| count > MAX_CHILDREN) {
            return Vec::new();
        }
        self.children(obj)
    }

    /// The object embedded in `obj`'s text where its caret stands, as a page
    /// shows its fields and a rich editor its paragraphs: found by its place,
    /// so in the same time on a page of any length.
    fn at_caret(&self, obj: &Obj) -> Option<Obj> {
        let caret = self.caret(obj).filter(|caret| *caret >= 0)?;
        let (index,) = self
            .call(
                obj,
                "org.a11y.atspi.Hypertext",
                "GetLinkIndex",
                Some((caret,).to_variant()),
            )?
            .get::<(i32,)>()?;
        if index < 0 {
            return None;
        }
        let link = self
            .call(
                obj,
                "org.a11y.atspi.Hypertext",
                "GetLink",
                Some((index,).to_variant()),
            )?
            .child_value(0)
            .get::<(String, ObjectPath)>()?;
        self.call(
            &link,
            "org.a11y.atspi.Hyperlink",
            "GetObject",
            Some((0i32,).to_variant()),
        )?
        .child_value(0)
        .get::<(String, ObjectPath)>()
        .filter(|(name, path)| !name.is_empty() && path.as_str() != "/org/a11y/atspi/null")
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

    fn select(&self, obj: &Obj, start: i32, end: i32, toolkit: &str) -> bool {
        let existing = self
            .text_call(obj, "GetNSelections", None)
            .and_then(|reply| reply.get::<(i32,)>())
            .map_or(0, |(count,)| count);
        let set = |method: &str, args: Variant| {
            self.text_call(obj, method, Some(args))
                .and_then(|reply| reply.get::<(bool,)>())
                .is_some_and(|(done,)| done)
        };
        // Firefox keeps several ranges: one added stands beside the caret's own,
        // and a paste changes both. Slate lost the text between them that way.
        if existing > 0 || toolkit == GECKO {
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

/// A focused, editable field, and what its window and toolkit are.
struct Field {
    /// The object whose text holds the caret.
    obj: Obj,
    /// The object that has the focus: `obj` or an ancestor of it.
    focused: Obj,
    window: Obj,
    toolkit: String,
}

/// The focused, editable object with a Text interface in an active window.
fn find_field(bus: &Bus) -> Result<Field, Refusal> {
    let root = (
        "org.a11y.atspi.Registry".to_string(),
        path("/org/a11y/atspi/accessible/root").ok_or(Refusal::Unreadable)?,
    );
    bus.listen();
    let started = Instant::now();
    let mut deadline = started + ACTIVE_DEADLINE;
    let mut woken: Vec<Obj> = Vec::new();
    loop {
        let apps = bus.children(&root);
        if apps.is_empty() {
            return Err(Refusal::Unreadable);
        }
        let mut active = false;
        for app in &apps {
            for window in bus.children(app) {
                if !bus.has(&window, STATE_ACTIVE) {
                    continue;
                }
                let toolkit = bus.toolkit(&window);
                active |= toolkit != CHROMIUM;
                let mut walk = Walk {
                    bus,
                    toolkit: &toolkit,
                    started: Instant::now(),
                    nodes: 0,
                };
                if let Some(focused) = walk.focused_field(window.clone())? {
                    return Ok(Field {
                        obj: focused.clone(),
                        focused,
                        window,
                        toolkit,
                    });
                }
                if toolkit == CHROMIUM && !woken.contains(&window) {
                    bus.wake(&window);
                    woken.push(window);
                    deadline = Instant::now() + WAKE_DEADLINE;
                }
            }
        }
        // An active window that has shown its whole tree holds no field.
        if (active && woken.is_empty()) || Instant::now() >= deadline {
            return Err(Refusal::NoField);
        }
        std::thread::sleep(POLL);
    }
}

/// Asks the active window, when it is Chromium's, for its page before it is
/// needed: a fix starts with the person speaking, and a long page takes
/// seconds to answer. Reads no text and changes nothing. Blocks.
pub fn prepare() {
    if let Some(bus) = Bus::connect() {
        let _ = find_field(&bus);
    }
}

/// Whether something else in a Chromium window has the focus. A page's field
/// says it is focused as long as its page remembers it, also while the
/// address bar, the find bar or another view of the window takes the keys.
/// The root of a page with nothing focused in it also says it is focused
/// whenever its view exists, as Chrome's toolbar, a page of its own, does; one
/// that isn't editable takes no paste, so it doesn't count.
fn focus_elsewhere(bus: &Bus, field: &Field) -> bool {
    if field.toolkit != CHROMIUM {
        return false;
    }
    // The outermost page around the field holds one focus, the field's.
    let mut page = None;
    let mut node = field.focused.clone();
    for _ in 0..200 {
        if node == field.window {
            break;
        }
        if bus.role(&node) == Some(ROLE_DOCUMENT_WEB) {
            page = Some(node.clone());
        }
        let Some(parent) = bus.parent(&node) else {
            return true;
        };
        node = parent;
    }
    let started = Instant::now();
    let mut stack = vec![field.window.clone()];
    while let Some(node) = stack.pop() {
        if Some(&node) == page.as_ref() || node == field.focused {
            continue;
        }
        let states = bus.states(&node);
        if started.elapsed() > FIND_DEADLINE
            || (states & (1 << STATE_FOCUSED) != 0
                && (states & (1 << STATE_EDITABLE) != 0 || !bus.is_page_root(&node)))
        {
            return true;
        }
        if states & (1 << STATE_SHOWING) != 0 {
            stack.extend(bus.some_children(&node, &field.toolkit));
        }
    }
    false
}

/// Whether a page's field is the one a person sees and types in, or why not.
/// Asks for the field's size and never for a character's place, which would
/// put Electron apps in their screen reader mode.
fn typed_in(bus: &Bus, field: &Field) -> Result<(), Refusal> {
    if !matches!(field.toolkit.as_str(), CHROMIUM | GECKO) {
        return Ok(());
    }
    // xterm.js, the terminal of VS Code and of web consoles.
    if bus
        .attribute(&field.focused, "class")
        .is_some_and(|class| class.contains("xterm"))
    {
        return Err(Refusal::Terminal);
    }
    // Firefox answers a first question about size only once its page has.
    let mut size = None;
    soon(|| {
        size = bus.size(&field.focused).filter(|(width, _)| *width >= 0);
        size.is_some()
    });
    match size {
        Some((width, height)) if width >= MIN_PAGE_FIELD.0 && height >= MIN_PAGE_FIELD.1 => Ok(()),
        _ => Err(Refusal::HiddenField),
    }
}

/// The object under `focused` whose own text holds the caret right after
/// `pasted`. A rich editor's focused field shows each of its paragraphs only
/// as U+FFFC; the paragraph has the text and the caret. Goes down only to an
/// editable object at the caret that says it holds the caret too.
fn caret_object(bus: &Bus, focused: &Obj, pasted: &str) -> Obj {
    let pasted = fold(pasted);
    let mut node = focused.clone();
    for _ in 0..60 {
        let Some(now) = read(bus, &node) else {
            break;
        };
        let chars: Vec<char> = now.text.chars().collect();
        let here = UNITS.iter().any(|unit| {
            from_unit(&chars, now.caret, *unit)
                .is_some_and(|c| fold(&chars[..c].iter().collect::<String>()).ends_with(&pasted))
        });
        if here || !now.text.contains('\u{fffc}') {
            break;
        }
        match bus.at_caret(&node) {
            Some(child)
                if bus.caret(&child).is_some_and(|caret| caret >= 0)
                    && bus.has(&child, STATE_EDITABLE) =>
            {
                node = child
            }
            _ => break,
        }
    }
    node
}

struct Walk<'a> {
    bus: &'a Bus,
    toolkit: &'a str,
    started: Instant,
    nodes: usize,
}

impl Walk<'_> {
    /// The focused, editable object the caret of `page` leads to.
    fn field_at_caret(&self, page: &Obj) -> Option<Obj> {
        let wanted = (1 << STATE_FOCUSED) | (1 << STATE_EDITABLE);
        let mut node = self.bus.at_caret(page)?;
        for _ in 0..200 {
            if self.bus.states(&node) & wanted == wanted {
                return Some(node);
            }
            node = self.bus.at_caret(&node)?;
        }
        None
    }

    /// The innermost focused, editable text under `top`. GTK 4's entry
    /// reports itself focused and editable around the text that holds the
    /// caret.
    fn focused_field(&mut self, top: Obj) -> Result<Option<Obj>, Refusal> {
        let bus = self.bus;
        let web = matches!(self.toolkit, CHROMIUM | GECKO);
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
                    // A page has one focus, and a long text in it many parts.
                    _ if web && states & (1 << STATE_EDITABLE) != 0 => return Ok(Some(node)),
                    _ if states & (1 << STATE_EDITABLE) != 0 => {
                        // Only its own children can hold a deeper one.
                        stack = bus.some_children(&node, self.toolkit);
                        stack.reverse();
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
            // A page's caret leads to its focused field; a page can be too long
            // to walk. A field in a frame of the page is found by walking.
            if web && bus.role(&node) == Some(ROLE_DOCUMENT_WEB) {
                if let Some(field) = self.field_at_caret(&node) {
                    stack.push(field);
                    continue;
                }
            }
            stack.extend(bus.some_children(&node, self.toolkit).into_iter().rev());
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

/// Whether a selection that reads as `range`, with the caret at `caret`, can
/// only be the one asked for, `from..to` in `unit`.
///
/// Chromium converts a selection's offsets from UTF-16 to code points twice
/// (`GetSelectionWithText` in its `ax_platform_node_auralinux.cc`), so each
/// reads lower after a character outside the Basic Multilingual Plane, while
/// the caret is converted once and reads right. The second conversion gives
/// every offset it is defined for a different answer, so its answer for both
/// ends, with the caret at the end where Chromium puts it, names this
/// selection and no other. A Chromium that converts once reads the offsets
/// themselves, and with the caret at the end can't be taken for this one.
fn names_selection(
    toolkit: &str,
    chars: &[char],
    unit: Unit,
    (from, to): (i32, i32),
    range: (i32, i32),
    caret: i32,
) -> bool {
    if toolkit == CHROMIUM && unit == Unit::CodePoints {
        let twice = |offset| from_unit(chars, offset, Unit::Utf16).map(|index| index as i32);
        return caret == to
            && (range == (from, to) || (Some(range.0), Some(range.1)) == (twice(from), twice(to)));
    }
    range == (from, to) && (caret == from || caret == to)
}

/// Whether the field shows the selection `from..to`, in `unit`.
fn selected(bus: &Bus, field: &Field, chars: &[char], from: i32, to: i32, unit: Unit) -> bool {
    match (bus.selections(&field.obj).as_deref(), bus.caret(&field.obj)) {
        (Some([range]), Some(caret)) => {
            names_selection(&field.toolkit, chars, unit, (from, to), *range, caret)
        }
        _ => false,
    }
}

/// Polls until `check` holds, for at most PLACE_DEADLINE.
fn soon(mut check: impl FnMut() -> bool) -> bool {
    let deadline = Instant::now() + PLACE_DEADLINE;
    loop {
        if check() {
            return true;
        }
        if Instant::now() >= deadline {
            return false;
        }
        std::thread::sleep(POLL);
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
/// An editor can put a new paragraph in the changed one's place, as Trix does:
/// the text is then the one at the caret of the field that has the focus.
fn settle(bus: &Bus, field: &Field, expected: &[char], caret: usize, unit: Unit) -> bool {
    let want_text = fold(&expected.iter().collect::<String>());
    let reads = |obj: &Obj| read(bus, obj).is_some_and(|now| fold(&now.text) == want_text);
    let deadline = Instant::now() + SETTLE_DEADLINE;
    let obj = loop {
        if reads(&field.obj) {
            break field.obj.clone();
        }
        if field.obj != field.focused {
            let mut below =
                std::iter::successors(bus.at_caret(&field.focused), |node| bus.at_caret(node));
            if let Some(obj) = below.by_ref().take(60).find(&reads) {
                break obj;
            }
        }
        if Instant::now() >= deadline {
            return false;
        }
        std::thread::sleep(Duration::from_millis(50));
    };
    let obj = &obj;
    bus.remove_selections(obj);
    let want = to_unit(expected, caret, unit);
    if bus.caret(obj) != Some(want) {
        bus.set_caret(obj, want);
    }
    verified(bus, obj, expected, caret, unit)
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
    let mut found = match find_field(&bus) {
        Ok(field) => field,
        Err(reason) => return refused(reason),
    };
    if !window_active(&bus, &found.focused) {
        return refused(Refusal::NotActiveWindow);
    }
    if focus_elsewhere(&bus, &found) {
        return refused(Refusal::NoField);
    }
    if let Err(reason) = typed_in(&bus, &found) {
        return refused(reason);
    }
    found.obj = caret_object(&bus, &found.focused, pasted);
    let field = found.obj.clone();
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

    // Firefox answers that it made an EditableText change and makes none.
    if found.toolkit != GECKO
        && bus
            .interfaces(&field)
            .iter()
            .any(|name| name == "org.a11y.atspi.EditableText")
    {
        // EditableText counts in the unit its Text interface reads back in:
        // code points in GTK, UTF-16 in Qt and LibreOffice, an emoji before
        // the change included (research/voice-correction-checked-2026-11).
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
            acted |= bus.edit(
                &field,
                "InsertText",
                (at(base + start), text, insert_length(&found.toolkit, text)).to_variant(),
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
            return if settle(&bus, &found, &expected, new_caret, unit) {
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

    if replacement.is_empty() {
        return refused(Refusal::CantRemove);
    }
    let (from, to) = (at(base + start), at(base + end));
    let mut placed = false;
    let mut place = || {
        placed = if from == to {
            bus.set_caret(&field, from)
                && soon(|| {
                    bus.caret(&field) == Some(from)
                        && bus
                            .selections(&field)
                            .is_some_and(|ranges| ranges.iter().all(|(a, b)| a == b))
                })
        } else {
            // Three reads must agree: the selection's offsets, the text between
            // them and the caret at one of its ends.
            bus.select(&field, from, to, &found.toolkit)
                && soon(|| selected(&bus, &found, &chars, from, to, unit))
                && bus.text(&field, from, to).is_some_and(|text| {
                    fold(&text) == fold(&chars[base + start..base + end].iter().collect::<String>())
                })
        }
        // The keys go wherever the focus is by now.
        && bus.has(&found.focused, STATE_FOCUSED)
            && window_active(&bus, &found.focused)
            && !focus_elsewhere(&bus, &found);
        placed
    };
    match paste(&edit.replacement, &mut place) {
        Ok(()) if settle(&bus, &found, &expected, new_caret, unit) => FieldOutcome::Changed {
            method: Method::SelectAndPaste,
        },
        Ok(()) => FieldOutcome::Uncertain {
            detail: "the field didn't read back as fixed after the paste".into(),
        },
        Err(_) if !placed => {
            // Nothing was sent. The attempt may have left a selection or moved
            // the caret, where the next paste would land: put both back.
            let back = settle(&bus, &found, &chars, c, unit);
            if back {
                refused(Refusal::NotPlaced)
            } else {
                FieldOutcome::Uncertain {
                    detail: "the selection couldn't be put back".into(),
                }
            }
        }
        Err(error) => {
            if settle(&bus, &found, &chars, c, unit) {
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

    /// Every selection of texts with characters outside the Basic Multilingual
    /// Plane, as Chromium reads it back today and as it would once fixed: only
    /// the selection asked for is taken for it.
    #[test]
    fn a_chromium_selection_is_taken_only_for_itself() {
        for text in [
            "🙂🙂 ab🙂c",
            "🙂🙂🙂🙂abcdef",
            "ab 🙂 cd",
            "plain",
            "a👩\u{200d}👧b🙂🙂",
        ] {
            let chars: Vec<char> = text.chars().collect();
            let count = chars.len() as i32;
            let twice = |offset| from_unit(&chars, offset, Unit::Utf16).map(|i| i as i32);
            let pairs = || (0..count).flat_map(|a| (a + 1..=count).map(move |b| (a, b)));
            let mut taken = 0;
            for asked in pairs() {
                for real in pairs() {
                    let reads = [
                        Some(real),
                        twice(real.0).and_then(|a| twice(real.1).map(|b| (a, b))),
                    ];
                    for range in reads.into_iter().flatten() {
                        let accepts = names_selection(
                            CHROMIUM,
                            &chars,
                            Unit::CodePoints,
                            asked,
                            range,
                            real.1,
                        );
                        assert!(
                            !accepts || real == asked,
                            "{text}: {asked:?} {real:?} {range:?}"
                        );
                        taken += i32::from(accepts);
                    }
                }
            }
            assert!(taken > 0);
        }
        // As measured: (21, 26) after one emoji reads (20, 25), caret 26.
        let chars: Vec<char> = "Hi 🙂 meet me at the beach on Friday".chars().collect();
        assert!(names_selection(
            CHROMIUM,
            &chars,
            Unit::CodePoints,
            (21, 26),
            (20, 25),
            26
        ));
        assert!(!names_selection(
            CHROMIUM,
            &chars,
            Unit::CodePoints,
            (21, 26),
            (20, 25),
            25
        ));
        assert!(!names_selection(
            "WebKitGTK",
            &chars,
            Unit::CodePoints,
            (21, 26),
            (20, 25),
            26
        ));
    }

    /// One fix in the focused field of a real desktop session, which
    /// `scripts/test-fix-text.py` sets up: the field ends with
    /// `VOCO_FIX_E2E_PASTED` and the person said `VOCO_FIX_E2E_HEARD`. A
    /// paste goes through the harness, in `VOCO_FIX_E2E_PASTE_DIR`: it copies
    /// the text, this checks the field as `desktop_paste_after` does between
    /// the copy and the keys, and the harness sends Shift+Insert. Prints the
    /// outcome as one JSON line for the harness to check.
    /// `VOCO_FIX_E2E_SPEAK_MS` gives the field that long to get ready first, as
    /// the person's speech does.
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
        // The app prepares the field while the person speaks.
        if let Ok(spoken) = std::env::var("VOCO_FIX_E2E_SPEAK_MS") {
            std::thread::spawn(prepare);
            std::thread::sleep(Duration::from_millis(spoken.parse().unwrap()));
        }
        let started = Instant::now();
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
            serde_json::json!({"outcome": outcome, "pasteAsked": asked, "ms": started.elapsed().as_millis() as u64})
        );
    }

    #[test]
    fn qt_takes_utf16_lengths_and_the_rest_bytes() {
        assert_eq!(insert_length("Qt", "café🙂"), 6);
        assert_eq!(insert_length("GTK", "café🙂"), 9);
    }
}
