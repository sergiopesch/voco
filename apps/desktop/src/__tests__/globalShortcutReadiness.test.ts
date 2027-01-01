import { afterEach, describe, expect, it, vi } from "vitest";
import { browserStopReceipt, keepShortcutHeartbeat, shouldMarkHotkeyHandlerReady, shouldProcessHotkeyEvent } from "@/hooks/useGlobalShortcut";
describe("shortcut heartbeat", () => {
  afterEach(() => { vi.useRealTimers(); });
  const wait = (ms: number) => vi.advanceTimersByTimeAsync(ms);

  it("keeps the pace Rust names, and answers at once when Rust asks", async () => {
    vi.useFakeTimers();
    let pause = 1_000;
    const say = vi.fn(async (_ready: boolean) => pause);
    const heartbeat = keepShortcutHeartbeat(say);
    expect(say).toHaveBeenCalledExactlyOnceWith(true);
    await wait(2_000);
    expect(say).toHaveBeenCalledTimes(3);
    // Nothing acts on it: one in half a minute.
    pause = 30_000;
    await wait(1_000);
    expect(say).toHaveBeenCalledTimes(4);
    await wait(29_900);
    expect(say).toHaveBeenCalledTimes(4);
    await wait(100);
    expect(say).toHaveBeenCalledTimes(5);
    // An engine started: one now, and one a second from then on.
    await wait(10_000);
    pause = 1_000;
    heartbeat.beat();
    expect(say).toHaveBeenCalledTimes(6);
    await wait(3_000);
    expect(say).toHaveBeenCalledTimes(9);
    heartbeat.stop();
    expect(say).toHaveBeenLastCalledWith(false);
    await wait(60_000);
    heartbeat.beat();
    expect(say).toHaveBeenCalledTimes(10);
  });

  it("goes on every second without an answer, and never faster", async () => {
    vi.useFakeTimers();
    const silent = vi.fn(() => new Promise<number>(() => {}));
    const failing = vi.fn(async () => { throw new Error("no answer"); });
    const hasty = vi.fn(async () => 0);
    const all = [silent, failing, hasty];
    const heartbeats = all.map(keepShortcutHeartbeat);
    await wait(3_000);
    expect(all.map((say) => say.mock.calls.length)).toEqual([4, 4, 4]);
    for (const heartbeat of heartbeats) heartbeat.stop();
  });
});
describe("global shortcut readiness", () => {
  it("replays only after dictation listener and runtime readiness, once", () => {
    expect(shouldMarkHotkeyHandlerReady(false, true, false)).toBe(false);
    expect(shouldMarkHotkeyHandlerReady(true, false, false)).toBe(false);
    expect(shouldMarkHotkeyHandlerReady(true, true, true)).toBe(false);
    expect(shouldMarkHotkeyHandlerReady(true, true, false)).toBe(true);
  });

  it("acknowledges only a processed directed browser Stop", () => {
    expect(browserStopReceipt("browser:current", "stop", true)).toBe("browser:current");
    expect(browserStopReceipt("browser:current", "stop", false)).toBeNull();
    expect(browserStopReceipt("browser:current", "start", true)).toBeNull();
    expect(browserStopReceipt("tray:stop", "stop", true)).toBeNull();
  });
  it("delivers browser Stop during paused readiness without admitting other events", () => {
    expect(shouldProcessHotkeyEvent(false, "browser:current", "stop")).toBe(true);
    expect(shouldProcessHotkeyEvent(false, "browser:current", "start")).toBe(false);
    expect(shouldProcessHotkeyEvent(false, "tray:stop", "stop")).toBe(false);
    expect(shouldProcessHotkeyEvent(false, "tray:stop", "stop", "1:2")).toBe(true);
    expect(shouldProcessHotkeyEvent(false, "tray:stop", "start", "1:2")).toBe(false);
    expect(shouldProcessHotkeyEvent(false, "tray:stop", "stop", "")).toBe(false);
    expect(shouldProcessHotkeyEvent(false, "session:locked", "stop")).toBe(true);
    expect(shouldProcessHotkeyEvent(false, "session:locked", "start")).toBe(false);
    expect(shouldProcessHotkeyEvent(false)).toBe(false);
    expect(shouldProcessHotkeyEvent(true)).toBe(true);
  });
});
