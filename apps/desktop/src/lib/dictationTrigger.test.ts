import { describe, expect, it } from "vitest";
import { admitsDictationTrigger, canStopOnboardingTest, cancelsPendingStart, isLocalTrigger } from "./dictationTrigger";

describe("directed browser recording triggers", () => {
  it("never treats a second start as a stop", () => {
    expect(admitsDictationTrigger("idle", undefined, "browser:a", "start")).toBe(true);
    for (const phase of ["starting", "recording", "stopping", "ending"] as const) {
      expect(admitsDictationTrigger(phase, "browser:a", "browser:a", "start")).toBe(false);
    }
  });
  it("only stops the recording belonging to the exact trigger", () => {
    for (const phase of ["starting", "recording"] as const) {
      expect(admitsDictationTrigger(phase, "browser:a", "browser:a", "stop")).toBe(true);
      expect(admitsDictationTrigger(phase, "browser:a", "browser:b", "stop")).toBe(false);
      expect(admitsDictationTrigger(phase, undefined, "browser:a", "stop")).toBe(false);
    }
    for (const phase of ["idle", "error", "stopping", "ending"] as const) {
      expect(admitsDictationTrigger(phase, "browser:a", "browser:a", "stop")).toBe(false);
    }
  });
  it("keeps a Say it check's Start and Stop bound to it", () => {
    expect(isLocalTrigger("words:check")).toBe(true);
    expect(isLocalTrigger("onboarding:test")).toBe(true);
    expect(isLocalTrigger("browser:a")).toBe(false);
    expect(isLocalTrigger(undefined)).toBe(false);
    expect(admitsDictationTrigger("idle", undefined, "words:check", "start")).toBe(true);
    expect(admitsDictationTrigger("error", undefined, "words:check", "start")).toBe(true);
    expect(admitsDictationTrigger("recording", "words:check", "words:check", "start")).toBe(false);
    expect(admitsDictationTrigger("recording", "words:check", "words:check", "stop")).toBe(true);
    expect(admitsDictationTrigger("recording", "onboarding:test", "words:check", "stop")).toBe(false);
    expect(admitsDictationTrigger("recording", "words:check", "tray:stop", "stop")).toBe(true);
  });
  it("keeps onboarding Start and Stop bound to their own test", () => {
    expect(admitsDictationTrigger("idle", undefined, "onboarding:test", "start")).toBe(true);
    expect(admitsDictationTrigger("recording", "onboarding:test", "onboarding:test", "start")).toBe(false);
    expect(admitsDictationTrigger("recording", "onboarding:test", "onboarding:test", "stop")).toBe(true);
    expect(admitsDictationTrigger("recording", "browser:a", "onboarding:test", "stop")).toBe(false);
  });
  it("retains native toggle semantics and rejects unqualified directed messages", () => {
    expect(admitsDictationTrigger("recording", undefined)).toBe(true);
    expect(admitsDictationTrigger("idle", undefined, "ibus:a", "start")).toBe(false);
    expect(admitsDictationTrigger("idle", undefined, undefined, "start")).toBe(false);
  });
  it("admits explicit native tray Stop only while capture can stop", () => {
    for (const origin of [undefined, "browser:a", "onboarding:test"]) {
      for (const phase of ["starting", "recording"] as const) {
        expect(admitsDictationTrigger(phase, origin, "tray:stop", "stop")).toBe(true);
        expect(admitsDictationTrigger(phase, origin, "typing:closed", "stop")).toBe(true);
      }
      for (const phase of ["idle", "error", "stopping", "ending"] as const) {
        expect(admitsDictationTrigger(phase, origin, "tray:stop", "stop")).toBe(false);
        expect(admitsDictationTrigger(phase, origin, "tray:stop", "start")).toBe(false);
        expect(admitsDictationTrigger(phase, origin, "typing:closed", "stop")).toBe(false);
      }
    }
  });

  it("admits the screen lock's Stop only while capture can stop, and never Start", () => {
    for (const origin of [undefined, "browser:a", "onboarding:test"]) {
      for (const phase of ["starting", "recording"] as const) {
        expect(admitsDictationTrigger(phase, origin, "session:locked", "stop")).toBe(true);
        expect(admitsDictationTrigger(phase, origin, "session:locked", "start")).toBe(false);
      }
      for (const phase of ["idle", "error", "stopping", "ending"] as const) {
        expect(admitsDictationTrigger(phase, origin, "session:locked", "stop")).toBe(false);
        expect(admitsDictationTrigger(phase, origin, "session:locked", "start")).toBe(false);
      }
    }
    expect(cancelsPendingStart("onboarding:test", "session:locked", "stop")).toBe(true);
  });

  it("cancels pending admission only for a matching browser Stop", () => {
    expect(cancelsPendingStart("browser:current", "browser:current", "stop")).toBe(true);
    expect(cancelsPendingStart("browser:current", "browser:old", "stop")).toBe(false);
    expect(cancelsPendingStart(undefined, "browser:old", "stop")).toBe(false);
    expect(cancelsPendingStart("onboarding:test", "browser:old", "stop")).toBe(false);
    expect(cancelsPendingStart("browser:current", "browser:current", "start")).toBe(false);
    expect(cancelsPendingStart("onboarding:test", "tray:stop", "stop")).toBe(true);
    expect(cancelsPendingStart(undefined)).toBe(true);
  });

  it("keeps browser Start and Stop outside the onboarding test control", () => {
    expect(canStopOnboardingTest("browser:old")).toBe(false);
    expect(canStopOnboardingTest("browser:new")).toBe(false);
    expect(canStopOnboardingTest("tray:stop")).toBe(true);
    expect(canStopOnboardingTest(undefined)).toBe(true);
  });
});
