import { afterEach, beforeEach, expect, test, vi } from "vitest";

vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => ({ listen: vi.fn() }) }));
vi.mock("@/lib/tauri", () => ({ fixText: vi.fn(), showNotification: vi.fn() }));

import { follow } from "./useFixText";
import { useStore } from "@/store/useStore";

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("window", globalThis);
  useStore.setState({ status: "idle", dictationPurpose: "cursor", transcript: "", error: null, audioLevel: 0 });
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

test("the words heard go to the caller and leave the store", async () => {
  const stop = vi.fn(() => useStore.setState({ status: "idle" }));
  const heard = follow(stop);
  useStore.setState({ dictationPurpose: "fix", status: "recording", audioLevel: 0.8 });
  await vi.advanceTimersByTimeAsync(600);
  useStore.setState({ transcript: "at the pier on", audioLevel: 0 });
  await vi.advanceTimersByTimeAsync(1500);
  expect(stop).toHaveBeenCalledOnce();
  await expect(heard).resolves.toEqual({ heard: "at the pier on", problem: null });
  expect(useStore.getState().transcript).toBe("");
});

test("a recording that never starts is stopped, so none begins unfollowed", async () => {
  const stop = vi.fn();
  const heard = follow(stop);
  await vi.advanceTimersByTimeAsync(10_200);
  await expect(heard).resolves.toMatchObject({ heard: null });
  expect(stop).toHaveBeenCalledOnce();
});

test("a failure is told once and clears the store", async () => {
  const heard = follow(vi.fn());
  useStore.setState({ dictationPurpose: "fix", status: "error", error: "The microphone stopped." });
  await vi.advanceTimersByTimeAsync(100);
  await expect(heard).resolves.toEqual({ heard: null, problem: "The microphone stopped." });
  expect(useStore.getState()).toMatchObject({ status: "idle", error: null });
});
