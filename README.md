<!-- markdownlint-disable MD033 MD041 -->
<p align="center"><img src="assets/voco-readme-banner.svg" alt="VOCO, the voice layer for Linux. Today: private dictation." width="560"></p>

<p align="center">
  <a href="#get-started">Install</a> ·
  <a href="docs/everyday-use.md">Everyday use</a> ·
  <a href="docs/README.md">Documentation</a> ·
  <a href="https://www.youtube.com/watch?v=mw2ACJs5rXg">Watch the film</a> ·
  <a href="#help-and-feedback">Help and feedback</a>
</p>

<p align="center">
  <a href="https://snapcraft.io/voco"><img src="https://snapcraft.io/voco/badge.svg" alt="VOCO in the Snap Store"></a>
  <a href="https://github.com/sergiopesch/voco/actions/workflows/ci.yml"><img src="https://github.com/sergiopesch/voco/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="License: MIT"></a>
</p>

Dictation is the first step. We're building the voice layer for Linux: private,
local, and under your control.

**Today: private dictation for Linux.** Press a shortcut, speak, and your words
appear where you are typing, while you speak.

<p align="center"><img src="assets/voco-demo.gif" alt="VOCO writing four sentences as they are spoken: in Claude Code, in Codex, in a shell and in GNOME Text Editor. Its microphone in the top bar shows a meter while it listens."></p>

<p align="center"><sub>Screen recordings from an Ubuntu 26.04 test machine, not sped up. A synthetic voice speaks and VOCO writes.<br>VOCO isn't affiliated with the apps shown.</sub></p>

- **Private.** Your speech stays on your computer. There's no account,
  subscription, telemetry or cloud transcription.
- **Local.** An English speech model runs on your processor. You don't need a
  GPU or a cloud service.
- **Under your control.** VOCO acts in your apps only when you ask. It listens
  only when you start it, shows that it's listening and never presses Enter.
- **Open source app, NVIDIA model.** VOCO's code is MIT-licensed. Its speech model,
  NVIDIA Nemotron, is under the [NVIDIA Open Model License](runtime/notices/NVIDIA-OPEN-MODEL-LICENSE.html),
  which isn't an open-source licence.
- **Types into any app that pastes on Shift+Insert,** browsers and terminals
  included. Words appear while you speak, with punctuation and capital letters.
  In a terminal, don't dictate while a program waits for an answer, such as a
  coding agent's permission prompt: it may
  [read your words as keys](docs/everyday-use.md#where-your-words-go).
- **One shortcut.** Press `Super+X` to start and again to finish. Super is the
  key with the Windows or logo symbol.
- **Writes your words your way.** List names and terms on the **My words** page,
  and VOCO writes them as you typed them, with their capitals and accents. Say a
  word to check it, and if VOCO hears it wrong, teach VOCO how you say it.
- **Fixes a word when you say it again.** Press `Super+Z`, say the right words
  with a word or two either side, and VOCO changes only those in what it typed
  last. It works in fields that share their text with your desktop's
  accessibility service, never in terminals or password fields, and
  [says so when it can't](docs/everyday-use.md#fix-what-voco-typed). Firefox and
  some other apps share theirs once you turn on **Fix text in more apps** in
  VOCO's settings. On GNOME's Wayland session it needs the VOCO panel; the snap
  can't do it yet.
- **Stays out of the way** in the system tray, or in the GNOME top bar with live
  microphone bars. It starts when you sign in, unless you turn that off.
- **Keeps your words.** If a paste fails, VOCO copies the rest of your words to
  the clipboard. If VOCO closes unexpectedly, Review gives your text back.

## Get started

Install VOCO 2026.0.82 from a terminal in your desktop session:

```bash
wget -qO voco-install https://raw.githubusercontent.com/sergiopesch/voco/voco.2026.0.82/install && bash voco-install
```

The installer checks the release signature and package checksum, installs the
Debian package with APT on Ubuntu and Debian or the RPM with DNF on Fedora,
checks desktop input, turns on the GNOME panel and opens VOCO. To upgrade from an
earlier version, follow the [upgrade steps](docs/releases/2026.0.82.md#upgrade).
For manual installation, verification and removal, see
[Install VOCO](docs/install.md).

On Ubuntu, VOCO is also in the App Center and the
[Snap Store](https://snapcraft.io/voco), which keeps it up to date:

```bash
sudo snap install voco
```

The snap types on GNOME on Wayland, after you allow it once in GNOME's own
dialog during setup, and in X11 sessions. On other Wayland desktops, use the
installer above. See [the snap](docs/install.md#snap-store) for how it types and
what it leaves out.

## Your first dictation

VOCO asks which English you write, runs a short voice test, then offers to
check that it writes your name right.

1. Choose **British English** or **American English**, then **Continue**.
   British is preselected.
2. Choose **Start test** and say a sentence. Your words appear in the window, in
   your spelling.
3. Choose **Finish test**, then **Continue**.
4. Choose **Say it** and say your name, or **Skip for now**. If VOCO heard it
   wrong, choose **Teach VOCO**. Then choose **Continue** and **Done**. If the
   button says **Check desktop setup**, choose it first and follow any
   instructions VOCO shows.
5. Click where you want the text in another app, press `Super+X` and speak.
   Press `Super+X` again to finish. If you set VOCO up before it chose `Super+X`,
   your shortcut stays the one you had.

VOCO pastes through the clipboard, so dictation replaces what you copied last.
Text goes to whichever window has keyboard focus. See
[Everyday use](docs/everyday-use.md) for the tray, shortcuts and Review.

## Requirements

VOCO supports these systems on 64-bit Intel and AMD processors with AVX2, FMA
and F16C:

| System | Desktop | Sessions | Package |
| --- | --- | --- | --- |
| Ubuntu 24.04 LTS | GNOME 46 | Wayland, X11 | Debian package, with APT |
| Ubuntu 26.04 LTS | GNOME 50 | Wayland | Debian package, with APT |
| Debian 13 † | GNOME 48 | Wayland, X11 | Debian package, with APT |
| Fedora 44 Workstation † | GNOME 50 | Wayland | RPM, with DNF |

† Tested as a new user in a virtual machine, with a virtual microphone. Not
tested on a physical computer.

On Ubuntu, the [snap](docs/install.md#snap-store) is another way to install
VOCO: it types on GNOME on Wayland, after you allow it once in GNOME's own
dialog, and in X11 sessions.

You also need a microphone. On Wayland, the packages need access to
`/dev/uinput`, which they give the user of the active local session. On GNOME
46, 48, 50 and 51 the VOCO panel handles the shortcut, and KDE Plasma holds it
for VOCO; on other Wayland desktops, bind a keyboard shortcut to `voco --toggle`, and one to `voco --fix`.
[Platform support](docs/platform/README.md) covers each system and how it is
tested.

## Privacy

- Recognition runs on your computer, in a worker that can't open network
  sockets. Audio never leaves it, and VOCO doesn't save audio in normal use.
- VOCO has no account and no telemetry. On its own it only asks GitHub which
  releases exist, and you can turn that automatic check off. Only
  **Install update**, when you choose it, downloads a newer release from
  GitHub, and VOCO installs it only after its signature and checksum verify
  and you enter your password. The snap has no network access at all.
- Each phrase passes through the clipboard, and the last one stays there.
  Clipboard managers may keep a copy.
- While you dictate, VOCO keeps a private copy of the text so it can recover it
  after a crash. It deletes that copy when the dictation ends normally.
- To fix a word, VOCO keeps its last dictation's text in memory until the next
  one or until it quits, and reads the field you are in, only when you press the
  fix shortcut.
- Diagnostic logs are off unless you turn them on.

See [What VOCO keeps](docs/everyday-use.md#what-voco-keeps) and the
[security model](docs/security/README.md).

## How VOCO is built

VOCO's code, tests and documentation are written with coding agents, directed
by its maintainer, who decides what is built and approves every merge and
release. The work follows these rules:

- **A written contract.** [AGENTS.md](AGENTS.md) says what VOCO may and may not
  do. A new capability changes that contract first, in its own pull request,
  before any code.
- **Every change is tested before it merges.** CI runs the test suites, checks
  recognition against public recordings, and runs the release build in
  isolated GNOME sessions, where what it pastes into real text fields must
  match exactly. [Testing](docs/testing/README.md#ci-jobs) lists the jobs.
- **Privacy is measured.** [`scripts/check-privacy.sh`](scripts/check-privacy.sh)
  runs a release build in a container and records what it reaches on the
  network and when a microphone stream exists. You can run it yourself;
  [Security](docs/security/README.md#release-check) says what it shows.
- **A bug is reproduced before it is fixed,** in a throwaway test machine, and
  its cause is written in the issue first. See
  [Feedback and issues](docs/issue-process.md).
- **No personal data in tests.** Fixtures are public or synthetic speech, never
  anyone's own recordings or dictated text.
- **Releases are built, verified and signed on the maintainer's own machine,**
  never in hosted CI. The installer checks that signature before it installs
  anything.

## Documentation

- [Documentation index](docs/README.md)
- [Install VOCO](docs/install.md)
- [Everyday use](docs/everyday-use.md)
- [What VOCO doesn't do](docs/scope.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Platform support](docs/platform/README.md)
- [Inside VOCO: a visual tour](docs/guide/README.md)

## Help and feedback

- **Something doesn't work:** [report a problem](https://github.com/sergiopesch/voco/issues/new?template=bug.yml),
  or choose **Report a problem** in VOCO's Help, which fills in the version and
  the desktop for you.
- **A question, or help with setup:** ask in
  [Discussions](https://github.com/sergiopesch/voco/discussions).
- **An idea:** [suggest an improvement](https://github.com/sergiopesch/voco/issues/new?template=feature.yml).

VOCO sends nothing by itself, so we only hear what you choose to tell us.

## Contributing

Contributions are welcome. Start with [CONTRIBUTING.md](CONTRIBUTING.md), then
read [AGENTS.md](AGENTS.md) and the [code map](docs/architecture/code-map.md).
Everyone taking part follows the [Code of Conduct](CODE_OF_CONDUCT.md).

Report security problems privately, as described in [SECURITY.md](SECURITY.md).

VOCO is released under the [MIT License](LICENSE). The bundled speech runtime
and model come with their own notices and license terms, starting with
[runtime/notices/NOTICE](runtime/notices/NOTICE).
