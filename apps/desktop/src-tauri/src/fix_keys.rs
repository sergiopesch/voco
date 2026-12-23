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
//! inside. hterm, Chrome's Secure Shell, does pass Ctrl+Insert on, which a shell
//! shows as a few stray characters. Shift+Left, Shift+Home and the rest do reach it, and in a shell
//! Shift+Left types a "D". So no other key goes out until a selection came
//! back that ends with the pasted text, which no password field can answer and a
//! terminal only where the person selected that text in it. An app with a terminal of its own gets not even those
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
/// How many pages back the pasted text may reach.
const PAGES: usize = 16;
/// How often the selection is corrected before VOCO gives up.
const PLACE_TRIES: usize = 8;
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
        toolkit: desk.toolkit(&window),
        window,
        pasted: plain(pasted),
        fixed: plain(&fixed),
        from,
        proof: Cell::default(),
        pace: Cell::default(),
        late: Cell::default(),
        pending: RefCell::default(),
    };
    let outcome = field.change(unread);
    // The questions left a page of the person's text on the clipboard, or a
    // blank: what stays there is the dictation, as after any paste. But where the
    // app may still read a paste, that finds what it may write.
    let holds = match (field.pending.take(), &outcome) {
        (Some(late), FieldOutcome::Uncertain { .. }) => late,
        (_, FieldOutcome::Changed { .. }) => fixed,
        _ => pasted.to_string(),
    };
    desk.put(&holds);
    outcome
}

struct Field<'a> {
    desk: &'a dyn Desk,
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
    /// The app copied nothing in the run that selected, though it may be a field.
    late: Cell<bool>,
    /// Until the app shows that it read VOCO's last paste: what the clipboard
    /// must hold, should it read it only now.
    pending: RefCell<Option<String>>,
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

    /// Lets go of so many selected characters before the caret.
    fn release(&self, steps: usize) -> Chord {
        match self.by_one() {
            true => Chord::Forth(steps),
            false => Chord::Right,
        }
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

    /// Lets go of a selection that ends at the caret, once the app has shown it
    /// selects text: a terminal would take Right for its program.
    fn let_go(&self, then: Refusal) -> FieldOutcome {
        let old = self.pasted[self.from..].chars().count();
        match self.send(&[self.release(old)]) {
            Ok(()) => refused(then),
            Err(_) => uncertain(LEFT),
        }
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

    /// How long the app gets to copy what it has selected.
    fn answer(&self) -> Duration {
        self.pace
            .get()
            .map_or(ANSWER, |pace| (pace * TIMES).clamp(QUICKEST, SLOWEST))
    }

    /// How long until nothing copied means that nothing is selected.
    fn silence(&self) -> Duration {
        match (self.pace.get(), self.toolkit) {
            (Some(pace), _) => (pace * 3).clamp(NO_ANSWER, ANSWER),
            (None, Toolkit::Other) => FIRST_ANSWER,
            (None, _) => NO_ANSWER,
        }
    }

    /// Waits for the clipboard to hold something other than `old`, and for that
    /// to stop changing unless it is what was `wanted`.
    fn read(&self, old: &str, limit: Duration, wanted: impl Fn(&str) -> bool) -> Option<String> {
        let started = self.desk.clock();
        let mut last: Option<(String, Duration)> = None;
        loop {
            let now = self.desk.get().map(|text| plain(&text));
            if let Some(now) = now.filter(|now| now != old) {
                if wanted(&now) {
                    let took = self.desk.clock() - started;
                    self.pace.set(self.pace.get().max(Some(took)));
                    return Some(now);
                }
                match &last {
                    Some((text, since)) if *text == now => {
                        if self.desk.clock() - *since >= CALM {
                            return Some(now);
                        }
                    }
                    _ => last = Some((now, self.desk.clock())),
                }
            }
            if self.desk.clock() - started >= limit {
                return last.map(|(text, _)| text);
            }
            self.desk.sleep(POLL);
        }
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
        if !self.desk.put(marker) {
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
        self.late.set(self.toolkit == Toolkit::Other);
    }

    /// The same question by single characters. What copies is as long as `text`,
    /// or less where the field holds less.
    fn ask_by_one(&self, text: &str, marker: &str) -> Asked {
        let steps = text.chars().count();
        if !self.desk.put(marker) {
            return Asked::Stopped(Refusal::PasteHeldBack);
        }
        let run = [Chord::Back(steps), Chord::Copy, Chord::Forth(steps)];
        if let Err(reason) = self.send(&run) {
            // A modifier may have stopped the run once the text was selected.
            let selected = self.send(&[Chord::Copy]).is_ok()
                && self
                    .read(marker, self.answer(), |now| is(now, text))
                    .is_some_and(|now| is(&now, text));
            if selected {
                let _ = self.send(&[Chord::Forth(steps)]);
            }
            return Asked::Stopped(reason);
        }
        // An app draws after each step, so many take a while.
        let limit = self.answer() + Duration::from_millis(3) * steps as u32;
        match self.read(marker, limit, |now| is(now, text)) {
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
        // the character, and it stands in its place.
        let Some(now) = now.filter(|now| !now.ends_with('\n') && look().as_ref() == Some(now))
        else {
            return Err(uncertain(LOST));
        };
        if now.chars().count() > 1 {
            return Err(refused(Refusal::Selection));
        }
        match self.ask_by_one(&self.pasted, "??") {
            Asked::Other(held) => Err(self.moved_by_one(&held)),
            _ => Err(uncertain(LOST)),
        }
    }

    /// The text began within a look `steps` back, which copied `held`, so the way
    /// back went too far. From the text's start `held` leads to the caret.
    fn come_back(&self, held: &str, steps: usize) {
        let way = [Chord::Back(steps), Chord::Forth(held.chars().count())];
        let _ = self.send(&way);
    }

    /// The field answered with something else than the dictation. A key pressed
    /// within the question may have done that: then it answers otherwise now.
    fn moved_by_one(&self, held: &str) -> FieldOutcome {
        // Where the text began within the question, the way back went too far.
        let (steps, had) = (self.pasted.chars().count(), held.chars().count());
        // Nothing was selected, or all but the last character is still there: a
        // key took what was.
        let mut most = self.pasted.chars();
        most.next_back();
        if held.ends_with('\n') || held.contains(most.as_str()) {
            return uncertain(LOST);
        }
        if had < steps {
            self.come_back(held, steps);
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
        match self.read(BLANK, self.answer(), |now| is(now, old)) {
            Some(now) if is(&now, old) => {
                self.proof.set(self.desk.clock());
                Ok(())
            }
            copied => {
                // So much is selected still, or the editor copied its line.
                let steps = old.chars().count();
                if copied.is_some_and(|now| now.chars().count() == steps) {
                    let _ = self.let_go(Refusal::NotPlaced);
                }
                Err(uncertain(CHANGED))
            }
        }
    }

    /// Reads the text before the caret, with what a key left there, and whether
    /// that is all of it. By single characters, no more than LOOK_BACK of it.
    fn page(&self, pages: usize, marker: &str) -> Option<(String, bool)> {
        if !self.desk.put(marker) {
            return None;
        }
        if self.by_one() {
            let run = [Chord::Back(LOOK_BACK), Chord::Copy, Chord::Forth(LOOK_BACK)];
            self.send(&run).ok()?;
            let now = self.read(marker, self.answer(), |_| false)?;
            let had = now.chars().count();
            if had < LOOK_BACK {
                self.come_back(&now, LOOK_BACK);
            }
            return Some((now, had < LOOK_BACK));
        }
        self.send(&self.look(Chord::Up(pages), Chord::Right)).ok()?;
        self.read(marker, self.answer(), |_| false)
            .map(|now| (now.trim_end_matches('\n').to_string(), false))
    }

    /// What follows the caret, a few characters of it, or None where that can't
    /// be said. The caret comes back.
    fn next(&self, before: &str) -> Option<String> {
        const AHEAD: usize = 4;
        if !self.desk.put(BLANK) {
            return None;
        }
        if self.by_one() {
            // Never a copy with nothing selected: one step on, and what stands
            // before the caret then ends otherwise, or nothing follows.
            let back = before.chars().count().clamp(1, LOOK_BACK);
            let run = [
                Chord::Right,
                Chord::Back(back),
                Chord::Copy,
                Chord::Forth(back),
            ];
            self.send(&run).ok()?;
            let now = self.read(BLANK, self.answer(), |_| false)?;
            if before.ends_with(&now) {
                return Some(String::new());
            }
            // Right leaves such a selection at its start.
            self.send(&[Chord::Back(1), Chord::Right]).ok()?;
            return now.chars().last().map(String::from);
        }
        self.send(&[Chord::Forth(AHEAD), Chord::Copy]).ok()?;
        // Longer is an editor's copy of its line, where nothing is selected.
        let next = self
            .read(BLANK, self.silence(), |_| false)
            .filter(|next| next.chars().count() <= AHEAD);
        let Some(next) = next else {
            return Some(String::new());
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
        // The words may stand after the caret, as they were or as VOCO writes them,
        // if the person moved it there. Where not even the text before them
        // shows, anything after it says so.
        let Some(next) = self.next(&now) else {
            return unsure;
        };
        if let Some(next) = next.trim_end_matches('\n').chars().next() {
            let tails = [&gone, &self.pasted[self.from..], &self.fixed[self.from..]];
            if now == typed || tails.iter().any(|tail| tail.starts_with(next)) {
                return unsure;
            }
        }
        self.follow();
        // Never a text that ends the whole one, and one space more if the app
        // reads it only now.
        let late = format!("{gone} ");
        *self.pending.borrow_mut() = Some(late.clone());
        match self.desk.paste(&gone, &mut || self.here()) {
            Ok(()) => {}
            Err(failure) => {
                if matches!(failure, PasteFailure::NotSent) {
                    self.pending.take();
                }
                return unsure;
            }
        }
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
                    self.pending.take();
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
        let line = match self.by_one() {
            true => match self.starts_unselected() {
                Ok(()) => None,
                Err(outcome) => return self.whole_again(&seen, outcome),
            },
            false if !self.desk.put(BLANK) => return refused(Refusal::PasteHeldBack),
            false => {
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
            asked = self.ask(&self.pasted, BLANK, 1, false);
        }
        let (head, pages) = match asked {
            // The question copied what copied before it, so its keys selected
            // nothing that shows: a terminal on a web page answers so while the
            // dictation is selected in it.
            Asked::Holds { copied, .. } if line.as_ref() == Some(&copied) => {
                return refused(unread);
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
            Asked::Silent => return refused(unread),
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

    /// An outcome that isn't sure, after what a key replaced is put back.
    fn whole_again(&self, seen: &Seen, outcome: FieldOutcome) -> FieldOutcome {
        match outcome {
            // A paste still on its way would find what mending asks with.
            FieldOutcome::Uncertain { .. } if self.pending.borrow().is_none() && self.here() => {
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
            if !self.desk.put(BLANK) {
                return self.let_go_of_pages(uncertain(LEFT));
            }
            if self.send(&self.look(up, right)).is_err() {
                let _ = self.send(&[Chord::Right]);
                return uncertain(LEFT);
            }
            match self.read(BLANK, self.answer(), same) {
                Some(now) if same(&now) => return refused(Refusal::Moved),
                Some(_) => break,
                None => self.missed(),
            }
        }
        uncertain(LOST)
    }

    /// Refuses where the keys move by whole cells, as in a spreadsheet on a web
    /// page. Its chosen cell copies with nothing selected, as `line` did, like
    /// a line in an editor that copies the line. One step back selects another
    /// cell there, and in a text its last character.
    fn moves_by_characters(&self, line: &str) -> Result<(), FieldOutcome> {
        let copied = self.send(&[Chord::Back(1)]).and_then(|()| {
            self.follow();
            let mut now = None;
            for _ in 0..=COPIES {
                if !self.desk.put(BLANK) {
                    return Err(Refusal::PasteHeldBack);
                }
                self.send(&[Chord::Copy])?;
                now = self.read(BLANK, self.silence(), |_| false);
                // The run before copied its page as often, which a slow app may
                // only get to now.
                let page = |now: &str| before(now, &self.pasted).is_some() && !now.contains('\t');
                if !now.as_deref().is_some_and(|now| now != line && page(now)) {
                    break;
                }
            }
            Ok(now)
        });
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
        // Character by character the first keys select just these words. What a
        // word is differs: Chromium stops at a full stop, Firefox doesn't.
        let steps = old.chars().count();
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
                        self.moves_by_characters(line)?;
                        first.clone()
                    }
                    None => [&caret[..], &first[..]].concat(),
                }
            }
        };
        let mut again = true;
        let mut last = whole.clone();
        // How many of the pages may still come, that the questions and the way to
        // the caret copied: a slow app gets to them only now.
        let mut pages_due = 2 * COPIES + 1;
        // Once a selection was corrected, an answer may be an earlier one, that
        // came late: then only a second one like it counts.
        let mut sure = true;
        let mut on_its_way = false;
        for _ in 0..PLACE_TRIES + pages_due {
            // Never in one run with the copy: that may read the selection as it
            // was before the last of these keys, and the paste would then
            // replace more than was read.
            if !chords.is_empty() {
                if let Err(reason) = self.send(&chords) {
                    return Err(self.let_go(reason));
                }
                self.follow();
            }
            if !self.desk.put(BLANK) {
                return Err(self.let_go(Refusal::PasteHeldBack));
            }
            // Another copy, while the words' own is still to come, would answer once
            // the clipboard holds the new ones.
            if !on_its_way {
                if let Err(reason) = self.send(&[Chord::Copy]) {
                    return Err(self.let_go(reason));
                }
            }
            // Nothing is selected any more, or the app is slow. Where the text is
            // whole they are selected anew. Right would pass the caret on.
            let Some(now) = self.read(BLANK, self.answer(), |now| is(now, old)) else {
                if std::mem::take(&mut on_its_way) {
                    continue;
                }
                let whole = again
                    && matches!(
                        self.ask(&self.pasted, BLANK, pages, true),
                        Asked::Holds { .. }
                    );
                again = false;
                if !whole {
                    return Err(uncertain(CHANGED));
                }
                chords = first.clone();
                continue;
            };
            if is(&now, old) {
                self.proof.set(self.desk.clock());
                if sure {
                    return Ok(());
                }
                sure = true;
                on_its_way = false;
                chords.clear();
                continue;
            }
            if pages_due > 0 && now == whole {
                pages_due -= 1;
                chords.clear();
                on_its_way = true;
                continue;
            }
            on_its_way = false;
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
            let (has, wants) = (now.trim_end(), old.trim_end());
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
        let mut copied = self.read(BLANK, self.answer(), |now| now == last);
        // More of the text's end is what a look before copied, that came late.
        for _ in 0..COPIES * READ_TRIES {
            let late = |now: &String| whole(now).is_none() && shown.ends_with(now.trim_end());
            if !copied.as_ref().is_some_and(late) {
                break;
            }
            if !self.desk.put(BLANK) || self.send(&[Chord::Copy]).is_err() {
                return failed();
            }
            copied = self.read(BLANK, self.answer(), |now| now == last);
        }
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
        // Should the paste come only later, it writes them and one space more.
        let late = format!("{again} ");
        *self.pending.borrow_mut() = Some(late.clone());
        if let Err(failure) = self.desk.paste(&again, &mut || self.here()) {
            if matches!(failure, PasteFailure::NotSent) {
                self.pending.take();
            }
            return failed();
        }
        // A copy with nothing selected would move the caret there. The fix's own
        // paste came, so this one does.
        if self.by_one() {
            self.desk.sleep(TRY_AGAIN);
            return true;
        }
        // While they still copy, the paste hasn't come.
        for _ in 0..PASTE_TRIES {
            if !self.desk.put(&late) || self.send(&[Chord::Copy]).is_err() {
                return failed();
            }
            // As long as any answer takes: another look would leave the caret
            // before that space again.
            let now = self.read(&late, self.answer(), |now| now == copied);
            if now.is_none_or(|now| now != copied) {
                self.pending.take();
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
        if !self.desk.put(BLANK) {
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
        if !self.desk.put(marker) {
            return None;
        }
        let look = self.look(Chord::Back(steps), self.release(steps));
        if self.send(&look).is_err() {
            let _ = self.send(&[self.release(steps)]);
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

    /// Pastes over the selected words and reads the text back.
    fn write(&self, head: &str, pages: usize) -> FieldOutcome {
        let (old, new) = (&self.pasted[self.from..], &self.fixed[self.from..]);
        *self.pending.borrow_mut() = Some(old.to_string());
        match self.desk.paste(new, &mut || self.here()) {
            Ok(()) => {}
            Err(PasteFailure::NotSent) => {
                self.pending.take();
                return self.let_go(Refusal::PasteHeldBack);
            }
            Err(PasteFailure::Unknown) => return uncertain("the paste's keys"),
        }
        // The keys arrive in order, but an app may read the clipboard later.
        // While the old words still copy, the paste hasn't come. They are also
        // what the question then leaves on the clipboard, so a paste that comes
        // later still writes them as they were.
        let mut landed = self.by_one();
        for _ in 0..if landed { 0 } else { PASTE_TRIES } {
            if self.send(&[Chord::Copy]).is_err() {
                return uncertain("the window after the paste");
            }
            let copied = self.read(new, self.silence(), |now| is(now, old));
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
        for _ in 0..READ_TRIES {
            match self.ask(shown, old, pages, true) {
                Asked::Holds {
                    head: now,
                    unspaced,
                    ..
                } => {
                    self.pending.take();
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
                        self.pending.take();
                    }
                    // A key took the page the question held: soon it can go back.
                    if now.chars().count() <= 2 && !self.fixed.ends_with(&now) {
                        break;
                    }
                    self.desk.sleep(TRY_AGAIN);
                }
                Asked::Silent => self.desk.sleep(TRY_AGAIN),
            }
        }
        if self.by_one() {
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
