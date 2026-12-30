# Shortcut recorder replay for #467 and #470

This probe loads the real App and Settings in headless Chromium through the repository’s renderer fixture. It controls the timing and content of native diagnostic replies. It uses synthetic shortcuts and mock saves. It does not change desktop bindings or establish that a saved shortcut will trigger dictation. The reporter’s exact keystrokes and timing remain unknown.

## Replay

Run from the root of the VOCO revision under test with Node 24 or newer. Keep the probe in the research directory or use its absolute path from another checkout. It imports the fixture from the current working directory.

```sh
npm ci
npx playwright install chromium
node research/mint-wayland-2026-12/review/shortcut/probe.mjs
```

Use a host with Chromium’s Linux dependencies. The recorded runs used Node 24.22.3 and Playwright 1.66.0 with a local launcher selecting Debian Chromium 156.0.8078.79. The probe uses the fixture’s default Chromium when run as shown. No native VOCO build, display, microphone, keyboard access or GitHub login is required. Standard output is a JSON trace. Failed assertions exit nonzero and leave a partial trace.

## Results

| Revision | Trace | Save and hide after the desktop reply |
| --- | --- | --- |
| [f96254d1](https://github.com/sergiopesch/voco/commit/f96254d1d72a9034aaf0fc90a6c42e83ab12fbf6) | [Earlier failure](f96254d1.json) | Zero requests. VOCO hid with Super+X. The first assertion stopped the run. |
| [52f86cfa](https://github.com/sergiopesch/voco/commit/52f86cfaf5e9a36a544acaf8d56282ad411458fd) | [Reviewed revision](52f86cfa.json) | One request. VOCO hid with the typed Ctrl+Alt+J. |

The second run also checks that the input retains focus through a confirmed desktop command, a stalled poll and a report of no confirmed command. The keys are pressed on the page so Playwright cannot refocus a detached field. F8 during a retry shows the modifier hint. Escape restores the rejection of Alt+F4. Leaving for Help ends capture and preserves the typed draft.

The trace records attempted saves in `requests` and the active in-memory setting in `stored`. Each scenario starts at Super+X. A refused attempt appears in the request list without changing the setting.

## Observations outside the pass criteria

- With an unconfirmed desktop command, the stored chord became Ctrl+Alt+K. The summary referred to a key already chosen in desktop settings while the hint directed the user to the tray. The fixture cannot verify an external binding.
- Typing Ctrl+Alt+N over the rejected Alt+F4 kept the earlier rejection and invalid field state until Enter accepted the correction.
- After typing Alt+D, starting recording again and pressing F8, the input showed only “Press your shortcut…” and the modifier hint. **Apply shortcut** was still enabled. Clicking it saved the hidden Alt+D draft. Hiding or disabling Apply during capture would make its target clear.
