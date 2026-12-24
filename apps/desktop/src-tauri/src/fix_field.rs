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
//!   every Qt field and in Firefox (`edits_through_interface`).
//! - Browsers show a page's text only to a client that asks for it, and Chromium
//!   says which window is active only once one listens. VOCO does both, for the
//!   active window alone, and changes no setting of the session or the app.
//! - Report a change only when the whole text reads back as asked, the caret
//!   stands at the end of the changed text and nothing is selected.
//!
//! Terminals are refused: their only rung is Backspace and paste, and VOCO's
//! keyboards send no key but Shift and Insert. Password fields are refused.
//! The interface's calls block, so this runs off the main thread.

use std::cell::{Cell, RefCell};
use std::rc::Rc;
use std::sync::Mutex;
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
/// How long a browser may take to build its page's tree once asked (at most
/// 123 ms in the runs of `scripts/test-fix-text.py`; large pages take longer).
const TREE_DEADLINE: Duration = Duration::from_millis(2500);
/// How long it may take while its page still shows nothing at all: a page of a
/// million characters, on a busy computer.
const PAGE_DEADLINE: Duration = Duration::from_secs(8);
/// How long an app may take to say which window is active, once a client
/// listens (at most 11 ms measured).
const ACTIVE_DEADLINE: Duration = Duration::from_millis(400);
/// How long a selection may take to read back: browsers make it in the page's
/// own process.
const PLACE_DEADLINE: Duration = Duration::from_millis(1500);
/// How long a selection must stand before the paste goes over it.
const KEPT: Duration = Duration::from_millis(40);
/// The narrowest and lowest page field VOCO takes for one a person types in.
/// Editors that draw their text themselves put a hidden one at their caret, 0
/// to 10 wide where measured (Ace, Monaco, xterm.js), whose text is a copy: a
/// paste there goes to the editor's own caret, or into a terminal.
const MIN_PAGE_FIELD: (i32, i32) = (64, 8);
const POLL: Duration = Duration::from_millis(15);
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
/// How long an editor that mirrors its text ignores a selection after it wrote
/// that text itself: 100 ms in Monaco (`screenReaderContentSimple.ts`).
const MIRROR_DEAF: Duration = Duration::from_millis(130);
/// How often such an editor is asked again, and how long it may take to say, the
/// first time: on a busy computer it took more than a second, and asking anew
/// sets it back, so it gets twice as long each time.
const MIRROR_TRIES: u32 = 4;
const MIRROR_ANSWER: Duration = Duration::from_millis(400);
/// Monaco's copy holds 500 characters on each side of the caret, and ten lines.
const SLIVER_CHARS: usize = 500;
const MAX_NODES: usize = 20_000;
/// The most children asked of a list, a table or a Chromium object at once
/// (`children_to_search`).
const MAX_CHILDREN: i32 = 1000;

const STATE_ACTIVE: u32 = 1;
const STATE_EDITABLE: u32 = 7;
const STATE_FOCUSED: u32 = 12;
const STATE_SHOWING: u32 = 25;
const STATE_MANAGES_DESCENDANTS: u32 = 31;
const ROLE_PASSWORD_TEXT: u32 = 40;
const ROLE_STATUS_BAR: u32 = 54;
const ROLE_TERMINAL: u32 = 60;
const ROLE_APPLICATION: u32 = 75;
const ROLE_DESKTOP_FRAME: u32 = 14;
const ROLE_FILLER: u32 = 20;
const ROLE_TEXT: u32 = 61;
const ROLE_ENTRY: u32 = 79;
const ROLE_DIALOG: u32 = 16;
const ROLE_FRAME: u32 = 23;
const ROLE_WINDOW: u32 = 69;
const ROLE_DOCUMENT_WEB: u32 = 95;

/// The toolkit names Chromium (Electron included), Firefox and Qt give.
const CHROMIUM: &str = "Chromium";
const GECKO: &str = "Gecko";
const QT: &str = "Qt";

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
    /// Not through the accessibility bus at all (fix_keys.rs).
    Keys,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub enum Refusal {
    /// No accessibility bus, or the field couldn't be read.
    Unreadable,
    /// No focused editable field was found in the active window.
    NoField,
    /// No window says it is active: the one the person is in belongs to an app
    /// that keeps its text to itself.
    NotShared,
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
    /// The field is a page editor's hidden one, not the text a person sees.
    HiddenField,
    /// So is this one, and it is VS Code's, which shows its text once the
    /// person changes a setting of its own.
    HiddenInVsCode,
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
    /// The screen locked, or another login took the seat, during the fix.
    Locked,
    /// The keys move by whole cells there, as in a spreadsheet on a web page.
    Cells,
    /// The app shares nothing, and VOCO can't tell what it is or
    /// knows it as one its keys mustn't ask (focused_window.rs).
    UnknownWindow,
}

/// Why a paste failed: whether its keys may have reached the field.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PasteFailure {
    NotSent,
    Unknown,
}

impl Refusal {
    /// Whether the accessibility bus shows no field at all, so that keys may
    /// ask the app for its text (fix_keys.rs). Never where it showed one and
    /// VOCO refused that, nor while an app doesn't answer.
    pub fn unread(self) -> bool {
        matches!(
            self,
            Self::Unreadable | Self::NoField | Self::NotShared | Self::HiddenField
        )
    }

    /// What the person reads under "Nothing changed": what happened, and what
    /// to do next. Never a word of the text.
    pub fn message(self) -> &'static str {
        match self {
            Self::Unreadable => "This app didn't let VOCO read your text, so VOCO can't fix it here. Correct it by hand.",
            Self::NoField => "VOCO couldn't find the text you dictated. Click at its end and press the fix shortcut again. If that doesn't help, this app doesn't share its text, so correct it by hand.",
            Self::NotShared => "This app doesn't share its text, so VOCO can't fix it here. Correct it by hand. If you just turned on Fix text in more apps in VOCO's settings, close the app and open it again.",
            Self::Denied => "The VOCO snap isn't allowed to read text in other apps, so it can't fix it. Correct it by hand. VOCO's .deb and RPM packages can fix text.",
            Self::NoAnswer => "An app isn't answering, so VOCO couldn't look for your text. Press the fix shortcut again once it does.",
            Self::ReadOnly => "The text you're in can't be edited. Click at the end of your dictation and press the fix shortcut again.",
            Self::ManyFields => "VOCO couldn't tell which window you're typing in. Click at the end of your dictation and press the fix shortcut again.",
            Self::Terminal => "VOCO can't fix text in a terminal yet. Correct it by hand.",
            Self::Password => "VOCO never changes a password field. Correct it by hand.",
            Self::NotActiveWindow => "You moved to another window or field before VOCO could fix your text. Click at the end of your dictation and press the fix shortcut again.",
            Self::Selection => "Some text is selected. Click at the end of your dictation and press the fix shortcut again.",
            Self::HiddenField => "This editor doesn't share its text, so VOCO can't fix it here. Correct it by hand.",
            Self::HiddenInVsCode => "VS Code's editor hides its text. Set Accessibility Support to on in VS Code's settings, and VOCO can fix your dictations there. Correct this one by hand.",
            Self::Moved => "The cursor isn't at the end of what VOCO typed. Click there and press the fix shortcut again. If you've edited those words since, correct them by hand.",
            Self::OffsetsUnsure => "VOCO couldn't tell exactly where the words are in this app. Correct them by hand.",
            Self::NotPlaced => "This app didn't let VOCO select the words to change. Press the fix shortcut to try once more, or correct them by hand.",
            Self::CantRemove => "This app doesn't let VOCO take words out. Correct them by hand.",
            Self::PasteHeldBack => "VOCO couldn't paste the change. Let go of every key and press the fix shortcut again.",
            Self::Locked => crate::fix::LOCKED,
            Self::Cells => "VOCO can't fix text in a spreadsheet's cells. Correct it by hand.",
            Self::UnknownWindow => "This app doesn't share its text, so VOCO can't fix it here. Correct it by hand.",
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

    /// One question to each of `objects`, all asked at once, and their answers
    /// in the same order: a walk waits once for each level of a tree, not once
    /// for each object in it.
    fn ask_all(
        &self,
        objects: &[Obj],
        interface: &str,
        method: &str,
        args: Option<Variant>,
    ) -> Vec<Option<Variant>> {
        let context = glib::MainContext::new();
        let answers = Rc::new(RefCell::new(vec![None; objects.len()]));
        let left = Rc::new(Cell::new(objects.len()));
        let _ = context.with_thread_default(|| {
            for (index, obj) in objects.iter().enumerate() {
                let (answers, left) = (answers.clone(), left.clone());
                self.connection.call(
                    Some(&obj.0),
                    obj.1.as_str(),
                    interface,
                    method,
                    args.as_ref(),
                    None,
                    gio::DBusCallFlags::NO_AUTO_START,
                    CALL_TIMEOUT_MS,
                    gio::Cancellable::NONE,
                    move |answer| {
                        answers.borrow_mut()[index] = answer.ok();
                        left.set(left.get() - 1);
                    },
                );
            }
            // Each call ends by itself, answered or not, in CALL_TIMEOUT_MS.
            while left.get() > 0 {
                context.iteration(true);
            }
        });
        answers.take()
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

    /// Where the object is in its window.
    fn place(&self, obj: &Obj) -> Option<(i32, i32)> {
        let (x, y, _, _) = self
            .call(
                obj,
                "org.a11y.atspi.Component",
                "GetExtents",
                Some((1u32,).to_variant()),
            )?
            .child_value(0)
            .get::<(i32, i32, i32, i32)>()?;
        Some((x, y))
    }

    fn has(&self, obj: &Obj, state: u32) -> bool {
        self.states(obj) & (1 << state) != 0
    }

    fn accessible(&self, obj: &Obj, method: &str) -> Option<Variant> {
        self.call(obj, "org.a11y.atspi.Accessible", method, None)
    }

    fn children(&self, obj: &Obj) -> Vec<Obj> {
        self.children_told(obj).unwrap_or_default()
    }

    /// None when the object didn't answer.
    fn children_told(&self, obj: &Obj) -> Option<Vec<Obj>> {
        children_of(self.accessible(obj, "GetChildren")?)
    }

    /// The children of all of `objects`, as `children_to_search` gives them.
    fn children_of_all(&self, objects: Vec<Obj>) -> Vec<Obj> {
        let few: Vec<Obj> = self
            .ask_all(
                &objects,
                "org.freedesktop.DBus.Properties",
                "Get",
                Some(("org.a11y.atspi.Accessible", "ChildCount").to_variant()),
            )
            .into_iter()
            .zip(objects)
            .filter(|(count, _)| {
                count
                    .as_ref()
                    .and_then(|count| count.child_value(0).as_variant()?.get::<i32>())
                    .is_some_and(|count| (1..=MAX_CHILDREN).contains(&count))
            })
            .map(|(_, obj)| obj)
            .collect();
        self.ask_all(&few, "org.a11y.atspi.Accessible", "GetChildren", None)
            .into_iter()
            .filter_map(|reply| children_of(reply?))
            .flatten()
            .collect()
    }

    /// The children of an object in these states to look for a field in, none
    /// where asking is too dear. A Calc sheet has two billion cells for
    /// children, and LibreOffice answers nothing, the keyboard included, while
    /// it lists them: it was still frozen after 20 s. The text being edited in a
    /// cell is no child of the sheet. Chromium's answer takes time with the
    /// square of their number, on the thread that draws its windows: 0.1 s for
    /// 2,000 and 8 s for 20,000, whether or not the caller still waits.
    fn children_to_search(&self, obj: &Obj, toolkit: &str, states: u64) -> Vec<Obj> {
        let dear = toolkit == CHROMIUM || states & (1 << STATE_MANAGES_DESCENDANTS) != 0;
        if dear
            && !self
                .child_count(obj)
                .is_some_and(|count| (0..=MAX_CHILDREN).contains(&count))
        {
            return Vec::new();
        }
        self.children(obj)
    }

    fn child_count(&self, obj: &Obj) -> Option<i32> {
        self.property(obj, "org.a11y.atspi.Accessible", "ChildCount")?
            .get::<i32>()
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
        self.states_told(obj).unwrap_or(0)
    }

    /// None when the object didn't answer.
    fn states_told(&self, obj: &Obj) -> Option<u64> {
        states_of(self.accessible(obj, "GetState")?)
    }

    fn states_of_all(&self, objects: &[Obj]) -> Vec<Option<u64>> {
        self.ask_all(objects, "org.a11y.atspi.Accessible", "GetState", None)
            .into_iter()
            .map(|reply| states_of(reply?))
            .collect()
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

    /// Whether the object's text can be edited. WebKitGTK gives the parts of an
    /// edited page no such state and says it among their text's attributes.
    fn edits(&self, obj: &Obj) -> bool {
        self.has(obj, STATE_EDITABLE)
            || self
                .text_call(obj, "GetDefaultAttributes", None)
                .and_then(|reply| reply.get::<(std::collections::HashMap<String, String>,)>())
                .is_some_and(|(all,)| all.get("editable").is_some_and(|is| is == "true"))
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

fn states_of(reply: Variant) -> Option<u64> {
    reply.child_value(0).get::<Vec<u32>>().map(|words| {
        words
            .iter()
            .take(2)
            .enumerate()
            .fold(0, |all, (i, word)| all | (u64::from(*word) << (32 * i)))
    })
}

fn children_of(reply: Variant) -> Option<Vec<Obj>> {
    Some(
        reply
            .child_value(0)
            .get::<Vec<(String, ObjectPath)>>()?
            .into_iter()
            .filter(|(name, path)| !name.is_empty() && path.as_str() != "/org/a11y/atspi/null")
            .collect(),
    )
}

/// A field's text and caret, read whole.
struct Read {
    text: String,
    caret: i32,
}

fn read(bus: &Bus, obj: &Obj) -> Option<Read> {
    let count = bus.character_count(obj)?;
    let counted = bus.text(obj, 0, count);
    let whole = counted.as_ref().is_some_and(|text| {
        UNITS
            .iter()
            .any(|unit| text.chars().map(|c| unit.width(c)).sum::<i32>() == count)
    });
    // VTE counts characters in bytes, and asking for the rest of the text
    // (-1) reads it whole there; GTK 4's entry reads nothing for -1. The
    // longer of the two is the whole text. A long text takes an app a while to
    // tell, so one that is as long as its count isn't asked for twice.
    let mut text = match counted {
        Some(counted) if whole => counted,
        counted => match (counted, bus.text(obj, 0, -1)) {
            (Some(counted), Some(rest)) if rest.len() > counted.len() => rest,
            (Some(counted), _) => counted,
            (None, rest) => rest?,
        },
    };
    let caret = bus.caret(obj)?;
    // A page's paragraph ends in a line break of its own, never drawn, that
    // the editor drops or adds as it likes.
    if text.ends_with('\n') && !ends_at(&text, caret) {
        text.pop();
    }
    (caret >= 0).then_some(Read { text, caret })
}

/// Whether `caret` is the end of `text`, whatever its offsets count.
fn ends_at(text: &str, caret: i32) -> bool {
    UNITS
        .iter()
        .any(|unit| text.chars().map(|c| unit.width(c)).sum::<i32>() == caret)
}

/// Rich-text fields store a space at a paste's edge as a no-break space.
fn fold(text: &str) -> String {
    text.replace('\u{a0}', " ")
}

/// `pasted` as the field shows it. A dictation ends in a space, and Chromium
/// leaves the last space of a line that keeps its spaces, as Quill's do, out of
/// the text it tells: it counts the caret after the space as the text's end.
fn as_shown<'a>(toolkit: &str, now: &Read, pasted: &'a str) -> &'a str {
    let shown = pasted.trim_end_matches(' ');
    let text = fold(&now.text);
    if toolkit == CHROMIUM
        && ends_at(&now.text, now.caret)
        && !text.ends_with(' ')
        && text.ends_with(&fold(shown))
    {
        shown
    } else {
        pasted
    }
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
#[derive(Clone)]
struct Field {
    /// The object whose text holds the caret.
    obj: Obj,
    /// The object that has the focus: `obj` or an ancestor of it.
    focused: Obj,
    window: Obj,
    toolkit: String,
    /// The field is a copy of an editor's text, and this is where the editor
    /// says where its own caret stands (`Mirror`).
    mirror: Option<Mirror>,
}

/// Monaco, the editor of VS Code and of many web pages, keeps its text
/// elsewhere. For a screen reader it shows a copy in the focused element and
/// follows a selection made there, but passes over one made just after it wrote
/// the copy itself, and the copy shows the selection either way: a paste would
/// then go in at the editor's own caret. `says` tells where that is.
#[derive(Clone)]
struct Mirror {
    says: Says,
    /// The line of the pasted text, and what its columns are ahead of the
    /// field's char indices: the pasted text is one line of one-column
    /// characters.
    line: usize,
    ahead: isize,
    /// When VOCO first saw the copy as it is now: the editor wrote it before.
    written: Instant,
}

/// What shows where Monaco's own caret stands.
#[derive(Clone)]
enum Says {
    /// VS Code's status bar, "Ln 1, Col 36 (5 selected)", in numbers whatever
    /// the language.
    Bar(Obj),
    /// The copy itself, a sliver that Monaco draws at its caret, as before it
    /// took to `EditContext`.
    Place,
}

impl Mirror {
    fn new(says: Says) -> Self {
        Self {
            says,
            line: 0,
            ahead: 0,
            written: Instant::now(),
        }
    }

    /// The status bar's item in the page `obj` is in, without which VOCO can't
    /// tell what the editor heard. The bar is the last part of the window.
    fn of(bus: &Bus, obj: &Obj) -> Option<Self> {
        let mut page = obj.clone();
        for _ in 0..200 {
            if bus.role(&page) == Some(ROLE_DOCUMENT_WEB) {
                break;
            }
            page = bus.parent(&page)?;
        }
        let started = Instant::now();
        let mut stack = vec![page];
        while let Some(node) = stack.pop() {
            if started.elapsed() > FIND_DEADLINE {
                return None;
            }
            let children = bus.children_to_search(&node, CHROMIUM, 0);
            if bus.role(&node) == Some(ROLE_STATUS_BAR) {
                return children
                    .into_iter()
                    .map(|status| Self::new(Says::Bar(status)))
                    .find(|mirror| mirror.is_there(bus));
            }
            stack.extend(children);
        }
        None
    }

    fn is_there(&self, bus: &Bus) -> bool {
        matches!(&self.says, Says::Bar(status)
            if bus.attribute(status, "id").as_deref() == Some("status.editor.selection"))
    }

    /// Line, column and, where text is selected, how many characters.
    fn told(&self, bus: &Bus) -> Option<Vec<usize>> {
        let Says::Bar(status) = &self.says else {
            return None;
        };
        let name = bus
            .property(status, "org.a11y.atspi.Accessible", "Name")?
            .get::<String>()?;
        name.split(|c: char| !c.is_ascii_digit())
            .filter(|digits| !digits.is_empty())
            .map(|digits| digits.parse().ok())
            .collect()
    }

    /// Takes the caret's place, char index `caret` of `chars`, as the editor
    /// says it.
    fn stand(&mut self, bus: &Bus, chars: &[char], caret: usize) -> bool {
        self.written = Instant::now();
        if matches!(self.says, Says::Place) {
            // A longer copy starts and ends elsewhere once the caret moves.
            return chars.len() < SLIVER_CHARS;
        }
        match self.told(bus).as_deref() {
            Some([line, column]) => {
                self.line = *line;
                self.ahead = *column as isize - caret as isize;
                true
            }
            _ => false,
        }
    }

    /// Makes `from..to`, char indices of `chars`, the editor's own selection, or
    /// puts its caret there where they are the same: asks until the editor says
    /// so itself. It hears what it passed over once it is asked anew, for
    /// which the copy must show another place first. `written` is when the copy
    /// was first seen as it is.
    fn select(
        &self,
        bus: &Bus,
        obj: &Obj,
        chars: &[char],
        (from, to): (usize, usize),
        unit: Unit,
        written: Instant,
    ) -> bool {
        if matches!(self.says, Says::Place) {
            return self.follow(bus, obj, chars, (from, to), unit, written);
        }
        let mut wanted = vec![self.line, (to as isize + self.ahead).max(0) as usize];
        if to > from {
            wanted.push(to - from);
        }
        let beside = if to > 0 {
            to - 1
        } else {
            (to + 1).min(chars.len())
        };
        let [from, to, beside] = [from, to, beside].map(|index| to_unit(chars, index, unit));
        std::thread::sleep(MIRROR_DEAF.saturating_sub(written.elapsed()));
        for attempt in 0..MIRROR_TRIES {
            if attempt > 0 {
                std::thread::sleep(MIRROR_DEAF);
                bus.set_caret(obj, beside);
                std::thread::sleep(MIRROR_DEAF);
            }
            if from == to {
                bus.set_caret(obj, to);
            } else {
                bus.select(obj, from, to, CHROMIUM);
            }
            let until = Instant::now() + MIRROR_ANSWER * (1 << attempt);
            while Instant::now() < until {
                if self.told(bus).as_ref() == Some(&wanted) {
                    return true;
                }
                std::thread::sleep(POLL);
            }
        }
        false
    }
}

impl Mirror {
    /// `select` where the copy's own place says what the editor heard. A place
    /// alone names no character, so each has to be reached from another: the
    /// caret at `from`, at `to` and at `from` again, and then the selection,
    /// which takes it to `to`'s place once more.
    fn follow(
        &self,
        bus: &Bus,
        obj: &Obj,
        chars: &[char],
        (from, to): (usize, usize),
        unit: Unit,
        written: Instant,
    ) -> bool {
        let beside = if to > 0 { to - 1 } else { to + 1 };
        if beside > chars.len() {
            return false;
        }
        let [from, to, beside] = [from, to, beside].map(|index| to_unit(chars, index, unit));
        // Asks, and answers where the copy stands once it left `place`, for
        // `wanted` where that is known.
        let go = |range: (i32, i32), place: (i32, i32), wanted: Option<(i32, i32)>| {
            if range.0 == range.1 {
                bus.set_caret(obj, range.0);
            } else {
                bus.select(obj, range.0, range.1, CHROMIUM);
            }
            let until = Instant::now() + MIRROR_ANSWER;
            while Instant::now() < until {
                let now = bus.place(obj)?;
                if now != place && wanted.is_none_or(|wanted| now == wanted) {
                    return Some(now);
                }
                std::thread::sleep(POLL);
            }
            None
        };
        std::thread::sleep(MIRROR_DEAF.saturating_sub(written.elapsed()));
        for attempt in 0..MIRROR_TRIES {
            if attempt > 0 {
                // From a place the first step can leave.
                bus.set_caret(obj, to);
                std::thread::sleep(MIRROR_DEAF);
            }
            let heard = || {
                let start = bus.place(obj)?;
                if from == to {
                    let beside = go((beside, beside), start, None)?;
                    return go((to, to), beside, None);
                }
                let first = go((from, from), start, None)?;
                let last = go((to, to), first, None)?;
                go((from, from), last, Some(first))?;
                go((from, to), first, Some(last))
            };
            if heard().is_some() {
                return true;
            }
        }
        false
    }
}

/// The focused, editable object with a Text interface in an active window. A
/// window can go on calling itself active after focus left it, so every
/// active window is looked at, and two that hold a focused field refuse.
/// `before` is what `prepare` saw: a field it found is looked at first, and
/// every other active window still in full.
fn find_field(bus: &Bus, before: &mut Seen) -> Result<Field, Refusal> {
    let root = (
        "org.a11y.atspi.Registry".to_string(),
        path("/org/a11y/atspi/accessible/root").ok_or(Refusal::Unreadable)?,
    );
    bus.listen();
    let begun = Instant::now();
    let mut looks = 0;
    loop {
        let started = Instant::now();
        let apps = bus.children(&root);
        if apps.is_empty() {
            return Err(if bus.denied.get() {
                Refusal::Denied
            } else {
                Refusal::Unreadable
            });
        }
        let mut found: Vec<Result<Field, Refusal>> = Vec::new();
        let (mut active, mut read_only, mut unanswered) = (false, false, false);
        let mut late = false;
        let mut deadline = begun + ACTIVE_DEADLINE;
        // All asked at once, so an app that doesn't answer costs its time once.
        let mut windows = Vec::new();
        for reply in bus.ask_all(&apps, "org.a11y.atspi.Accessible", "GetChildren", None) {
            match reply.and_then(children_of) {
                Some(some) => windows.extend(some),
                None => unanswered = true,
            }
        }
        for (window, states) in windows.iter().zip(bus.states_of_all(&windows)) {
            unanswered |= states.is_none();
            if states.unwrap_or(0) & (1 << STATE_ACTIVE) == 0 {
                continue;
            }
            if started.elapsed() > LOOK_DEADLINE {
                unanswered = true;
                break;
            }
            active = true;
            let known = before
                .field
                .as_ref()
                .filter(|field| field.window == *window);
            let toolkit = known.map_or_else(|| bus.toolkit(window), |field| field.toolkit.clone());
            let mut walk = |top: &Obj| {
                let mut walk = Walk {
                    bus,
                    toolkit: &toolkit,
                    started: Instant::now(),
                    nodes: 0,
                    read_only: false,
                    blank: false,
                    late: false,
                };
                let field = walk.focused_field(top.clone());
                late |= walk.late;
                (field, walk.read_only, walk.blank)
            };
            let (field, passed, blank) = match known.map(|field| walk(&field.focused)) {
                Some(answer @ (Ok(Some(_)) | Err(Refusal::Password | Refusal::Terminal), _, _)) => {
                    answer
                }
                _ => walk(window),
            };
            read_only |= passed;
            match field {
                Ok(Some((focused, obj))) => found.push(Ok(Field {
                    obj,
                    focused,
                    window: window.clone(),
                    toolkit,
                    mirror: None,
                })),
                Err(reason) => found.push(Err(reason)),
                Ok(None) => {
                    if toolkit != CHROMIUM {
                        continue;
                    }
                    let asked = before.woken.iter().find(|(woken, _)| woken == window);
                    let asked = asked.map(|(_, when)| *when).unwrap_or_else(|| {
                        bus.wake(window);
                        before.woken.push((window.clone(), Instant::now()));
                        Instant::now()
                    });
                    let wait = if blank { PAGE_DEADLINE } else { TREE_DEADLINE };
                    deadline = deadline.max(asked + wait);
                }
            }
        }
        looks += 1;
        if found.len() > 1 {
            return Err(Refusal::ManyFields);
        }
        if let Some(found) = found.pop() {
            return found;
        }
        // Nor did any say so all the while the person spoke: the app shares
        // nothing, and waiting again would only hold up a fix by keys.
        if before.none_active && !active && !unanswered && !bus.denied.get() {
            return Err(Refusal::NotShared);
        }
        // On a busy machine an app may only be late: it gets as long as one that
        // builds its page.
        if unanswered || late {
            deadline = deadline.max(begun + TREE_DEADLINE);
        }
        // Chromium may not have said yet which of its windows is active, also
        // where another app's window goes on calling itself so. An app that
        // doesn't answer can use up a look, so there are always two.
        if looks > 1 && Instant::now() >= deadline {
            return Err(if bus.denied.get() {
                Refusal::Denied
            } else if read_only {
                Refusal::ReadOnly
            } else if unanswered {
                Refusal::NoAnswer
            } else if active {
                Refusal::NoField
            } else {
                Refusal::NotShared
            });
        }
        std::thread::sleep(POLL);
    }
}

/// What one look at the desktop leaves for the next.
#[derive(Default)]
struct Seen {
    field: Option<Field>,
    /// The Chromium windows asked for their pages, which need it once, and
    /// when they were.
    woken: Vec<(Obj, Instant)>,
    /// No window said it was active, however long it was asked.
    none_active: bool,
}

/// What `prepare` found, with its connection, for the fix that follows. Held
/// while it looks: a fix asked for meanwhile waits for it.
static PREPARED: Mutex<Option<(Instant, Bus, Seen)>> = Mutex::new(None);
/// How long it is kept for a fix that never comes. A client that listens has
/// every app tell of its windows.
const KEEP_PREPARED: Duration = Duration::from_secs(90);

fn prepared() -> std::sync::MutexGuard<'static, Option<(Instant, Bus, Seen)>> {
    PREPARED
        .lock()
        .unwrap_or_else(|poisoned| poisoned.into_inner())
}

/// Finds the field while the person speaks. A browser's page takes a moment to
/// show its text, a long one seconds, and LibreOffice's window is half a second
/// to search. Only where the field is gets kept, and all of it is checked again
/// before a change. Reads no text and changes nothing. Blocks.
pub fn prepare() {
    let started = Instant::now();
    {
        let mut kept = prepared();
        *kept = None;
        let Some(bus) = Bus::connect() else { return };
        let mut seen = Seen::default();
        match find_field(&bus, &mut seen) {
            Ok(mut field) => {
                let _ = typed_in(&bus, &mut field, None);
                seen.field = Some(field);
            }
            Err(reason) => seen.none_active = reason == Refusal::NotShared,
        }
        *kept = Some((started, bus, seen));
    }
    std::thread::sleep(KEEP_PREPARED);
    let mut kept = prepared();
    if kept.as_ref().is_some_and(|(when, _, _)| *when == started) {
        *kept = None;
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
    let mut level = vec![field.window.clone()];
    while !level.is_empty() {
        level.retain(|node| Some(node) != page.as_ref() && *node != field.focused);
        let states = bus.states_of_all(&level);
        if started.elapsed() > FIND_DEADLINE {
            return true;
        }
        let has = |states: &Option<u64>, state: u32| states.unwrap_or(0) & (1 << state) != 0;
        if level.iter().zip(&states).any(|(node, states)| {
            has(states, STATE_FOCUSED) && (has(states, STATE_EDITABLE) || !bus.is_page_root(node))
        }) {
            return true;
        }
        let shown = level
            .into_iter()
            .zip(&states)
            .filter(|(_, states)| has(states, STATE_SHOWING))
            .map(|(node, _)| node)
            .collect();
        level = bus.children_of_all(shown);
    }
    false
}

/// Whether a page's field is the one a person sees and types in, or why not.
/// Asks for the field's size and never for a character's place, which would
/// put Electron apps in their screen reader mode.
/// `known` is where the editor says its caret stands, as `prepare` found it.
fn typed_in(bus: &Bus, field: &mut Field, known: Option<Mirror>) -> Result<(), Refusal> {
    if !matches!(field.toolkit.as_str(), CHROMIUM | GECKO) {
        return Ok(());
    }
    let class = bus.attribute(&field.focused, "class").unwrap_or_default();
    // xterm.js, the terminal of VS Code and of web consoles.
    if class.contains("xterm") {
        return Err(Refusal::Terminal);
    }
    // MarkText's editor takes its caret from the keys pressed in it and passes
    // over a selection made for it, so a paste goes in at the old caret.
    if bus.attribute(&field.focused, "id").as_deref() == Some("ag-editor-id") {
        return Err(Refusal::HiddenField);
    }
    // Firefox answers a first question about size only once its page has.
    let mut size = None;
    soon(|| {
        size = bus.size(&field.focused).filter(|(width, _)| *width >= 0);
        size.is_some()
    });
    match size {
        Some((width, height)) if width >= MIN_PAGE_FIELD.0 && height >= MIN_PAGE_FIELD.1 => {}
        // Monaco's copy, unless it wraps its lines: the copy then stays where
        // it is, whatever the editor hears.
        Some((width, height)) if class.contains("inputarea") && width <= 2 && height > 0 => {
            field.mirror = Some(Mirror::new(Says::Place));
        }
        _ if class.contains("native-edit-context") && Mirror::of(bus, &field.focused).is_some() => {
            return Err(Refusal::HiddenInVsCode)
        }
        _ => return Err(Refusal::HiddenField),
    }
    if class.contains("native-edit-context") {
        let mirror = known
            .filter(|mirror| mirror.is_there(bus))
            .or_else(|| Mirror::of(bus, &field.focused));
        field.mirror = Some(mirror.ok_or(Refusal::HiddenField)?);
    }
    Ok(())
}

/// The object under `top` whose own text holds the caret right after
/// `pasted`. A rich editor's focused field shows each of its paragraphs only
/// as U+FFFC; the paragraph has the text and the caret. Goes down only to an
/// editable object at the caret that says it holds the caret too.
fn caret_object(bus: &Bus, top: &Obj, pasted: &str) -> Obj {
    let pasted = fold(pasted);
    let mut node = top.clone();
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
                if bus.caret(&child).is_some_and(|caret| caret >= 0) && bus.edits(&child) =>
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
    /// A focused text that can't be edited was passed.
    read_only: bool,
    /// So was a page that shows nothing, not yet or not at all.
    blank: bool,
    /// Something didn't answer, which may have been the field.
    late: bool,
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

    /// The text that holds the caret in a page edited as a whole, as mail
    /// editors do: its document has the focus and no text of its own.
    fn text_of_page(&self, page: &Obj) -> Option<Obj> {
        let started = Instant::now();
        let mut stack = self.bus.children(page);
        stack.reverse();
        while let Some(node) = stack.pop() {
            if started.elapsed() > FIND_DEADLINE {
                return None;
            }
            if self.bus.caret(&node).is_some_and(|caret| caret >= 0) {
                return self.bus.edits(&node).then_some(node);
            }
            stack.extend(self.bus.children(&node).into_iter().rev());
        }
        None
    }

    /// The innermost focused, editable text under `top`, and the object whose
    /// text holds the caret as far as it is known, else the same. GTK 4's
    /// entry reports itself focused and editable around the text that holds
    /// the caret.
    fn focused_field(&mut self, top: Obj) -> Result<Option<(Obj, Obj)>, Refusal> {
        let bus = self.bus;
        let web = matches!(self.toolkit, CHROMIUM | GECKO);
        let mut stack = vec![top];
        let (mut found, mut page) = (None, None);
        while let Some(node) = stack.pop() {
            self.nodes += 1;
            // What wasn't looked at inside the field may be a password's.
            if self.nodes > MAX_NODES || self.started.elapsed() > FIND_DEADLINE {
                return Err(Refusal::NoField);
            }
            let states = match bus.states_told(&node) {
                Some(states) => states,
                None if found.is_some() => return Err(Refusal::NoAnswer),
                None => {
                    self.late = true;
                    0
                }
            };
            if states & (1 << STATE_FOCUSED) != 0
                && bus
                    .interfaces(&node)
                    .iter()
                    .any(|name| name == "org.a11y.atspi.Text")
            {
                match bus.role(&node) {
                    // It may be a terminal or a password field.
                    None => return Err(Refusal::NoAnswer),
                    Some(ROLE_TERMINAL) => return Err(Refusal::Terminal),
                    Some(ROLE_PASSWORD_TEXT) => return Err(Refusal::Password),
                    // A page has one focus, and a long text in it many parts.
                    _ if web && states & (1 << STATE_EDITABLE) != 0 => {
                        return Ok(Some((node.clone(), node)))
                    }
                    _ if states & (1 << STATE_EDITABLE) != 0 => {
                        // Only its own children can hold a deeper one.
                        stack = bus.children_told(&node).ok_or(Refusal::NoAnswer)?;
                        stack.reverse();
                        found = Some((node.clone(), node));
                        // They get the whole time, however long the way here.
                        self.nodes = 0;
                        self.started = Instant::now();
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
            if !web
                && states & (1 << STATE_FOCUSED) != 0
                && bus.role(&node) == Some(ROLE_DOCUMENT_WEB)
            {
                page = Some(node.clone());
            }
            // A page's caret leads to its focused field; a page can be too long
            // to walk. A field in a frame of the page is found by walking.
            if web && bus.role(&node) == Some(ROLE_DOCUMENT_WEB) {
                if let Some(field) = self.field_at_caret(&node) {
                    stack.push(field);
                    continue;
                }
            }
            let children = bus.children_to_search(&node, self.toolkit, states);
            self.blank |= web
                && children.is_empty()
                && bus.role(&node) == Some(ROLE_DOCUMENT_WEB)
                && bus.child_count(&node) == Some(0);
            stack.extend(children.into_iter().rev());
        }
        // A page says it has the focus with a field of it, which comes first.
        Ok(found.or_else(|| {
            let page = page?;
            self.text_of_page(&page).map(|text| (page, text))
        }))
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

/// Polls the field until `done`, for `limit` where it answers, and returns the
/// object whose text is. An editor can put a new paragraph in the changed
/// one's place, as Trix does: the text is then the one at the caret of the field
/// that has the focus.
fn wait_for(
    bus: &Bus,
    field: &Field,
    limit: Duration,
    done: impl Fn(&Read) -> bool,
) -> Option<Obj> {
    let started = Instant::now();
    let mut limit = started + limit;
    loop {
        let now = read(bus, &field.obj);
        if now.as_ref().is_some_and(&done) {
            return Some(field.obj.clone());
        }
        let mut awake = now.is_some();
        if field.obj != field.focused {
            let mut below =
                std::iter::successors(bus.at_caret(&field.focused), |node| bus.at_caret(node))
                    .take(60);
            if let Some(obj) = below.find(|obj| read(bus, obj).is_some_and(|now| done(&now))) {
                return Some(obj);
            }
            awake |= bus.states_told(&field.focused).is_some();
        }
        if !awake {
            if started.elapsed() >= WAKE_DEADLINE {
                return None;
            }
            // Asleep: what it was asked to do comes after it wakes.
            limit = limit.max(Instant::now() + REMOVE_DEADLINE);
        } else if Instant::now() >= limit {
            return None;
        }
        std::thread::sleep(Duration::from_millis(10));
    }
}

/// Waits until the text reads as `expected`, then leaves nothing selected
/// and the caret at the end of the change, as the next paste needs them, and
/// checks that it stays so for STEADY from `since`, when it first read so.
fn settle(
    bus: &Bus,
    field: &Field,
    expected: &[char],
    caret: usize,
    unit: Unit,
    since: Option<Instant>,
) -> bool {
    let Some(obj) = wait_for(bus, field, SETTLE_DEADLINE, |now| reads_as(now, expected)) else {
        return false;
    };
    let since = since.unwrap_or_else(Instant::now);
    let obj = &obj;
    // Most fields already stand so, and a page of a million characters takes
    // Chromium 150 ms for each question about its caret or its selection.
    let mut stood = field.mirror.is_none() && stands(bus, obj, expected, caret, unit);
    if !stood {
        bus.remove_selections(obj);
        let want = to_unit(expected, caret, unit);
        if let Some(mirror) = &field.mirror {
            if !mirror.select(bus, obj, expected, (caret, caret), unit, since) {
                return false;
            }
        }
        if bus.caret(obj) != Some(want) {
            bus.set_caret(obj, want);
        }
    }
    let deadline = Instant::now() + SETTLE_DEADLINE;
    loop {
        let steady = since.elapsed() >= STEADY;
        if !stands(bus, obj, expected, caret, unit) {
            stood = false;
        } else if stood && steady {
            return true;
        } else {
            stood = true;
        }
        if Instant::now() >= deadline {
            return false;
        }
        // Twice at least, however long ago the text came.
        std::thread::sleep(if stood {
            STEADY.saturating_sub(since.elapsed()).max(POLL)
        } else {
            Duration::from_millis(50)
        });
    }
}

/// Why keys wouldn't reach `field` now: it isn't focused, its window isn't
/// the active one, something else in the window has the keys, or it doesn't
/// say.
fn keyboard_elsewhere(bus: &Bus, field: &Field) -> Option<Refusal> {
    match bus.states_told(&field.focused) {
        None => Some(Refusal::Unreadable),
        Some(states) if states & (1 << STATE_FOCUSED) == 0 => Some(Refusal::NotActiveWindow),
        Some(_) => (!window_active(bus, &field.focused) || focus_elsewhere(bus, field))
            .then_some(Refusal::NotActiveWindow),
    }
}

/// Whether the words change through EditableText. Qt makes that change behind
/// the app's back: a line edit's text is set anew, twice, which clears its undo
/// history and never tells the app that the person edited it (`textEdited`),
/// and a text edit takes two undo steps with the words missing in between. A
/// paste is one edit and one undo step there. Qt also takes InsertText's length
/// in UTF-16 code units and pads a longer one with NUL, where the rest take
/// bytes, so a field that doesn't say its toolkit gets a paste too. Firefox
/// answers that it made the change and makes none.
fn edits_through_interface(toolkit: &str) -> bool {
    !toolkit.is_empty() && !toolkit.eq_ignore_ascii_case(QT) && toolkit != GECKO
}

/// What to paste after `head`, the pasted text before the change, and the
/// index in `head` it starts at. A paste can't remove words, and one with a
/// space at its edge loses it in some fields and gets a no-break space in
/// others. The rule removes and inserts words right after another word: that
/// word goes along.
fn paste_over(head: &[char], replacement: &str) -> (usize, String) {
    if !replacement.is_empty() && replacement.trim() == replacement {
        return (head.len(), replacement.to_string());
    }
    let word = head
        .iter()
        .rposition(|c| c.is_whitespace())
        .map_or(0, |space| space + 1);
    let before: String = head[word..].iter().collect();
    (word, before + replacement)
}

/// Makes `edit` to `pasted`, the text VOCO pasted last, in the focused field.
/// `allowed` says whether VOCO may type in this session now, which the lock
/// ends. `paste` pastes text through VOCO's desktop paste, running its argument
/// between the copy and the keys, which go out only when that says yes.
pub fn change(
    pasted: &str,
    edit: &crate::correction::Edit,
    allowed: &dyn Fn() -> bool,
    paste: impl FnOnce(&str, &mut dyn FnMut() -> bool) -> Result<(), PasteFailure>,
) -> FieldOutcome {
    let kept = prepared().take();
    let (bus, seen) = match kept {
        Some((_, bus, seen)) => (Some(bus), seen),
        None => (Bus::connect(), Seen::default()),
    };
    match bus {
        Some(bus) => change_on(&bus, seen, pasted, edit, allowed, paste),
        None => FieldOutcome::Refused {
            reason: Refusal::Unreadable,
        },
    }
}

/// The field as VOCO found it, and the change asked for: char indices of
/// `chars`, offsets in `unit`.
#[derive(Clone)]
struct Plan<'a> {
    chars: Vec<char>,
    /// The caret, after the pasted text.
    caret: usize,
    unit: Unit,
    /// The words to replace, `from == to` for words only added.
    from: usize,
    to: usize,
    replacement: &'a str,
    /// The spaces after the pasted text that the field has and doesn't tell
    /// (`as_shown`). No offset leads past them, so a paste brings its own.
    untold: &'a str,
    /// EditableText already removed the old words and added nothing.
    removed: bool,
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
        // Before the paste lands, "beaches" already holds a new "beach".
        if same(&text, &self.chars) {
            return None;
        }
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

/// Why the change can't be made now. Finding the field and the copy can each
/// take seconds, in which the person may type, turn to another window or lock
/// the screen, so all of it is asked again, the text last: nothing comes
/// between that and the change.
fn changed_since(
    bus: &Bus,
    field: &Field,
    plan: &Plan,
    allowed: &dyn Fn() -> bool,
) -> Option<Refusal> {
    if let Some(reason) = keyboard_elsewhere(bus, field) {
        return Some(reason);
    }
    if !allowed() {
        return Some(Refusal::Locked);
    }
    match read(bus, &field.obj) {
        None => Some(Refusal::Unreadable),
        Some(now) if !reads_as(&now, &plan.chars) => Some(Refusal::Moved),
        Some(_) if !unselected(bus, &field.obj) => Some(Refusal::Selection),
        // Where a removal leaves the caret is the app's affair.
        Some(now) => (!plan.removed && now.caret != plan.at(plan.caret)).then_some(Refusal::Moved),
    }
}

fn change_on(
    bus: &Bus,
    mut seen: Seen,
    pasted: &str,
    edit: &crate::correction::Edit,
    allowed: &dyn Fn() -> bool,
    paste: impl FnOnce(&str, &mut dyn FnMut() -> bool) -> Result<(), PasteFailure>,
) -> FieldOutcome {
    let refused = |reason| FieldOutcome::Refused { reason };
    let mut field = match find_field(bus, &mut seen) {
        Ok(field) => field,
        Err(reason) => return refused(reason),
    };
    let known = seen
        .field
        .filter(|known| known.focused == field.focused)
        .and_then(|known| known.mirror);
    if let Err(reason) = typed_in(bus, &mut field, known) {
        return refused(reason);
    }
    field.obj = caret_object(bus, &field.obj, pasted);
    // Selecting moves the caret, and what the person hears of is the selection.
    match bus.selections(&field.obj) {
        None => return refused(Refusal::Unreadable),
        Some(ranges) if ranges.iter().any(|(a, b)| a != b) => return refused(Refusal::Selection),
        Some(_) => {}
    }
    // A copy's own text changes nothing in the editor behind it.
    let editable_text = field.mirror.is_none()
        && edits_through_interface(&field.toolkit)
        && bus
            .interfaces(&field.obj)
            .iter()
            .any(|name| name == "org.a11y.atspi.EditableText");
    let Some(now) = read(bus, &field.obj) else {
        return refused(Refusal::Unreadable);
    };
    let chars: Vec<char> = now.text.chars().collect();
    let (pasted, untold) = match as_shown(&field.toolkit, &now, pasted) {
        shown if edit.end <= shown.len() => pasted.split_at(shown.len()),
        _ => (pasted, ""),
    };
    let pasted_chars: Vec<char> = pasted.chars().collect();
    // The edit's byte offsets in the pasted text, as char indices.
    let start = pasted[..edit.start].chars().count();
    let end = pasted[..edit.end].chars().count();
    let located = match locate(
        bus,
        &field.obj,
        &chars,
        now.caret,
        &pasted_chars,
        (start, end),
    ) {
        Ok(located) => located,
        Err(reason) => return refused(reason),
    };
    if let Some(mirror) = &mut field.mirror {
        if !mirror.stand(bus, &chars, located.caret) {
            return refused(Refusal::HiddenField);
        }
    }
    let base = located.caret - pasted_chars.len();
    let mut plan = Plan {
        chars,
        caret: located.caret,
        unit: located.unit,
        from: base + start,
        to: base + end,
        replacement: &edit.replacement,
        untold,
        removed: false,
    };
    // A paste asks all of it again, once the clipboard holds the new words:
    // reading the text twice within a moment says nothing more.
    let elsewhere = if editable_text {
        changed_since(bus, &field, &plan, allowed)
    } else {
        keyboard_elsewhere(bus, &field).or_else(|| (!allowed()).then_some(Refusal::Locked))
    };
    if let Some(reason) = elsewhere {
        return refused(reason);
    }
    let mut removed = None;
    if editable_text {
        match edit_text(bus, &mut field, &plan) {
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
    let (kept, mut text) = paste_over(&plan.chars[base..plan.from], plan.replacement);
    if text.is_empty() {
        return refused(Refusal::CantRemove);
    }
    if !untold.is_empty() {
        text.extend(&plan.chars[plan.to..plan.caret]);
        plan.to = plan.caret;
    }
    plan.from = base + kept;
    plan.replacement = &text;
    let outcome = select_and_paste(bus, &field, &plan, allowed, paste);
    match (outcome, removed) {
        // Nothing took their place, so the old words go back.
        (FieldOutcome::Refused { reason }, Some(words)) => {
            insert(bus, &field, &plan, &words);
            let (chars, caret) = plan.with(&words);
            if settle(bus, &field, &chars, caret, plan.unit, None) {
                refused(reason)
            } else {
                uncertain("the old words couldn't be put back")
            }
        }
        (outcome, _) => outcome,
    }
}

fn insert(bus: &Bus, field: &Field, plan: &Plan, text: &str) -> bool {
    // The length is in bytes, as libatspi documents and ATK and GTK take it.
    bus.edit(
        &field.obj,
        "InsertText",
        (plan.at(plan.from), text, text.len() as i32).to_variant(),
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
/// reads back in: code points in GTK, UTF-16 in LibreOffice, an emoji before the
/// change included (research/voice-correction-checked-2026-11).
/// What each step answers is never trusted, nor sent again: the text says
/// what it did, and words go in only once the old ones read back as gone, so
/// a removal that did nothing never leaves both.
/// An editor may put a new paragraph in the changed one's place, which is the
/// field's from then on.
fn edit_text(bus: &Bus, field: &mut Field, plan: &Plan) -> Edited {
    let (without, _) = plan.with("");
    if plan.to > plan.from {
        let range = (plan.at(plan.from), plan.at(plan.to));
        bus.edit(&field.obj, "DeleteText", range.to_variant());
        // Typing goes in at the caret, after the pasted text: the text before
        // it still says whether the removal is done.
        let upto = plan.caret - (plan.to - plan.from);
        let head = fold(&without[..upto].iter().collect::<String>());
        let removed = wait_for(bus, field, REMOVE_DEADLINE, |now| {
            fold(&now.text).starts_with(&head) && !reads_as(now, &plan.chars)
        });
        if let Some(obj) = removed {
            field.obj = obj;
        } else {
            return if read(bus, &field.obj).is_some_and(|now| reads_as(&now, &plan.chars)) {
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
    if settle(bus, field, &fixed, caret, plan.unit, None) {
        return Edited::Done(FieldOutcome::Changed {
            method: Method::EditableText,
        });
    }
    match read(bus, &field.obj) {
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
    field: &Field,
    plan: &Plan,
    allowed: &dyn Fn() -> bool,
    paste: impl FnOnce(&str, &mut dyn FnMut() -> bool) -> Result<(), PasteFailure>,
) -> FieldOutcome {
    let refused = |reason| FieldOutcome::Refused { reason };
    let words = (plan.from, plan.to);
    let (from, to) = (plan.at(plan.from), plan.at(plan.to));
    let mut placing = Placing::NotAsked;
    let mut place = || {
        let refusal = changed_since(bus, field, plan, allowed);
        placing = refusal.map_or(Placing::Ready, Placing::Refused);
        if placing != Placing::Ready {
            return false;
        }
        let obj = &field.obj;
        let placed = if from == to {
            field.mirror.as_ref().map_or_else(
                || bus.set_caret(obj, from),
                |mirror| mirror.select(bus, obj, &plan.chars, words, plan.unit, mirror.written),
            ) && soon(|| bus.caret(obj) == Some(from) && unselected(bus, obj))
        } else {
            // KTextEditor, Kate's and KWrite's, selects and leaves the caret
            // where it was: put it at the words' end and select them again.
            let select = || match &field.mirror {
                Some(mirror) => {
                    mirror.select(bus, obj, &plan.chars, words, plan.unit, mirror.written)
                }
                None => bus.select(obj, from, to, &field.toolkit),
            };
            let caret_left = || {
                field.toolkit.eq_ignore_ascii_case(QT)
                    && bus.caret(obj).is_none_or(|at| at != from && at != to)
            };
            // Three reads must agree: the selection's offsets, the text between
            // them and the caret at one of its ends.
            let placed = || {
                select()
                    && (!caret_left() || (bus.set_caret(obj, to) && select()))
                    && soon(|| selected(bus, field, &plan.chars, from, to, plan.unit))
                    && {
                        std::thread::sleep(KEPT);
                        selected(bus, field, &plan.chars, from, to, plan.unit)
                    }
            };
            // WebKitGTK on KDE Plasma can drop a selection moments after it
            // took it, which left both words once the paste came; it keeps
            // the next.
            (placed() || placed())
                && bus.text(obj, from, to).is_some_and(|text| {
                    fold(&text) == fold(&plan.chars[plan.from..plan.to].iter().collect::<String>())
                })
        };
        // Last of all: keys go to the window that has the keyboard, whatever
        // this field holds.
        let reason = keyboard_elsewhere(bus, field)
            .or_else(|| (!allowed()).then_some(Refusal::Locked))
            .or((!placed).then_some(Refusal::NotPlaced));
        if let Some(reason) = reason {
            placing = Placing::Failed(reason);
        }
        placing == Placing::Ready
    };
    let sent = paste(&[plan.replacement, plan.untold].concat(), &mut place);
    // Puts back the selection and the caret this left, where the next paste
    // or the person's next key would land.
    let put_back = || settle(bus, field, &plan.chars, plan.caret, plan.unit, None);
    let reason = match (sent, placing) {
        (Ok(()) | Err(PasteFailure::Unknown), Placing::Ready) => {
            // An editor that dropped the space at the dictation's end has it
            // now: the paste brought its own.
            let spaced = [plan.replacement, plan.untold].concat();
            let spaced = Plan {
                replacement: &spaced,
                untold: "",
                ..plan.clone()
            };
            let holder = wait_for(bus, field, SETTLE_DEADLINE, |now| {
                [plan, &spaced]
                    .iter()
                    .any(|plan| reads_as(now, &plan.fixed().0))
                    || plan.typed_into(now).is_some()
            });
            let has_space =
                |obj| read(bus, obj).is_some_and(|now| reads_as(&now, &spaced.fixed().0));
            let plan = if holder.as_ref().is_some_and(has_space) {
                &spaced
            } else {
                plan
            };
            let (fixed, caret) = plan.fixed();
            let since = holder.is_some().then(Instant::now);
            if holder.is_some_and(|obj| keep_typing_apart(bus, &obj, plan)) {
                return uncertain("something was typed as the paste went in");
            }
            if settle(bus, field, &fixed, caret, plan.unit, since) {
                return FieldOutcome::Changed {
                    method: Method::SelectAndPaste,
                };
            }
            let unchanged = |now: &Read| reads_as(now, &plan.chars);
            if wait_for(bus, field, Duration::ZERO, unchanged).is_some() {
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
    fn only_chromium_at_the_texts_end_leaves_out_a_dictations_last_space() {
        let shown = |toolkit, text: &str, caret| {
            let now = Read {
                text: text.into(),
                caret,
            };
            as_shown(toolkit, &now, "Hi there. ").len()
        };
        assert_eq!(shown(CHROMIUM, "Sam, Hi\u{a0}there.", 14), 9);
        assert_eq!(shown(CHROMIUM, "🙂 Hi there.", 11), 9);
        assert_eq!(shown(CHROMIUM, "Hi there. ", 10), 10);
        assert_eq!(shown(CHROMIUM, "Hi there.", 8), 10);
        assert_eq!(shown(CHROMIUM, "Hi you.", 7), 10);
        assert_eq!(shown(GECKO, "Hi there.", 9), 10);
    }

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
    /// `VOCO_FIX_E2E_OWN_PASTE` lets VOCO copy and press the keys itself, as
    /// the app does: on X11 only, where its keys go to the private server.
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
            if std::env::var_os("VOCO_FIX_E2E_KEYS").is_some() {
                std::thread::spawn(crate::focused_window::prepare);
            }
            std::thread::sleep(Duration::from_millis(spoken.parse().unwrap()));
        }
        let started = Instant::now();
        // The whole of fix.rs, with VOCO's own copy, checks and paste keys.
        if std::env::var_os("VOCO_FIX_E2E_OWN_PASTE").is_some() {
            crate::fix::note_paste(Some("e2e"), &pasted, Ok(()));
            let report = crate::fix::fix_text(&heard);
            let outcome = match report.outcome {
                "fixed" => "changed",
                "unchanged" => "refused",
                other => other,
            };
            println!(
                "VOCO_FIX_E2E {}",
                serde_json::json!({"outcome": {"outcome": outcome, "message": report.message},
                    "ms": started.elapsed().as_millis() as u64})
            );
            return;
        }
        let mut copying = Duration::ZERO;
        let mut outcome = change(&pasted, &edit, &|| true, |text, between| {
            asked = true;
            let copied = Instant::now();
            put(dir, "copy", text);
            if wait(&dir.join("copied")).as_deref() != Some("ok") {
                return Err(PasteFailure::NotSent);
            }
            copying = copied.elapsed();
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
        let mut unread = None;
        if let (FieldOutcome::Refused { reason }, true) =
            (&outcome, std::env::var_os("VOCO_FIX_E2E_KEYS").is_some())
        {
            if reason.unread() {
                unread = Some(*reason);
                let desk = crate::insertion::HarnessDesk::new(dir);
                outcome = crate::fix_keys::change(&desk, &pasted, &edit, *reason);
                eprintln!("KEYS {}", desk.log());
            }
        }
        println!(
            "VOCO_FIX_E2E {}",
            serde_json::json!({"outcome": outcome, "unread": unread, "pasteAsked": asked, "ms": started.elapsed().as_millis() as u64,
                // The harness's own, slower than the app's.
                "copyMs": copying.as_millis() as u64})
        );
    }

    #[test]
    fn a_paste_takes_the_word_before_where_it_has_no_word_of_its_own() {
        let pasted: Vec<char> = "meet at the the café on Friday".chars().collect();
        let over = |start, replacement| paste_over(&pasted[..start], replacement);
        assert_eq!(over(16, "pier"), (16, "pier".into()));
        // The words after "the" go, or more come after it.
        assert_eq!(over(11, ""), (8, "the".into()));
        assert_eq!(over(11, " north"), (8, "the north".into()));
        assert_eq!(over(4, ""), (0, "meet".into()));
        assert_eq!(over(0, ""), (0, String::new()));
    }

    #[test]
    fn qt_firefox_and_a_silent_toolkit_get_a_paste() {
        assert!(edits_through_interface("gtk"));
        assert!(edits_through_interface("GTK"));
        assert!(edits_through_interface(CHROMIUM));
        assert!(!edits_through_interface("Qt"));
        assert!(!edits_through_interface(GECKO));
        assert!(!edits_through_interface(""));
    }
}
