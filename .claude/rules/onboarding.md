---
paths:
  - "apps/desktop/src/components/{Onboarding,SetupWords,EnglishSpellingChoice,PortalSetup,WordCheck}*.tsx"
  - "scripts/test-{setup-words,english-spelling}-renderer.mjs"
---

# Onboarding

Setup, from the first question to the tray.

- Setup first asks which English to write, British preselected, unless a choice
  is saved; Run setup again asks again. A choice saves at once, and the voice
  test shows it.
- The voice test uses the production recognition queue with local-only output.
  Never paste or copy onboarding output. The test keeps its local retry.
- After the voice test, setup offers My words with the user's name as its
  default entry: the full name of their account, read locally, when the list is
  empty and the name could be an entry; otherwise the name starts empty.
  - Until they change or save it, setup says the name came from their account on
    this computer, so nobody wonders how VOCO knows it.
  - It is saved only if they keep it and continue, or say it, and a name they
    edit is checked like any entry.
  - Run setup again keeps the saved list and its versions: the account's name,
    if listed, shows as saved, and the step changes only the name and the words
    added in it, never the rest of the list.
  - Anything else is theirs to type; setup suggests no kinds of words.
  - If they say no word, or leave nothing listed, setup says they can
    personalise VOCO in Settings later.
- Say it, in setup and Settings, uses the same queue with local-only output and
  the saved list, as recognized, without spelling. Never paste or copy it.
- In the snap on GNOME Wayland, setup's desktop step asks for GNOME's permission
  to type from the user's click, through the RemoteDesktop dialog. It says first
  what GNOME will show and what to choose, and that GNOME shows an orange icon
  while VOCO types. With the companion attached, setup skips that step. A
  refusal keeps the step, says what happened and offers the button again; setup
  completes only once typing is allowed. Nothing outside VOCO and GNOME is
  needed.
- The snap's shortcut needs no question. On its last screen setup adds VOCO's
  shortcut to GNOME's keyboard shortcuts by itself, unless the companion's lease
  holds the saved chord: a companion before version 23 grabs only Alt chords, so
  with Super+X GNOME's shortcut is still added. Nothing else there reaches VOCO,
  so Done waits until GNOME holds the shortcut, and until then the screen names
  no shortcut to press. When something else in GNOME uses the keys, setup says
  what, offers the same keys again and VOCO's other presets, and only then lets
  the person finish without a shortcut.
- Setup's last step names the shortcut to press and, for a Super chord, says
  Super is the key with the Windows or logo symbol. Where VOCO will start at
  login, it says first that VOCO is running now: "starts when you sign in" on
  its own reads as a request to sign in again.
- Finish must flush capture and recognition successfully. Check the desktop
  input prerequisites without sending keys or changing the clipboard; only then
  save completion. Done returns straight to the hidden tray surface without
  presenting or focusing a Ready window.
