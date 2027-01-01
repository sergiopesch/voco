import type { DictationSessionPhase } from "./dictationSession";

export type DictationTriggerAction = "start" | "stop";

export function isBrowserTrigger(triggerId?: string): triggerId is `browser:${string}` {
  return triggerId?.startsWith("browser:") ?? false;
}

/** A directed browser Stop can only cancel admission for its own Start. */
export function cancelsPendingStart(
  pendingTriggerId: string | undefined,
  triggerId?: string,
  action?: DictationTriggerAction,
): boolean {
  return action !== "start" && (!isBrowserTrigger(triggerId) || triggerId === pendingTriggerId);
}

/** A browser's Stop never ends setup's voice test or a Say it check. */
export function canStopOnboardingTest(triggerId?: string): boolean {
  return !isBrowserTrigger(triggerId);
}

/** The voice test and Say it record for VOCO's own window only. */
export function isLocalTrigger(triggerId?: string): boolean {
  return triggerId === "onboarding:test" || triggerId === "words:check";
}

/** Browser stop messages belong to their original recording, even after focus loss. */
export function admitsDictationTrigger(
  phase: DictationSessionPhase,
  activeTriggerId: string | undefined,
  triggerId?: string,
  action?: DictationTriggerAction,
): boolean {
  if (action === undefined) return true;
  // The app's own Stop controls, GNOME closing the snap's typing session, and
  // the screen lock, apply to its current recording regardless of start origin.
  // They never admit Start or turn a delayed Stop into a toggle.
  if (triggerId === "tray:stop" || triggerId === "typing:closed" || triggerId === "session:locked") {
    return action === "stop" && (phase === "starting" || phase === "recording");
  }
  if (!isLocalTrigger(triggerId) && !isBrowserTrigger(triggerId)) return false;
  if (action === "start") return phase === "idle" || phase === "error";
  return triggerId === activeTriggerId && (phase === "starting" || phase === "recording");
}

/** What VOCO says when the screen lock ended a dictation, or a start, unless
 *  the lock's Stop brings a `detail` of its own (`stop_detail` in
 *  desktop_session.rs). */
export const STOPPED_AT_LOCK = "VOCO stopped listening when the screen locked.";

/** GNOME closes the snap's typing session as the screen locks, before it tells
 *  logind, which the snap reads once a second. A lock seen this soon after such
 *  a close is what ended the dictation; a close without one is the Stop of
 *  GNOME's orange icon. */
export const LOCK_AFTER_CLOSE_MS = 5_000;

/** What VOCO says to a press that came as, or just after, a dictation ended by itself
 * (`consumeLateStop`). lib.rs says the same when VOCO's window took the
 * dictation with it. */
export const ALREADY_STOPPED = {
  title: "Dictation had already stopped",
  body: "VOCO took your press as the stop, so it isn't listening. Press the shortcut again to start.",
};
