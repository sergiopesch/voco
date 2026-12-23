import { describe, expect, it } from "vitest";
import { FIX_LISTEN, fixListenEnded, fixTitle, heardForFix, type FixListening } from "./fixListen";
import { FIX_TRIGGER, admitsDictationTrigger, isLocalTrigger } from "./dictationTrigger";

const at = (state: Partial<FixListening>): FixListening =>
  ({ spokenMs: 0, quietSince: null, words: "", wordsAt: 0, ready: false, listenedMs: 0, behindMs: 0, ...state });

describe("a fix's recording", () => {
  it("ends soon after words that fix something, and waits longer for any others", () => {
    for (const [ready, quietMs] of [[true, FIX_LISTEN.readyQuietMs], [false, FIX_LISTEN.quietMs]] as const) {
      const quiet = at({ spokenMs: 400, quietSince: 1000, words: "at the pier on", wordsAt: 1000, ready, listenedMs: 2000 });
      expect(fixListenEnded(quiet, 1000 + quietMs - 1)).toBe(false);
      expect(fixListenEnded(quiet, 1000 + quietMs)).toBe(true);
    }
    expect(FIX_LISTEN.readyQuietMs).toBeLessThan(FIX_LISTEN.quietMs);
  });

  it("ends in a room that is never quiet, once the words stop changing", () => {
    for (const [ready, settledMs] of [[true, FIX_LISTEN.readySettledMs], [false, FIX_LISTEN.settledMs]] as const) {
      const loud = at({ spokenMs: 9000, words: "at the pier on", wordsAt: 0, ready, listenedMs: 3000 });
      expect(fixListenEnded(loud, settledMs - 1)).toBe(false);
      expect(fixListenEnded(loud, settledMs)).toBe(true);
    }
  });

  it("gives up on silence, or on noise without words, and never runs past its longest", () => {
    expect(fixListenEnded(at({ listenedMs: FIX_LISTEN.nothingSaidMs - 1 }), 0)).toBe(false);
    expect(fixListenEnded(at({ listenedMs: FIX_LISTEN.nothingSaidMs }), 0)).toBe(true);
    // Someone who started to speak just before still gets to finish.
    expect(fixListenEnded(at({ spokenMs: 100, listenedMs: FIX_LISTEN.nothingSaidMs }), 0)).toBe(false);
    expect(fixListenEnded(at({ spokenMs: 100, listenedMs: FIX_LISTEN.noWordsMs }), 0)).toBe(true);
    expect(fixListenEnded(at({ spokenMs: 3000, words: "at", listenedMs: FIX_LISTEN.longestMs }), 0)).toBe(true);
  });

  it("doesn't take a recognizer that is behind for a speaker who is done", () => {
    const behindMs = FIX_LISTEN.keepsUpMs + 1;
    expect(fixListenEnded(at({ spokenMs: 3000, words: "at the", behindMs, listenedMs: 9000 }), 9000)).toBe(false);
    expect(fixListenEnded(at({ spokenMs: 3000, behindMs, listenedMs: 9000 }), 9000)).toBe(false);
    // Quiet is heard in the sound itself, however late the words are.
    expect(fixListenEnded(at({ spokenMs: 3000, quietSince: 7000, behindMs, listenedMs: 9000 }), 9000)).toBe(true);
    expect(fixListenEnded(at({ spokenMs: 3000, behindMs, listenedMs: FIX_LISTEN.longestMs }), 0)).toBe(true);
  });

  it("takes no words from a recording that heard none", () => {
    expect(heardForFix("  ")).toBeNull();
    expect(heardForFix("(no speech detected)")).toBeNull();
    expect(heardForFix(" at the pier ")).toBe("at the pier");
  });

  it("names each outcome without the words", () => {
    expect(fixTitle("fixed")).toBe("Text fixed");
    expect(fixTitle("unchanged")).toBe("Nothing changed");
    expect(fixTitle("uncertain")).toBe("Check your text");
  });

  it("records for VOCO only and stops only itself", () => {
    expect(isLocalTrigger(FIX_TRIGGER)).toBe(true);
    expect(admitsDictationTrigger("idle", undefined, FIX_TRIGGER, "start")).toBe(true);
    expect(admitsDictationTrigger("recording", FIX_TRIGGER, FIX_TRIGGER, "stop")).toBe(true);
    expect(admitsDictationTrigger("recording", "words:check", FIX_TRIGGER, "stop")).toBe(false);
  });
});
