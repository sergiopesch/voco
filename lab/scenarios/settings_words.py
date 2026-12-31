"""My words and English spelling, through Settings and then in real dictations. Entries are typed or pasted into
the field as a person would: what the contract allows must be saved as written, what it refuses must be refused
with a reason and never saved, the 101st entry too. A listed term must be written as listed, a taught version must
be rewritten, spelling must follow the choice, and none of the words may reach a log."""
import json, re, subprocess, time
import vmlib as L
import scenarios.settings_common as S

PEPPER, DANCE, HONOR = ["1919-142785-0000"], L.LONGER, ["1673-143396-0000"]
FIELD = "Word or name*"
A40 = "abcdefghij abcdefghij abcdefghij abcdefg"       # four words, 40 characters
# what is typed, whether it must be saved (None: to be seen), what is saved if not the text itself
ADD = [
    ("LongPepper", True, None), ("longpepper", False, None), ("Long-Pepper", False, None), ("long pepper", False, None), ("LONG  PEPPER", False, None),
    ("Zo\u00eb", True, None), ("Zoe", False, None), ("ZOE\u0308", False, None),
    ("one two three four five", False, None), ("a" * 41, False, None), (A40, True, None), (A40 + "h", False, None),
    ("\U0001F600", False, None), ("C++", False, None), ("-dash", False, None), ("<b>bold</b>", False, None), ("semi;colon", False, None),
    ("\u6771\u4eac", True, None), ("\u0391\u03b8\u03ae\u03bd\u03b1", True, None), ("\u0645\u062d\u0645\u062f", True, None), ("\u0110\u1eb7ng Th\u1ecb H\u1ed3ng", True, None),
    ("\u0130stanbul", True, None), ("istanbul", False, None), ("\u0131stanbul", None, None),
    ("O\u2019Brien", True, None), ("o'brien", False, None), ("St. Ives", True, None), ("st ives", None, None),
    ("Stra\u00dfe", True, None), ("STRASSE", False, None), ("  spaced   out  ", True, "spaced out"),
    ("1\ufe0f\u20e3", None, None), ("\ufb01nance", None, None), ("x\u0301\u0301\u0301\u0301", False, None), ("Zxqvoco", True, None),
]


def count():
    """'N of 100' as the window says it, and the window's rows."""
    got = S.rows(); n = next((r["text"] for r in got if re.fullmatch(r"\d+ of 100", r["text"])), None) or next((r["desc"] for r in got if re.fullmatch(r"\d+ of 100", r["desc"])), None)
    return n, got
def words(): return (S.read_config() or {}).get("myWords") or []
def add(text, wait=2.5):
    """Types or pastes one entry and presses Add. Returns (what the field took, whether Add could be pressed, what VOCO said)."""
    shown = S.fill(FIELD, text); ok = S.press("Add", "push button", 0, wait); time.sleep(1.1)
    n, got = count()
    return shown, ok, S.alerts(got), n


def adding():
    L.check("My words: an empty list says so", (count()[0] or "").startswith("0 of 100") and words() == [], str(count()[0]))
    want = []
    for text, must, becomes in ADD:
        before = words(); shown, ok, said, n = add(text); after = words(); took = after != before
        entry = becomes or text
        if took and after[:-1] == before: want = after
        detail = f"field held {shown!r}; Add pressed={ok}; VOCO says {said}; {n}; list {'grew by ' + repr(after[-1]) if took else 'unchanged'}"
        if must is None: L.note(f"My words: {text!r} is {'saved' if took else 'refused'}", detail)
        elif must: L.check(f"My words: {text!r} is saved as written", took and after[-1] == entry and after[:-1] == before, detail)
        else: L.check(f"My words: {text!r} is refused with a reason and not saved", not took and (bool(said) or not ok), detail)
        if shown is not None and not took and must and text.strip() not in (shown or ""): L.q.shot("words-field")
    L.q.shot("words-added"); got = S.dump("My words, after the entries")
    L.check("My words: the window lists exactly what the file holds, in the same order", S.listed() == words(), f"window {S.listed()}\nfile {words()}")
    # Remove, and the entry it blocked can then be added.
    ok = S.press("Remove Zo\u00eb", "push button"); time.sleep(1.2)
    L.check("My words: Remove takes an entry out of the file", ok and "Zo\u00eb" not in words(), str(words())[:300])
    shown, ok, said, n = add("Zoe")
    L.check("My words: an entry refused as a duplicate is accepted once the other is removed", "Zoe" in words(), f"{said} {n}")
    return words()


def limit():
    """99 entries in the file, the 100th and 101st through the window; then 105 written by hand."""
    fill = [f"Filler{n:02d}" for n in range(99)]
    S.restore({"myWords": fill})
    if not S.open_settings("My words"): return L.check("My words: Settings opens with 99 entries", False)
    L.check("My words: 99 entries from the file are shown", (count()[0] or "").startswith("99 of 100"), str(count()[0]))
    shown, ok, said, n = add("LongPepper")
    L.check("My words: the 100th entry is saved", words() == fill + ["LongPepper"] and (n or "").startswith("100 of 100"), f"{n} {said}")
    shown, ok, said, n = add("Kubernetes")
    L.check("My words: the 101st entry is refused with the reason and not saved", len(words()) == 100 and "Kubernetes" not in words() and (not ok or any("100" in s for s in said)), f"Add pressed={ok}; VOCO says {said}; {n}")
    L.q.shot("words-101")
    S.hide(); time.sleep(1)
    if L.open_terminal():
        S.dictate(PEPPER, "My words: with 100 entries a listed term is written as listed", expect=["LongPepper"]); L.close_terminal()
    # By hand: five more than the limit.
    S.restore({"myWords": [f"Filler{n:03d}" for n in range(105)]})
    if not S.open_settings("My words"): return L.check("My words: Settings opens with 105 entries written by hand", False)
    n, got = count(); L.log("105 by hand:", n, S.alerts(got))
    ok = S.press("Remove Filler000", "push button"); time.sleep(1.5); n2, got = count()
    L.check("My words: a list a person wrote too long by hand can be shortened in Settings", ok and len(words()) == 104, f"{n} -> {n2}; file holds {len(words())}; VOCO says {S.alerts(got)}")
    L.q.shot("words-105"); S.hide()


def spelling_and_terms():
    """Real dictations: the spelling choice changes dictated words, a listed term is written as listed and never respelt."""
    if not L.open_terminal(): return
    S.dictate(PEPPER, "baseline: the pepper clip with no list")
    S.dictate(HONOR, "Spelling: British writes honour", expect=["honour"])
    L.close_terminal()
    for choice, expect, refuse in (("american", ["honor"], ["honour"]), ("as-recognised", [], [])):
        S.restore({"englishSpelling": choice})
        if L.open_terminal():
            S.dictate(HONOR, f"Spelling: {choice} writes {expect or 'what was recognised'}", expect=expect, refuse=refuse); L.close_terminal()
    S.restore({"myWords": ["LongPepper", "DOWSON", "Honor", "\u6771\u4eac", "\u0645\u062d\u0645\u062f", "Zo\u00eb", "1\ufe0f\u20e3", "\u0130stanbul"]})
    if L.open_terminal():
        S.dictate(PEPPER, "My words: a listed term is written as listed (LongPepper)", expect=["LongPepper"])
        S.dictate(DANCE, "My words: a listed name is written as listed in a long sentence (DOWSON)", expect=["DOWSON"])
        L.close_terminal()
    # The recogniser writes "honour" by itself, so the listed word that the other spelling must leave alone is that one.
    S.restore({"englishSpelling": "american", "myWords": ["honour"]})
    if L.open_terminal():
        S.dictate(HONOR, "My words: American spelling leaves the listed word honour alone", expect=["honour"], refuse=["honor "]); L.close_terminal()


def say_it(press_name, clips, seconds=14, wav=None):
    """Presses an entry's Say it, speaks, and returns what the window then says."""
    if not S.press(press_name, "push button", 0, 6): return None
    time.sleep(1.2); live = L.recording()
    if clips: L.say(clips)
    if wav: L.play(wav).wait()
    end = time.monotonic() + seconds
    while time.monotonic() < end:      # the check has ended once its button offers to say it again
        if any(r["role"] == "push button" and r["name"].startswith("Say it again: ") for r in S.rows()): break
        time.sleep(.7)
    time.sleep(.6)
    return live, S.rows()


def refused(label, got, why=()):
    """Nothing may offer to teach what was just heard, and the window must say one of these reasons."""
    offers, said = [x["name"] for x in got if x["name"] in ("Teach VOCO", "Teach anyway")], S.said(got)
    L.check(label, not offers and "VOCO heard" in said and any(w in said for w in why) and not (S.read_config() or {}).get("myWordsHeard"), f"offers {offers} | {said[-420:]}")
def refusals():
    """What Say it hears but must not learn: a sentence, a version across a pause, another entry of the list."""
    r = say_it("Say it*", L.LONGER, 25); live, got = r or (False, [])
    refused("Say it: a whole sentence is not offered for teaching, and VOCO asks for the word alone", got, ("Say just",))
    # The end of the longer clip, which the recogniser writes "Ernest Dowson, etcetera.": three words with a comma inside.
    w = L.W / "comma.wav"; subprocess.run(f"sox {L.clip(L.LONGER[0])} {w} trim -2.5 pad .3 .6", shell=True)
    r = say_it("Say it*", None, 14, wav=w); live, got = r or (False, []); said = S.said(got); offers = [x["name"] for x in got if x["name"] in ("Teach VOCO", "Teach anyway")]
    heard = re.search(r"VOCO heard \u201c([^\u201d]*)", said); comma = bool(heard and "," in heard[1])
    L.check("Say it: a version across a pause's comma is not offered, and VOCO asks for it without the pause", not offers and "without stopping" in said if comma else None, f"heard {heard and heard[1]!r}; offers {offers} | {said[-420:]}")
    # What VOCO hears is another entry of the list.
    S.hide(); S.restore({"myWords": ["Quixotica", "Illustration long pepper"]})
    if S.open_settings("My words"):
        r = say_it("Say it: Quixotica", PEPPER); live, got = r or (False, [])
        refused("Say it: what is another entry already is not offered for teaching", got, ("already writes",)); S.hide()
    S.restore({"myWords": ["Quixotica", "Zxqvoco"]}); S.open_settings("My words")
def teaching():
    S.restore({"myWords": ["Quixotica", "Zxqvoco"]})
    L.open_terminal(); typed = L.terminal_text(); S.clip("lab-sentinel-clipboard")
    if not S.open_settings("My words"): return L.check("Say it: Settings opens", False)
    # Nothing said.
    r = say_it("Say it: Quixotica", None, 12)
    if not r: return L.check("Say it: its button can be pressed", False, S.said()[:300])
    live, got = r
    L.check("Say it: the microphone opens, and with nothing said VOCO says so and closes it", live and "hear anything" in S.said(got) and not L.recording(), f"microphone opened={live} open now={L.recording()} | {S.said(got)[-300:]}")
    refusals()
    # Heard wrong: teach it.
    r = say_it("Say it*", PEPPER); live, got = r or (False, [])
    L.q.shot("words-heard"); L.log("after the pepper clip:\n" + "\n".join(S.line(x) for x in got[-14:]))
    teach = next((x["name"] for x in got if x["name"] in ("Teach VOCO", "Teach anyway")), None)
    L.check("Say it: VOCO shows what it heard and offers to learn it", (bool(teach) and "VOCO heard" in S.said(got)) or None, S.said(got)[-400:])
    if teach:
        S.press(teach, "push button"); time.sleep(1.5); got = S.rows(); c = S.read_config() or {}
        L.check("Say it: the taught version is saved for that entry", bool(c.get("myWordsHeard")) and all(h.get("writes") == "Quixotica" for h in c["myWordsHeard"]) and "learned" in S.said(got), f"{c.get('myWordsHeard')} | {S.said(got)[-300:]}")
        L.q.shot("words-taught")
    L.check("Say it: nothing was typed into the terminal and the clipboard is as it was", L.terminal_text() == typed and "lab-sentinel-clipboard" in S.clipboard(), f"terminal +{L.terminal_text()[len(typed):]!r}; clipboard {S.clipboard()[:80]!r}")
    S.hide(); time.sleep(1); L.q.click(640, 420); time.sleep(.6)
    heard = (S.read_config() or {}).get("myWordsHeard") or []
    if heard:
        S.dictate(PEPPER, "A taught version is rewritten in a real dictation", expect=["Quixotica"], wer=None)
    L.close_terminal()
    # Five versions for one entry, by the file; the sixth is refused in the window.
    five = [{"heard": f"pepper {w}", "writes": "Quixotica"} for w in ("one", "two", "three", "four", "five")]
    S.restore({"myWords": ["Quixotica"], "myWordsHeard": five})
    if S.open_settings("My words"):
        got = S.dump("My words with five taught versions"); L.q.shot("words-five")
        r = say_it("Say it*", PEPPER); live, got = r or (False, [])
        L.check("Say it: a sixth version for one entry is refused", "five versions" in S.said(got) and not any(x["name"] in ("Teach VOCO", "Teach anyway") for x in got) and len((S.read_config() or {}).get("myWordsHeard") or []) == 5, S.said(got)[-400:])
        ok = S.press("Forget*", "push button", 0, 5); time.sleep(1.2); left = (S.read_config() or {}).get("myWordsHeard") or []
        L.check("Say it: Forget removes one taught version from the file", ok and len(left) == 4, str(left))
        # An entry that is itself what another version is heard as must be refused.
        shown, ok, said, n = add("Pepper Two")
        L.check("My words: an entry that a taught version already rewrites is refused", "Pepper Two" not in words(), f"{said} {n}")
        S.hide()


def privacy(t0):
    """The list and what was taught stay in the settings file: not in the state folder, the journal or VOCO's caches."""
    out = L.me(f"grep -D skip -rl -i -e zxqvoco -e quixotica -e longpepper ~/.local/state ~/.local/share ~/.cache /var/tmp 2>/dev/null | grep -v lab- | head -20; echo ---; "
               f"journalctl --user --since=@{t0} --no-pager -o cat 2>/dev/null | grep -i -c -e zxqvoco -e quixotica -e longpepper; journalctl --since=@{t0} --no-pager -o cat 2>/dev/null | grep -i -e zxqvoco -e quixotica -e longpepper | grep -v -e 'sudo\\|sshd\\|bash\\|COMMAND' | head -5", 90)[1]
    files, _, rest = out.partition("---")
    L.check("Privacy: My words and taught versions are in no log, journal entry or cache", not files.strip() and rest.strip().splitlines()[:1] in ([], ["0"]) and len(rest.strip().splitlines()) <= 1, out[:900])
    L.check("Privacy: the settings folder is owner-only after all of it", not S.loose(S.modes()), S.modes()[:1500])


def run(P):
    t0 = L.now(); only = P.get("only")
    if not only or "adding" in only:
        S.restore()
        if S.open_settings("My words", "words-empty"): adding(); S.hide()
        else: L.check("My words: its page opens", False, S.said()[:300])
    if not only or "limit" in only: limit()
    if not only or "dictation" in only: spelling_and_terms()
    if not only or "teaching" in only: teaching()
    privacy(t0); S.restore()
