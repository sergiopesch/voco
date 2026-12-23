/**
 * When a fix's recording ends by itself. The live words say how patient to be:
 * once they fix something, a short quiet is enough, since VOCO has asked for
 * the last word by then or Stop takes it in; until then a pause is more likely a thought, and ending there
 * would only refuse what the person was about to finish.
 */
export const FIX_LISTEN = {
  speakingLevel: 0.45,
  quietLevel: 0.3,
  spokenMs: 200,
  /** Quiet after which VOCO asks for every word said so far. */
  peekQuietMs: 250,
  /** Quiet after words that fix something. */
  readyQuietMs: 450,
  /** The same in a room too loud to ever be quiet: no new words this long. */
  readySettledMs: 1100,
  /** Quiet after anything else: people think for more than a second midway. */
  quietMs: 2000,
  settledMs: 3000,
  nothingSaidMs: 5000,
  noWordsMs: 7000,
  longestMs: 12000,
  /** With more than this still to be recognized, words that don't come say
   * nothing of the speaker: a busy machine is late. */
  keepsUpMs: 1000,
} as const;

export interface FixListening {
  /** Time spent above the speaking level. */
  spokenMs: number;
  /** When the level last fell below the quiet level, while still below it. */
  quietSince: number | null;
  /** The words so far, and when they last changed. */
  words: string;
  wordsAt: number;
  /** Whether Rust would change the text with these very words. */
  ready: boolean;
  /** How long VOCO has been recording. */
  listenedMs: number;
  /** How much of that the recognizer hasn't got to yet. */
  behindMs: number;
}

export function fixListenEnded(state: FixListening, now: number): boolean {
  const quiet = state.spokenMs >= FIX_LISTEN.spokenMs && state.quietSince !== null &&
    now - state.quietSince >= (state.ready ? FIX_LISTEN.readyQuietMs : FIX_LISTEN.quietMs);
  // Speech brings new words well within these, however loud the room is.
  const keepsUp = state.behindMs <= FIX_LISTEN.keepsUpMs;
  const settled = keepsUp && state.words.trim() !== "" &&
    now - state.wordsAt >= (state.ready ? FIX_LISTEN.readySettledMs : FIX_LISTEN.settledMs);
  const silent = state.words.trim() === "" &&
    (state.spokenMs === 0 ? state.listenedMs >= FIX_LISTEN.nothingSaidMs : keepsUp && state.listenedMs >= FIX_LISTEN.noWordsMs);
  return quiet || settled || silent || state.listenedMs >= FIX_LISTEN.longestMs;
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
