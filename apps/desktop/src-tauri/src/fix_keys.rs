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
//! What is selected is what the next key the person presses replaces. So a page
//! is only ever selected within one run of keys that also lets go of it, a few
//! milliseconds, and only the words VOCO is about to write again are held.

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
const LOST: &str = "a key may have replaced what the question selected";
const POLL: Duration = Duration::from_millis(12);
/// How long an app gets to copy with nothing selected, which most never do.
const NO_ANSWER: Duration = Duration::from_millis(140);
/// How long a copy may take.
const ANSWER: Duration = Duration::from_millis(600);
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
const MAX_STEPS: usize = 40;

fn plain(text: &str) -> String {
    text.replace('\u{a0}', " ").replace("\r\n", "\n")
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
        qt: desk.toolkit(&window) == Toolkit::Qt,
        window,
        pasted: plain(pasted),
        fixed: plain(&fixed),
        from,
    };
    let outcome = field.change(unread);
    // The questions left a page of the person's text on the clipboard, or a
    // blank: what stays there is the dictation, as after any paste.
    let holds = match outcome {
        FieldOutcome::Changed { .. } => &fixed,
        _ => pasted,
    };
    desk.put(holds);
    outcome
}

struct Field<'a> {
    desk: &'a dyn Desk,
    window: Window,
    /// One of Qt's own fields.
    qt: bool,
    pasted: String,
    fixed: String,
    /// The text from here to the caret is written again.
    from: usize,
}

/// The question's answer.
enum Asked {
    /// The text before the caret, up to the pasted text.
    Holds {
        head: String,
        pages: usize,
        /// The copy left out the space the text ends with.
        unspaced: bool,
    },
    /// It is a field, and holds something else there: what it copied.
    Other(String),
    /// Nothing came back: a terminal, a password, or an app with no such keys.
    Silent,
    /// The keys didn't go out, or go elsewhere now.
    Stopped(Refusal),
}

impl Field<'_> {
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
        if !self.qt {
            self.desk.sleep(FOLLOWS);
        }
    }

    /// Lets go of a selection that ends at the caret, once the app has shown it
    /// selects text: a terminal would take Right for its program.
    fn let_go(&self, then: Refusal) -> FieldOutcome {
        match self.send(&[Chord::Right]) {
            Ok(()) => refused(then),
            Err(_) => uncertain(LEFT),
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
        let mut old = marker.to_string();
        if !self.desk.put(marker) {
            return Asked::Stopped(Refusal::PasteHeldBack);
        }
        let mut answered = None;
        while pages <= PAGES {
            let let_go = match self.qt || proven {
                true => Chord::Right,
                false => Chord::Down(pages),
            };
            let mut chords = vec![Chord::Up(pages), Chord::Copy, let_go];
            if self.qt {
                chords.insert(1, Chord::Home);
            }
            if let Err(reason) = self.send(&chords) {
                // A modifier may have stopped the run after the pages were
                // selected: let go of them as soon as it is up.
                if matches!(reason, Refusal::PasteHeldBack) {
                    let _ = self.send(&[let_go]);
                }
                return Asked::Stopped(reason);
            }
            let holds = |now: &str| before(now, text).is_some();
            let Some(now) = self.read(&old, ANSWER, holds) else {
                break;
            };
            if let Some(head) = before(&now, text) {
                return Asked::Holds {
                    head: head.to_string(),
                    pages,
                    unspaced: text.ends_with(' ') && !now.trim_end_matches('\n').ends_with(' '),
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
        answered.map_or(Asked::Silent, Asked::Other)
    }

    fn change(&self, unread: Refusal) -> FieldOutcome {
        // Something is selected already: that copies, and stays as it is. Some
        // editors copy the line where nothing is, which holds the dictation.
        if !self.desk.put(BLANK) {
            return refused(Refusal::PasteHeldBack);
        }
        if let Err(reason) = self.send(&[Chord::Copy]) {
            return refused(reason);
        }
        let line = self.read(BLANK, NO_ANSWER, |_| false);
        let of_this = |line: &str| line.contains(self.pasted.trim_end());
        if line
            .as_deref()
            .is_some_and(|line| !line.trim().is_empty() && !of_this(line))
        {
            return refused(Refusal::Selection);
        }
        // An editor busy following the page's selection may miss the first
        // question. A second one does no more than the first where none answers.
        let (asked, missed) = match self.ask(&self.pasted, BLANK, 1, false) {
            Asked::Silent => (self.ask(&self.pasted, BLANK, 1, false), true),
            asked => (asked, false),
        };
        let (head, pages) = match asked {
            Asked::Holds { head, pages, .. } => (head, pages),
            // A key pressed in the question that went unanswered may have taken
            // the page: what copies now would then be all that is left.
            Asked::Other(_) if missed => return self.let_go_of_pages(uncertain(LOST)),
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
        match self.select(&head, pages) {
            Ok(()) => self.write(&head, pages),
            Err(outcome) => outcome,
        }
    }

    /// Lets go of what the question may have left selected.
    fn let_go_of_pages(&self, then: FieldOutcome) -> FieldOutcome {
        if self.qt {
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
        if !self.desk.put(BLANK) {
            return self.let_go_of_pages(uncertain(LEFT));
        }
        let [up, right] = back_to_the_caret(1);
        let mut look = vec![up, Chord::Copy, right];
        if self.qt {
            look.insert(1, Chord::Home);
        }
        if self.send(&look).is_err() {
            let _ = self.send(&[Chord::Right]);
            return uncertain(LEFT);
        }
        let held = held.trim_end();
        let same = |now: &str| {
            let now = now.trim_end();
            !now.is_empty() && (now.ends_with(held) || held.ends_with(now))
        };
        match self.read(BLANK, ANSWER, same) {
            Some(now) if same(&now) => refused(Refusal::Moved),
            _ => uncertain(LOST),
        }
    }

    /// Selects the old words before the caret.
    fn select(&self, head: &str, pages: usize) -> Result<(), FieldOutcome> {
        let old = &self.pasted[self.from..];
        let whole = format!("{head}{}", self.pasted);
        if !self.qt {
            if let Err(reason) = self.send(&back_to_the_caret(pages)) {
                return Err(self.let_go(reason));
            }
            self.follow();
        }
        let mut chords = vec![Chord::Words(old.split_whitespace().count())];
        let mut last = whole.clone();
        // The first answer may be all of the text, which the clipboard holds
        // already.
        if !self.desk.put(BLANK) {
            return Err(uncertain(LEFT));
        }
        let mut held = BLANK.to_string();
        for _ in 0..PLACE_TRIES {
            // Never in one run with the copy: that may read the selection as it
            // was before the last of these keys, and the paste would then
            // replace more than was read.
            for run in [&chords[..], &[Chord::Copy]] {
                if let Err(reason) = self.send(run) {
                    return Err(self.let_go(reason));
                }
                if run != [Chord::Copy] {
                    self.follow();
                }
            }
            let now = self
                .read(&held, ANSWER, |now| is(now, old))
                .unwrap_or_else(|| held.clone());
            if is(&now, old) {
                return Ok(());
            }
            let stuck = now == last;
            held = now.clone();
            last = now;
            let now = last.trim_end_matches('\n');
            // A key pressed meanwhile replaced what was selected.
            if now.trim().is_empty()
                || before(&whole, now).is_none() && !whole.trim_end().ends_with(now)
            {
                let _ = self.let_go(Refusal::NotPlaced);
                return Err(uncertain("the text changed while it was selected"));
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
    /// pages selected for a moment, and a key pressed just then replaced them
    /// after they were copied, so the copy read right with the text gone. Each
    /// look here selects less than the one it checks: the last word, two
    /// characters, and one, which is also written again. By characters, since
    /// for some editors a last space is a word.
    fn still_there(&self, unspaced: bool) -> bool {
        // Never a text that ends the fixed one.
        let marker = format!("{}?", self.fixed);
        let word = self.fixed.split_whitespace().last().unwrap_or_default();
        let word = word.chars().count().clamp(2, MAX_STEPS);
        [word + 1, 2]
            .into_iter()
            .all(|steps| self.looks_right(steps, unspaced, &marker))
            && self.write_the_end(unspaced, &marker)
    }

    fn looks_right(&self, steps: usize, unspaced: bool, marker: &str) -> bool {
        (0..READ_TRIES).any(|_| self.ends_right(steps, unspaced, marker))
    }

    /// The last look, at the last character, after a dictation its space. No
    /// look could come after it to see that a key replaced what it selected, so
    /// it writes that character again: a key pressed at any moment here then
    /// stands before it, and nothing is lost. A key that came before is what
    /// copies instead, and then nothing is written.
    fn write_the_end(&self, unspaced: bool, marker: &str) -> bool {
        // An editor that doesn't draw a last space, as Quill in Chromium, has
        // the caret before it now, where the next dictation would join the last
        // word. It gets the space again too.
        let shown = match unspaced {
            true => self.fixed.trim_end(),
            false => &self.fixed,
        };
        let Some(last) = shown.chars().last() else {
            return false;
        };
        let last = last.to_string();
        let again = match unspaced {
            true => format!("{last} "),
            false => last.clone(),
        };
        let failed = || {
            let _ = self.send(&[Chord::Right]);
            false
        };
        self.follow();
        if !self.desk.put(BLANK) {
            return false;
        }
        // Two runs, as where the words are selected: an editor that follows late
        // would paste beside the character.
        for run in [Chord::Back(1), Chord::Copy] {
            if self.send(&[run]).is_err() {
                return failed();
            }
            if run != Chord::Copy {
                self.follow();
            }
        }
        let space = last == BLANK;
        let limit = if space { NO_ANSWER } else { ANSWER };
        let copied = self.read(BLANK, limit, |now| now == last);
        match copied.as_deref().map(|now| now.trim_matches('\n')) {
            Some(now) if now == last => {}
            // The clipboard held a space already, or a space alone isn't copied.
            None | Some("") if space => {}
            // The caret stood after the space it doesn't draw.
            None | Some("") if unspaced => {
                let _ = self.send(&[Chord::Right]);
                return self.looks_right(1, true, marker)
                    && self.desk.paste(BLANK, &mut || self.here()).is_ok();
            }
            _ => return failed(),
        }
        if self.desk.paste(&again, &mut || self.here()).is_err() {
            return failed();
        }
        // While the character still copies, the paste hasn't come. Should it
        // come only now, it writes the character and one space more.
        let late = format!("{again} ");
        for _ in 0..PASTE_TRIES {
            if !self.desk.put(&late) || self.send(&[Chord::Copy]).is_err() {
                return failed();
            }
            let copied = self.read(&late, NO_ANSWER, |now| now == last);
            if copied.is_none_or(|now| now.trim_matches('\n') != last) {
                return true;
            }
            self.desk.sleep(TRY_AGAIN);
        }
        failed()
    }

    fn here(&self) -> bool {
        self.desk.allowed() && self.desk.window().as_ref() == Some(&self.window)
    }

    /// Whether the last `steps` characters copy as the fixed text's end.
    fn ends_right(&self, steps: usize, unspaced: bool, marker: &str) -> bool {
        self.follow();
        if !self.desk.put(marker) {
            return false;
        }
        let look = [Chord::Back(steps), Chord::Copy, Chord::Right];
        if self.send(&look).is_err() {
            let _ = self.send(&[Chord::Right]);
            return false;
        }
        // Some editors copy no space that stands alone.
        let space = steps == 1 && self.fixed.ends_with(' ');
        let limit = if space { NO_ANSWER } else { ANSWER };
        let right = |end: &str| {
            !end.trim().is_empty()
                && self.fixed.trim_end().ends_with(end.trim_end())
                // One character of a text that shows its last space is that.
                && (!space || unspaced || end.ends_with(' '))
        };
        match self.read(marker, limit, right) {
            Some(end) if !end.trim().is_empty() => right(&end),
            _ => space,
        }
    }

    /// Pastes over the selected words and reads the text back.
    fn write(&self, head: &str, pages: usize) -> FieldOutcome {
        let (old, new) = (&self.pasted[self.from..], &self.fixed[self.from..]);
        match self.desk.paste(new, &mut || self.here()) {
            Ok(()) => {}
            Err(PasteFailure::NotSent) => return self.let_go(Refusal::PasteHeldBack),
            Err(PasteFailure::Unknown) => return uncertain("the paste's keys"),
        }
        // The keys arrive in order, but an app may read the clipboard later.
        // While the old words still copy, the paste hasn't come. They are also
        // what the question then leaves on the clipboard, so a paste that comes
        // later still writes them as they were.
        let mut landed = false;
        for _ in 0..PASTE_TRIES {
            if self.send(&[Chord::Copy]).is_err() {
                return uncertain("the window after the paste");
            }
            let copied = self.read(new, NO_ANSWER, |now| is(now, old));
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
        for _ in 0..READ_TRIES {
            match self.ask(&self.fixed, old, pages, true) {
                Asked::Holds {
                    head: now,
                    unspaced,
                    ..
                } => {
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
                Asked::Other(_) | Asked::Silent => self.desk.sleep(TRY_AGAIN),
            }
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
