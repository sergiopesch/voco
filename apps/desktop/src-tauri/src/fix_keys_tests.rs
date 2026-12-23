//! fix_keys.rs against a scripted app: a field that shows its selection one
//! way or another, a terminal, a password, and a person or an app that does
//! something at a chosen moment.

use std::cell::{Cell, RefCell};
use std::collections::VecDeque;
use std::time::Duration;

use super::*;
use crate::correction;

const PASTED: &str = "Meet me at the beach on Friday. ";
const HEARD: &str = "at the pier on";
const FIXED: &str = "Meet me at the pier on Friday. ";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Kind {
    Copies,
    /// Also copies the line where nothing is selected, as code editors do.
    CopiesLine,
    /// The same without the line's break, as CodeMirror 6.
    CopiesBareLine,
    /// Leaves the last space out of what it copies, as Quill does.
    HidesSpace,
    /// Shows nothing, whatever is selected.
    Password,
    /// The same in Qt.
    QtPassword,
    /// One line that Shift+Page Up doesn't select in.
    NoPages,
    /// Qt's: Shift+Page Up stays in its column, here at the text's end.
    Qt,
    /// KDE's text editor: Right leaves a selection where the caret is.
    LeavesCaret,
    /// LibreOffice Writer: Right goes one on from there, and nothing copies
    /// where nothing is selected.
    Writer,
    /// A terminal in a page: these are the keys its program was sent.
    Terminal,
    /// The same, with all of its text selected in it.
    TerminalSelected,
    /// A page of cells, three in a row, the dictation in the middle one of the
    /// third row: caret and anchor count cells. It copies as slowly as
    /// `copies_after`.
    Cells,
}

const CELL: usize = 7;

struct App {
    kind: Kind,
    text: Vec<char>,
    caret: usize,
    anchor: usize,
    /// Characters a page has.
    page: usize,
    program: Vec<Chord>,
    /// Pastes that were asked for and not read yet: read after so many polls.
    late: usize,
    waiting: Vec<usize>,
    ignores_paste: bool,
    /// The editor follows a selection only so many copies later, or once VOCO
    /// waits: until then nothing copies.
    behind: usize,
    to_go: usize,
    /// So many copies hold only the selection's last character: it has followed
    /// only the first step back.
    halfway: usize,
    /// Copies that never reach the clipboard first, as on a busy machine.
    copies_after: usize,
    /// How long until the app gets to a key, and the keys on their way: None is a
    /// paste, which reads the clipboard only then.
    slow: Duration,
    coming: VecDeque<(Duration, Option<Chord>)>,
    /// GTK's: a paste asks for the clipboard and goes in once the text is there,
    /// so much later. Keys that come meanwhile are carried out first.
    apart: Duration,
    reading: Option<Duration>,
    pastes: usize,
}

type Moment = Box<dyn Fn(&mut App, &Cell<u32>, &Cell<bool>)>;

struct Stand {
    app: RefCell<App>,
    clipboard: RefCell<String>,
    window: Cell<u32>,
    allowed: Cell<bool>,
    /// The step of the first paste.
    pasted_at: Cell<Option<usize>>,
    /// Counts sends and pastes; at `moment.0`, `moment.1` happens.
    step: Cell<usize>,
    moment: Option<(usize, Moment)>,
    process: Option<u32>,
    /// At this step a modifier goes down after the run's first chord.
    held_at: Option<usize>,
    /// At this step the person types x after so many of the run's chords.
    typed_in: Option<(usize, usize)>,
    clock: Cell<Duration>,
}

impl Stand {
    fn new(kind: Kind, before: &str, after: &str) -> Self {
        let head: Vec<char> = before.chars().collect();
        let caret = head.len();
        let mut text = head;
        text.extend(after.chars());
        Self {
            app: RefCell::new(App {
                kind,
                text,
                caret,
                anchor: caret,
                page: 400,
                program: Vec::new(),
                late: 0,
                waiting: Vec::new(),
                ignores_paste: false,
                behind: 0,
                to_go: 0,
                halfway: 0,
                copies_after: 0,
                slow: Duration::ZERO,
                coming: VecDeque::new(),
                apart: Duration::ZERO,
                reading: None,
                pastes: 0,
            }),
            clipboard: RefCell::new("something else".into()),
            window: Cell::new(1),
            allowed: Cell::new(true),
            pasted_at: Cell::new(None),
            step: Cell::new(0),
            moment: None,
            process: Some(std::process::id()),
            held_at: None,
            typed_in: None,
            clock: Cell::default(),
        }
    }

    fn text(&self) -> String {
        self.app.borrow().text.iter().collect()
    }

    fn fix(&self) -> FieldOutcome {
        let edit = correction::fix(PASTED, HEARD).unwrap();
        change(self, PASTED, &edit, Refusal::NotShared)
    }

    fn step(&self) {
        let now = self.step.get();
        self.step.set(now + 1);
        if let Some((at, moment)) = &self.moment {
            if *at == now {
                moment(&mut self.app.borrow_mut(), &self.window, &self.allowed);
            }
        }
    }
}

impl App {
    fn selected(&self) -> String {
        let (from, to) = (self.caret.min(self.anchor), self.caret.max(self.anchor));
        let mut text: String = self.text[from..to].iter().collect();
        if self.kind == Kind::HidesSpace && to == self.text.len() && text.ends_with(' ') {
            text.pop();
        }
        text
    }

    fn put_in(&mut self, new: &str) {
        let (from, to) = (self.caret.min(self.anchor), self.caret.max(self.anchor));
        self.text.splice(from..to, new.chars());
        self.caret = from + new.chars().count();
        self.anchor = self.caret;
    }

    fn word_back(&self) -> usize {
        let mut at = self.caret;
        while at > 0 && self.text[at - 1].is_whitespace() {
            at -= 1;
        }
        // Punctuation is a stop of its own, as in Chromium.
        let kind = |c: char| c.is_alphanumeric();
        if at > 0 {
            let same = kind(self.text[at - 1]);
            while at > 0 && !self.text[at - 1].is_whitespace() && kind(self.text[at - 1]) == same {
                at -= 1;
            }
        }
        at
    }

    fn cells(&self) -> String {
        let (from, to) = (self.caret.min(self.anchor), self.caret.max(self.anchor));
        let (left, right) = ((from % 3).min(to % 3), (from % 3).max(to % 3));
        let row = |row: usize| {
            let cell = |column| match row * 3 + column {
                CELL => self.text.iter().collect(),
                other if other < CELL => format!("cell {other}"),
                _ => String::new(),
            };
            (left..=right).map(cell).collect::<Vec<_>>().join("\t")
        };
        (from / 3..=to / 3).map(row).collect::<Vec<_>>().join("\n")
    }

    fn cell_key(&mut self, chord: Chord, clipboard: &mut String) {
        let column = self.caret % 3;
        self.caret = match chord {
            Chord::Copy if self.copies_after > 0 => {
                self.copies_after -= 1;
                return;
            }
            Chord::Copy => {
                *clipboard = self.cells();
                return;
            }
            Chord::Up(_) => column,
            Chord::Down(_) => 27 + column,
            Chord::Home | Chord::Words(_) => self.caret - column,
            Chord::Back(times) => self.caret - column.min(times),
            Chord::Forth(_) => self.caret + usize::from(column < 2),
            // From the cell that was chosen, not the last of the range.
            Chord::Right => self.anchor + usize::from(self.anchor % 3 < 2),
        };
        if chord == Chord::Right {
            self.anchor = self.caret;
        }
    }

    fn key(&mut self, chord: Chord, clipboard: &mut String) {
        if self.kind == Kind::Cells {
            return self.cell_key(chord, clipboard);
        }
        if self.kind == Kind::TerminalSelected && chord == Chord::Copy {
            *clipboard = self.text.iter().collect();
        }
        if matches!(self.kind, Kind::Terminal | Kind::TerminalSelected) {
            if !matches!(chord, Chord::Up(_) | Chord::Down(_) | Chord::Copy) {
                self.program.push(chord);
            }
            return;
        }
        if chord != Chord::Copy {
            self.to_go = self.behind;
        } else if self.to_go > 0 {
            self.to_go -= 1;
            return;
        }
        match chord {
            Chord::Up(_) if matches!(self.kind, Kind::NoPages | Kind::Qt | Kind::QtPassword) => {}
            Chord::Home => self.caret = 0,
            Chord::Up(times) => self.caret = self.caret.saturating_sub(times * self.page),
            Chord::Down(times) => {
                self.caret = (self.caret + times * self.page).min(self.text.len())
            }
            Chord::Copy if matches!(self.kind, Kind::Password | Kind::QtPassword) => {}
            Chord::Copy => {
                if self.caret != self.anchor && self.halfway > 0 {
                    self.halfway -= 1;
                    *clipboard = self.selected().chars().last().into_iter().collect();
                } else if self.caret != self.anchor {
                    *clipboard = self.selected();
                } else if self.kind == Kind::LeavesCaret {
                    // KDE's text editor takes the caret to the line's start.
                    *clipboard = self.text.iter().collect::<String>() + "\n";
                    self.caret = 0;
                    self.anchor = 0;
                } else if self.kind == Kind::CopiesLine {
                    *clipboard = self.text.iter().collect::<String>() + "\n";
                } else if self.kind == Kind::CopiesBareLine {
                    let text: String = self.text.iter().collect();
                    let from = text[..].rfind('\n').map_or(0, |at| at + 1);
                    *clipboard = text[from..].into();
                }
            }
            Chord::Right => {
                let end = match self.kind {
                    Kind::LeavesCaret | Kind::Writer => self.caret,
                    _ => self.caret.max(self.anchor),
                };
                self.caret = if self.caret == self.anchor || self.kind == Kind::Writer {
                    (end + 1).min(self.text.len())
                } else {
                    end
                };
                self.anchor = self.caret;
            }
            Chord::Words(times) => (0..times).for_each(|_| self.caret = self.word_back()),
            Chord::Back(times) => self.caret = self.caret.saturating_sub(times),
            Chord::Forth(times) => self.caret = (self.caret + times).min(self.text.len()),
        }
    }
}

impl Desk for Stand {
    fn window(&self) -> Option<Window> {
        Some(Window {
            id: self.window.get().to_string(),
            class: "app".into(),
            process: self.process,
        })
    }

    fn toolkit(&self, _: &Window) -> Toolkit {
        match self.app.borrow().kind {
            Kind::Qt | Kind::QtPassword => Toolkit::Qt,
            Kind::LeavesCaret | Kind::Writer => Toolkit::LeavesCaret,
            _ => Toolkit::Other,
        }
    }

    fn allowed(&self) -> bool {
        self.allowed.get()
    }

    fn send(&self, chords: &[Chord]) -> bool {
        let step = self.step.get();
        let held = self.held_at == Some(step);
        self.step();
        for (index, chord) in chords[..if held { 1 } else { chords.len() }]
            .iter()
            .enumerate()
        {
            let mut app = self.app.borrow_mut();
            match app.slow.is_zero() {
                true => app.key(*chord, &mut self.clipboard.borrow_mut()),
                false => {
                    let due = self.clock.get() + app.slow;
                    app.coming.push_back((due, Some(*chord)));
                }
            }
            drop(app);
            if self.typed_in == Some((step, index + 1)) {
                self.app.borrow_mut().put_in("x");
            }
        }
        !held
    }

    fn put(&self, text: &str) -> bool {
        // As slow as the machine is, in the measure VOCO's own copies are.
        let slow = self.app.borrow().slow;
        if !slow.is_zero() {
            self.sleep(slow / 6);
        }
        *self.clipboard.borrow_mut() = text.into();
        true
    }

    fn get(&self) -> Option<String> {
        Some(self.clipboard.borrow().clone())
    }

    fn paste(&self, text: &str, last: &mut dyn FnMut() -> bool) -> Result<(), PasteFailure> {
        self.put(text);
        if !last() {
            return Err(PasteFailure::NotSent);
        }
        let step = self.step.get();
        self.pasted_at.set(self.pasted_at.get().or(Some(step)));
        self.step();
        let mut app = self.app.borrow_mut();
        if !app.slow.is_zero() {
            let due = self.clock.get() + app.slow;
            app.coming.push_back((due, None));
        } else if !app.ignores_paste {
            match app.late {
                0 => app.put_in(text),
                late => app.waiting.push(late),
            }
        }
        Ok(())
    }

    fn sleep(&self, time: Duration) {
        // An app reads a paste once it gets to it, from the clipboard of then.
        let mut app = self.app.borrow_mut();
        app.to_go = 0;
        let mut due = 0;
        app.waiting.retain_mut(|left| {
            *left -= 1;
            due += usize::from(*left == 0);
            *left > 0
        });
        for _ in 0..due {
            let text = self.clipboard.borrow().clone();
            app.put_in(&text);
        }
        self.clock.set(self.clock.get() + time);
        let clipboard = &mut self.clipboard.borrow_mut();
        loop {
            let next = app.coming.front().map(|(due, _)| *due);
            let read = app.reading.filter(|at| next.is_none_or(|next| *at <= next));
            if read.or(next).is_none_or(|due| due > self.clock.get()) {
                break;
            }
            if read.is_some() {
                app.reading = None;
                app.pastes += 1;
                app.put_in(clipboard);
                continue;
            }
            match app.coming.pop_front().unwrap() {
                (_, Some(chord)) => app.key(chord, clipboard),
                (due, None) => app.reading = Some(due + app.apart),
            }
        }
    }

    fn taken(&self, limit: Duration) -> Option<bool> {
        if self.app.borrow().apart.is_zero() {
            return None;
        }
        let (asked, before) = (self.clock.get(), self.app.borrow().pastes);
        while self.app.borrow().pastes == before && self.clock.get() - asked < limit {
            self.sleep(POLL);
        }
        Some(self.app.borrow().pastes > before)
    }

    fn clock(&self) -> Duration {
        self.clock.get()
    }
}

const FIELDS: [Kind; 6] = [
    Kind::Copies,
    Kind::CopiesLine,
    Kind::HidesSpace,
    Kind::Qt,
    Kind::LeavesCaret,
    Kind::Writer,
];
const BY_ONE: [Kind; 2] = [Kind::LeavesCaret, Kind::Writer];

#[test]
fn a_field_that_shares_nothing_is_fixed_by_keys() {
    for kind in FIELDS {
        for (before, after) in [("", ""), ("Dear Sam, ", ""), ("One\nTwo ", " Best, Al")] {
            let stand = Stand::new(kind, &format!("{before}{PASTED}"), after);
            let outcome = stand.fix();
            let method = Method::Keys;
            assert_eq!(outcome, FieldOutcome::Changed { method }, "{kind:?}");
            assert_eq!(stand.text(), format!("{before}{FIXED}{after}"), "{kind:?}");
            let app = stand.app.borrow();
            assert_eq!(app.caret, app.anchor, "{kind:?} is left selected");
            let end = before.chars().count() + FIXED.chars().count();
            assert_eq!(app.caret, end, "{kind:?}");
            // The person's own text isn't what stays on the clipboard.
            assert_eq!(*stand.clipboard.borrow(), FIXED);
        }
    }
}

#[test]
fn a_dictation_longer_than_a_page_is_read_page_by_page() {
    for kind in FIELDS {
        let stand = Stand::new(kind, &format!("Dear Sam, {PASTED}"), "");
        stand.app.borrow_mut().page = 9;
        let method = Method::Keys;
        assert_eq!(stand.fix(), FieldOutcome::Changed { method }, "{kind:?}");
    }
}

#[test]
fn a_terminal_or_a_password_gets_no_key_that_does_anything() {
    let shell = Stand::new(Kind::Terminal, &format!("$ echo {PASTED}"), "");
    assert_eq!(shell.fix(), refused(Refusal::NotShared));
    assert!(shell.app.borrow().program.is_empty());
    for kind in [Kind::Password, Kind::QtPassword, Kind::NoPages] {
        let field = Stand::new(kind, PASTED, "");
        assert_eq!(field.fix(), refused(Refusal::NotShared), "{kind:?}");
        assert_eq!(field.text(), PASTED);
        let app = field.app.borrow();
        assert_eq!(app.caret, app.anchor, "{kind:?} is left selected");
        assert_eq!(*field.clipboard.borrow(), PASTED);
    }
}

/// Wherever the caret stands in it: what stays selected goes with the next key.
#[test]
fn a_password_is_left_with_nothing_selected() {
    for at in 0..=PASTED.len() {
        let (before, after) = PASTED.split_at(at);
        let field = Stand::new(Kind::QtPassword, before, after);
        assert_eq!(field.fix(), refused(Refusal::NotShared));
        let app = field.app.borrow();
        assert_eq!(app.caret, app.anchor, "{at}");
        // At the very start the caret ends up behind the first character:
        // nothing tells that from the end, where a dictation leaves it.
        assert_eq!(app.caret, at.max(1), "{at}");
    }
}

/// What the person selected in a terminal on a page copies again and again, and
/// may be the dictation: nothing says then that it isn't a terminal.
#[test]
fn a_dictation_selected_in_a_terminal_gets_no_key_that_does_anything() {
    for before in ["", "$ echo "] {
        let shell = Stand::new(Kind::TerminalSelected, &format!("{before}{PASTED}"), "");
        assert_eq!(shell.fix(), refused(Refusal::NotShared));
        assert!(shell.app.borrow().program.is_empty());
    }
}

/// CodeMirror's line without its break can't be told from that where the line
/// is all of the text; with another line before it, it can.
#[test]
fn an_editor_that_copies_its_bare_line_is_fixed_where_it_shows_more() {
    let method = Method::Keys;
    let two = Stand::new(Kind::CopiesBareLine, &format!("One\nTwo {PASTED}"), "");
    assert_eq!(two.fix(), FieldOutcome::Changed { method });
    assert_eq!(two.text(), format!("One\nTwo {FIXED}"));
    let one = Stand::new(Kind::CopiesBareLine, &format!("Two {PASTED}"), "");
    assert_eq!(one.fix(), refused(Refusal::NotShared));
    let app = one.app.borrow();
    assert_eq!((app.caret, app.anchor), (app.text.len(), app.text.len()));
}

/// A cell's column ends with the dictation, as a text would.
#[test]
fn cells_on_a_page_refuse_and_keep_what_they_hold() {
    // The first copy may come too late to say that something is chosen.
    for copies_after in 0..2 {
        let sheet = Stand::new(Kind::Cells, PASTED, "");
        {
            let mut app = sheet.app.borrow_mut();
            (app.caret, app.anchor, app.copies_after) = (CELL, CELL, copies_after);
        }
        assert_eq!(sheet.fix(), refused(Refusal::Cells), "{copies_after}");
        assert_eq!(sheet.text(), PASTED);
    }
}

#[test]
fn a_window_that_cant_be_placed_gets_no_key() {
    let mut stand = Stand::new(Kind::Copies, PASTED, "");
    stand.process = None;
    assert_eq!(stand.fix(), refused(Refusal::UnknownWindow));
    assert_eq!(stand.step.get(), 0);
}

#[test]
fn a_caret_elsewhere_or_a_selection_refuses_and_changes_nothing() {
    for kind in FIELDS {
        let typed = Stand::new(kind, &format!("{PASTED}ok"), "");
        assert_eq!(typed.fix(), refused(Refusal::Moved), "{kind:?}");
        let moved = Stand::new(kind, "Meet me at the beach on Fri", "day. ");
        assert_eq!(moved.fix(), refused(Refusal::Moved), "{kind:?}");
        let app = moved.app.borrow();
        assert_eq!((app.caret, app.anchor), (27, 27), "{kind:?}");
        let selected = Stand::new(kind, PASTED, "");
        selected.app.borrow_mut().caret -= 6;
        assert_eq!(selected.fix(), refused(Refusal::Selection), "{kind:?}");
        assert_eq!(selected.text(), PASTED);
    }
}

/// On a busy machine an editor may follow the page's selection only after the
/// question's copy.
#[test]
fn an_editor_that_follows_late_is_still_asked_and_fixed() {
    for kind in [Kind::Copies, Kind::CopiesLine] {
        for behind in 1..COPIES {
            let stand = Stand::new(kind, &format!("Dear Sam, {PASTED}"), " Best, Al");
            stand.app.borrow_mut().behind = behind;
            let method = Method::Keys;
            assert_eq!(stand.fix(), FieldOutcome::Changed { method }, "{behind}");
            assert_eq!(stand.text(), format!("Dear Sam, {FIXED} Best, Al"));
            // Typed after, or the caret elsewhere: nothing was lost.
            for (before, after) in [(format!("{PASTED}ok"), ""), (PASTED[..27].into(), "day. ")] {
                let stand = Stand::new(kind, &before, after);
                stand.app.borrow_mut().behind = behind;
                assert_eq!(stand.fix(), refused(Refusal::Moved), "{kind:?} {behind}");
                assert_eq!(stand.text(), format!("{before}{after}"));
            }
        }
    }
}

/// It may fall behind at any moment, and then nothing is unsure either.
#[test]
fn an_editor_that_falls_behind_midway_is_asked_again() {
    for kind in [Kind::Copies, Kind::CopiesLine] {
        for at in 0..12 {
            for (typed, outcome) in [
                (
                    "",
                    FieldOutcome::Changed {
                        method: Method::Keys,
                    },
                ),
                ("ok", refused(Refusal::Moved)),
            ] {
                for halfway in [0, 1] {
                    let text = format!("Dear Sam, {PASTED}{typed}");
                    let mut stand = Stand::new(kind, &text, "");
                    stand.moment = Some((
                        at,
                        Box::new(move |app, _, _| match halfway {
                            0 => app.behind = 1,
                            _ => app.halfway = 1,
                        }),
                    ));
                    assert_eq!(stand.fix(), outcome, "{kind:?} {at} {typed} {halfway}");
                }
            }
        }
    }
}

/// At every step the person presses a key, turns to another window or locks
/// the screen. VOCO may refuse or be unsure. It never says a wrong text is
/// right, and never loses a word outside the ones it had selected.
#[test]
fn whatever_happens_meanwhile_is_never_reported_as_right() {
    let (mut endings, mut mended) = ([0; 3], 0);
    for kind in FIELDS {
        for at in 0..30 {
            for what in 0..3 {
                let mut stand = Stand::new(kind, &format!("Dear Sam, {PASTED}"), "");
                stand.moment = Some((
                    at,
                    Box::new(move |app, window, allowed| match what {
                        0 => app.put_in("x"),
                        1 => window.set(2),
                        _ => allowed.set(false),
                    }),
                ));
                let outcome = stand.fix();
                let text = stand.text().replace("  ", " ");
                let right = text.trim_end() == format!("Dear Sam, {FIXED}").trim_end();
                match outcome {
                    FieldOutcome::Changed { .. } => {
                        endings[0] += 1;
                        // A key that lands after the last reading is typed text.
                        let typed = text.replace('x', "");
                        let kept = typed.trim_end() == format!("Dear Sam, {FIXED}").trim_end();
                        assert!(right || what == 0 && kept, "{kind:?} {at}: {text:?}");
                    }
                    FieldOutcome::Refused { reason } => {
                        endings[1] += 1;
                        let typed = text.replace('x', "");
                        assert_eq!(
                            typed.trim_end(),
                            format!("Dear Sam, {PASTED}").trim_end(),
                            "{kind:?} {at} {what} {reason:?}"
                        );
                    }
                    FieldOutcome::Uncertain { detail } => {
                        endings[2] += 1;
                        if detail == MENDED {
                            mended += 1;
                            let kept = text.replacen('x', "", 1).replace("  ", " ");
                            let whole = [PASTED, FIXED].map(|text| format!("Dear Sam, {text}"));
                            let whole = whole.iter().any(|text| text.trim_end() == kept.trim_end());
                            assert!(whole, "{kind:?} {at} {text:?}");
                        } else if what == 0 {
                            // Typed words stand somewhere among them, and none is gone.
                            let kept = text.replace('x', "").replace("  ", " ");
                            let whole = [PASTED, FIXED].map(|text| format!("Dear Sam, {text}"));
                            let whole = whole.iter().any(|text| text.trim_end() == kept.trim_end());
                            // Where a copy of nothing moves the caret, VOCO can't
                            // look whether the words may go back.
                            assert!(
                                whole || BY_ONE.contains(&kind),
                                "{kind:?} {at} {detail} {text:?}"
                            );
                        }
                    }
                }
            }
        }
    }
    assert!(endings.iter().all(|count| *count > 0), "{endings:?}");
    assert!(mended > 0);
}

/// A key pressed within a run may replace what is selected just then. VOCO
/// calls the text fixed only where none of it is lost, but for the space that
/// an editor doesn't draw. In the last run of all nothing could show it: there
/// the run going out as one piece is what lets no key in
/// (chord_keys::tests::a_page_is_selected_copied_and_let_go_of_in_one_piece).
#[test]
fn a_key_within_a_run_is_never_called_right_with_the_text_gone() {
    let (mut lost, mut mended) = (0, 0);
    for kind in FIELDS {
        for step in 0..30 {
            for index in 1..5 {
                let mut stand = Stand::new(kind, &format!("Dear Sam, {PASTED}"), "");
                stand.typed_in = Some((step, index));
                let outcome = stand.fix();
                let text = stand.text().replace("  ", " ");
                let whole = text.contains("Dear Sam, Meet me at the");
                lost += usize::from(!whole);
                if outcome == uncertain(MENDED) {
                    mended += 1;
                    let kept = text.replacen('x', "", 1).replace("  ", " ");
                    let whole = [PASTED, FIXED].map(|text| format!("Dear Sam, {text}"));
                    let whole = whole.iter().any(|text| text.trim_end() == kept.trim_end());
                    assert!(whole, "{kind:?} {step} {index} {text:?}");
                }
                if matches!(outcome, FieldOutcome::Changed { .. }) {
                    let fixed = format!("Dear Sam, {FIXED}");
                    let typed = text.replace('x', "").replace("  ", " ");
                    let whole = match kind {
                        Kind::HidesSpace => typed.trim_end() == fixed.trim_end(),
                        _ => typed == fixed,
                    };
                    let last = step + 1 == stand.step.get();
                    assert!(whole || last, "{kind:?} {step} {index} {text:?}");
                }
                // Nor is it said that nothing changed.
                if matches!(outcome, FieldOutcome::Refused { .. }) {
                    assert!(
                        text.replace('x', "") == format!("Dear Sam, {PASTED}"),
                        "{kind:?} {step} {index} {outcome:?} {text:?}"
                    );
                }
            }
        }
    }
    // A page that went within a run goes back only soon after: later the same
    // sight may be another, empty field.
    assert!(lost > 0 && mended > lost, "{lost} {mended}");
}

/// A modifier that goes down within a run ends it there, perhaps with a page
/// selected.
#[test]
fn a_run_cut_short_leaves_nothing_selected() {
    for kind in FIELDS {
        for at in 0..30 {
            let mut stand = Stand::new(kind, &format!("Dear Sam, {PASTED}"), "");
            stand.held_at = Some(at);
            let outcome = stand.fix();
            let app = stand.app.borrow();
            let selected = app.caret.abs_diff(app.anchor);
            assert_eq!(selected, 0, "{kind:?} {at} {outcome:?}");
            if matches!(outcome, FieldOutcome::Refused { .. }) {
                assert_eq!(
                    app.text.iter().collect::<String>(),
                    format!("Dear Sam, {PASTED}")
                );
            }
        }
    }
}

#[test]
fn a_paste_that_comes_late_never_lands_on_the_page() {
    for kind in FIELDS {
        for late in [1, 3, 20, 60, 150] {
            let stand = Stand::new(kind, &format!("Dear Sam, {PASTED}"), "");
            stand.app.borrow_mut().late = late;
            let outcome = stand.fix();
            let text = stand.text().replace("  ", " ");
            assert!(text.starts_with("Dear Sam, Meet me at the"), "{text:?}");
            if outcome
                == (FieldOutcome::Changed {
                    method: Method::Keys,
                })
            {
                assert_eq!(text.trim_end(), format!("Dear Sam, {FIXED}").trim_end());
            }
        }
    }
}

#[test]
fn an_app_that_takes_no_paste_is_never_called_fixed() {
    for kind in FIELDS {
        let stand = Stand::new(kind, &format!("Dear Sam, {PASTED}"), "");
        stand.app.borrow_mut().ignores_paste = true;
        assert!(matches!(stand.fix(), FieldOutcome::Uncertain { .. }));
        assert_eq!(stand.text(), format!("Dear Sam, {PASTED}"));
        let app = stand.app.borrow();
        assert_eq!(app.caret, app.anchor, "{kind:?} is left selected");
    }
}

#[test]
fn a_copy_ends_with_the_pasted_text_as_editors_copy_it() {
    assert_eq!(
        before("Dear Sam, at the pier. ", "at the pier. "),
        Some("Dear Sam, ")
    );
    assert_eq!(
        before("Dear Sam, at the pier.\n", "at the pier. "),
        Some("Dear Sam, ")
    );
    assert_eq!(before("at the pier. x", "at the pier. "), None);
    assert_eq!(before("at the pier", "at the pier. "), None);
    assert!(is("at the pier.", "at the pier. "));
    assert!(!is("look at the pier.", "at the pier. "));
}

#[test]
fn the_text_written_again_begins_and_ends_with_a_word() {
    for (pasted, fixed, start, tail) in [
        ("at the beach on", "at the pier on", 7, 7),
        // The change begins inside a word.
        ("see the beaches", "see the beach", 13, 8),
        // Only a space would be left.
        ("one two three", "one two", 7, 4),
        ("two one", "one", 0, 0),
    ] {
        assert_eq!(tail_start(pasted, fixed, start), tail, "{pasted:?}");
    }
}

/// A key pressed between VOCO's runs costs no word: it replaces the words VOCO
/// had selected at most, and those are written again. The one thing it can take
/// is text after the caret, for the moment until VOCO knows that this is a
/// field: Shift+Page Down has it selected.
#[test]
fn a_key_between_runs_costs_no_text() {
    let mut mended = 0;
    for kind in FIELDS {
        for after in ["", " Best, Al"] {
            for at in 0..30 {
                for key in ["x", "Backspace"] {
                    let mut stand = Stand::new(kind, &format!("Dear Sam, {PASTED}"), after);
                    stand.moment = Some((
                        at,
                        Box::new(move |app, _, _| {
                            if key == "Backspace" && app.caret == app.anchor {
                                app.anchor -= 1;
                            }
                            app.put_in(if key == "x" { "x" } else { "" });
                        }),
                    ));
                    let outcome = stand.fix();
                    let text = stand.text();
                    mended += usize::from(outcome == uncertain(MENDED));
                    let kept = text.replacen('x', "", 1).replace("  ", " ");
                    let whole = [PASTED, FIXED].iter().any(|text| {
                        let whole = format!("Dear Sam, {text}{after}").replace("  ", " ");
                        // Backspace takes what it takes when no fix runs.
                        whole == kept
                            || key == "Backspace"
                                && (0..whole.len()).any(|gone| {
                                    let mut one = whole.clone();
                                    one.remove(gone);
                                    one.replace("  ", " ") == kept
                                })
                    });
                    // Where a space doesn't show, how much a key deleted can't be said.
                    let whole = whole || kind == Kind::HidesSpace && key == "Backspace";
                    let known = after.is_empty()
                        || matches!(kind, Kind::Qt | Kind::LeavesCaret | Kind::Writer);
                    assert!(
                        whole || !known && at == 2,
                        "{kind:?} {after:?} {at} {key} {outcome:?} {text:?}"
                    );
                    if matches!(outcome, FieldOutcome::Changed { .. }) {
                        assert!(
                            text.contains("at the pier on"),
                            "{kind:?} {at} {key} {text:?}"
                        );
                    }
                }
            }
        }
    }
    assert!(mended > 0);
}

/// The person clicks elsewhere in the text or in another field of the window,
/// and types there at once or not. VOCO writes nothing there, but for a click
/// just as the paste's keys go out.
#[test]
fn a_click_elsewhere_gets_nothing_of_the_fix() {
    const OTHER: usize = 1000;
    for kind in FIELDS {
        let whole = Stand::new(kind, &format!("Dear Sam, {PASTED}"), " Best, Al");
        whole.fix();
        let paste = whole.pasted_at.get();
        for at in (0..whole.step.get()).filter(|at| Some(*at) != paste) {
            for place in [0, 5, 25, 38, 100, OTHER, OTHER + 1] {
                for typed in ["", "x"] {
                    // Nobody gets to an empty field and types in no time.
                    if place == OTHER && !typed.is_empty() {
                        continue;
                    }
                    let mut stand = Stand::new(kind, &format!("Dear Sam, {PASTED}"), " Best, Al");
                    stand.moment = Some((
                        at,
                        Box::new(move |app, _, _| {
                            match place {
                                OTHER => app.text = Vec::new(),
                                0..OTHER => {}
                                _ => app.text = "Shopping list: milk ".chars().collect(),
                            }
                            app.caret = place.min(app.text.len());
                            app.anchor = app.caret;
                            app.put_in(typed);
                        }),
                    ));
                    let outcome = stand.fix();
                    let text = stand.text();
                    let kept = text.replacen('x', "", 1);
                    let fine = match place {
                        OTHER => kept.is_empty(),
                        0..OTHER => [PASTED, FIXED]
                            .iter()
                            .any(|text| kept == format!("Dear Sam, {text} Best, Al")),
                        _ => kept == "Shopping list: milk ",
                    };
                    assert!(fine, "{kind:?} {at} {place} {typed:?} {outcome:?} {text:?}");
                }
            }
        }
    }
}

/// The caret stands before all of the text, or near its start: no step back
/// goes there, so the way back from one selects what follows, which the next
/// dictation would replace.
#[test]
fn a_caret_near_the_start_leaves_nothing_selected() {
    for kind in FIELDS {
        for text in [format!("Dear Sam, {PASTED}"), "ab".into(), "\nab".into()] {
            for at in 0..4.min(text.chars().count()) {
                let (before, after) = text.split_at(at);
                let stand = Stand::new(kind, before, after);
                let outcome = stand.fix();
                if BY_ONE.contains(&kind) {
                    assert_eq!(outcome, refused(Refusal::Moved), "{kind:?} {text:?} {at}");
                }
                let app = stand.app.borrow();
                assert_eq!(app.caret, app.anchor, "{kind:?} {text:?} {at}");
                assert_eq!(app.caret, at, "{kind:?} {text:?}");
            }
        }
    }
}

/// A key that overtakes the paste moves the caret, and the words go in there, or
/// over what it selected.
#[test]
fn no_key_overtakes_a_paste_the_app_still_reads() {
    for kind in FIELDS {
        for (slow, apart) in (70..9000)
            .step_by(430)
            .flat_map(|slow| [20, 200, 900, 7000].map(|apart| (slow, apart)))
        {
            // One that answers keys all the while takes no paste, it seems then.
            if slow + apart > 5000 && !BY_ONE.contains(&kind) {
                continue;
            }
            let before = format!("Dear Sam, {PASTED}");
            let stand = Stand::new(kind, &before, " Best, Al");
            {
                let mut app = stand.app.borrow_mut();
                app.slow = Duration::from_millis(slow);
                app.apart = Duration::from_millis(apart);
            }
            let outcome = stand.fix();
            stand.sleep(Duration::from_secs(30));
            let what = format!("{kind:?} {slow} {apart} {outcome:?}");
            let spaced = |text: String| text.replace("  ", " ");
            let whole = spaced(format!("{before} Best, Al"));
            let text = spaced(stand.text());
            let right = text == whole.replacen("beach", "pier", 1);
            assert!(right || text == whole, "{what} left {text:?}");
            if let FieldOutcome::Changed { .. } = outcome {
                assert!(right, "{what}");
            }
        }
    }
}

/// An app may take seconds to copy, and a copy VOCO no longer waited for comes
/// as if it answered a later question. No text is lost and nothing stays
/// selected, which the next dictation would replace. Up to 1.5 s, the text is
/// fixed or VOCO knows why not.
#[test]
fn however_slow_an_app_is_nothing_stays_selected() {
    for kind in FIELDS {
        for slow in (0..12000).step_by(70) {
            for (before, after) in [
                (format!("Dear Sam, {PASTED}"), " Best, Al"),
                (PASTED.into(), " Best, Al. More of it than VOCO steps back."),
                (format!("{PASTED}ok"), " Best, Al"),
                ("Meet me at the beach on Fri".into(), "day. "),
                ("Me".into(), "et me at the beach on Friday. "),
                (String::new(), PASTED),
            ] {
                let stand = Stand::new(kind, &before, after);
                stand.app.borrow_mut().slow = Duration::from_millis(slow);
                let outcome = stand.fix();
                // What VOCO sent last is still to come.
                stand.sleep(Duration::from_secs(20));
                let what = format!("{kind:?} {slow} {before:?} {outcome:?}");
                let spaced = |text: String| text.replace("  ", " ");
                let whole = spaced(format!("{before}{after}"));
                let right = whole.replacen("beach", "pier", 1);
                let text = spaced(stand.text());
                let there = before.ends_with(PASTED);
                assert!(
                    text == whole || there && text == right,
                    "{what} left {text:?}"
                );
                // An app this slow is given up. Only by single characters does the
                // caret come back all the same, but for the text's very start.
                let by_one = BY_ONE.contains(&kind) && !before.is_empty();
                if slow > 2400 && !by_one {
                    continue;
                }
                let app = stand.app.borrow();
                assert_eq!(app.caret, app.anchor, "{what} is left selected");
                if slow <= 1500 && !before.is_empty() {
                    let method = Method::Keys;
                    match there {
                        true => assert_eq!(outcome, FieldOutcome::Changed { method }, "{what}"),
                        false => assert_eq!(outcome, refused(Refusal::Moved), "{what}"),
                    }
                }
            }
        }
    }
}
