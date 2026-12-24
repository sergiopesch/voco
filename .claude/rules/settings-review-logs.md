---
paths:
  - "apps/desktop/src-tauri/src/{config,crash_recovery,performance,hotkey_trace,problem_report}.rs"
  - "apps/desktop/src/lib/{crashRecovery,dictationRecovery,configSnapshot}*.ts"
  - "apps/desktop/src/components/{CrashReview,ConfigRecoveryPanel,ControlPanel}*.tsx"
---

# Settings, Review and logs

What VOCO writes to disk: the config, the crash journal and optional logs.

## The config

- The config (`config.rs`) holds the shortcut (`DEFAULT_HOTKEY`, Super+X, until
  the user saves another), the microphone, English spelling (null until someone
  chooses; dictation then spells British), My words and its taught versions
  (empty until the user adds one), onboarding state, whether VOCO starts at
  login (on until the user turns it off), the update channel, the startup update
  check and the installation method.
  - Retired keys are ignored on read and dropped on the next save, and patches
    that name them are rejected. Retired package channels read as GitHub
    Release.
  - Each save also writes `config.json.last`, keeping the keys a later VOCO left
    in it, and a start rewrites it when it is missing or older than the config.
    An earlier VOCO rewrites the config without the keys it doesn't know, so a
    load restores them from that copy, unless a Reset by any version renamed the
    config after the copy was saved (a backup's name carries the time of its
    reset); that copy is then deleted.
  - Restored taught versions that clash with the list are dropped, and only
    their count is logged.
  - VOCO never overwrites a config it cannot read, nor repairs one from the
    copy: Settings shows a recovery panel, and only Reset renames the file to a
    `config.recovery-backup-*` copy before writing defaults. Reset also deletes
    `config.json.last` and the backups of earlier resets.
  - The snap keeps its portal restore token beside the config, owner-only; Reset
    deletes it and removes VOCO's shortcut from GNOME's keyboard shortcuts, and
    setup then asks GNOME to let VOCO type and adds the shortcut again.

## Review and the crash journal

- Normal completion and handled failures clear text and audio and delete the
  active checkpoint; they never expose a saved transcript.
- Only an earlier unexpected exit, a replaced renderer, or a Stop or a
  recognition failure that could neither paste nor copy its remainder, puts text
  into Review. Review never opens, pastes or retries by itself.
- When WebKit's web process crashes, VOCO reloads the window, at most three
  times in five minutes. `renderer_replaced` runs on every main page load and on
  a refused reload: toggles wait for the next renderer, the active entry moves
  to Review, and native capture and the Chromium exact-field session end. The
  full-app `web-process` case covers it, with the shortcut pressed while the
  window loads.
- The journal is owner-only, bounded, local and text only, never audio. Keep
  earlier entries until the user discards them: at most five, the oldest evicted
  by a sixth. Without a checkpoint dictation continues and notifies.

## Logs

What a log may never hold is under Privacy in
[AGENTS.md](../../AGENTS.md#privacy). The capture audit's flags are in
[capture](capture.md).
