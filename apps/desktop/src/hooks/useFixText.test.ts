import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useStore } from "@/store/useStore";
import { FIX_LISTEN } from "@/lib/fixListen";
import { FIX_TRIGGER, STOPPED_AT_LOCK } from "@/lib/dictationTrigger";

const rust = vi.hoisted(() => ({
  fixProblem: vi.fn<() => Promise<string | null>>(),
  fixReady: vi.fn<(heard: string) => Promise<boolean>>(),
  fixText: vi.fn<(heard: string) => Promise<{ outcome: string; message: string }>>(),
  showNotification: vi.fn<(title: string, body: string) => Promise<void>>(),
}));
vi.mock("@/lib/tauri", () => rust);
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: vi.fn() }));

import { pressFix, type FixTextEnv } from "./useFixText";

/** A recorder that publishes the store updates dictationRecording.ts does. */
function recorder() {
  let inProgress = false;
  const store = () => useStore.getState();
  const finish = (words: string) => {
    store().setTranscript(words);
    inProgress = false;
    store().setStatus("idle");
  };
  const env = {
    toggle: vi.fn((trigger?: string, action?: string) => {
      if (action === "stop" || trigger === undefined) store().setStatus("processing");
      return true;
    }),
    canHandle: () => true,
    startPending: () => false,
    dictationInProgress: () => inProgress,
    start: vi.fn(async () => {
      inProgress = true;
      store().setDictationPurpose("fix");
      store().setTranscript("");
      store().setStatus("recording");
      return null as string | null;
    }),
    peekWords: vi.fn(async () => null as string | null),
    behindMs: () => 0,
  } satisfies FixTextEnv;
  return { env, finish, dictate: () => { inProgress = true; store().setDictationPurpose("cursor"); store().setStatus("recording"); } };
}

const settle = () => vi.advanceTimersByTimeAsync(0);

describe("the fix shortcut", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.stubGlobal("window", globalThis);
    useStore.setState({ status: "idle", dictationPurpose: "cursor", transcript: "", error: null, captureNotice: null, surface: "hidden", audioLevel: 0 });
    rust.fixProblem.mockResolvedValue(null);
    rust.fixReady.mockResolvedValue(false);
    rust.fixText.mockResolvedValue({ outcome: "fixed", message: "Fixed 1 word." });
    rust.showNotification.mockResolvedValue();
  });
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

  it("says there's nothing to fix without listening", async () => {
    rust.fixProblem.mockResolvedValue("There's nothing to fix yet.");
    const { env } = recorder();
    const busy = { current: false };
    await pressFix(env, busy);
    expect(env.start).not.toHaveBeenCalled();
    expect(rust.showNotification.mock.calls).toEqual([["Nothing changed", "There's nothing to fix yet."]]);
    expect(busy.current).toBe(false);
  });

  it("stops soon after words that already fix the text, and hands them to Rust alone", async () => {
    const { env, finish } = recorder();
    rust.fixReady.mockImplementation(async heard => heard === "at the pier on");
    const fixing = pressFix(env, { current: false });
    await settle();
    useStore.setState({ audioLevel: 0.8 });
    await vi.advanceTimersByTimeAsync(400);
    useStore.setState({ transcript: "at the pier" });
    await vi.advanceTimersByTimeAsync(300);
    useStore.setState({ transcript: "at the pier on", audioLevel: 0 });
    await vi.advanceTimersByTimeAsync(FIX_LISTEN.readyQuietMs - 100);
    expect(env.toggle).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(200);
    expect(env.toggle.mock.calls).toEqual([[FIX_TRIGGER, "stop"]]);
    finish("at the pier on Thursday");
    // A dictation that starts in the same turn keeps its own words.
    useStore.setState({ dictationPurpose: "cursor", status: "recording", transcript: "A new one" });
    await fixing;
    expect(rust.fixText.mock.calls).toEqual([["at the pier on Thursday"]]);
    expect(rust.showNotification.mock.calls).toEqual([["Text fixed", "Fixed 1 word."]]);
    expect(useStore.getState().transcript).toBe("A new one");
  });

  it("asks for the last words once the speaker is quiet, and ends on them", async () => {
    const { env, finish } = recorder();
    rust.fixReady.mockImplementation(async heard => heard === "at the pier on");
    env.peekWords.mockResolvedValue("at the pier on");
    const fixing = pressFix(env, { current: false });
    await settle();
    useStore.setState({ audioLevel: 0.8 });
    await vi.advanceTimersByTimeAsync(400);
    useStore.setState({ transcript: "at the", audioLevel: 0 });
    await vi.advanceTimersByTimeAsync(FIX_LISTEN.peekQuietMs - 100);
    expect(env.peekWords).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(150);
    expect(env.peekWords).toHaveBeenCalledOnce();
    // The live words lag behind; the ones asked for say the text can be fixed.
    await vi.advanceTimersByTimeAsync(FIX_LISTEN.readyQuietMs - FIX_LISTEN.peekQuietMs);
    expect(env.toggle.mock.calls).toEqual([[FIX_TRIGGER, "stop"]]);
    expect(env.peekWords).toHaveBeenCalledOnce();
    finish("at the pier on");
    await fixing;
    expect(rust.fixText.mock.calls).toEqual([["at the pier on"]]);
  });

  it("asks again at the next quiet when the speaker went on", async () => {
    const { env, finish } = recorder();
    env.peekWords.mockResolvedValue("at the");
    const fixing = pressFix(env, { current: false });
    await settle();
    for (const said of [1, 2]) {
      useStore.setState({ audioLevel: 0.8, transcript: said === 1 ? "at" : "at the pier" });
      await vi.advanceTimersByTimeAsync(400);
      useStore.setState({ audioLevel: 0 });
      await vi.advanceTimersByTimeAsync(FIX_LISTEN.quietMs - 200);
      expect(env.peekWords).toHaveBeenCalledTimes(said);
      expect(env.toggle).not.toHaveBeenCalled();
    }
    await vi.advanceTimersByTimeAsync(300);
    expect(env.toggle).toHaveBeenCalledOnce();
    finish("at the");
    await fixing;
  });

  it("keeps time by the audio, since a hidden page's timers run once a second", async () => {
    const { env, finish } = recorder();
    vi.stubGlobal("setInterval", () => 0);
    rust.fixReady.mockResolvedValue(true);
    const fixing = pressFix(env, { current: false });
    await settle();
    useStore.setState({ audioLevel: 0.8 });
    await vi.advanceTimersByTimeAsync(300);
    useStore.setState({ audioLevel: 0.8, transcript: "at the pier on" });
    for (let block = 0; block * 20 <= FIX_LISTEN.readyQuietMs + 20; block += 1) {
      expect(env.toggle).not.toHaveBeenCalled();
      useStore.setState({ audioLevel: 0 });
      await vi.advanceTimersByTimeAsync(20);
    }
    expect(env.toggle.mock.calls).toEqual([[FIX_TRIGGER, "stop"]]);
    finish("at the pier on");
    await fixing;
    expect(rust.fixText).toHaveBeenCalledOnce();
  });

  it("ends a dictation first, and fixes only once that one is typed", async () => {
    const { env, finish, dictate } = recorder();
    dictate();
    const fixing = pressFix(env, { current: false });
    await vi.advanceTimersByTimeAsync(200);
    expect(env.toggle.mock.calls).toEqual([[]]);
    expect(rust.fixProblem).not.toHaveBeenCalled();
    finish("");
    await vi.advanceTimersByTimeAsync(100);
    expect(env.start).toHaveBeenCalledOnce();
    finish("at the pier on");
    await fixing;
    expect(rust.fixText).toHaveBeenCalledOnce();
  });

  it("says once why a recording failed, and leaves no error behind", async () => {
    const { env } = recorder();
    const fixing = pressFix(env, { current: false });
    await settle();
    // interruptRecording publishes the state first, then the reason.
    useStore.getState().setStatus("error");
    useStore.getState().setError("The microphone was unplugged.");
    await fixing;
    expect(rust.showNotification.mock.calls).toEqual([["Nothing changed", "The microphone was unplugged."]]);
    expect(useStore.getState()).toMatchObject({ status: "idle", error: null });
  });

  it("reports a start the lock cancelled, but no older error", async () => {
    const { env, finish } = recorder();
    useStore.setState({ error: "An older problem." });
    let fixing = pressFix(env, { current: false });
    await settle();
    finish("");
    useStore.getState().setCaptureNotice(STOPPED_AT_LOCK);
    await fixing;
    expect(useStore.getState().captureNotice).toBeNull();
    fixing = pressFix(env, { current: false });
    await settle();
    finish("(no speech detected)");
    await fixing;
    expect(rust.showNotification.mock.calls.map(([, body]) => body)).toEqual([`${STOPPED_AT_LOCK} Press the fix shortcut to try again.`, expect.stringContaining("didn't hear")]);
    expect(rust.fixText).not.toHaveBeenCalled();
  });

  it("ends the listening at a second press, and never works beside VOCO's window or an earlier press", async () => {
    const { env, finish } = recorder();
    const busy = { current: false };
    const fixing = pressFix(env, busy);
    await settle();
    await pressFix(env, busy);
    expect(env.toggle.mock.calls).toEqual([[FIX_TRIGGER, "stop"]]);
    await pressFix(env, busy);
    expect(env.start).toHaveBeenCalledOnce();
    finish("at the pier on");
    await fixing;
    useStore.setState({ surface: "settings" });
    await pressFix(env, busy);
    expect(env.start).toHaveBeenCalledOnce();
    expect(rust.showNotification).toHaveBeenLastCalledWith("Close VOCO's window first", expect.any(String));
  });
});
