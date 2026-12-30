# Review of the Mint Wayland changes in #470

Reviewed [52f86cfa](https://github.com/sergiopesch/voco/pull/470/commits/52f86cfaf5e9a36a544acaf8d56282ad411458fd) on 30 December 2026. The [initial study](https://github.com/sergiopesch/voco/pull/471) and [Cinnamon validation](../validation/README.md) describe different experiments. This branch adds evidence only. The reporter confirmed the [microphone preview](https://github.com/sergiopesch/voco/issues/467#issuecomment-8219986044). Their keyboard layout, terminal and input method remain unknown.

**Rechecked [c7abc9c2](https://github.com/sergiopesch/voco/commit/c7abc9c26f2ac820c8437b0baa29ae1917f98a8b).** The only changes since 52f86cfa are the #469 lockfile and two lines of the validation handoff. Combining c7abc9c2 with #468 at 557da4c0 gives the exact [tested preview tree](preview/README.md) except for those two handoff lines.

**Hold #470 for the first two findings.** The new code handles a remapped Shift and delayed Insert in the recorded normal cases. We can still make a recipient paste the next chunk, and an accepted gesture can still send a different command. Neither reproduction identifies the reporter's configuration.

## 1. An unrelated client can release Shift and let the next chunk replace this one

[Selection probe, source and data](selection/README.md) · [Read classification](https://github.com/sergiopesch/voco/blob/52f86cfaf5e9a36a544acaf8d56282ad411458fd/apps/desktop/src-tauri/src/selection_owner.rs#L285-L348) · [Shift release](https://github.com/sergiopesch/voco/blob/52f86cfaf5e9a36a544acaf8d56282ad411458fd/apps/desktop/src-tauri/src/virtual_keyboard.rs#L136-L159) · [Next copy](https://github.com/sergiopesch/voco/blob/52f86cfaf5e9a36a544acaf8d56282ad411458fd/apps/desktop/src-tauri/src/insertion.rs#L477-L492)

Cinnamon with XWayland now uses xclip. The read counter records a helper answering a request. It carries no client identity. After the expected initial CLIPBOARD request, another client can satisfy the Shift wait and the later [transaction read](https://github.com/sergiopesch/voco/blob/52f86cfaf5e9a36a544acaf8d56282ad411458fd/apps/desktop/src-tauri/src/insertion.rs#L1301-L1351). The next copy can then replace both selections immediately.

We ran the production timing and selection code with real xclip on private Xvfb, simulated key events and a second chunk queued immediately. In two runs the intended recipient got A in **24/24 controls**. When a different client asked at +5 ms and the intended recipient at +175 ms, the intended recipient got **B in 17/18 trials**. One output was still A because ownership changed later. Without the expected manager read, the sole CLIPBOARD client got A but Shift stayed down for about a second. When we replaced the scripted manager with Muffin 6.8.9 and its XWayland bridge, **12/12 controls got A and 9/9 competing trials got B**. These are constructed races. They do not estimate the frequency on Mint.

**Confirmed in the packaged app.** A [deliberately slow VTE target](preview/delayed/README.md) asked for PRIMARY 175 ms after Shift+Insert. VOCO dictated its own chunks from fixture speech. All five controls preserved the ending. With one additional reader per paste, five out of five dictations lost the final `r?` and pasted the trailing space twice. This test used the real application queue. The earlier A/B probe isolated why the signal is unreliable.

Separate the decision to release Shift from permission to overwrite the selections. Keep a conservative interval before the next copy even after an unattributed read and test it against both selection types, with and without a clipboard history tool. A fixed delay alone cannot prove delivery. Verify the timing on Muffin with actual queued chunks and check for both wrongly repeated and missing text. Avoid automatic retries when delivery is uncertain.

## 2. Shift is tested with locks off

[Keymap probe, source and data](keymap/README.md) · [Simulation](https://github.com/sergiopesch/voco/blob/52f86cfaf5e9a36a544acaf8d56282ad411458fd/apps/desktop/src-tauri/src/paste_keymap.rs#L145-L202)

The previous example in which a key named Shift_R held Control now fails safely. The new simulation covers every group but seeds the locked modifiers with zero. With the stock option `shift:both_capslock_cancel` and Caps Lock on, either Shift can clear Caps Lock and leave Insert bare. We observed this in four of 5,356 offline replays of accepted maps, all using that option. A custom lock-sensitive map also changed Insert to Delete. No keys were sent to a real desktop.

The [downloaded combined executable](preview/README.md) reproduced the first-chunk failure in **3/3** dictations through nested Muffin and a VTE terminal. The terminal received ESC [ 2 ~ and Caps Lock turned off. With the same option and Caps Lock off, or Caps Lock on without that option, all Insert events carried Shift. This isolates a mechanism for the escape sequence. It does not explain a leading `t`.

Test both candidates with Caps Lock, Num Lock and their combination. Check the symbol and effective modifiers at Insert and verify the original locks and group after release. Keep a regression case for `shift:breaks_caps`. Deny a known unsafe gesture before copying if neither candidate is safe. A failed keymap query still defaults to left Shift. Without an X display, Cinnamon still uses wl-copy and has no xclip read signal.

## 3. The draft survives, but Apply can save a hidden value

[Renderer probe and both traces](shortcut/README.md) · [Editor](https://github.com/sergiopesch/voco/blob/52f86cfaf5e9a36a544acaf8d56282ad411458fd/apps/desktop/src/components/ControlPanel.tsx#L1054-L1067)

The delayed diagnostic discarded Ctrl+Alt+J on f96254d1. At 52f86cfa the same sequence saved it exactly once. Focus and the modifier hint also survived the retry. The 20 renderer cases passed. Native diagnostic replies and shortcut saves were simulated.

After typing Alt+D, choose **Record keys**, then press F8. The prompt hides Alt+D while **Apply shortcut** remains available and saves that earlier draft. Hide or disable Apply during recording. Clear stale rejection text when the manual draft changes, and avoid claiming a desktop binding is active until confirmed. These are follow-ups independent of the original lost focus.

## Recounting the archived evidence

From the repository root, the following checks read only the synthetic traces.

```sh
d=research/mint-wayland-2026-12/review
python3 "$d/check_native.py" | diff -u "$d/native.csv" -
python3 "$d/check_nested.py"
python3 "$d/check_selection.py"
python3 "$d/preview/check.py"
python3 "$d/preview/delayed/verify.py"
```

All 70 native summaries matched the recorded bytes. The [recount](native.csv) additionally checks order, extra copies, focus losses and stray bytes. A zero in `exact_stream` means the complete requested stream did not arrive byte for byte. An intentional refusal also scores zero. The final code in those trials was e5e5a191. The later commits through 52f86cfa change research only. This is a reanalysis of the VM traces, not a fresh boot of either VM.

- The remapped left Shift case went from 14 occurrences of `t` and ESC [ 2 ~ to 14 correct pastes. The two warmed busy runs delivered all 50 strings, and the 45, 80, 150 and 300 ms delay runs delivered all 40 without stray bytes. An early busy run missed four of 25.
- At 600 ms the ten texts each arrived once **plus 40 bare Inserts**. At 1,200 ms five texts were absent and the other five accounted for 120 copies in total, including **115 extras**, plus five bare Inserts. The phrase “every paste is still lost” obscures the duplicates. Neither timing describes normal performance.
- With simultaneous Super+T or Alt+T at 150 ms, all eight texts in each trial arrived but extra letters appeared. The archived stock layout tallies also disagree. [results.txt](../validation/native/results.txt) lists 1,626 left and two right. The [narrative](../validation/README.md#which-shift-key) says 1,624 left and two right. Check the original corpus before quoting a total. Our Debian sweep uses a different set of layouts.
