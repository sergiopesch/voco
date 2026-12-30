# A slow terminal and an extra clipboard reader

On the [combined preview](../README.md) the last two chunks were `r?` and a space. The terminal got two spaces in their place in **5 of 5** dictations when an independent process read PRIMARY early. All **5 of 5** controls ended in `r?` and a space. This demonstrates actual loss at the end of a dictation under the constructed conditions. The isolated A/B experiment and [replay through Muffin](../../selection/README.md) explain how this can occur. We have no evidence of another clipboard reader or a slow terminal on the reporter's machine.

## Read the traces

Run `python3 verify.py` in this directory. It checks ten alternating trials, including all 41 gestures in [keyboard.txt](keyboard.txt), and compares each request with the next bytes returned by VTE. The control runs have no observer. The recorded traces should pass as archived. With `--strict` the verifier instead exits nonzero when the observed and received bytes differ. Use that flag on fresh captures of a proposed fix.

Here is the end of [race-1](race-1.jsonl), in milliseconds from the third Insert. Times come from the terminal's monotonic clock.

| Elapsed | Event |
| --- | --- |
| 0 | VTE receives Shift+Insert for chunk 3 |
| 61.0 | The extra xclip client finishes reading `r?` (hex 723f) |
| 171.6 | VTE receives the next Shift+Insert |
| 184.0 | The extra client finishes reading a space (hex 20) |
| 184.1 | VTE requests PRIMARY for chunk 3 |
| 189.5 | The pseudoterminal gets a space |
| 347.0 | VTE requests PRIMARY for chunk 4 |
| 348.9 | The pseudoterminal gets another space |

By contrast, in [control-1](control-1.jsonl) the third request gets `r?` before the final Insert. No next Insert preceded the previous request in any control. The [stream loop](https://github.com/sergiopesch/voco/blob/c7abc9c26f2ac820c8437b0baa29ae1917f98a8b/apps/desktop/src/lib/dictationStream.ts#L325-L362) awaits each dispatch. A completed dispatch still permits an immediate follow-up. The [settle rule](https://github.com/sergiopesch/voco/blob/c7abc9c26f2ac820c8437b0baa29ae1917f98a8b/apps/desktop/src-tauri/src/insertion.rs#L477-L492) provides no minimum delay once an unrelated read has been classified as the application's.

## Repeat in the private lab

Use only the disposable [nested Muffin setup](../README.md) with the regular file simulating /dev/uinput, private Xvfb on :74, no input devices, the /h/muff68 lab script, an empty /ev folder for the trial switches, XWayland on :0 and its private XAUTHORITY. Keep the VOCO test app, its three-code relay and PipeWire running. No test uses a shell inside VTE.

1. Launch [target.py](target.py) with GDK_BACKEND=wayland, WAYLAND_DISPLAY=wayland-0 and DISPLAY=:0. Capture stdout, verify the initial focus event, then record the subsequent lines separately for each trial. The VTE widget handles Shift+Insert by calling its normal paste_primary method on a 175 ms timer. All other keys retain their usual behavior.
2. Leave /ev/compete absent for a control. For a competing trial create that empty file in the private test container. The widget then starts an additional xclip reader on a 5 ms timer. The recorded observer timestamp marks the completion of that read. Scheduling can shift the actual request times.
3. Toggle the installed VOCO command on, wait 1.2 s, play the repository's 84-121123-0000.wav fixture into the test sink, wait 0.7 s and toggle off. Wait for dictation_stop_to_idle and one further second before the next trial. The executable chooses its own chunk boundaries, final space and timing.
4. Alternate five control and five competing trials. Save the target records using the supplied filenames and save the relay timestamps, evdev codes and values in keyboard.txt. Keep fresh data in a separate directory. Compare observed bytes with terminal bytes, since the speech recognizer can vary punctuation.

The injected delay models a slow client. The extra reader is intentional. The data establish a failure mode and provide a regression test. They cannot measure prevalence on normal Cinnamon desktops.
