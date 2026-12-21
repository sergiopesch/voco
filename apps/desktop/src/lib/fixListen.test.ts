import { describe, expect, it } from "vitest";
import { FIX_LISTEN, fixListenEnded, fixTitle, heardForFix, type FixListening } from "./fixListen";
import { FIX_TRIGGER, admitsDictationTrigger, isLocalTrigger } from "./dictationTrigger";

const at = (state: Partial<FixListening>): FixListening =>
  ({ spokenMs: 0, quietSince: null, words: "", wordsAt: 0, listenedMs: 0, ...state });

describe("a fix's recording", () => {
  it("ends once the person spoke and fell quiet", () => {
    expect(fixListenEnded(at({ spokenMs: 400, quietSince: 1000, listenedMs: 1500 }), 1000 + FIX_LISTEN.quietMs - 1, 0.1)).toBe(false);
    expect(fixListenEnded(at({ spokenMs: 400, quietSince: 1000, listenedMs: 2000 }), 1000 + FIX_LISTEN.quietMs, 0.1)).toBe(true);
  });

  it("ends when the words stop changing, but not while the voice goes on", () => {
    const settled = at({ spokenMs: 50, words: "at the pier", wordsAt: 0, listenedMs: 2000 });
    expect(fixListenEnded(settled, FIX_LISTEN.settledMs, 0.2)).toBe(true);
    expect(fixListenEnded(settled, FIX_LISTEN.settledMs, 0.9)).toBe(false);
  });

  it("gives up on silence and never runs past its longest", () => {
    expect(fixListenEnded(at({ listenedMs: FIX_LISTEN.nothingSaidMs - 1 }), 0, 0)).toBe(false);
    expect(fixListenEnded(at({ listenedMs: FIX_LISTEN.nothingSaidMs }), 0, 0)).toBe(true);
    expect(fixListenEnded(at({ spokenMs: 3000, listenedMs: FIX_LISTEN.longestMs }), 0, 0.9)).toBe(true);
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
