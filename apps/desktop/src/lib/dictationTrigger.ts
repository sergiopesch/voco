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

/** The fix shortcut's recording: the words said again, for Rust to place
 * in what VOCO typed last (fix.rs). Never typed itself. */
export const FIX_TRIGGER = "fix:listen";

/** The voice test, Say it and a fix record for VOCO's own use only. */
export function isLocalTrigger(triggerId?: string): boolean {
  return triggerId === "onboarding:test" || triggerId === "words:check" || triggerId === FIX_TRIGGER;
}

/** Browser stop messages belong to their original recording, even after focus loss. */
export function admitsDictationTrigger(
  phase: DictationSessionPhase,
  activeTriggerId: string | undefined,
  triggerId?: string,
  action?: DictationTriggerAction,
): boolean {
  if (action === undefined) return true;
  // The app's own Stop controls, and the screen lock, apply to its current
  // recording regardless of start origin. They never admit Start or turn a
  // delayed Stop into a toggle.
  if (triggerId === "tray:stop" || triggerId === "session:locked") {
    return action === "stop" && (phase === "starting" || phase === "recording");
  }
  if (!isLocalTrigger(triggerId) && !isBrowserTrigger(triggerId)) return false;
  if (action === "start") return phase === "idle" || phase === "error";
  return triggerId === activeTriggerId && (phase === "starting" || phase === "recording");
}

/** What VOCO says when the screen lock ended a dictation, or a start. */
export const STOPPED_AT_LOCK = "VOCO stopped listening when the screen locked.";
