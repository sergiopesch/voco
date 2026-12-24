//! Fixing text in an app that shares none of it, with keys and the clipboard.
//!
//! Firefox, and most browsers and editors where the desktop's accessibility is
//! off, tell VOCO nothing (fix_field.rs refuses them). There this module asks
//! the field itself: it selects back from the caret, lets the app publish what
//! it selected, and goes on only when that ends exactly with what VOCO pasted.
//!
//! Two chords carry the question, Shift+Page Up and Ctrl+Insert, because a
//! terminal in a web page (xterm.js) keeps both to itself: the first scrolls it
//! and the second copies its own selection, so neither reaches the program
//! inside. Shift+Left, Shift+Home and the rest do reach it, and in a shell
//! Shift+Left types a "D". So no other key goes out until a selection came
//! back that ends with the pasted text, which no terminal and no password
//! field can answer. An app with a terminal of its own gets not even those
//! two: `window` names the window the keys go to, and focused_window.rs knows
//! a terminal by the pseudo-terminal its process holds. Qt's own fields aren't
//! web pages and get Shift+Home and Right at once: there Shift+Page Up stays in
//! its column, so in a short text it selects nothing.
//!
//! Then the words from the change to the caret are selected, read back, and
//! pasted over; and the text before the caret is read once more before the fix
//! counts. The paste is always over a selection that was read back as exactly
//! the old words, so at worst they are written again as they were.
//!
//! In KDE's text editor and LibreOffice, Right leaves a selection at its start
//! and the caret would stay there. Both are windows of their own, never a web
//! page, so there VOCO selects back by single characters, as many as it pasted,
//! and comes back with as many the other way. A copy with nothing selected
//! copies the line in KDE's and takes the caret to its start, so there VOCO
//! copies only what it selected.
//!
//! What is selected is what the next key the person presses replaces. So a page
//! is only ever selected within one run of keys that also lets go of it, a few
//! milliseconds, and only the words VOCO is about to write again are held.
//! Where a key took them all the same, VOCO knows what stood there and writes
//! it again after what the person typed (`mend`).
//!
//! An app takes the keys in order, but may be late. So an answer counts only as
//! what no earlier question could have copied (`read_past`), and what is on the
//! clipboard until a paste has come does no harm where it is pasted (`pending`).

use std::cell::{Cell, RefCell};
use std::time::Duration;

use crate::correction::Edit;
use crate::fix_field::{FieldOutcome, Method, PasteFailure, Refusal};
use crate::focused_window::{Toolkit, Window};

/// The keys this module may ask for. Nothing here can submit, delete or cut.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub(crate) enum Chord {
    /// Shift+Page Up, so many times: selects back, or scrolls a terminal.
    Up(usize),
    /// Shift+Page Down, so many times: takes that back where VOCO doesn't know
    /// yet that it is a field.
    Down(usize),
    /// Shift+Home, only for Qt: selects on, back to the line's start.
    Home,
    /// Ctrl+Insert: copies the selection, and never interrupts a program.
    Copy,
    /// Right: puts the caret back at the selection's end.
    Right,
    /// Ctrl+Shift+Left, so many times.
    Words(usize),
    /// Shift+Left, so many times.
    Back(usize),
    /// Shift+Right, so many times.
    Forth(usize),
}

/// The desktop as this module uses it, so tests can stand in for an app.
pub(crate) trait Desk {
    /// The window the keys go to now.
    fn window(&self) -> Option<Window>;
    /// What that window's process is made with.
    fn toolkit(&self, window: &Window) -> Toolkit {
        window.toolkit()
    }
    /// Whether the fix may still act: no lock since it was asked for.
    fn allowed(&self) -> bool;
    /// Sends the chords in one run, once no modifier is held. False when they
    /// didn't all go out.
    fn send(&self, chords: &[Chord]) -> bool;
    /// Puts `text` on the clipboard. False when it isn't there.
    fn put(&self, text: &str) -> bool;
    /// The clipboard's text.
    fn get(&self) -> Option<String>;
    /// VOCO's own paste, whose keys go out only when `last` says so. Returns
    /// once the app has had time to read it.
    fn paste(&self, text: &str, last: &mut dyn FnMut() -> bool) -> Result<(), PasteFailure>;
    /// Waits until the app has taken that paste's text, for `limit` at most:
    /// whether it has, or None where nothing tells.
    fn taken(&self, _limit: Duration) -> Option<bool> {
        None
    }
    /// Time since some moment, and waiting, so a test needn't wait.
    fn clock(&self) -> Duration;
    fn sleep(&self, time: Duration);
}

/// What the clipboard holds before a question, so an answer is never a text left
/// over from before. No dictation is only a space, and one does no harm where
/// someone pastes it.
const BLANK: &str = " ";
const LEFT: &str = "words may still be selected";
const CHANGED: &str = "the text changed while it was selected";
const AT_THE_START: &str = "a key may have replaced the last character";
const LOST: &str = "a key may have replaced what the question selected";
const POLL: Duration = Duration::from_millis(12);
/// How long an app gets to copy with nothing selected, which most never do. At
/// first, longer: what the person had selected must show, since a terminal on a
/// web page with the dictation selected looks like a field where it copies later.
const NO_ANSWER: Duration = Duration::from_millis(140);
const FIRST_ANSWER: Duration = Duration::from_millis(250);
/// How long a copy may take, where VOCO doesn't know the app's pace yet, and at
/// least and at most where it does: some times what the app took before.
const ANSWER: Duration = Duration::from_millis(600);
const QUICKEST: Duration = Duration::from_millis(300);
const SLOWEST: Duration = Duration::from_millis(2500);
const TIMES: u32 = 8;
/// How many copies give an editor time, within a run, to follow the page's
/// selection: no key of the person's can come between them.
const COPIES: usize = 3;
/// An answer that no longer changes for this long is the whole one.
const CALM: Duration = Duration::from_millis(40);
/// An editor that keeps a selection of its own, as Slate and CKEditor, takes up
/// to this long to follow the page's. Before it has, it may undo what is
/// selected next, and a paste goes to where its own selection was.
const FOLLOWS: Duration = Duration::from_millis(120);
/// How often the paste is waited for, and the text read again after it.
const PASTE_TRIES: usize = 8;
const READ_TRIES: usize = 4;
const TRY_AGAIN: Duration = Duration::from_millis(150);
/// How long an app gets to take the text of a paste.
const TAKES: Duration = Duration::from_secs(5);
/// How many pages back the pasted text may reach.
const PAGES: usize = 16;
/// How often the selection is corrected before VOCO gives up.
const PLACE_TRIES: usize = 8;
/// How often an app that must answer is asked, which may only be slow.
const ASKED_TWICE: usize = 2;
/// The most steps by single characters in one correction.
const MAX_STEPS: usize = 60;
/// The most characters selected one by one, where nothing else comes back.
const MAX_BY_ONE: usize = 1200;
/// The most a person may have typed over the words VOCO puts back.
const TYPED_OVER: usize = 4;
/// The most characters that copy for the last two steps, where one is an emoji.
const MAX_END: usize = 12;
/// How much of the text before those words must show, to know it for theirs.
const SHOWN: usize = 12;
/// So many characters back it is read, where they are selected one by one.
const LOOK_BACK: usize = 40;
/// So soon after VOCO read its words before the caret, the caret is still there:
/// to click in another field and type takes longer.
const SOON: Duration = Duration::from_millis(700);
/// A key replaced words that VOCO had selected, and VOCO wrote them again.
pub(crate) const MENDED: &str = "a key replaced words, which were put back";

fn plain(text: &str) -> String {
    text.replace('\u{a0}', " ").replace("\r\n", "\n")
}

/// One step passes one character only in plain text.
fn plain_step(c: char) -> bool {
    c < '\u{300}' || ('\u{2010}'..='\u{2026}').contains(&c)
}

/// What stands before `pasted` in the copied text that ends with it. A rich
/// editor may end a copy with a line, or leave out a space it doesn't draw at
/// the end of one.
fn before<'a>(copied: &'a str, pasted: &str) -> Option<&'a str> {
    let copied = copied.trim_end_matches('\n');
    copied
        .strip_suffix(pasted)
        .or_else(|| copied.strip_suffix(pasted.strip_suffix(' ')?))
}

/// Whether the copied text is exactly `words`, by the same rules.
fn is(copied: &str, words: &str) -> bool {
    before(copied, words) == Some("")
}

/// Where the text to write again begins in the pasted text: at the start of
/// the word the change begins in, or of the one before when only a space would
/// be left.
fn tail_start(pasted: &str, fixed: &str, start: usize) -> usize {
    let mut at = start.min(pasted.len());
    loop {
        let head = &pasted[..at];
        let word = head.rfind(char::is_whitespace).map_or(0, |space| {
            space + head[space..].chars().next().map_or(1, char::len_utf8)
        });
        let begins = |text: &str| text.starts_with(|c: char| !c.is_whitespace());
        if word == 0 || begins(&pasted[word..]) && begins(&fixed[word..]) {
            return word;
        }
        at = head.trim_end().len();
    }
}

/// Whether `now` is `held` and a little typed after it.
fn typed_on(held: &str, now: &str) -> bool {
    let typed = now.strip_prefix(held).map(|typed| typed.chars().count());
    typed.is_some_and(|typed| (1..=TYPED_OVER).contains(&typed))
}

fn refused(reason: Refusal) -> FieldOutcome {
    FieldOutcome::Refused { reason }
}

fn uncertain(detail: &str) -> FieldOutcome {
    FieldOutcome::Uncertain {
        detail: detail.into(),
    }
}

/// Makes the change with keys and the clipboard. `unread` is why the
/// accessibility bus couldn't, which stands when the field doesn't answer here
/// either.
pub(crate) fn change(desk: &dyn Desk, pasted: &str, edit: &Edit, unread: Refusal) -> FieldOutcome {
    let fixed = edit.applied(pasted);
    let from = plain(&pasted[..tail_start(pasted, &fixed, edit.start)]).len();
    let Some(window) = desk.window() else {
        return refused(unread);
    };
    if let Some(reason) = window.refusal() {
        return refused(reason);
    }
    let field = Field {
        desk,
        why: unread,
        toolkit: desk.toolkit(&window),
        window,
        pasted: plain(pasted),
        fixed: plain(&fixed),
        from,
        proof: Cell::default(),
        pace: Cell::default(),
        late: Cell::default(),
        owed: Cell::default(),
        empties: Cell::default(),
        putting: Cell::default(),
        pending: RefCell::default(),
        fresh: Cell::default(),
    };
    let outcome = field.change(unread);
    // The questions left a page of the person's text on the clipboard, or a
    // blank: what stays there is the dictation, as after any paste. But where the
    // app may still read a paste, that finds what it may write.
    let holds = match (field.pending.take(), &outcome) {
        (Some(late), FieldOutcome::Uncertain { .. } | FieldOutcome::Changed { .. }) => late,
        (_, FieldOutcome::Changed { .. }) => fixed,
        _ => pasted.to_string(),
    };
    desk.put(&holds);
    outcome
}

struct Field<'a> {
    desk: &'a dyn Desk,
    /// Why the accessibility bus couldn't read it, which stands where nothing
    /// answers here either.
    why: Refusal,
    window: Window,
    toolkit: Toolkit,
    pasted: String,
    fixed: String,
    /// The text from here to the caret is written again.
    from: usize,
    /// When a copy last showed VOCO's words before the caret.
    proof: Cell<Duration>,
    /// The longest a copy that came took the app: more on a busy machine.
    pace: Cell<Option<Duration>>,
    /// The longest a copy of VOCO's own took: 8 ms on a machine at rest, 60 ms on
    /// a busy one, and its apps are then as late.
    putting: Cell<Duration>,
    /// What VOCO put on the clipboard last, from a paste on until the text shows
    /// that it came: the app may read that paste only now, and writes this then.
    pending: RefCell<Option<String>>,
    /// Nothing has replaced the paste itself there yet.
    fresh: Cell<bool>,
    /// The app copied nothing in the run that selected, though it may be a field.
    late: Cell<bool>,
    /// The app has emptied the clipboard, as Quill does with nothing selected. So
    /// it answers every question, and one with no answer is still to come.
    empties: Cell<bool>,
    /// How many questions by single characters went unanswered: each of their
    /// copies may still come, and look like the answer to a later one.
    owed: Cell<usize>,
}

/// What the first question showed.
struct Seen {
    /// The text before the dictation, as far as it was read, or None where only
    /// the dictation was.
    head: Option<String>,
    pages: usize,
    /// A copy shows the space the text ends with.
    spaced: bool,
}

/// Where a look for a caret before all of the text found it.
enum Start {
    Here,
    /// Here until a key took what was selected.
    Typed,
    Elsewhere,
    Silent,
}

/// The question's answer.
enum Asked {
    /// The text before the caret, up to the pasted text.
    Holds {
        head: String,
        pages: usize,
        /// The copy left out the space the text ends with.
        unspaced: bool,
        /// The copy as it came.
        copied: String,
    },
    /// It is a field, and holds something else there: what it copied.
    Other(String),
    /// Nothing came back: a terminal, a password, or an app with no such keys.
    Silent,
    /// The keys didn't go out, or go elsewhere now.
    Stopped(Refusal),
}

impl Field<'_> {
    /// One of Qt's own fields.
    fn qt(&self) -> bool {
        self.toolkit == Toolkit::Qt
    }

    /// One where only the same steps back leave the caret where it was.
    fn by_one(&self) -> bool {
        self.toolkit == Toolkit::LeavesCaret
    }

    /// Keys only while the same window has them and no lock came.
    fn send(&self, chords: &[Chord]) -> Result<(), Refusal> {
        if !self.desk.allowed() {
            return Err(Refusal::Locked);
        }
        if self.desk.window().as_ref() != Some(&self.window) {
            return Err(Refusal::NotActiveWindow);
        }
        match self.desk.send(chords) {
            true => Ok(()),
            false => Err(Refusal::PasteHeldBack),
        }
    }

    fn follow(&self) {
        if self.toolkit == Toolkit::Other {
            self.desk.sleep(FOLLOWS);
        }
    }

    /// Lets go of so many selected characters before the caret, in the run that
    /// selected them.
    fn release(&self, steps: usize) -> Chord {
        match self.by_one() {
            true => Chord::Forth(steps),
            false => Chord::Right,
        }
    }

    /// Lets go of a selection that ends at the caret, once the app has shown it
    /// selects text: a terminal would take Right for its program.
    fn let_go(&self, then: Refusal) -> FieldOutcome {
        if self.by_one() {
            let old = self.pasted[self.from..].chars().count();
            return match self.let_go_by_one(old) {
                true => refused(then),
                false => uncertain(LEFT),
            };
        }
        match self.send(&[Chord::Right]) {
            Ok(()) => refused(then),
            Err(_) => uncertain(LEFT),
        }
    }

    /// The same where Right would leave the caret at the words' start. As many
    /// steps the other way bring it back, but where nothing is selected any more
    /// they would select the text after the caret, which the next key would then
    /// replace. So one step back and forth asks first: it copies one character
    /// more than is selected, `most` at most.
    fn let_go_by_one(&self, most: usize) -> bool {
        for _ in 0..ASKED_TWICE {
            let Some(now) = self.copy_back(1, "??") else {
                continue;
            };
            let left = now.chars().count().saturating_sub(1);
            return left == 0
                || left <= most
                    && !now.ends_with('\n')
                    && self.send(&[Chord::Forth(left)]).is_ok();
        }
        false
    }

    /// So many single characters back, a copy, and as many forth, all at once:
    /// what copied, or None where nothing did. Whatever was selected is so again
    /// afterwards, unless the text began within the steps (`come_back`). After a
    /// question that went unanswered this may bring the answer to that one, so the
    /// same is then asked once more for each, and the last answer is its own.
    fn copy_back(&self, steps: usize, marker: &str) -> Option<String> {
        let mut copied = None;
        for _ in 0..=self.owed.get() {
            if !self.put(marker) {
                return None;
            }
            self.send(&[Chord::Back(steps), Chord::Copy, Chord::Forth(steps)])
                .ok()?;
            copied = self.answered(marker, steps, |_| false).or(copied);
        }
        // To ask on would take away the marker, and each answer with it.
        copied.or_else(|| self.read(marker, SLOWEST, |_| false))
    }

    /// The answer to a question of so many single steps. An app draws after each,
    /// so many take a while.
    fn answered(
        &self,
        marker: &str,
        steps: usize,
        wanted: impl Fn(&str) -> bool,
    ) -> Option<String> {
        let limit = self.answer() + Duration::from_millis(3) * steps as u32;
        let now = self.read(marker, limit, wanted);
        if now.is_none() {
            self.owed.set(self.owed.get() + 1);
        }
        now
    }

    /// The run that selects so and copies, and then lets go.
    fn look(&self, up: Chord, let_go: Chord) -> Vec<Chord> {
        let mut run = vec![up];
        if self.qt() && matches!(up, Chord::Up(_)) {
            run.push(Chord::Home);
        }
        let copies = if self.late.get() { COPIES } else { 1 };
        run.extend([Chord::Copy].repeat(copies));
        run.push(let_go);
        run
    }

    /// Puts a question's marker on the clipboard, or anything else. While the app
    /// may still read a paste it may only be text that does no harm there, and
    /// the paste itself isn't put there again: that could stop it halfway.
    fn put(&self, text: &str) -> bool {
        if let Some(pending) = &mut *self.pending.borrow_mut() {
            if self.fresh.take() && pending == text {
                return true;
            }
            *pending = text.into();
        }
        let began = self.desk.clock();
        let there = self.desk.put(text);
        let took = self.desk.clock() - began;
        self.putting.set(self.putting.get().max(took));
        there
    }

    /// The clipboard's text. None where the app emptied it: that is its answer,
    /// and no text.
    fn on_the_clipboard(&self) -> Option<String> {
        let now = self.desk.get().map(|text| plain(&text));
        let now = now.filter(|now| !now.is_empty());
        self.empties.set(self.empties.get() || now.is_none());
        now
    }

    /// The text shows that the paste came.
    fn came(&self) {
        self.pending.take();
        self.fresh.set(false);
    }

    /// Whether this machine or app is so slow that an answer may come once VOCO
    /// has stopped waiting for it.
    fn slow(&self) -> bool {
        self.putting.get().max(self.pace.get().unwrap_or_default()) * TIMES > ANSWER / 2
    }

    /// How long the app gets to copy what it has selected. One that copies its
    /// line even where nothing is selected always answers, so only a slow one is
    /// waited for longer; the first time not so long, since it isn't always one.
    fn answer(&self) -> Duration {
        if self.by_one() && (self.pace.get().is_some() || self.owed.get() > 0) {
            return SLOWEST;
        }
        self.pace
            .get()
            .map_or(ANSWER, |pace| pace * TIMES)
            .max(self.putting.get() * TIMES)
            .clamp(QUICKEST, SLOWEST)
    }

    /// How long until nothing copied means that nothing is selected. VOCO's own
    /// copies tell the pace only until the app has: KWin 5.27 takes 0.3 s over
    /// each of them, however quick the app is.
    fn silence(&self) -> Duration {
        let least = match (self.pace.get(), self.toolkit) {
            (Some(pace), _) => return (pace * 3).clamp(NO_ANSWER, ANSWER.max(pace * 2)),
            (None, Toolkit::Other) => FIRST_ANSWER,
            (None, _) => NO_ANSWER,
        };
        (self.putting.get() * TIMES).clamp(least, SLOWEST)
    }

    /// Waits for the clipboard to hold something other than `old`, and for that
    /// to stop changing unless it is what was `wanted`.
    fn read(&self, old: &str, limit: Duration, wanted: impl Fn(&str) -> bool) -> Option<String> {
        self.read_past(old, |_| false, limit, wanted)
    }

    /// The same past what an `earlier` copy brings only now. It says that the app
    /// is still getting to this one, which has the whole time from there.
    fn read_past(
        &self,
        old: &str,
        earlier: impl Fn(&str) -> bool,
        limit: Duration,
        wanted: impl Fn(&str) -> bool,
    ) -> Option<String> {
        let started = self.desk.clock();
        let mut behind = None;
        let mut last: Option<(String, Duration)> = None;
        loop {
            let now = self.on_the_clipboard().filter(|now| now != old);
            if now.is_some() {
                self.fresh.set(false);
            }
            let late = now.as_deref().is_some_and(&earlier);
            if late && behind.is_none() {
                behind = Some(self.desk.clock());
            }
            if let Some(now) = now.filter(|_| !late) {
                if wanted(&now) {
                    self.took(self.desk.clock() - started);
                    return Some(now);
                }
                match &last {
                    Some((text, since)) if *text == now => {
                        if self.desk.clock() - *since >= CALM {
                            // An answer all the same, and it counts where it was slow.
                            if self.by_one() || (*since - started) * TIMES > ANSWER {
                                self.took(*since - started);
                            }
                            return Some(now);
                        }
                    }
                    _ => last = Some((now, self.desk.clock())),
                }
            }
            if self.desk.clock() - behind.unwrap_or(started) >= limit {
                return last.map(|(text, _)| text);
            }
            self.desk.sleep(POLL);
        }
    }

    fn took(&self, time: Duration) {
        self.pace.set(self.pace.get().max(Some(time)));
    }

    /// Whether the text before the caret ends with `text`, read from `pages`
    /// back and from further while the text began earlier. `marker` goes on the
    /// clipboard first. Right lets go of the pages where it can do no harm:
    /// `proven` says a copy has shown a field here.
    fn ask(&self, text: &str, marker: &str, mut pages: usize, proven: bool) -> Asked {
        if self.by_one() {
            return self.ask_by_one(text, marker);
        }
        let mut old = marker.to_string();
        if !self.put(marker) {
            return Asked::Stopped(Refusal::PasteHeldBack);
        }
        let mut answered = None;
        while pages <= PAGES {
            let let_go = match self.qt() || proven {
                true => Chord::Right,
                false => Chord::Down(pages),
            };
            if let Err(reason) = self.send(&self.look(Chord::Up(pages), let_go)) {
                // A modifier may have stopped the run after the pages were
                // selected: let go of them as soon as it is up.
                if matches!(reason, Refusal::PasteHeldBack) {
                    let _ = self.send(&[let_go]);
                }
                return Asked::Stopped(reason);
            }
            let holds = |now: &str| before(now, text).is_some();
            let Some(now) = self.read(&old, self.answer(), holds) else {
                break;
            };
            if let Some(head) = before(&now, text) {
                self.proof.set(self.desk.clock());
                return Asked::Holds {
                    head: head.to_string(),
                    pages,
                    unspaced: text.ends_with(' ') && !now.trim_end_matches('\n').ends_with(' '),
                    copied: now,
                };
            }
            // Typed between the two pages: the first is what stood there.
            if answered.as_deref().is_some_and(|held| typed_on(held, &now)) {
                break;
            }
            answered = Some(now.clone());
            let part = now.trim_end();
            if part.is_empty() || !text.trim_end().ends_with(part) {
                break;
            }
            old = now;
            pages *= 2;
        }
        if answered.is_none() {
            self.missed();
        }
        answered.map_or(Asked::Silent, Asked::Other)
    }

    /// Nothing copied: an editor may have followed the run too late, so the next
    /// one gives it more time.
    fn missed(&self) {
        self.owed.set(self.owed.get() + 1);
        self.late.set(self.toolkit == Toolkit::Other);
    }

    /// The same question by single characters. What copies is as long as `text`,
    /// or less where the field holds less.
    fn ask_by_one(&self, text: &str, marker: &str) -> Asked {
        let steps = text.chars().count();
        if !self.put(marker) {
            return Asked::Stopped(Refusal::PasteHeldBack);
        }
        let run = [Chord::Back(steps), Chord::Copy, Chord::Forth(steps)];
        if let Err(reason) = self.send(&run) {
            // A modifier may have stopped the run anywhere.
            self.let_go_by_one(steps);
            return Asked::Stopped(reason);
        }
        match self.answered(marker, steps, |now| is(now, text)) {
            Some(now) if is(&now, text) => {
                self.proof.set(self.desk.clock());
                Asked::Holds {
                    head: String::new(),
                    pages: 1,
                    unspaced: false,
                    copied: now,
                }
            }
            Some(now) => Asked::Other(now),
            None => Asked::Silent,
        }
    }

    /// Whether one step back selects the pasted text's last character and no
    /// more, as it does where nothing was selected.
    fn starts_unselected(&self) -> Result<(), FieldOutcome> {
        let last: String = self.pasted.chars().last().into_iter().collect();
        let look = || match self.ask_by_one(&last, "??") {
            Asked::Holds { .. } => Some(last.clone()),
            Asked::Other(other) => Some(other),
            Asked::Silent | Asked::Stopped(_) => None,
        };
        let now = look();
        if now.as_ref() == Some(&last) {
            return Ok(());
        }
        // The same twice is what stands there; otherwise a key may have taken
        // the character, and it stands in its place. An app that didn't answer
        // may only be slow.
        let again = look();
        if now.is_none() && again.as_ref() == Some(&last) {
            return Ok(());
        }
        // The line, or nothing: perhaps no character stands before the caret.
        let mut silent = false;
        if again.as_ref().is_none_or(|again| again.ends_with('\n')) {
            match self.at_the_start(again.as_deref(), 1) {
                Start::Here
                    if again
                        .as_deref()
                        .is_some_and(|line| self.lacks_the_last(line)) =>
                {
                    // A key may have taken the character, and the copy the caret there.
                    return Err(uncertain(AT_THE_START));
                }
                Start::Here => return Err(refused(Refusal::Moved)),
                Start::Typed => return Err(uncertain(AT_THE_START)),
                Start::Silent => silent = true,
                Start::Elsewhere => {}
            }
        }
        if silent && again.is_some() {
            return Err(uncertain(AT_THE_START));
        }
        // Nothing at all may be a password. The look at what follows selected its
        // last character where nothing does: Right lets go of that in Qt, and
        // one step back first keeps the caret where nothing was selected.
        if self.qt() && now.is_none() && again.is_none() {
            let _ = self.send(&[Chord::Back(1), Chord::Right]);
            return Err(match silent {
                true => refused(self.why),
                false => uncertain(AT_THE_START),
            });
        }
        // Nothing stood before the caret, and now something does, but where the
        // first answer was only late: then the second one is still to come.
        if now.is_none()
            && again.is_some()
            && self.put("??")
            && self.read("??", self.answer(), |_| false).is_none()
        {
            return Err(uncertain(AT_THE_START));
        }
        let twice = now == again;
        let Some(now) = again.filter(|again| now.is_none() || now.as_ref() == Some(again)) else {
            return Err(uncertain(LOST));
        };
        // The caret at a line's start.
        if now == "\n" {
            return Err(refused(Refusal::Moved));
        }
        if now.chars().count() > 1 {
            return Err(refused(Refusal::Selection));
        }
        // The question by lines says more.
        if self.qt() && twice {
            return Ok(());
        }
        match self.ask_by_one(&self.pasted, "??") {
            Asked::Other(held) => Err(self.moved_by_one(&held)),
            Asked::Silent => Err(self.unanswered()),
            _ => Err(uncertain(LOST)),
        }
    }

    /// The question by single characters went unanswered in an app that always
    /// answers, once it gets to it. Where the text began within the question, it
    /// then stands with text after the caret selected.
    fn unanswered(&self) -> FieldOutcome {
        let steps = self.pasted.chars().count();
        if let Some(held) = self.copy_back(steps, "??") {
            self.settled(held, steps);
        }
        uncertain(LOST)
    }

    /// Whether a text holds all of the dictation but its last character: a key
    /// pressed while that was selected took it.
    fn lacks_the_last(&self, text: &str) -> bool {
        let mut most = self.pasted.chars();
        most.next_back();
        text.contains(most.as_str()) && !text.contains(self.pasted.as_str())
    }

    /// Whether the caret stands before all of the text: `copied` is what a look
    /// so many `steps` back copied then, the line or, by the app, nothing. The
    /// steps back went nowhere, and those forth selected the text's beginning,
    /// which the next key would replace. One step more shows it, and else one
    /// character. Lets go of it, and looks whether a key came before that.
    fn at_the_start(&self, copied: Option<&str>, steps: usize) -> Start {
        let look = |run: &[Chord]| {
            let sent = self.put("??") && self.send(run).is_ok();
            sent.then(|| self.answered("??", 1, |_| false)).flatten()
        };
        let Some(first) = look(&[Chord::Forth(1), Chord::Copy, Chord::Back(1)]) else {
            return Start::Silent;
        };
        let more = first.chars().count() > 1;
        let begins = match copied {
            Some(line) => {
                more && (line.starts_with(&first) || first.starts_with(line))
                    || line.strip_suffix('\n') == Some(&first)
            }
            // Two characters, or the line, as the late answer to the first look.
            None => more,
        };
        if !begins {
            // The line copied since nothing stood before the caret, and now
            // something does.
            let typed = !more && copied.is_some_and(|line| line.chars().count() > 1);
            return if typed {
                Start::Typed
            } else {
                Start::Elsewhere
            };
        }
        let run = [
            Chord::Back(steps),
            Chord::Forth(1),
            Chord::Copy,
            Chord::Back(1),
        ];
        match look(&run) {
            Some(one) if first.starts_with(&one) => Start::Here,
            now => {
                // It stands behind the typed one, which this run then selected,
                // but where a copy of the line took the caret back.
                if !now.is_some_and(|line| line.ends_with('\n')) {
                    let _ = self.send(&[Chord::Forth(1)]);
                }
                Start::Typed
            }
        }
    }

    /// After a look so many `steps` back that copied `held`: brings the caret
    /// back where the text began within them. Returns what stands before it, or
    /// None where nothing does or that can't be said.
    fn settled(&self, held: String, steps: usize) -> Option<String> {
        if held.ends_with('\n')
            && matches!(
                self.at_the_start(Some(&held), steps),
                Start::Here | Start::Typed
            )
        {
            return None;
        }
        match held.chars().count() < steps {
            true => self.come_back(held, steps),
            false => Some(held),
        }
    }

    /// The text began within a look `steps` back, which copied `held`, so the way
    /// back went too far, and selected what follows the caret. From the text's
    /// start `held` leads there. Returns what does, where `held` may have been a
    /// late answer, or None where a key pressed meanwhile replaced what followed.
    fn come_back(&self, mut held: String, steps: usize) -> Option<String> {
        if self.owed.get() > 0 {
            held = self.copy_back(steps, BLANK)?;
        }
        if !self.put("??") {
            return None;
        }
        let forth = Chord::Forth(held.chars().count());
        self.send(&[Chord::Back(steps), Chord::Copy, forth]).ok()?;
        let now = self.answered("??", steps, |now| now == held)?;
        if now == held {
            return Some(held);
        }
        // It ends one short of the typed one.
        let _ = self.send(&[Chord::Forth(1)]);
        None
    }

    /// The field answered with something else than the dictation. A key pressed
    /// within the question may have done that: then it answers otherwise now.
    fn moved_by_one(&self, held: &str) -> FieldOutcome {
        let steps = self.pasted.chars().count();
        let Some(held) = self.settled(held.to_string(), steps) else {
            return uncertain(LOST);
        };
        if self.lacks_the_last(&held) {
            return uncertain(LOST);
        }
        if held.chars().count() < steps {
            return refused(Refusal::Moved);
        }
        match self.ask_by_one(&self.pasted, BLANK) {
            Asked::Other(now) if now == held => refused(Refusal::Moved),
            _ => uncertain(LOST),
        }
    }

    /// Selects the old words by single characters, and copies them.
    fn select_by_one(&self) -> Result<(), FieldOutcome> {
        let old = &self.pasted[self.from..];
        if let Err(reason) = self.select_and_copy(old.chars().count()) {
            return Err(self.let_go(reason));
        }
        match self.answered(BLANK, old.chars().count(), |now| is(now, old)) {
            Some(now) if is(&now, old) => {
                self.proof.set(self.desk.clock());
                Ok(())
            }
            _ => {
                let _ = self.let_go(Refusal::NotPlaced);
                Err(uncertain(CHANGED))
            }
        }
    }

    /// Reads the text before the caret, with what a key left there, and whether
    /// that is all of it. By single characters, no more than LOOK_BACK of it.
    fn page(&self, pages: usize, marker: &str) -> Option<(String, bool)> {
        if !self.put(marker) {
            return None;
        }
        if self.by_one() {
            // One that doesn't answer in time isn't asked further back than the
            // dictation: nothing would say how the caret comes back.
            let steps = match self.owed.get() {
                0 => LOOK_BACK,
                _ => LOOK_BACK.min(self.pasted.chars().count().min(self.fixed.chars().count())),
            };
            let run = [Chord::Back(steps), Chord::Copy, Chord::Forth(steps)];
            self.send(&run).ok()?;
            let now = self.answered(marker, steps, |_| false)?;
            let now = self.settled(now, steps)?;
            let all = now.chars().count() < steps;
            return Some((now, all));
        }
        self.send(&self.look(Chord::Up(pages), Chord::Right)).ok()?;
        self.read(marker, self.answer(), |_| false)
            .map(|now| (now.trim_end_matches('\n').to_string(), false))
    }

    /// What follows the caret, a few characters of it, or None where that can't
    /// be said. The caret comes back.
    fn next(&self) -> Option<String> {
        const AHEAD: usize = 4;
        if !self.put(BLANK) {
            return None;
        }
        if self.by_one() {
            // Never a copy with nothing selected, and never Right, which each of
            // these leaves elsewhere: one step on and two back select one
            // character, or two where nothing follows.
            let run = [
                Chord::Forth(1),
                Chord::Back(2),
                Chord::Copy,
                Chord::Forth(1),
            ];
            self.send(&run).ok()?;
            let Some(now) = self.answered(BLANK, 2, |_| false) else {
                self.let_go_by_one(1);
                return None;
            };
            if now.chars().count() > 1 {
                self.send(&[Chord::Forth(1)]).ok()?;
                return Some(String::new());
            }
            if !self.put(BLANK) {
                return None;
            }
            self.send(&[Chord::Forth(1), Chord::Copy, Chord::Back(1)])
                .ok()?;
            return self.answered(BLANK, 1, |_| false);
        }
        self.send(&[Chord::Forth(AHEAD), Chord::Copy]).ok()?;
        // Longer is an editor's copy of its line, where nothing is selected.
        let next = self
            .read(BLANK, self.silence(), |_| false)
            .filter(|next| next.chars().count() <= AHEAD);
        let Some(next) = next else {
            // At the text's end Right goes nowhere. Where a slow app selected some
            // of what follows, that must not stay so.
            self.send(&[Chord::Right]).ok()?;
            return (!self.slow()).then(String::new);
        };
        self.send(&[Chord::Back(next.chars().count())]).ok()?;
        Some(next)
    }

    /// Puts back what a key the person pressed replaced, where the text shows
    /// exactly that: what stood before the words VOCO had selected, then what
    /// was typed, and nothing of those words after the caret. They go in after
    /// the typed ones, over nothing. Whatever is less clear stays as it is, and
    /// the app's undo brings it back.
    fn mend(&self, seen: &Seen, unsure: FieldOutcome) -> FieldOutcome {
        self.follow();
        // Nothing at all may also be an app that is slow to answer.
        let page = self.page(seen.pages, BLANK).or_else(|| {
            self.missed();
            self.page(seen.pages, BLANK)
        });
        let Some((now, all)) = page else {
            return unsure;
        };
        let soon = self.desk.clock() - self.proof.get() <= SOON;
        let Some((typed, gone)) = self.gone(seen, &now, all, soon) else {
            return unsure;
        };
        // Nor may a page that came late show nothing typed.
        if typed.is_empty() && (self.owed.get() > 0 || self.slow()) {
            return unsure;
        }
        // The words may stand after the caret, as they were or as VOCO writes them,
        // if the person moved it there. Where not even the text before them
        // shows, anything after it says so.
        let Some(next) = self.next() else {
            return unsure;
        };
        if let Some(next) = next.trim_end_matches('\n').chars().next() {
            let tails = [&gone, &self.pasted[self.from..], &self.fixed[self.from..]];
            if now == typed || tails.iter().any(|tail| tail.starts_with(next)) {
                return unsure;
            }
        }
        self.follow();
        if !matches!(self.paste(&gone), Ok(None | Some(true))) {
            return unsure;
        }
        // Never a text that ends the whole one, and one space more if the app
        // reads it only now.
        let late = format!("{gone} ");
        let whole = format!("{typed}{gone}");
        let end = whole.char_indices().rev().nth(LOOK_BACK - 1);
        let end = &whole[end.map_or(0, |(at, _)| at)..];
        for _ in 0..PASTE_TRIES {
            self.follow();
            let there = |now: &str| match gone.trim().is_empty() {
                true => now.ends_with(end),
                false => before(now, end).is_some(),
            };
            match self.page(seen.pages, &late) {
                Some((now, _)) if there(&now) => {
                    self.came();
                    return uncertain(MENDED);
                }
                Some(_) => self.desk.sleep(TRY_AGAIN),
                None => break,
            }
        }
        unsure
    }

    /// What the person typed, and the words it replaced as they should stand:
    /// the end from anywhere in the words VOCO writes. As few typed as fit, since
    /// a fix is short; none where the key deleted, and then only what VOCO had
    /// selected. What stood before must show, since the person may be in another
    /// field of the window by now. Only `soon` after VOCO read its words there
    /// may the field hold nothing but what was typed: nobody clicks in another
    /// field and types that fast.
    fn gone(&self, seen: &Seen, now: &str, all: bool, soon: bool) -> Option<(String, String)> {
        let head = seen.head.as_deref();
        let count = now.chars().count();
        for typed in 0..=TYPED_OVER.min(count) {
            let at = typed.checked_sub(1);
            let at = at.and_then(|typed| now.char_indices().rev().nth(typed));
            let (rest, typed) = now.split_at(at.map_or(now.len(), |(at, _)| at));
            if typed.contains('\n') {
                return None;
            }
            for text in [&self.fixed, &self.pasted] {
                // Where each stood, the latest first, and whether all of that shows.
                let ends = text.char_indices().map(|(at, _)| at).chain([text.len()]);
                let mut fits = Vec::new();
                for from in ends.rev() {
                    let stood = format!("{}{}", head.unwrap_or_default(), &text[..from]);
                    let ends = rest.ends_with(&stood) || stood.ends_with(rest);
                    let shown = rest.chars().count().min(stood.chars().count());
                    let whole = rest == stood
                        && (head.is_some() || all)
                        && (shown >= 4 || soon && shown == 0 && !typed.is_empty());
                    if ends && (shown >= SHOWN || whole) {
                        fits.push((from, rest.len() >= stood.len()));
                    }
                }
                let from = match fits[..] {
                    [] => continue,
                    [(from, _)] | [(from, true), ..] => from,
                    // The words come twice, and which are gone can't be said.
                    _ => return None,
                };
                let words = &text[from..];
                // Where a copy leaves out a last space, it may still be there.
                let known = !words.trim().is_empty() || !words.is_empty() && seen.spaced;
                let held = !typed.is_empty() || self.held(text, from);
                return (known && held).then(|| (typed.to_string(), words.to_string()));
            }
        }
        // All that VOCO saw, page and dictation.
        let head = head.filter(|_| soon && (1..=2).contains(&count))?;
        Some((now.to_string(), format!("{head}{}", self.fixed)))
    }

    /// Whether VOCO may have had a selection from there to the end while it
    /// waited: from a word among those it writes again, or a look at the end.
    fn held(&self, text: &str, from: usize) -> bool {
        let left = text[from..].chars().count();
        from >= self.from && text[..from].ends_with(char::is_whitespace)
            || from == self.from
            || [1, 2, self.last_word() + 1].contains(&left)
    }

    /// How long the last word is.
    fn last_word(&self) -> usize {
        let word = self.fixed.split_whitespace().last().unwrap_or_default();
        word.chars().count().clamp(2, MAX_STEPS)
    }

    fn change(&self, unread: Refusal) -> FieldOutcome {
        if self.by_one()
            && (self.pasted.chars().count() > MAX_BY_ONE
                || !self
                    .pasted
                    .chars()
                    .chain(self.fixed.chars())
                    .all(plain_step))
        {
            return refused(unread);
        }
        let mut seen = Seen {
            head: None,
            pages: 1,
            spaced: self.by_one(),
        };
        // Something is selected already: that copies, and stays as it is. Some
        // editors copy the line where nothing is, which holds the dictation.
        let mut line = match self.toolkit {
            Toolkit::Qt | Toolkit::LeavesCaret => match self.starts_unselected() {
                Ok(()) => None,
                Err(outcome) => return self.whole_again(&seen, outcome),
            },
            Toolkit::Other if !self.put(BLANK) => return refused(Refusal::PasteHeldBack),
            Toolkit::Other => {
                if let Err(reason) = self.send(&[Chord::Copy]) {
                    return refused(reason);
                }
                self.read(BLANK, self.silence(), |_| false)
            }
        };
        let of_this = |line: &str| line.contains(self.pasted.trim_end());
        if line
            .as_deref()
            .is_some_and(|line| !line.trim().is_empty() && !of_this(line))
        {
            return refused(Refusal::Selection);
        }
        // An editor busy following the page's selection may miss the first
        // question. A second one does no more than the first where none answers.
        let mut asked = self.ask(&self.pasted, BLANK, 1, false);
        let missed = matches!(asked, Asked::Silent);
        // A character may be all that such an editor had selected yet, or all
        // that a key left there.
        if missed
            || !self.by_one() && matches!(&asked, Asked::Other(held) if held.chars().count() <= 2)
        {
            self.missed();
            let again = self.ask(&self.pasted, BLANK, 1, false);
            // A key pressed between the two may have replaced what follows.
            if let (Asked::Other(held), Asked::Other(now)) = (&asked, &again) {
                if typed_on(held, now) {
                    return self.let_go_of_pages(uncertain(LOST));
                }
            }
            asked = again;
        }
        // The answer may be a line that copied with nothing selected and comes only
        // now, or the text after the caret, which the first question left selected
        // and an editor busy following still copied: nothing says yet that these
        // are a field's keys.
        let doubtful = |copied: &str| missed || self.slow() || copied.ends_with('\n');
        if let (Toolkit::Other, None, Asked::Holds { copied, .. }) = (self.toolkit, &line, &asked) {
            if doubtful(copied) {
                let mut bare = None;
                // Copies of the question that come late run out, and what is
                // selected doesn't.
                for _ in 0..READ_TRIES {
                    if !self.put(BLANK) {
                        return refused(Refusal::PasteHeldBack);
                    }
                    if let Err(reason) = self.send(&[Chord::Copy]) {
                        return refused(reason);
                    }
                    bare = self.read(BLANK, self.silence(), |_| false);
                    if bare.as_ref() != Some(copied) {
                        break;
                    }
                }
                if bare.as_ref() == Some(copied) && !copied.ends_with('\n') {
                    return self.unselect_what_follows(None);
                }
                let again = self.ask(&self.pasted, BLANK, 1, false);
                // A key pressed since the first answer may have replaced what
                // follows the caret.
                if matches!(again, Asked::Other(_)) {
                    return self.let_go_of_pages(uncertain(LOST));
                }
                // Else it is some text after the caret, not all there is.
                line = bare.filter(|line| of_this(line));
                asked = again;
            }
        }
        let (head, pages) = match asked {
            // The question copied what copied before it, so its keys selected
            // nothing that shows: a terminal on a web page answers so while the
            // dictation is selected in it.
            Asked::Holds { copied, .. } if line.as_ref() == Some(&copied) => {
                return self.unselect_what_follows(line.as_deref());
            }
            Asked::Holds {
                head,
                pages,
                unspaced,
                ..
            } => {
                if !self.by_one() {
                    seen.head = Some(head.clone());
                    seen.spaced = !unspaced;
                }
                seen.pages = pages;
                (head, pages)
            }
            Asked::Other(_) if missed && self.by_one() => return uncertain(LOST),
            Asked::Other(held) if self.by_one() => return self.moved_by_one(&held),
            Asked::Other(held) if self.qt() && self.lacks_the_last(&held) => {
                return self.whole_again(&seen, uncertain(LOST))
            }
            // Both always answer: a key may have taken what was selected.
            Asked::Silent if self.by_one() => return uncertain(LOST),
            // A key pressed in the question that went unanswered may have taken
            // the page: what copies now would then be all that is left, unless
            // the dictation, or a part of it, stands there.
            Asked::Other(held) if missed && !self.stands_in(&held) => {
                return self.let_go_of_pages(uncertain(LOST))
            }
            Asked::Other(held) => {
                // An editor that copied its line showed the dictation there a
                // moment ago, and the text up to the caret begins as it did.
                let last = held.trim_end().rsplit('\n').next().unwrap_or_default();
                let of_line = line.is_none_or(|line| {
                    line.trim().is_empty() || line.lines().any(|line| line.starts_with(last))
                });
                return match of_line {
                    true => self.moved(&held),
                    false => self.let_go_of_pages(uncertain(LOST)),
                };
            }
            Asked::Silent => {
                return self.unselect_what_follows(line.as_deref());
            }
            Asked::Stopped(reason) => return refused(reason),
        };
        let selected = match self.by_one() {
            true => self.select_by_one(),
            false => self.select(&head, pages, line.as_deref()),
        };
        let outcome = match selected {
            Ok(()) => self.write(&head, pages),
            Err(outcome) => outcome,
        };
        self.whole_again(&seen, outcome)
    }

    /// After a question that nothing answered: from a caret before all of the
    /// text, or in an app too slow to answer, Shift+Page Down has selected what
    /// follows, and the next key would replace it. Only a field copies anything
    /// now, and something else once more is selected; what a terminal copies late
    /// is the same each time. `line` is what copied with nothing selected. Lets go
    /// of it, and refuses, unless a key may have taken it by then.
    fn unselect_what_follows(&self, line: Option<&str>) -> FieldOutcome {
        let unread = refused(self.why);
        // Up past the caret: before all of the text that selects nothing.
        let [up, right] = back_to_the_caret(1);
        if self.toolkit != Toolkit::Other || !self.put(BLANK) || self.send(&[Chord::Copy]).is_err()
        {
            return unread;
        }
        let Some(follows) = self.read(BLANK, self.silence(), |_| false) else {
            // Nothing is selected: nothing follows, or a key took it, and then
            // the typed one stands before the caret.
            let look = self.look(Chord::Up(1), Chord::Down(1));
            if !self.put(BLANK) || self.send(&look).is_err() {
                return unread;
            }
            return match self.read(BLANK, self.silence(), |_| false) {
                Some(now) if Some(now.as_str()) != line => self.let_go_of_pages(uncertain(LOST)),
                Some(_) => {
                    let _ = self.send(&[up]);
                    unread
                }
                // It copied before, so it is only slow, or nothing is left where
                // the dictation was.
                None if self.empties.get()
                    || self.pace.get().is_some()
                    || line.is_some_and(|line| !line.is_empty()) =>
                {
                    uncertain(LOST)
                }
                None => unread,
            };
        };
        // Nothing is selected, or that can't be told from it.
        if Some(follows.as_str()) == line {
            return unread;
        }
        if !self.put(&follows) || self.send(&[up, Chord::Copy]).is_err() {
            return unread;
        }
        match self.read(&follows, self.answer(), |_| false) {
            Some(now) if Some(now.as_str()) != line && !now.ends_with('\n') => {
                match self.send(&[right]) {
                    Ok(()) => uncertain(LOST),
                    Err(_) => uncertain(LEFT),
                }
            }
            // The same again may be what a slow app copied for an earlier question.
            None if self.slow() || self.empties.get() && self.on_the_clipboard().is_some() => {
                // So it must still copy, from where the caret stands now.
                let look = [Chord::Down(1), Chord::Copy, up];
                let there = self.put(BLANK)
                    && self.send(&look).is_ok()
                    && self
                        .read(BLANK, self.answer(), |now| now == follows)
                        .is_some_and(|now| now == follows);
                match there {
                    true => unread,
                    false => uncertain(LOST),
                }
            }
            _ => unread,
        }
    }

    /// An outcome that isn't sure, after what a key replaced is put back.
    fn whole_again(&self, seen: &Seen, outcome: FieldOutcome) -> FieldOutcome {
        match outcome {
            // A paste still on its way would find what mending asks with, or come
            // after its keys. Nor where an app that must answer never did: it
            // copied nothing yet.
            FieldOutcome::Uncertain { ref detail }
                if self.pending.borrow().is_none()
                    && !(self.owed.get() > 0 && self.slow())
                    && self.here()
                    && detail != AT_THE_START
                    && !(self.by_one() && self.pace.get().is_none()) =>
            {
                self.mend(seen, outcome)
            }
            outcome => outcome,
        }
    }

    /// Whether what stands before the caret is the dictation with a little typed
    /// after it, or a part of the dictation.
    fn stands_in(&self, held: &str) -> bool {
        let held = held.trim_end();
        let end = held.char_indices().rev().nth(SHOWN - 1);
        held.contains(self.pasted.trim_end())
            || end.is_some_and(|(at, _)| self.pasted.contains(&held[at..]))
    }

    /// Lets go of what the question may have left selected.
    fn let_go_of_pages(&self, then: FieldOutcome) -> FieldOutcome {
        if self.qt() {
            return then;
        }
        match self.send(&back_to_the_caret(1)) {
            Ok(()) => then,
            Err(_) => uncertain(LEFT),
        }
    }

    /// The field holds something else before the caret, `held`. It is copied
    /// once more, on the way back to the caret: a key pressed within the
    /// question replaced the page it had selected, which is no refusal that
    /// left the text alone.
    fn moved(&self, held: &str) -> FieldOutcome {
        let [up, right] = back_to_the_caret(1);
        let held = held.trim_end();
        let same = |now: &str| {
            let now = now.trim_end();
            !now.is_empty() && (now.ends_with(held) || held.ends_with(now))
        };
        for _ in 0..READ_TRIES {
            if !self.put(BLANK) {
                return self.let_go_of_pages(uncertain(LEFT));
            }
            if self.send(&self.look(up, right)).is_err() {
                let _ = self.send(&[Chord::Right]);
                return uncertain(LEFT);
            }
            match self.read(BLANK, self.answer(), same) {
                Some(now) if same(&now) => {
                    // It may still be a copy of the question's, and one of this
                    // run's show more. And in a slow app nothing after the caret
                    // may be what a key replaced long after VOCO read it.
                    let typed = self.late.get()
                        && self.put(BLANK)
                        && self
                            .read(BLANK, self.silence(), |_| false)
                            .is_some_and(|last| last != now);
                    let slow = self.toolkit == Toolkit::Other && self.owed.get() > 0 && self.slow();
                    return match typed || slow && !self.anything_follows(&now) {
                        true => uncertain(LOST),
                        false => refused(Refusal::Moved),
                    };
                }
                Some(_) => break,
                None => self.missed(),
            }
        }
        uncertain(LOST)
    }

    /// Whether some characters follow the caret, which comes back. In one run, so
    /// that no key finds them selected. `held` is what stands before the caret,
    /// which copies made before this one may still bring.
    fn anything_follows(&self, held: &str) -> bool {
        const SOME: usize = 3;
        let run = [Chord::Forth(SOME), Chord::Copy, Chord::Back(SOME)];
        if !self.put(BLANK) || self.send(&run).is_err() {
            return false;
        }
        let earlier = |now: &str| now.chars().count() != SOME || now.starts_with(held);
        let follow = self.read_past(BLANK, earlier, self.answer(), |_| true);
        if follow.is_none() {
            // Near the text's end the way back selected what is before the caret.
            let _ = self.send(&[Chord::Right]);
        }
        follow.is_some()
    }

    /// Refuses where the keys move by whole cells, as in a spreadsheet on a web
    /// page. Its chosen cell copies with nothing selected, as `line` did, like
    /// a line in an editor that copies the line. One step back selects another
    /// cell there, and in a text its last character.
    fn moves_by_characters(&self, line: &str, whole: &str) -> Result<(), FieldOutcome> {
        if !self.put(BLANK) {
            return Err(uncertain(LEFT));
        }
        let copied = self.send(&[Chord::Back(1)]).and_then(|()| {
            self.follow();
            self.send(&[Chord::Copy])
        });
        // The page that the way back to the caret copied may come only now.
        let page = |now: &str| before(now, whole).is_some();
        let copied = copied.map(|()| self.read_past(BLANK, page, self.answer(), |_| false));
        if self.send(&[Chord::Forth(1)]).is_err() {
            return Err(self.let_go(Refusal::NotActiveWindow));
        }
        let now = copied.map_err(refused)?.unwrap_or_default();
        let (text, end) = (self.pasted.trim(), now.trim());
        let cells = now.contains('\t') && !line.contains('\t');
        if !cells && end.len() < text.len() && text.ends_with(end) {
            self.follow();
            return Ok(());
        }
        // A key that took the character leaves an editor's line to copy.
        Err(match cells || now == line {
            true => refused(Refusal::Cells),
            false => uncertain(LOST),
        })
    }

    /// Selects the old words before the caret. `line` is what copied
    /// with nothing selected.
    fn select(&self, head: &str, pages: usize, line: Option<&str>) -> Result<(), FieldOutcome> {
        let old = &self.pasted[self.from..];
        let whole = format!("{head}{}", self.pasted);
        // Where they are all of the text, its page and an editor's line copy as
        // they do, perhaps from before they were selected. All but their first
        // character copies as nothing else, and what comes after that is new.
        let begin = match old.len() == whole.len() {
            true => &old[old.chars().next().map_or(0, char::len_utf8)..],
            false => old,
        };
        let mut wants = begin;
        // Character by character the first keys select just these words. What a
        // word is differs: Chromium stops at a full stop, Firefox doesn't.
        let steps = wants.chars().count();
        let first = vec![match steps <= MAX_STEPS && old.chars().all(plain_step) {
            true => Chord::Back(steps),
            false => Chord::Words(old.split_whitespace().count()),
        }];
        // The question left text after the caret selected, which a key would
        // replace: that goes in the same run.
        let mut chords = match self.qt() {
            true => first.clone(),
            false => {
                // An editor that takes Right itself, as Slate, goes to the end
                // of its own selection, still that text's for a moment. The
                // copies give it time to follow while no key can come between.
                let [up, right] = back_to_the_caret(pages);
                let caret = [&[up], &[Chord::Copy; COPIES][..], &[right]].concat();
                match line {
                    Some(line) => {
                        if let Err(reason) = self.send(&caret) {
                            return Err(self.let_go(reason));
                        }
                        self.follow();
                        self.moves_by_characters(line, &whole)?;
                        first.clone()
                    }
                    None => [&caret[..], &first[..]].concat(),
                }
            }
        };
        let mut again = true;
        let mut last = whole.clone();
        // Once a selection was corrected, or a copy went unanswered, an answer may
        // be an earlier one, that came late: then only a second one like it counts.
        let mut sure = true;
        for _ in 0..PLACE_TRIES {
            // Never in one run with the copy: that may read the selection as it
            // was before the last of these keys, and the paste would then
            // replace more than was read.
            if !chords.is_empty() {
                if let Err(reason) = self.send(&chords) {
                    return Err(self.let_go(reason));
                }
                self.follow();
            }
            if !self.put(BLANK) {
                return Err(self.let_go(Refusal::PasteHeldBack));
            }
            if let Err(reason) = self.send(&[Chord::Copy]) {
                return Err(self.let_go(reason));
            }
            // The question and the way back to the caret copied the page, several
            // times, and in a slow app that comes only now. To move the selection
            // by it would leave it, and the paste, in the wrong place.
            let page = |now: &str| wants.len() < whole.len() && before(now, &whole).is_some();
            let wanted = |now: &str| is(now, wants);
            // Nothing is selected any more, or the app is slow. Where the text is
            // whole they are selected anew. Right would pass the caret on.
            let Some(now) = self.read_past(BLANK, page, self.answer(), wanted) else {
                let whole = again
                    && matches!(
                        self.ask(&self.pasted, BLANK, pages, true),
                        Asked::Holds { .. }
                    );
                again = false;
                sure = false;
                if !whole {
                    return Err(uncertain(CHANGED));
                }
                chords = first.clone();
                wants = begin;
                continue;
            };
            if is(&now, wants) {
                self.proof.set(self.desk.clock());
                if sure && wants.len() < old.len() {
                    wants = old;
                    chords = vec![Chord::Back(1)];
                    continue;
                }
                if sure {
                    return Ok(());
                }
                sure = true;
                chords.clear();
                continue;
            }
            sure = false;
            let stuck = now == last;
            last = now;
            let now = last.trim_end_matches('\n');
            // Nothing before the caret looks so: these are cells, whose first
            // copy came too late to say so.
            if now.contains('\t') && now.contains(self.pasted.trim_end()) && !whole.contains(now) {
                return Err(self.let_go(Refusal::Cells));
            }
            // A key pressed meanwhile replaced what was selected.
            if now.trim().is_empty()
                || before(&whole, now).is_none() && !whole.trim_end().ends_with(now)
            {
                // Nor where an editor copied its line because nothing is.
                let line = whole.rsplit('\n').next().unwrap_or_default();
                let start: String = line.chars().take(SHOWN).collect();
                if start.is_empty() || !now.starts_with(&start) {
                    let _ = self.let_go(Refusal::NotPlaced);
                }
                return Err(uncertain(CHANGED));
            }
            let (has, wants) = (now.trim_end(), wants.trim_end());
            chords = vec![match wants.strip_suffix(has) {
                Some(rest) => match rest.split_whitespace().count() {
                    // Stuck where a word can't be passed, or within a word.
                    _ if stuck => Chord::Back(1),
                    0 => Chord::Back(rest.chars().count().clamp(1, MAX_STEPS)),
                    words => Chord::Words(words),
                },
                None => {
                    let over = has.chars().count().saturating_sub(wants.chars().count());
                    Chord::Forth(over.clamp(1, MAX_STEPS))
                }
            }];
        }
        Err(self.let_go(Refusal::NotPlaced))
    }

    /// Whether the text's end is still there. The question before this one held
    /// pages selected for a moment, and a key pressed just then would replace
    /// them after they were copied. VOCO's keyboards let none in (chord_keys.rs),
    /// GNOME's in the Shell all but none, so one look at less, the last word, is
    /// enough. It changes nothing: by now the person sees the fix, and clicks or
    /// types on.
    fn still_there(&self, unspaced: bool) -> bool {
        // Never a text that ends the fixed one.
        let marker = format!("{}?", self.fixed);
        // One burst's worth (chord_keys.rs), by single characters less.
        let steps = match self.by_one() {
            true => 2,
            false => self.last_word() + 1,
        };
        for _ in 0..READ_TRIES {
            match self.ends_right(steps, &marker) {
                Some(true) => return !unspaced || self.write_the_end(),
                // What a key left there, which soon can be put right.
                Some(false) => break,
                None => {}
            }
        }
        false
    }

    /// An editor that doesn't draw a last space, as Quill in Chromium, has the
    /// caret before it now, where the next dictation would join the last word. So
    /// the last two characters are written again with that space. A key pressed
    /// meanwhile then stands before them, or is what copies instead, and then
    /// nothing is written.
    fn write_the_end(&self) -> bool {
        const LAST: usize = 2;
        let shown = self.fixed.trim_end();
        let space = &self.fixed[shown.len()..];
        let failed = || {
            let _ = self.send(&[self.release(LAST)]);
            false
        };
        self.follow();
        if self.select_and_copy(LAST).is_err() {
            return failed();
        }
        // The caret may have stood after the space, or an emoji be one step: what
        // copied is written again.
        let last: String = shown.chars().rev().take(LAST).collect();
        let last: String = last.chars().rev().collect();
        let most = match last.chars().all(plain_step) {
            true => LAST,
            false => MAX_END,
        };
        let whole = |now: &str| {
            let now = now.trim_matches('\n');
            let some = !now.trim().is_empty() && now.chars().count() <= most;
            (some && shown.ends_with(now)).then(|| format!("{now}{space}"))
        };
        // More of the text's end is what a look before copied, that came late.
        let look = |now: &str| whole(now).is_none() && shown.ends_with(now.trim_end());
        let copied = self.read_past(BLANK, look, self.answer(), |now| now == last);
        let Some(copied) = copied else {
            // Nothing is selected, or nothing says what is.
            return false;
        };
        let Some(again) = whole(&copied) else {
            // An editor copies its line where nothing is selected any more, and
            // Right would pass the caret on there.
            let line = copied.ends_with('\n') && copied.chars().count() > MAX_END;
            return !line && failed();
        };
        let taken = match self.paste(&again) {
            Ok(Some(false)) => return false,
            Ok(taken) => taken.is_some(),
            Err(_) => return failed(),
        };
        // While they still copy, the paste hasn't come. Should it come only now,
        // it writes them and one space more.
        let late = format!("{again} ");
        for _ in 0..PASTE_TRIES {
            if !self.put(&late) || self.send(&[Chord::Copy]).is_err() {
                return failed();
            }
            // As long as any answer takes: another look would leave the caret
            // before that space again.
            let now = self.read(&late, self.answer(), |now| now == copied);
            if now.as_ref() != Some(&copied) {
                // Nothing at all may be an app that stopped just then, unless it
                // read the paste, or emptied the clipboard, as Quill.
                if now.is_some() || taken || self.on_the_clipboard().is_none() {
                    self.came();
                }
                return true;
            }
            self.desk.sleep(TRY_AGAIN);
        }
        failed()
    }

    /// Selects so many characters back, and copies them over BLANK. In two runs
    /// where the app may follow a selection late: it would paste beside them.
    /// Where a copy with nothing selected moves the caret, in one, so that no key
    /// comes between.
    fn select_and_copy(&self, steps: usize) -> Result<(), Refusal> {
        if !self.put(BLANK) {
            return Err(Refusal::PasteHeldBack);
        }
        if self.by_one() {
            return self.send(&[Chord::Back(steps), Chord::Copy]);
        }
        self.send(&[Chord::Back(steps)])?;
        self.follow();
        self.send(&[Chord::Copy])
    }

    fn here(&self) -> bool {
        self.desk.allowed() && self.desk.window().as_ref() == Some(&self.window)
    }

    /// Whether the last `steps` characters copy as the fixed text's end. None
    /// where an editor may only be slow to say so.
    fn ends_right(&self, steps: usize, marker: &str) -> Option<bool> {
        self.follow();
        if !self.put(marker) {
            return None;
        }
        let look = self.look(Chord::Back(steps), self.release(steps));
        if self.send(&look).is_err() {
            match self.by_one() {
                true => self.let_go_by_one(steps),
                false => self.send(&[Chord::Right]).is_ok(),
            };
            return None;
        }
        // Fewer characters than were selected may be what an earlier look copied,
        // that came late. A space at the end may not show.
        let right = |end: &str| {
            let many = end.trim_end_matches('\n').chars().count() + 1 >= steps;
            many && !end.trim().is_empty() && self.fixed.trim_end().ends_with(end.trim_end())
        };
        let Some(shown) = self.read(marker, self.answer(), right) else {
            self.missed();
            return None;
        };
        if right(&shown) {
            self.proof.set(self.desk.clock());
            return Some(true);
        }
        // A little of the text's end is an editor still on its way back.
        if self.fixed.ends_with(&shown) {
            self.missed();
            return None;
        }
        (shown.chars().count() <= 2).then_some(false)
    }

    /// VOCO's own paste, and the wait until the app has taken its text. GTK asks
    /// for the text and goes on: keys that come before it is there are carried
    /// out first, and the words went in where those had taken the caret. False
    /// where it hasn't asked, so that no key may go, and None where nothing tells.
    fn paste(&self, text: &str) -> Result<Option<bool>, PasteFailure> {
        *self.pending.borrow_mut() = Some(text.into());
        self.fresh.set(true);
        let sent = self.desk.paste(text, &mut || self.here());
        if sent == Err(PasteFailure::NotSent) {
            self.came();
        }
        sent.map(|()| self.desk.taken(TAKES))
    }

    /// Pastes over the selected words and reads the text back.
    fn write(&self, head: &str, pages: usize) -> FieldOutcome {
        const UNREAD: &str = "the paste wasn't read";
        let (old, new) = (&self.pasted[self.from..], &self.fixed[self.from..]);
        let taken = match self.paste(new) {
            Ok(taken) => taken,
            Err(PasteFailure::NotSent) => return self.let_go(Refusal::PasteHeldBack),
            Err(PasteFailure::Unknown) => return uncertain("the paste's keys"),
        };
        let untaken = taken == Some(false);
        if untaken && self.by_one() {
            return uncertain(UNREAD);
        }
        // The keys arrive in order, but an app may read the clipboard later.
        // While the old words still copy, the paste hasn't come.
        let mut landed = self.by_one();
        for _ in 0..if landed { 0 } else { PASTE_TRIES } {
            if !self.put(new) || self.send(&[Chord::Copy]).is_err() {
                return uncertain("the window after the paste");
            }
            let copied = self.read(new, self.silence(), |now| is(now, old));
            if copied.is_none() && untaken {
                return uncertain(UNREAD);
            }
            landed = !copied.is_some_and(|copied| is(&copied, old));
            if landed {
                break;
            }
            self.desk.sleep(TRY_AGAIN);
        }
        if !landed {
            let _ = self.let_go(Refusal::NotPlaced);
            return uncertain("the paste never came");
        }
        // By single characters only what was written is read again, with a little
        // of what stands before it: the first question read the rest.
        let near = self.fixed[..self.from].char_indices().rev().nth(20);
        let shown = match self.by_one() {
            true => &self.fixed[near.map_or(0, |(at, _)| at)..],
            false => &self.fixed,
        };
        // Where nothing says that the app has read the paste, it stays on the
        // clipboard for the first question: taken away sooner, a slow app pasted
        // the old words again. After that it is those, so that a paste later still
        // writes them as they were. So it is where the new words are the answer.
        let mut marker = match taken == Some(true) || self.from == 0 && head.is_empty() {
            true => old,
            false => new,
        };
        let mut shows = None;
        for _ in 0..READ_TRIES {
            shows = match self.ask(shown, marker, pages, true) {
                Asked::Holds {
                    head: now,
                    unspaced,
                    ..
                } => {
                    self.came();
                    if !now.ends_with(head) && !head.ends_with(&now) {
                        return uncertain("the text before the dictation");
                    }
                    if !self.still_there(unspaced) {
                        return uncertain("the text after it was read");
                    }
                    return FieldOutcome::Changed {
                        method: Method::Keys,
                    };
                }
                Asked::Stopped(_) => return uncertain("the window after the paste"),
                Asked::Other(now) => {
                    // Without the old words before the caret, the paste came.
                    if before(&now, &self.pasted).is_none() {
                        self.came();
                    }
                    // A key took the page the question held: soon it can go back.
                    if now.chars().count() <= 2 && !self.fixed.ends_with(&now) {
                        break;
                    }
                    Some(now)
                }
                Asked::Silent => None,
            };
            marker = old;
            self.desk.sleep(TRY_AGAIN);
        }
        // The old words are still selected only where they show.
        if self.by_one() && shows.is_some_and(|now| now.ends_with(old)) {
            let _ = self.let_go(Refusal::NotPlaced);
        }
        uncertain("the text after the paste")
    }
}

/// From wherever Shift+Page Down left the selection's end: up past the caret,
/// which is where the selection still begins, and Right back to it.
fn back_to_the_caret(pages: usize) -> [Chord; 2] {
    [Chord::Up(pages + 1), Chord::Right]
}

#[cfg(test)]
#[path = "fix_keys_tests.rs"]
mod tests;
