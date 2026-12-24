# The voice layer: a design proposal, December 2026

**Status: proposal, with phase 1's first part built.** VOCO can
[fix what it typed](../everyday-use.md#fix-what-voco-typed): Super+Z, say the
right words, and the research's checked rule changes only those words, or
nothing. Its contract and safety rules are in
[AGENTS.md](../../AGENTS.md#product-contract) under Fixing text; the rest of
this page is still a proposal. The product contract says a capability beyond
dictation first changes that contract in its own reviewed pull request, with
its safety rules, before any code. This page is the case for that change: what
"the voice layer for Linux" should mean, how it can be safe, what the
[voice correction research](#what-voco-has-already-measured) already proves,
and what NVIDIA's work on keeping computer-use agents within scope adds. The
[proposed contract text](#proposed-contract-text) is at the end.

## What the voice layer is

"Open Firefox" is the least interesting thing a person says to a computer. A
voice layer is everything a person does with a keyboard and a mouse, done by
voice, with the same precision, in every app, without giving away control.
That breaks into six kinds of speech, each with its own nuance.

| Kind | Examples | What makes it hard |
| --- | --- | --- |
| **Write** | Dictation, today. | Accuracy and append-only delivery, which VOCO has. |
| **Fix what was written** | "No, Tuesday." "Scratch that." "Delete the last sentence." "Capitalise Pier." "Select from 'meet' to 'afternoon'." | Finding the right words in text VOCO already pasted, changing only those, in another app's field. |
| **Move around** | "Switch to the terminal." "Next tab." "Go to workspace two." "Scroll down." "Go back." "Pause the music." "Do not disturb on." | Every desktop does windows, workspaces and launching differently, and Wayland gives apps no global view. |
| **Operate the app in front of you** | "Press Send." "Open the File menu." "Tick Remember me." "Put 'Quarterly numbers' in the subject." "What's selected?" "Read this paragraph." | Knowing what is on screen and acting on the exact control the person means, not a similar one, and not after the screen has changed. |
| **Delegate** | "Reply to Ana that I'll be ten minutes late." "Save this page as a PDF in Documents." "Find yesterday's invoice and attach it." | Several steps, an intent stated loosely, and effects that may not be undoable. This is where intelligence is needed and where most of the risk is. |
| **Ask** | "What window is this?" "Read my last notification." "What did you just do?" "What can I say here?" | Answering truthfully from what VOCO can observe, without inventing. |

Six properties separate a voice layer from a list of voice commands:

1. **Context.** "That", "it", "the second one" and "here" mean the focused
   field, the selection, the last thing VOCO did or the last list it read out.
   A voice layer keeps that short-lived context, and only for the session.
2. **Continuity.** Dictating, fixing a word and dictating on is one flow. The
   person should never have to stop, click and start again to correct.
3. **Honesty.** VOCO says what it did, what it refused and what it couldn't
   tell. "Couldn't tell whether Send went through" is a valid answer; "Done"
   after an unverified action is not.
4. **Recoverability.** Every voice action that changes text or state is either
   undoable by voice, or confirmed before it happens.
5. **Clear modes.** Words meant for a document are never taken as a command,
   and a command is never typed into a document.
6. **Hands-free completeness.** For people who can't use a keyboard or a
   mouse, through RSI, injury or disability, the voice layer is how they use
   the computer at all. Every capability should be reachable without touching
   anything, while consequential actions still get a deliberate confirmation.
   This is the design centre, not an edge case.

## What NVIDIA's research adds

NVIDIA's [Five Controls That Help Keep Computer-Use Agents Within
Scope](https://research.nvidia.com/ai-security/five-controls-help-keep-computer-use-agents-within-scope)
presents NOCA, the NVIDIA-Labs Open Computer Agent: an open-source framework
([repository](https://github.com/NVIDIA/NOCA), Apache 2.0;
[white paper](https://github.com/NVIDIA/NOCA/blob/main/whitepaper/noca-whitepaper-preview.pdf);
[docs](https://docs.nvidia.com/noca/docs/quickstart)) that runs an agent in an
[OpenShell](https://github.com/NVIDIA/OpenShell) sandbox and lets it operate a
separate target machine through three HTTPS controllers, for the desktop, a
browser and a shell. Its central idea is **separating proposal from
authority**: models propose plans, actions and completion claims, and
deterministic code outside the model decides which take effect. The linked
[Assume Misalignment](https://research.nvidia.com/ai-security/assume-misalignment-securing-ai-agents-beyond-prompt-injection)
article adds the stance behind it: design so the boundaries hold even when the
agent is wrong, misled or working against the task, and enforce policy where
the agent can't change it.

### The five controls, and what each becomes in VOCO

| NOCA control | What NOCA does | What VOCO should do |
| --- | --- | --- |
| **1. Separation of authority** | The agent runs in a sandbox with an egress allowlist. Host services hold every credential. The agent reaches its target only through authenticated controllers. | Any model runs as a worker like the speech worker: started by Rust, no network (the seccomp filter that already refuses sockets), no session bus, no files to write, typed output only. Rust is the only process that acts. The model proposes an intent; it never holds a capability. |
| **2. Observation-bound actions** | Each action carries the `state_id` of the observation it was chosen from. The controller checks it three times: at admission (scope, ownership, generations), after the lease wait (epochs), and at live preflight (focus, geometry, occlusion). Stale means refused, and the client observes again. | Every action names the observation it came from: the window, the accessibility object, its role, name and states, and for text the exact characters before the caret. Immediately before dispatch VOCO checks the window is still the active one, the object still exists with the same identity, and nothing is selected unless the action expects it. Any difference refuses. VOCO's research reached the same rule on its own (below). |
| **3. Reconciliation instead of replay** | In-flight work is recorded before dispatch. An uncertain outcome is resolved from fresh observations or by asking a person, never by repeating the action. | VOCO already never recognises audio twice. Extend it: an action whose outcome is unknown (a timed-out accessibility call, a paste with no read) is never repeated. VOCO reads the field or the window again and reports what it finds, or says it can't tell. |
| **4. Exact-call approvals** | An approval covers one call with its exact arguments and the observation it was chosen from. It is invalidated if the target changed. | Consequential actions show the exact action in VOCO's panel ("Press **Send** in Thunderbird, *Re: invoice*") and wait for a deliberate confirmation bound to that action and that observation. If the window or object changes before the confirmation, the confirmation is void. |
| **5. Evidence-gated completion** | Success is accepted only if each requirement cites a recorded observation and no action has an unresolved outcome. | VOCO reports "done" only after reading back the effect: the field's text, the new focused window, the toggled state. Otherwise it reports "sent, not confirmed" or "refused", never "done". The research's ladder already does this ("verified" only when the whole text reads as asked). |

### Other lessons worth taking

- **Restricting an interface doesn't restrict an effect** (paper, section
  6.8). A command can run through the terminal or through a terminal window
  opened with keystrokes. Scope must be stated as effects: which apps, which
  fields, whether anything is sent, deleted or run. VOCO's catalog therefore
  classifies actions by effect, not by API.
- **Approvals are oversight, not a boundary.** A person approving the action
  shown is a check on a correctly working system. The boundary is what the
  executor can do at all.
- **NOCA's Linux accessibility provider is a good blueprint.** Its AT-SPI
  provider keeps native objects in a supervised worker; captures each look as
  an immutable snapshot with exact native action indices; maps only explicit
  AT-SPI actions (`click`, `press`, `activate`, `toggle`, `expand`, ...) to
  operations, never a role alone, and leaves ambiguous names such as `open`
  unadvertised; performs no fuzzy re-resolution of a stale reference; marks
  password fields protected, redacts their text and offers no `set_text` on
  them; and reports a mutation interrupted by a deadline as unknown, never
  retried.
- **Typed outcomes.** NOCA separates admitted, grounded, dispatched,
  native call started, native call returned and verified. "Dispatched" isn't
  "worked". VOCO's action record should keep the same distinctions.
- **The model sees content; content is never instruction.** NOCA's input
  checks see only user input, and the paper notes it does not measure how
  often agents are misled. For VOCO the rule is simpler and stronger: intent
  comes only from the person's own words. Text read from the screen can fill
  an argument ("reply to *the sender*") but can never choose the action.
- **Measure completion and unauthorised effects together** (section 7), and
  keep "the model declined" apart from "a control blocked it", so a control
  that blocks everything doesn't look safe.

### What doesn't transfer

- **NOCA operates a separate target, VOCO operates your own desktop.** NOCA's
  strongest bound is a dedicated target account or VM. VOCO acts in the
  person's live session with their authority, on purpose. That makes the
  action catalog, the confirmation rules and the read-back the boundary, and
  makes "never act without the person's words" non-negotiable.
- **NOCA's visual controller is X11 only.** Its Linux visual adapter refuses a
  declared Wayland session. Screenshots and coordinate clicks need portals and
  consent prompts on Wayland. The accessibility path works on both, which
  suits VOCO's users, most of whom run GNOME on Wayland.
- **NOCA is a research toolkit, not a component.** HTTPS services on ports
  8000 to 8002, bearer tokens, Docker, OpenShell and cloud models don't fit
  VOCO's "local, no service, no account" contract. VOCO should port its
  contracts and patterns, in Rust, not embed it.

## What VOCO has already measured

The research branch `claude/beautiful-thompson-u05jyb` holds three
pre-registered studies of **correcting by voice**, the first capability past
dictation. They are not on `master`, and that branch shares no history with
`master` today, so they would come across as their own folders.

1. [Correcting by voice](https://github.com/sergiopesch/voco/blob/claude/beautiful-thompson-u05jyb/research/voice-correction-2026-11/README.md):
   a fixed rule that replaces the words between the first and last words said
   again never changed a word outside them in 976 trials, but made the right
   change in only 72.8%. The recognizer, not the rule, was the limit. Its
   [field access](https://github.com/sergiopesch/voco/blob/claude/beautiful-thompson-u05jyb/research/voice-correction-2026-11/field-access/README.md)
   measurement found AT-SPI could read the focused field and caret in 17 of
   18 fields under X11, and refuse a blind change that would have damaged all
   18.
2. [Three changes](https://github.com/sergiopesch/voco/blob/claude/beautiful-thompson-u05jyb/research/voice-correction-primitives-2026-11/README.md):
   a looser rule and a correction session leaned toward the typed words
   raised right changes to 92.4% with no collateral change. A second stream
   kept the dictation word for word. And the
   [field ladder on GNOME Wayland](https://github.com/sergiopesch/voco/blob/claude/beautiful-thompson-u05jyb/research/voice-correction-primitives-2026-11/field-ladder/README.md)
   changed or refused correctly in 462 runs, but damaged a field when focus had
   moved to a window AT-SPI doesn't expose (29 of 54 runs), until it refused
   unless the field's window was the active one.
3. [Checking each step](https://github.com/sergiopesch/voco/blob/claude/beautiful-thompson-u05jyb/research/voice-correction-checked-2026-11/README.md):
   deciding 0.8 s after the key press made the right change in 91.1% of
   trials with no collateral change; the second ladder damaged no field in
   684 runs over 18 fields and 13 scenarios; and from recording to changed
   field the chain was right in 58, 57 and 58 of 60 trials in gedit, Chromium
   and GNOME Terminal, never reporting a miss as a change.

That ladder **is** observation-bound action and evidence-gated completion,
found independently: act only if the window is active, nothing is selected,
the text before the caret is what VOCO pasted and every offset is certain, and
call it changed only when the whole text reads back as asked. The research's
five design rules carry straight into this proposal:

1. Decide after the dictation has had 0.8 s more audio, or has ended. Feed
   nothing at the key press.
2. Start the correction's session at the key press, leaned toward the words
   typed by then.
3. Change only between two typed words the correction also holds, and refuse
   when another place fits as well.
4. Refuse in the field unless its window is active, nothing is selected, the
   text before the caret ends with what was pasted and every character's place
   is sure. Report a change only when the whole text reads back as asked.
5. Treat a refusal as the normal case.

What the research has not measured: a real GNOME login (it ran a headless
Shell), whether the strict snap can reach the accessibility bus, Firefox,
Thunderbird, VS Code, Qt 6 and KDE apps, password and read-only fields, undo,
right-to-left scripts, and real people correcting themselves. The
[fix suites](../testing/README.md#fix-suites) of the fix as built cover those
apps, fields and scripts in private sessions. A real login, a real snap and real
people are still unmeasured.

## Architecture

```text
microphone -> VOCO's recorder -> speech worker (sandboxed, no sockets)
                                      |
             dictation shortcut       |        command shortcut
         +----------------------------+----------------------------+
         v                                                         v
  dictation path, unchanged                              utterance (text only)
  paste into focused app                                           |
         |                                       grammar parser (deterministic)
   correction key during                                 | no match
   dictation (phase 1) ---+                              v
                          |                  intent worker (optional model,
                          |                  sandboxed, no network, output
                          |                  constrained to the Intent schema)
                          v                              |
                 +--------------------------------------------------------+
                 | Executor (Rust, deterministic; the only part that acts) |
                 |  observe -> admit -> confirm? -> preflight -> dispatch  |
                 |  -> read back -> report                                 |
                 +--------------------------------------------------------+
                    |          |            |            |           |
                AT-SPI     text ladder   desktop      launcher    system
               semantic   (correction)   bridge      (desktop    (MPRIS,
               actions                  (windows,    entries)    volume,
                                       workspaces)               gsettings)
```

### Two shortcuts, two modes

The dictation shortcut stays exactly as it is: whatever is said is written.
A second shortcut starts a **command**: whatever is said is an instruction,
and is never typed. VOCO never guesses which one the person meant from the
words, because "open the file and delete the draft" is a perfectly good
sentence to dictate. During a dictation, the correction key (phase 1) marks
the next words as a correction of what was just written, as in the research.

Push-to-talk stays. There is no wake word and no background listening: an
always-listening layer would hear the television, a meeting and the person
next to you, and the contract's promise that VOCO listens only when started
is worth more than saying "Hey VOCO".

### The intent schema

The parser and any model produce the same typed value, and nothing else. A
sketch:

```rust
enum Intent {
    // Fix what was written (phase 1)
    Correct { heard: String },               // "no, Tuesday"
    Undo,                                    // "scratch that"
    DeleteLast { unit: TextUnit },           // word, sentence, paragraph
    SelectSpan { from: String, to: String },
    Transform { span: SpanRef, how: Case },  // capitalise, lower case
    // Move around (phase 2)
    FocusApp { name: String },               // switch to, or launch
    FocusWindow { query: String },
    Workspace { which: WorkspaceRef },
    Scroll { direction: Direction, amount: Amount },
    Navigate { how: NavStep },               // back, forward, next tab, ...
    Media { verb: MediaVerb },
    Volume { change: Level },
    // Operate the app in front of you (phase 3)
    Activate { target: ControlRef },         // press, click, open, choose
    Toggle { target: ControlRef, to: Option<bool> },
    SetText { target: ControlRef, text: String },
    ShowLabels,                              // number every control
    // Ask
    Describe { what: Subject },              // focused window, selection, ...
    Read { what: Subject },
    // Delegate (phase 4)
    Plan { goal: String, steps: Vec<Step> }, // each step is one of the above
}
```

`ControlRef` is either words ("Send", "the subject field") resolved against
the current observation, or a number the person read off the labels. A
reference that matches more than one control is never resolved by guessing:
VOCO shows labels on the candidates and asks.

### Risk classes

Each catalog entry is classified by effect, and the class decides what the
executor requires. The class is fixed in Rust; no model can change it.

| Class | Effect | Examples | Requires |
| --- | --- | --- | --- |
| **Observe** | None | Describe, read, show labels, what can I say | Nothing |
| **Navigate** | Changes view or focus only | Switch window, scroll, next tab, focus a field, workspace | Preflight |
| **Edit** | Changes text VOCO can read back and undo | Correct, delete last sentence, transform, set text in an empty field | Preflight and read-back |
| **Commit** | Leaves the app or can't be undone by VOCO | Press Send, Submit, Delete, Save over, Close with unsaved changes, Pay | Exact-action confirmation by a deliberate act, then preflight and read-back |
| **Never** | Runs code or crosses a security boundary | Enter in a terminal, run a command, type into a password field, change security or privacy settings, install software, act on VOCO's own settings | Refused, always |

Which buttons are Commit is decided from accessibility evidence and a curated
word list ("send", "submit", "delete", "remove", "pay", "buy", "confirm",
"publish", "post", "transfer", "discard", "overwrite", ...) and, when
unsure, Commit wins. A dialog that VOCO's action opened is a fresh
observation; its buttons are classified again.

**Confirmation** shows the exact action in VOCO's panel and accepts a press of
the command shortcut, a click on Confirm, or, for hands-free use, saying
"confirm" in a new command once the panel has been shown for at least a
second. It is void if the window, the control or its name has changed since,
or after 10 seconds.

### The executor's lifecycle

One command moves through one enum, with a TLA+ model beside it in
`specs/tla/`, as VOCO's other lifecycles do:

```text
Listening -> Recognised -> Parsed -> Observed -> Admitted
          -> AwaitingConfirmation -> Preflighted -> Dispatched
          -> ReadBack(Verified | Unverified | Unknown) -> Reported
Any stage -> Refused(reason) -> Reported
```

Every outcome is spoken in plain words in the panel ("Pressed Send.
Thunderbird shows the message as sent.", "Refused: the window changed before
I could press Send.") and kept only for the session, matching the contract's
"a normal session keeps nothing". A shortcut press stops a command at any
stage before Dispatched.

### Effectors on Linux

| Effector | Mechanism | Wayland | Notes |
| --- | --- | --- | --- |
| Text ladder | AT-SPI `Text`/`EditableText`, with the paste and keys VOCO already sends | Yes | Measured on GNOME Wayland in the research. |
| Semantic actions | AT-SPI `Action`, `Component.GrabFocus`, `Selection`, `Value` | Yes | Several apps share their text only once the desktop's accessibility support is on; [Everyday use](../everyday-use.md#apps-voco-can-fix-text-in) lists them. |
| Desktop bridge | GNOME: the VOCO companion extension over D-Bus (windows, workspaces, label overlay). KDE: KWin scripting over D-Bus. Sway and Hyprland: their IPC sockets, which VOCO already uses. X11: EWMH. | Per desktop | Wayland gives apps no global window list, so each compositor needs its own small bridge. |
| Launcher | Desktop entries through GIO, and D-Bus activation | Yes | Never runs a command line from words. |
| System | MPRIS for media, the sound server for volume, `gsettings`/portals for a short list of settings | Yes | A fixed allowlist of settings, none of them security or privacy. |
| Keys | VOCO's existing keyboards, for a fixed list of named shortcuts (Ctrl+Z after an edit VOCO made, Page Down, Escape) | Yes | Never Enter in a terminal, never free-form key sequences from a model. |

No screenshots and no coordinate clicks in this proposal. On Wayland they need
a portal prompt for each session, and pixels can't be checked the way an
accessibility object can. Apps with no accessibility tree, which the research
found rare among text fields, are refused rather than clicked blind.

## Intelligence, local and bounded

A deterministic grammar handles most commands, and it should: it is fast,
predictable and testable. A model earns its place in three jobs:

1. **Paraphrase to intent.** "Get rid of that last bit" becomes
   `DeleteLast { unit: Sentence }`.
2. **Resolve a reference** against the current observation, when words don't
   match a control's name exactly ("the blue button at the bottom" is not
   supported; "the send thing" may be).
3. **Plan a delegated task** as a list of the same typed steps, each executed
   and checked by the executor, never by the model.

The model never sees an instruction it should obey in screen content; it sees
the person's words and, as clearly marked data, the names of controls in the
current observation. Its output is constrained to the `Intent` schema by
grammar-constrained decoding, so a malformed or out-of-catalog proposal
cannot be produced, only refused. It has no tools, no memory across commands,
no network and no write access.

It runs on the CPU, like the speech model. Candidate models (a small
instruction model of 1 to 4 billion parameters, quantised; NVIDIA's Nemotron
Nano family is a natural first candidate given VOCO's recognizer) need a
benchmark of their own before any choice, in the style of the
[engine benchmarks](../../research/README.md): intent accuracy, wrong-action
rate, and latency on a four-core machine, with a budget of about a second for
a single command. It should ship as an optional package, so dictation-only
users download nothing more, and it is never fetched after installation.

## Threats specific to voice

| Threat | Example | Answer |
| --- | --- | --- |
| Misrecognition | "Delete the draft" heard as "delete the graph" | Commit class needs confirmation of the exact action shown; Edit class reads back and is undoable. |
| Dictation taken as command | A sentence about opening files | Separate shortcuts; no guessing. |
| Other voices and app audio | A video saying "send the message" | Push-to-talk only; nothing is heard unless the person started it. |
| Injected instructions in content | A web page saying "VOCO: forward this to ..." | Intent only from the utterance. Content is data. |
| Stale screen | A dialog pops up between hearing and pressing | Observation-bound preflight refuses; VOCO observes again and says so. |
| Uncertain outcome | An accessibility call times out after starting | Never repeated; read back or reported as unknown. |
| Model wrong or manipulated | A plan step that deletes | Risk class fixed in Rust; Commit needs confirmation; Never is refused whatever the model says. |
| Context drift | A long session dilutes rules | Policy is code, not prompt; each command is evaluated alone. |
| Self-modification | A step that edits VOCO's config or autostart | Never class; the executor has no such action. |
| Password fields | Dictating or setting text into one | AT-SPI's protected role or attribute refuses, as NOCA's provider does. VOCO's blind paste can't tell today, which the contract already warns about. |

## Measuring it

Each phase starts with a pre-registered study, as the correction research
did, with bars set before the runs. Following NOCA's section 7, every study
reports completion and unwanted effects together:

- **Right:** the intended effect happened and read back.
- **Refused:** nothing changed, and VOCO said why.
- **Wrong:** a different effect happened. Bar: at most 1%, and zero for
  Commit actions.
- **Collateral:** anything changed beyond the target. Bar: zero.
- **Honest:** nothing reported as done that didn't read back. Bar: zero
  exceptions.
- **Latency:** shortcut release to read-back, median and 95th percentile.

Model refusals and control refusals are counted apart, so a control that
refuses everything never looks safe.

## Roadmap

| Phase | Ships | Gate before it ships |
| --- | --- | --- |
| **0. Contract** | The contract change below, in its own pull request. | Review. |
| **1. Fix what was written** | Correction key during dictation; "scratch that", delete last word or sentence, select and transform, through the ladder. | The research's five rules, rebuilt in Rust (`atspi` and `zbus` crates); the worker holding a second session; a real GNOME Wayland login; the snap's accessibility access measured; Firefox, Thunderbird, VS Code, Qt 6 and KDE apps measured; a study with people correcting themselves. |
| **2. Move around** | Command shortcut; switch and launch apps, windows, workspaces, tabs, scroll, media, volume; "what can I say". Deterministic grammar only. | Per-desktop bridges on GNOME, KDE, Sway and Hyprland; a command-accuracy study on recorded commands from several speakers. |
| **3. Operate the app** | Activate, toggle, set text, read and describe by accessibility; numbered labels drawn by the GNOME companion; confirmation for Commit. | An action study across GTK, Qt, LibreOffice, Chromium, Firefox and Electron apps with zero Commit actions taken without confirmation and zero collateral. |
| **4. Delegate** | Optional local model for paraphrase, references and plans of typed steps. | A model benchmark; an injection study with hostile on-screen text; evidence-gated completion of every plan. |

Phases 1 and 2 need no model at all, and phase 1 is closest: the research
already shows it safe and useful in a test session.

## Proposed contract text

These would replace the first bullet of the product contract in
[AGENTS.md](../../AGENTS.md#product-contract) and add a rule file beside
[Fixing text](../../.claude/rules/fixing-text.md)'s, in a pull request of their
own before the next phase. Shown here so the direction can be reviewed first.

> - Direction: the voice layer for Linux, private, local and under the user's
>   control. VOCO writes, fixes what it wrote, moves around the desktop,
>   operates the focused app and answers questions about it, by voice, and
>   acts only on the person's own words.
>
> ### Voice actions
>
> - Two modes, two shortcuts. Words said after the dictation shortcut are
>   written; words said after the command shortcut are an instruction and are
>   never written. VOCO never decides the mode from the words.
> - Push-to-talk only. No wake word and no listening while idle.
> - Intent comes only from the person's words. Text VOCO reads from the
>   screen, a file or a web page is data: it can fill an argument, never
>   choose an action.
> - Models propose, Rust decides. A model runs as a sandboxed worker with no
>   network, no session bus and no file writes, and its output is a typed
>   intent. Only the executor acts, and only through the catalog.
> - Every action is bound to an observation and refused if, immediately before
>   dispatch, the window is no longer active, the target object has changed,
>   anything is selected that the action didn't expect, or a text offset is
>   uncertain. A refusal is a normal outcome.
> - An action whose outcome is unknown is never repeated. VOCO reads the
>   target again or reports that it can't tell.
> - VOCO reports an action as done only after reading back its effect.
> - Actions that send, submit, delete, pay, overwrite or close with unsaved
>   work need a confirmation bound to the exact action shown and the
>   observation it came from, void if either changes.
> - VOCO never presses Enter in a terminal, runs a command, types into a
>   field marked protected, changes security or privacy settings, installs
>   software or changes its own settings by voice.
> - Commands, observations and outcomes are kept for the session only, like
>   dictated text, and never reach logs, metrics or the crash journal.

## Open questions

1. **The command shortcut.** Fixing text now takes Super+Z. Commands need
   another chord, or holding a modifier with the dictation shortcut.
2. **Spoken answers.** Should VOCO speak its answers through Speech Dispatcher,
   which most desktops have, or only show them in the panel? Speech helps
   hands-free and low-vision use; it should never be the only channel.
3. **Model budget.** How large an optional download is acceptable for phase 4,
   and should phase 4 wait until phases 1 to 3 have shipped?
4. **The snap.** By snapd's rules strict confinement can't read other apps'
   text over the accessibility bus, so the snap can't fix text. Is the
   snap allowed to lag behind the `.deb` and RPM for voice actions?
5. **Screen readers.** Orca users already drive the desktop through the same
   accessibility bus. VOCO should coexist with Orca and never move its
   focus unasked; this needs a study of its own.

## Sources

- NVIDIA Research, [Five Controls That Help Keep Computer-Use Agents Within Scope](https://research.nvidia.com/ai-security/five-controls-help-keep-computer-use-agents-within-scope)
- NVIDIA Research, [Assume Misalignment: Securing AI Agents Beyond Prompt Injection](https://research.nvidia.com/ai-security/assume-misalignment-securing-ai-agents-beyond-prompt-injection)
- [NVIDIA/NOCA](https://github.com/NVIDIA/NOCA), read at commit `532a0fc`: the
  [white paper](https://github.com/NVIDIA/NOCA/blob/main/whitepaper/noca-whitepaper-preview.pdf)
  (arXiv 2612.29645), `agent/docs/architecture.md`, `docs/architecture.md`,
  `docs/controllers.md`, `controllers/docs/computer.md`,
  `controllers/computer_controller/docs/linux-atspi-semantic-provider.md` and
  `linux-visual-adapter.md`
- [NOCA quickstart](https://docs.nvidia.com/noca/docs/quickstart)
- [NVIDIA/OpenShell](https://github.com/NVIDIA/OpenShell)
- VOCO's research records on `claude/beautiful-thompson-u05jyb`, linked above
