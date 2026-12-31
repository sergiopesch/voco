# The distribution lab (temporary)

Real virtual machines for testing VOCO to its limits. It lives only on the branch
`claude/project-thread-2ulc8f` and is removed before the pull request is ready:
`scripts/check-devops.sh` allows no workflow but `ci.yml`.

This container has no KVM. GitHub's hosted `ubuntu-24.04` runners do. So a test is a
**push**: a push that adds or changes a file in `lab/runs/` starts
`.github/workflows/distro-lab.yml`, which

1. builds this branch's own unsigned `.deb`, `.rpm` (and, if asked, snap) once for each
   state of the product's source, and keeps them as artifacts for later runs;
2. boots one QEMU/KVM computer for each entry of the run file from the distribution's own
   cloud image, installs its desktop with automatic login as `tester` (password `tester`,
   sudo without one), installs VOCO from the package, finishes setup, restarts;
3. runs the entry's scenarios (`lab/scenarios/<name>.py`) one after another, driving the
   computer as a person does: QEMU's keyboard and pointer, an emulated sound card whose
   microphone plays the recorded speech of `tests/fixtures/speech`, text read back from
   real apps;
4. after each scenario asks the same questions (`vmlib.after`): did anything crash, does
   VOCO still run, is the microphone closed, does a short dictation still arrive?

One computer costs about 12 minutes before the first scenario and has 4 CPUs and 9 GB.
A job's log can be read only **after the job ends**, so a round takes 30 to 60 minutes:
put many checks in each run, and log generously (`L.log`, `quiet=False`).

## A round

Work in your own worktree, never in `/home/claude/voco` itself:

```bash
git -C /home/claude/voco fetch -q origin claude/project-thread-2ulc8f
git -C /home/claude/voco worktree add --detach /home/claude/work/<your-name> origin/claude/project-thread-2ulc8f
cd /home/claude/work/<your-name>
```

1. Write or change `lab/scenarios/<yourprefix>_<what>.py` and add a **new** run file
   `lab/runs/<yourprefix>-<nn>-<what>.json` (a changed run file runs again too).
2. `lab/tools/submit.sh "Temporary lab: <what this run asks>"` lints, commits, merges what
   others pushed, pushes, and prints the pushed commit.
3. `python3 lab/tools/runs.py wait <commit>` blocks up to 9 minutes; exit 3 means it is
   still running, so call it again (run it with a 600000 ms tool timeout). Do nothing else
   in a loop: no `sleep` polling of your own.
4. `python3 lab/tools/runs.py fetch <commit> /home/claude/work/<your-name>/out/<nn>` writes
   each job's log and screenshots and prints each computer's summary. Read screenshots with
   the Read tool. Search logs with Grep; never read a whole log into your context.

Rules that keep the lab usable for everyone working on this branch at once:

- Add files; don't edit `lab/vmlib.py`, `lab/run.py`, `lab/plan.py`, the workflow or
  another agent's scenario. Put helpers in your own scenario file. If the library itself
  has a fault that blocks you, fix it with the smallest change and say so in your report.
- At most **3 computers in a push** while you develop a scenario, and wait for your run to
  end before the next push. GitHub runs 20 jobs at a time for the whole repository.
- Never push product code (anything outside `lab/`) unless your task says so.
- Commit messages start with `Temporary lab:` and say what the run asks, in plain words.
  `submit.sh` adds the attribution lines. Nothing about the person or their computer.

## A run file

```json
{
 "about": "What this run asks, in a sentence.",
 "build": "optional commit: build the packages from that commit's product source instead of this push's",
 "defaults": {"scenarios": ["audio_restart"], "minutes": 60},
 "vms": [
  {"name": "Ubuntu 24.04 GNOME Wayland", "distro": "ubuntu2404", "session": "wayland"},
  {"name": "Fedora 44 KDE", "distro": "fedora44", "desktop": "kde", "params": {"audio_restart": {"times": 20}}}
 ]
}
```

| Key | Values | Default |
| --- | --- | --- |
| `distro` | `ubuntu2404`, `ubuntu2604`, `debian13`, `fedora44` | required |
| `session` | `wayland`, `x11` (GNOME X11 exists on Ubuntu 24.04 and Debian 13 only) | `wayland` |
| `desktop` | `gnome`, `xfce`, `mate`, `cinnamon`, `cinnamon-wayland`, `kde`, `sway`, `hyprland` | `gnome` |
| `package` | `branch` (this branch's .deb or .rpm), `released` (the published 2026.0.82), `snap-branch`, `snap-store`, `none` (the scenario installs) | `branch` |
| `setup` | `seed` (settings written as if setup were done), `ui` (setup walked on the screen), `none` | `seed`; the snap on Wayland is always `ui` |
| `scenarios` | names of files in `lab/scenarios`, run in order in one computer | `[]` |
| `params` | `{"<scenario>": {...}}`, handed to that scenario's `run(P)` | `{}` |
| `minutes` | no new scenario starts after this many; the job is killed 50 minutes later | 75 |
| `cpus`, `ram`, `disk` | the computer's size, e.g. `2`, `"4G"`, `"32G"` | 4, `"9G"`, `"32G"` |
| `cpu` | QEMU's processor model, e.g. `"host,-avx2"` for a processor VOCO must refuse | `"host"` |
| `packages` | more of the distribution's packages, by that family's names, installed with the desktop | none |
| `log` | `RUST_LOG` for VOCO where the compositor starts it (Sway, Hyprland) | `info` |

The desktops the earlier round proved to work in the lab: GNOME on all four systems (X11
too on Ubuntu 24.04 and Debian 13); on Ubuntu 24.04 X11: `xfce`, `mate`, `cinnamon`, `kde`
(Plasma 5); Ubuntu 26.04 `cinnamon-wayland`; Fedora 44 `kde` (Plasma 6, Wayland);
Debian 13 `sway` and `hyprland`. Other pairs may need work in `vmlib.desktop`.

Compare with `"package": "released"` to say whether a fault is already in 2026.0.82, and
with `"build": "<commit>"` to compare a fix with what came before it.

## A scenario

```python
"""What it puts VOCO through and what must hold, in a sentence or two."""
import time
import vmlib as L

def run(P):                      # P: this scenario's params from the run file
    if not L.open_terminal(): return
    before = L.terminal_text()
    L.toggle(); time.sleep(.8)
    L.check("the microphone opens", L.recording())
    L.say(L.SHORT); L.toggle()
    got = L.settle(L.terminal_text, before)[len(before):]
    L.check("the words arrive", L.good(L.reference(L.SHORT), got), repr(got))
    L.close_terminal()
```

`L.check(name, ok, detail)` records PASS, FAIL (fails the job) or, with `ok=None`, a NOTE.
A scenario that raises is recorded as a failure and the next one still runs. Leave VOCO
running and at rest when you end, or the checks after the scenario say so (set
`AFTER = False` at module level to skip them, for a scenario that removes VOCO).

What `vmlib` gives you (read `lab/vmlib.py`, it is short):

- **Shell**: `L.sh(cmd)` as root, `L.me(cmd)` as the person inside their desktop session,
  both return `(status, output)`; `L.app(cmd, unit)` starts a program in the session;
  `L.py(code)` runs Python there; `L.put(local, remote)` copies a file in. `quiet=False`
  puts the output in the log.
- **Hands and eyes**: `L.q.chord("meta_l+x")`, `L.q.key(name, down)`, `L.q.type(text)`,
  `L.q.click(x, y)` on a 1280x800 screen, `L.q.shot(name)` for a screenshot in the log,
  `L.screen_words()` and `L.click_words("Finish test")` by OCR, `L.names()` and
  `L.press("Continue")` through AT-SPI for VOCO's own window. `L.q.q(command, **args)` is
  raw QMP: `L.q.plug_usb_mic()` / `unplug_usb_mic()` hot-plug a USB sound card that can only play (QEMU's has
  no microphone; `audio_common.plug()` / `unplug()` give one that comes and goes); after `systemctl suspend`, `L.q.q("system_wakeup")` wakes it.
- **Voice**: `L.say(ids)` speaks clips and returns when they end, `L.play(L.clip(id))`
  returns at once with the process. Clips: `L.SHORT` (2 s, "GO DO YOU HEAR"), `L.LONGER`
  (15 s), `L.LONG` (five clips, about a minute), all of `L.CLIPS`; `L.reference(ids)`,
  `L.wer(ref, got)`, `L.good(ref, got)` (word error rate at most .34 and no stray keys).
- **Targets**: `L.open_terminal()` (the desktop's own terminal on a program that logs every
  byte: `L.terminal_text()`, `L.terminal_events()` with times), `L.open_editor()` /
  `L.editor_text()` (GNOME Text Editor), `L.open_browser()` / `L.browser_text()` (Firefox,
  a textarea), each with its `close_`; `L.terminal_command(program)` for your own program.
- **Dictation**: `L.toggle()` is the person's shortcut on this desktop (Super+X where VOCO
  takes it itself, F8 bound to `voco --toggle` elsewhere), `L.dictate(read, ids)` returns
  `(got, reference, microphone_opened)`, `L.settle(read, before)`, `L.recording()`.
- **VOCO**: `L.voco_pid()`, `L.ready()`, `L.quit_voco()`, `L.start_voco()` (as at login),
  `L.launch()` (as a launcher click: opens the popover), `L.fresh_voco(extra_config)`,
  `L.seed_config(extra)`, `L.config()`, `L.setup()` (walks first-run setup), `L.procs()`
  and `L.usage()` (CPU, memory, files, threads of VOCO's processes), `L.voco_log()`,
  `L.perf_events(pattern)` (VOCO's own timing log; it holds no dictated words),
  `L.CONFIG_DIR`, `L.STATE_DIR`, `L.pm_install(path)`, `L.released_url(version)`.
- **Session**: `L.restart()`, `L.lock()`, `L.unlock()`, `L.locked()`.
- **Crashes**: `L.crashes(since)`, `L.crash_report()`, `L.now()`; `systemd-coredump`, `gdb`
  and `strace` are installed in every computer.
- **Facts**: `L.D`, `L.FAMILY` (`ubuntu`, `debian`, `fedora`), `L.SESSION`, `L.DE`,
  `L.PKG`, `L.SNAP`, `L.OWN_KEY`, `L.VERSION`, `L.LAB` (the whole entry).

## What a finding needs

- **Seen, not supposed.** A fault counts when a run shows it: name the job, quote the log
  lines, keep the screenshot. Say how often (7 of 20), on which systems, and whether
  2026.0.82 (`"package": "released"`) has it too.
- **Not the lab's own.** A virtual machine is slow and its screen is read by OCR. Before
  blaming VOCO, rule out: recognition falling behind on a busy machine (VOCO then ends the
  dictation by design); OCR missing a button; a focus click that missed; the desktop's own
  idle lock; a first dictation before the speech worker was ready. Repeat a failure at
  least once, and try it by another route.
- **Against the contract.** `AGENTS.md` (the product contract and the reasons behind most
  decisions), `docs/everyday-use.md`, `docs/troubleshooting.md` and
  `docs/platform/README.md` say what VOCO promises. Behaviour they describe as intended or
  as a known limit is not a fault; behaviour that contradicts them is, in the code or in
  the page.
- **A cause.** Read the code until you can name the file and lines and say why. Mark the
  cause *confirmed* (shown by an experiment that changes the outcome) or *plausible*.

Already found and fixed on this branch by the earlier round (PR 474), so don't report
them again: a freeze or crash in long dictations (logind check's main context), a stop
lost while VOCO held Shift for a paste, Fedora 44's DNF 5 refusing `--`, and a memory
leak of every D-Bus call from the GNOME panel.

Lab lessons from that round: Ubuntu 24.04's desktop packages can drop the VM's network
until a restart (handled); the snap's window exposes nothing to AT-SPI, so it is driven by
OCR, which sometimes misses "Finish test"; a busy machine makes recognition fall behind;
Cinnamon's idle lock must be off (it is); an interrupted dictation turns the next toggles
the wrong way round, so always check `L.recording()` before assuming a state; on Hyprland
a newly opened terminal may get no paste until the pointer moves over it (documented).
