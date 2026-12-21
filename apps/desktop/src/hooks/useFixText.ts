import { useEffect, useRef } from "react";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { isDictationActive } from "@/lib/activityMode";
import { FIX_TRIGGER, type DictationTriggerAction } from "@/lib/dictationTrigger";
import { fixListenEnded, fixTitle, heardForFix, FIX_LISTEN, type FixListening } from "@/lib/fixListen";
import { fixText, showNotification } from "@/lib/tauri";
import { useStore } from "@/store/useStore";

const FIX_EVENT = "voco:fix-text";
/** A dictation still finishing its last words gets this long to end. */
const DICTATION_END_MS = 15000;
const START_TIMEOUT_MS = 10000;
const LOOK_MS = 50;

export interface FixTextEnv {
  toggle: (triggerId?: string, action?: DictationTriggerAction) => boolean;
  canHandle: () => boolean;
  /** A Start still waiting for its microphone, which a fix never races. */
  startPending: () => boolean;
  dictationInProgress: () => boolean;
  ensureMicrophone: () => Promise<void>;
}

function notify(title: string, body: string) {
  void showNotification(title, body).catch(() => {});
}

function until(done: () => boolean, timeoutMs: number): Promise<boolean> {
  return new Promise(resolve => {
    const begun = performance.now();
    const timer = window.setInterval(() => {
      if (done()) { window.clearInterval(timer); resolve(true); }
      else if (performance.now() - begun > timeoutMs) { window.clearInterval(timer); resolve(false); }
    }, LOOK_MS);
  });
}

/** Follows the fix's recording until it ends: the words heard, or why none. A
 * start that comes too late is stopped, so nothing records unfollowed. */
export function follow(stop: () => void): Promise<{ heard: string | null; problem: string | null }> {
  return new Promise(resolve => {
    const begun = performance.now();
    let seen = false, stopping = false, recordingAt: number | null = null, lastAt = begun;
    const listening: FixListening = { spokenMs: 0, quietSince: null, words: "", wordsAt: begun, listenedMs: 0 };
    const timer = window.setInterval(() => {
      const store = useStore.getState();
      const now = performance.now();
      const ours = store.dictationPurpose === "fix";
      if (ours && store.status === "error") {
        window.clearInterval(timer);
        const problem = store.error ?? "VOCO couldn't hear the fix.";
        store.setError(null);
        store.setStatus("idle");
        store.clearTranscript();
        resolve({ heard: null, problem });
        return;
      }
      if (ours && isDictationActive(store.status)) {
        seen = true;
        if (store.status === "recording") {
          recordingAt ??= now;
          const level = store.audioLevel;
          if (level >= FIX_LISTEN.speakingLevel) { listening.spokenMs += now - lastAt; listening.quietSince = null; }
          else if (level < FIX_LISTEN.quietLevel) listening.quietSince ??= now;
          if (store.transcript !== listening.words) { listening.words = store.transcript; listening.wordsAt = now; }
          listening.listenedMs = now - recordingAt;
          if (!stopping && fixListenEnded(listening, now, level)) {
            stopping = true;
            stop();
          }
        }
        lastAt = now;
        return;
      }
      lastAt = now;
      if (!seen) {
        if (now - begun > START_TIMEOUT_MS) {
          window.clearInterval(timer);
          stop();
          resolve({ heard: null, problem: "VOCO couldn't start listening. Try again." });
        }
        return;
      }
      window.clearInterval(timer);
      const heard = heardForFix(store.transcript);
      // The fix's words go to Rust and nowhere else.
      store.clearTranscript();
      resolve({ heard, problem: store.error });
    }, LOOK_MS);
  });
}

/**
 * The fix shortcut: ends a dictation still running, listens for the words
 * said again, and asks Rust to fix them in the field (fix.rs). A second press
 * while it listens ends the listening there. VOCO says what happened in a
 * notification that names no words.
 */
export function useFixText(env: FixTextEnv) {
  const envRef = useRef(env);
  envRef.current = env;
  const busy = useRef(false);

  useEffect(() => {
    const press = async () => {
      const { toggle, canHandle, startPending, dictationInProgress, ensureMicrophone } = envRef.current;
      const state = useStore.getState();
      if (!canHandle()) return;
      if (state.dictationPurpose === "fix" && isDictationActive(state.status)) {
        toggle(FIX_TRIGGER, "stop");
        return;
      }
      if (busy.current || startPending()) return;
      if (state.surface !== "hidden") {
        notify("Close VOCO's window first", "A fix changes the text field you dictated into, so VOCO's window has to be closed.");
        return;
      }
      if (isDictationActive(state.status) && state.dictationPurpose !== "cursor") return;
      busy.current = true;
      try {
        if (isDictationActive(state.status) || dictationInProgress()) {
          // The dictation types its last words first: the fix works on them too.
          toggle();
          const ended = await until(() => !isDictationActive(useStore.getState().status) && !dictationInProgress(), DICTATION_END_MS);
          if (!ended) {
            notify("Nothing changed", "Your dictation was still finishing. Press the fix shortcut again.");
            return;
          }
          // The dictation has said what went wrong itself.
          if (useStore.getState().status === "error") return;
        }
        if (useStore.getState().captureBackendMode !== "webkit") await ensureMicrophone();
        if (!toggle(FIX_TRIGGER, "start")) {
          notify("VOCO couldn't listen for a fix", "Try again.");
          return;
        }
        const { heard, problem } = await follow(() => { toggle(FIX_TRIGGER, "stop"); });
        if (!heard) {
          notify("Nothing changed", problem ?? "VOCO didn't hear the words to fix. Press the fix shortcut and say them again.");
          return;
        }
        const report = await fixText(heard);
        notify(fixTitle(report.outcome), report.message);
      } catch (cause) {
        notify("Nothing changed", cause instanceof Error ? cause.message : "VOCO couldn't fix that. Try again.");
      } finally {
        busy.current = false;
      }
    };
    let cleanup: (() => void) | null = null;
    let disposed = false;
    void getCurrentWindow().listen(FIX_EVENT, () => { void press(); }).then(
      unlisten => { if (disposed) unlisten(); else cleanup = unlisten; },
      error => console.warn("Failed to register the fix listener:", error));
    return () => { disposed = true; cleanup?.(); };
  }, []);
}
