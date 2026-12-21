/**
 * When a fix's recording ends by itself: the person said the words again and
 * fell quiet, or the words stopped changing, or nothing was said. Like Say it
 * (useWordCheck.ts), with room for a few words.
 */
export const FIX_LISTEN = {
  speakingLevel: 0.45,
  quietLevel: 0.3,
  spokenMs: 200,
  quietMs: 900,
  settledMs: 1400,
  nothingSaidMs: 5000,
  longestMs: 10000,
} as const;

export interface FixListening {
  /** Time spent above the speaking level. */
  spokenMs: number;
  /** When the level last fell below the quiet level, while still below it. */
  quietSince: number | null;
  /** The words so far, and when they last changed. */
  words: string;
  wordsAt: number;
  /** How long VOCO has been recording. */
  listenedMs: number;
}

export function fixListenEnded(state: FixListening, now: number, level: number): boolean {
  const ended = state.spokenMs >= FIX_LISTEN.spokenMs && state.quietSince !== null &&
    now - state.quietSince >= FIX_LISTEN.quietMs;
  const settled = state.words.trim() !== "" && now - state.wordsAt >= FIX_LISTEN.settledMs &&
    level < FIX_LISTEN.speakingLevel;
  return ended || settled || state.listenedMs >= FIX_LISTEN.longestMs ||
    (state.spokenMs === 0 && state.listenedMs >= FIX_LISTEN.nothingSaidMs);
}

/** What the person heard back in the notification, by the fix's outcome. */
export function fixTitle(outcome: "fixed" | "unchanged" | "uncertain"): string {
  switch (outcome) {
    case "fixed": return "Text fixed";
    case "unchanged": return "Nothing changed";
    case "uncertain": return "Check your text";
  }
}

/** The recognizer's words for a fix, or null when it heard none. */
export function heardForFix(transcript: string): string | null {
  const heard = transcript.trim();
  return heard && heard !== "(no speech detected)" ? heard : null;
}
