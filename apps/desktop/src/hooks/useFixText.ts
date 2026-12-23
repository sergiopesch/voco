import { useEffect, useRef } from "react";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { isDictationActive } from "@/lib/activityMode";
import { FIX_TRIGGER, STOPPED_AT_LOCK, type DictationTriggerAction } from "@/lib/dictationTrigger";
import { fixListenEnded, fixTitle, heardForFix, FIX_LISTEN, type FixListening } from "@/lib/fixListen";
import { fixProblem, fixReady, fixText, showNotification } from "@/lib/tauri";
import { useStore } from "@/store/useStore";

const FIX_EVENT = "voco:fix-text";
/** A dictation still finishing its last words gets this long to end. */
const DICTATION_END_MS = 15000;
const LOOK_MS = 50;

export interface FixTextEnv {
  toggle: (triggerId?: string, action?: DictationTriggerAction) => boolean;
  canHandle: () => boolean;
  /** A Start still waiting for its microphone, which a fix never races. */
  startPending: () => boolean;
  dictationInProgress: () => boolean;
  /** Starts the fix's recording: why it couldn't, or null once it is starting. */
  start: () => Promise<string | null>;
  /** The words said so far, last one included, once the speaker is quiet, or
   * null when they went on meanwhile. The recording goes on (dictationStream.ts). */
  peekWords: () => Promise<string | null>;
  /** How much of what was said the recognizer hasn't got to yet. */
  behindMs: () => number;
}

function notify(title: string, body: string) {
  void showNotification(title, body).catch(() => {});
}

/**
 * Looks at every store update until `look` returns true. WebKit runs a hidden
 * page's timers once a second, and VOCO's window is hidden while it dictates,
 * so the updates themselves, one for each block of audio, keep the time. The
 * timer only covers a moment without any.
 */
function watch(look: () => boolean): void {
  let over = false;
  const step = () => {
    if (over || !look()) return;
    over = true;
    window.clearInterval(timer);
    unsubscribe();
  };
  const unsubscribe = useStore.subscribe(step);
  const timer = window.setInterval(step, LOOK_MS);
}

function until(done: () => boolean, timeoutMs: number): Promise<boolean> {
  const begun = performance.now();
  return new Promise(resolve => {
    if (done()) { resolve(true); return; }
    watch(() => {
      const ended = done();
      if (!ended && performance.now() - begun <= timeoutMs) return false;
      resolve(ended);
      return true;
    });
  });
}

/**
 * Follows the fix's recording, already started, until it ends: the words heard,
 * or why there are none. The words are taken in the store update that ends the
 * recording, so a dictation started right after never mixes with them.
 */
export function followFix(inProgress: () => boolean, stop: () => void, { peekWords, behindMs }: Pick<FixTextEnv, "peekWords" | "behindMs">): Promise<{ heard: string | null; problem: string | null }> {
  return new Promise(resolve => {
    const noticeBefore = useStore.getState().captureNotice;
    let stopping = false, recordingAt: number | null = null, lastAt = performance.now();
    let live = "", peeked = false;
    const listening: FixListening = { spokenMs: 0, quietSince: null, words: "", wordsAt: lastAt, ready: false, listenedMs: 0, behindMs: 0 };

    const heard = (words: string) => {
      Object.assign(listening, { words, wordsAt: performance.now(), ready: false });
      // An answer about earlier words says nothing about these.
      void fixReady(words).then(ready => { if (listening.words === words) listening.ready = ready; }, () => {});
    };
    // The reason follows the state that ended the recording, in the same turn.
    const end = (heard: string | null, problem: () => string | null) => {
      queueMicrotask(() => { resolve({ heard, problem: problem() }); });
      return true;
    };
    watch(() => {
      const store = useStore.getState();
      const now = performance.now();
      if (store.dictationPurpose !== "fix") return end(null, () => null);
      if (store.status === "error") {
        return end(null, () => {
          const { error, setError, setStatus, clearTranscript } = useStore.getState();
          setError(null);
          setStatus("idle");
          clearTranscript();
          return error ?? "VOCO couldn't hear the fix.";
        });
      }
      if (!isDictationActive(store.status) && !inProgress()) {
        return end(heardForFix(store.transcript), () => {
          // The fix's words go to Rust and nowhere else.
          const { captureNotice, setCaptureNotice, clearTranscript, dictationPurpose } = useStore.getState();
          if (dictationPurpose === "fix") clearTranscript();
          if (captureNotice === noticeBefore) return null;
          setCaptureNotice(null);
          return captureNotice;
        });
      }
      if (store.status === "recording") {
        recordingAt ??= now;
        if (store.transcript !== live) {
          live = store.transcript;
          heard(live);
        }
        if (store.audioLevel >= FIX_LISTEN.speakingLevel) listening.spokenMs += now - lastAt;
        if (store.audioLevel >= FIX_LISTEN.quietLevel) {
          listening.quietSince = null;
          peeked = false;
        } else {
          listening.quietSince ??= now;
          if (!peeked && listening.spokenMs >= FIX_LISTEN.spokenMs && now - listening.quietSince >= FIX_LISTEN.peekQuietMs) {
            peeked = true;
            void peekWords().then(words => { if (words && words !== listening.words) heard(words); }, () => {});
          }
        }
        listening.listenedMs = now - recordingAt;
        listening.behindMs = behindMs();
        if (!stopping && fixListenEnded(listening, now)) {
          stopping = true;
          // Not inside the update that ended it.
          queueMicrotask(stop);
        }
      }
      lastAt = now;
      return false;
    });
  });
}

/** One press of the fix shortcut; `busy` is true while an earlier one works. */
export async function pressFix(env: FixTextEnv, busy: { current: boolean }): Promise<void> {
  const state = useStore.getState();
  if (!env.canHandle()) return;
  if (state.dictationPurpose === "fix" && isDictationActive(state.status)) {
    env.toggle(FIX_TRIGGER, "stop");
    return;
  }
  if (busy.current || env.startPending()) return;
  if (state.surface !== "hidden") {
    notify("Close VOCO's window first", "VOCO fixes what you dictated into another app. Close VOCO's window, go back to your text and press the fix shortcut again.");
    return;
  }
  // Setup's test and Say it are recordings of their own.
  if (isDictationActive(state.status) && state.dictationPurpose !== "cursor") return;
  busy.current = true;
  try {
    if (isDictationActive(state.status) || env.dictationInProgress()) {
      // The dictation types its last words first: the fix works on them too.
      if (state.status !== "processing") env.toggle();
      const ended = await until(() => !isDictationActive(useStore.getState().status) && !env.dictationInProgress(), DICTATION_END_MS);
      if (!ended) {
        notify("Nothing changed", "Your dictation was still finishing. Wait for its last words, then press the fix shortcut again.");
        return;
      }
      // The dictation has said what went wrong itself.
      if (useStore.getState().status === "error") return;
    }
    // Nobody should say a correction that VOCO already knows it can't make.
    const nothingToFix = await fixProblem();
    if (nothingToFix) {
      notify("Nothing changed", nothingToFix);
      return;
    }
    const refused = await env.start();
    if (refused) {
      notify("VOCO couldn't listen for a fix", refused);
      return;
    }
    const { heard, problem } = await followFix(env.dictationInProgress, () => { env.toggle(FIX_TRIGGER, "stop"); }, env);
    if (!heard) {
      notify("Nothing changed", problem === null
        ? "VOCO didn't hear any words. Press the fix shortcut and say the right word with a word or two on each side: “at the pier on”, not only “pier”."
        : problem === STOPPED_AT_LOCK ? `${problem} Press the fix shortcut to try again.` : problem);
      return;
    }
    const report = await fixText(heard);
    notify(fixTitle(report.outcome), report.message);
  } catch (cause) {
    notify("Nothing changed", cause instanceof Error ? cause.message : "VOCO couldn't fix that. Press the fix shortcut to try again.");
  } finally {
    busy.current = false;
  }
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
    let cleanup: (() => void) | null = null;
    let disposed = false;
    void getCurrentWindow().listen(FIX_EVENT, () => { void pressFix(envRef.current, busy); }).then(
      unlisten => { if (disposed) unlisten(); else cleanup = unlisten; },
      error => console.warn("Failed to register the fix listener:", error));
    return () => { disposed = true; cleanup?.(); };
  }, []);
}
