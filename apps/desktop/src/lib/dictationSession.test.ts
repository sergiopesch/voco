import { describe, expect, it } from "vitest";
import {
  consumeLateStop,
  consumeQueuedStart,
  consumeQueuedStop,
  createDictationSessionState,
  dropQueuedStart,
  failSession,
  finishSessionIdle,
  LATE_STOP_MS,
  markRecording,
  requestStop,
  requestToggle,
  startSession,
} from "@/lib/dictationSession";

describe("dictation session state machine", () => {
  const stopping = () => requestStop(markRecording(startSession(createDictationSessionState())));

  it("queues a stop during startup", () => {
    let state = createDictationSessionState();
    let toggle = requestToggle(state);
    expect(toggle.action).toBe("start");

    state = startSession(toggle.state);
    toggle = requestToggle(state);
    expect(toggle.action).toBe("none");
    expect(toggle.state.queuedAction).toBe("stop");

    state = markRecording(toggle.state);
    const queued = consumeQueuedStop(state);
    expect(queued.shouldStop).toBe(true);
    expect(queued.state.queuedAction).toBeNull();
  });

  it("counts every press while starting, and a Stop from VOCO's menus stays a Stop", () => {
    let state = startSession(createDictationSessionState());
    for (let press = 1; press <= 5; press += 1) {
      const toggle = requestToggle(state);
      expect(toggle.action).toBe("none");
      state = toggle.state;
      expect(consumeQueuedStop(markRecording(state)).shouldStop).toBe(press % 2 === 1);
    }
    for (let stop = 1; stop <= 2; stop += 1) {
      state = requestToggle(state, true).state;
      expect(consumeQueuedStop(markRecording(state)).shouldStop).toBe(true);
    }
  });

  it("keeps a press while stopping for the next dictation, once, when this one is over", () => {
    const pressed = requestToggle(stopping());
    expect(pressed).toMatchObject({ action: "none", state: { phase: "stopping", queuedAction: "start" } });
    // Nothing starts before the last words are out.
    expect(consumeQueuedStart(pressed.state)).toEqual({ state: pressed.state, shouldStart: false });

    const next = consumeQueuedStart(finishSessionIdle(pressed.state));
    expect(next).toMatchObject({ shouldStart: true, state: { phase: "idle", queuedAction: null } });
    expect(consumeQueuedStart(next.state).shouldStart).toBe(false);
  });

  it("counts every press while stopping: each one flips whether the next dictation starts", () => {
    let state = stopping();
    for (let press = 1; press <= 5; press += 1) {
      const toggle = requestToggle(state);
      expect(toggle.action).toBe("none");
      state = toggle.state;
      expect(consumeQueuedStart(finishSessionIdle(state)).shouldStart).toBe(press % 2 === 1);
    }
    // One that comes after the last words are out, and before the start, too.
    const late = requestToggle(finishSessionIdle(state));
    expect(late).toMatchObject({ action: "none", state: { phase: "idle", queuedAction: null } });
    expect(requestToggle(late.state).action).toBe("start");
  });

  it("takes a press while VOCO ends the recording by itself for the person's stop", () => {
    const ending = requestStop(markRecording(startSession(createDictationSessionState())), "ending");
    const stop = requestToggle(ending);
    expect(stop).toMatchObject({ action: "none", state: { phase: "stopping", queuedAction: null } });
    expect(consumeQueuedStart(finishSessionIdle(stop.state)).shouldStart).toBe(false);
    // The press after it is for the next dictation.
    expect(consumeQueuedStart(finishSessionIdle(requestToggle(stop.state).state)).shouldStart).toBe(true);
    // The same press, as App asks first, so that VOCO can say what became of it.
    expect(consumeLateStop(ending)).toEqual({ state: stop.state, wasStop: true });
    expect(consumeLateStop(stop.state).wasStop).toBe(false);
  });

  it("takes the first press just after VOCO ended the recording by itself for the person's stop", () => {
    const recording = () => markRecording(startSession(createDictationSessionState()));
    const ended = finishSessionIdle(requestStop(recording(), "ending"), 1_000);
    const late = consumeLateStop(ended, 1_000 + LATE_STOP_MS - 1);
    expect(late.wasStop).toBe(true);
    // The press after it starts, however soon it comes.
    expect(consumeLateStop(late.state, 1_001).wasStop).toBe(false);
    expect(requestToggle(late.state).action).toBe("start");
    // So does the first one, once the person can have seen that VOCO stopped.
    expect(consumeLateStop(ended, 1_000 + LATE_STOP_MS).wasStop).toBe(false);
    expect(consumeLateStop(startSession(ended), 1_001).wasStop).toBe(false);

    // Nothing is left to stop after the person's own Stop, whether it came
    // while they were heard or while VOCO ended the recording, nor after a
    // start that failed: VOCO never showed that it listened.
    for (const over of [
      finishSessionIdle(requestStop(recording()), 1_000),
      finishSessionIdle(requestToggle(requestStop(recording(), "ending")).state, 1_000),
      failSession(startSession(createDictationSessionState())),
      finishSessionIdle(startSession(createDictationSessionState()), 1_000),
    ]) expect(consumeLateStop(over, 1_001).wasStop).toBe(false);
  });

  it("drops a start that waits and nothing else", () => {
    const waiting = requestToggle(stopping()).state;
    expect(consumeQueuedStart(finishSessionIdle(dropQueuedStart(waiting))).shouldStart).toBe(false);
    expect(startSession(finishSessionIdle(waiting)).queuedAction).toBeNull();
    const queuedStop = requestToggle(startSession(createDictationSessionState())).state;
    expect(dropQueuedStart(queuedStop)).toBe(queuedStop);
  });

  it("allows a new recording only after stopping reaches idle or error", () => {
    let state = stopping();
    expect(requestToggle(state).action).toBe("none");

    state = finishSessionIdle(state);
    expect(requestToggle(state).action).toBe("start");

    state = failSession(requestStop(markRecording(startSession(state))));
    expect(requestToggle(state).action).toBe("start");
  });

  it("completes repeated start-stop toggle cycles without stale state", () => {
    let state = createDictationSessionState();

    for (let session = 1; session <= 20; session += 1) {
      const start = requestToggle(state);
      expect(start.action).toBe("start");
      state = markRecording(startSession(start.state));

      const stop = requestToggle(state);
      expect(stop.action).toBe("stop");
      state = requestStop(stop.state);
      expect(requestToggle(state).action).toBe("none");

      state = finishSessionIdle(state);
      expect(state.phase).toBe("idle");
      expect(state.sessionId).toBe(session);
      expect(state.queuedAction).toBeNull();
    }
  });
});
