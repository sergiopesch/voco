/** A recording ends in "stopping" when the person asked for it, and in
 * "ending" when VOCO ends it by itself: at its limit, or for a failure. */
export type DictationSessionPhase =
  | "idle"
  | "starting"
  | "recording"
  | "stopping"
  | "ending"
  | "error";

/** What a press that came too early asked for: the Stop of a start in flight,
 * or the start of the next dictation while this one is stopping. */
export type DictationQueuedAction = "stop" | "start" | null;

/** How long after VOCO ended a recording by itself a press is still the Stop
 * of it. The person decided on that press before they could see that VOCO had
 * stopped; someone who saw it and wants the next dictation takes longer. It
 * counts from the session's end, not from when VOCO stopped listening: the
 * notice of a failure mostly comes only then, 3 s later where the sound server
 * froze. */
export const LATE_STOP_MS = 1_500;

export interface DictationSessionState {
  sessionId: number;
  phase: DictationSessionPhase;
  queuedAction: DictationQueuedAction;
  /** When VOCO ended the last recording by itself, until a press comes. */
  endedByItselfAtMs: number | null;
}

export function createDictationSessionState(): DictationSessionState {
  return {
    sessionId: 0,
    phase: "idle",
    queuedAction: null,
    endedByItselfAtMs: null,
  };
}

export function startSession(
  state: DictationSessionState,
): DictationSessionState {
  if (state.phase !== "idle" && state.phase !== "error") {
    return state;
  }

  return {
    ...state,
    sessionId: state.sessionId + 1,
    phase: "starting",
    queuedAction: null,
    endedByItselfAtMs: null,
  };
}

export function markRecording(
  state: DictationSessionState,
): DictationSessionState {
  if (state.phase !== "starting") {
    return state;
  }

  return { ...state, phase: "recording" };
}

/** `stopOnly` is a Stop from VOCO's menus, which never becomes a start. */
export function requestToggle(
  state: DictationSessionState,
  stopOnly = false,
): { state: DictationSessionState; action: "start" | "stop" | "none" } {
  switch (state.phase) {
    case "idle":
    case "error":
      // The start that waited is about to run: this press takes it back.
      if (state.queuedAction === "start") return { state: dropQueuedStart(state), action: "none" };
      return { state, action: "start" };
    case "starting":
      // A press asks for the Stop, and another takes it back.
      return { state: { ...state, queuedAction: state.queuedAction === "stop" && !stopOnly ? null : "stop" }, action: "none" };
    case "recording":
      return { state, action: "stop" };
    case "stopping":
      // The last words are still going out. The press asks for the next
      // dictation, which starts once they are, and another takes it back.
      return { state: { ...state, queuedAction: state.queuedAction === "start" ? null : "start" }, action: "none" };
    case "ending":
      // VOCO stopped by itself a moment ago, so the press means the Stop the
      // person doesn't know they no longer need. It never starts a dictation.
      return { state: { ...state, phase: "stopping" }, action: "none" };
  }
}

export function consumeQueuedStop(
  state: DictationSessionState,
): { state: DictationSessionState; shouldStop: boolean } {
  if (state.queuedAction !== "stop") {
    return { state, shouldStop: false };
  }

  return { state: { ...state, queuedAction: null }, shouldStop: true };
}

/** The start that waited for a Stop, once the session is over. */
export function consumeQueuedStart(
  state: DictationSessionState,
): { state: DictationSessionState; shouldStart: boolean } {
  if (state.queuedAction !== "start" || state.phase !== "idle") {
    return { state, shouldStart: false };
  }

  return { state: dropQueuedStart(state), shouldStart: true };
}

/** A Stop from VOCO's menus or the screen lock asks for no dictation at all. */
export function dropQueuedStart(
  state: DictationSessionState,
): DictationSessionState {
  return state.queuedAction === "start" ? { ...state, queuedAction: null } : state;
}

/** The first press as VOCO ends a recording by itself, or so soon after that
 * the person can't have seen it: the Stop they no longer need. Taken for a
 * start, it would open a microphone they think they closed. It may have been
 * meant as one, so the caller says what became of it. The next press starts. */
export function consumeLateStop(
  state: DictationSessionState,
  nowMs = performance.now(),
): { state: DictationSessionState; wasStop: boolean } {
  if (state.phase === "ending") return { state: requestToggle(state).state, wasStop: true };
  const endedAtMs = state.endedByItselfAtMs;
  if (endedAtMs === null) return { state, wasStop: false };
  return { state: { ...state, endedByItselfAtMs: null }, wasStop: nowMs - endedAtMs < LATE_STOP_MS };
}

export function requestStop(
  state: DictationSessionState,
  phase: "stopping" | "ending" = "stopping",
): DictationSessionState {
  if (state.phase !== "recording") {
    return state;
  }

  return {
    ...state,
    phase,
    queuedAction: null,
  };
}

export function finishSessionIdle(
  state: DictationSessionState,
  nowMs = performance.now(),
): DictationSessionState {
  return {
    ...state,
    phase: "idle",
    queuedAction: state.queuedAction === "start" ? "start" : null,
    endedByItselfAtMs: state.phase === "ending" ? nowMs : null,
  };
}

export function failSession(
  state: DictationSessionState,
): DictationSessionState {
  return {
    ...state,
    phase: "error",
    queuedAction: null,
  };
}
