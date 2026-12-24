# Review instructions

Rules for reviewing a pull request. The project's own rules are in `AGENTS.md`
and, for each area, `.claude/rules/`: read the file of every area the change
touches before you judge it, since code that looks wrong there is often
deliberate and the file says why.

## What Important means here

Reserve it for a change that can do one of these, and say how:

- type wrong, doubled or lost words, change text the person didn't ask to change,
  or report a change or a paste as done when it may not be;
- type, record or fix behind a lock, in another login, a terminal or a password
  field;
- let dictated text, audio, My words, a fix's words or a field's text reach disk,
  a log, a notification, the network or CI, beyond what the product contract
  names;
- widen the product contract, or what the speech worker, the snap, the update
  helper or the companion may reach, without saying so;
- hang or freeze VOCO, the desktop or another app;
- break an invariant in the area's rules, or change one without its rule, its test
  and, where it has one, its TLA+ model.

Everything else is a nit. Report five at most, and none about style.

## Evidence

- Cite the file and line for each claim about behaviour, and give the sequence of
  events that goes wrong. Read the code path; don't infer it from a name.
- When a mistake may repeat, search for its other places and report them together.
- A claim that something works in an app needs a run in that app. If the pull
  request shows only unit tests for a change to capture, typing, shortcuts or
  fixing, say which check in `.claude/skills/verify/SKILL.md` is missing.
- An unavailable check reported as passed is Important.

## Always check

- A user-visible change updates its page in `docs/`, and the text quoted there is
  the text in the code.
- A new wait on another app, a bus or a process has a deadline and says what
  happens when it passes.
- No new dependency, permission, snap plug or network request goes unexplained.

## Leave out

- What CI enforces: formatting, lint, types, version sync.
- `vendor/`, `runtime/notices/`, lockfiles, `docs/guide/site/*.json` and other
  generated files, except whether their generator was run.
