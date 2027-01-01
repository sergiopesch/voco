import { StatusMark } from "./StatusMark";
import { RecordingVoiceSignal } from "./VoiceSignal";
import { SettingsIcon } from "./SettingsIcon";
import { PanelSetup } from "./PanelSetup";
import { PortalSetup, shortcutReady } from "./PortalSetup";
import type { LoginStartByHand, PortalSetupStatus } from "@/lib/tauri";
import { StartByHand } from "./StartByHand";
import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import type { DictationStatus, EnglishSpelling } from "@/types";
import { useStore } from "@/store/useStore";
import { ENGLISH_VARIETIES } from "@/lib/englishSpelling";
import { BOUND_KEY, superKeyHint } from "@/lib/shortcutPresentation";

interface OnboardingProps {
  microphone: string;
  status: DictationStatus;
  passed: boolean;
  failed: boolean;
  attempted: boolean;
  setupError?: string | null;
  desktopSetupError?: string | null;
  /** Where the desktop failure is fixed: the panel's setup, or, in the snap,
   * GNOME's portal permissions. */
  desktopSetupArea?: "panel" | "portal" | null;
  /** Where the shortcut note is fixed, as above. */
  shortcutArea?: "panel" | "portal" | null;
  /** The Snap Store's VOCO, whose setup never asks for the panel. */
  storeSetup?: boolean;
  checkingDesktopSetup?: boolean;
  onCheckDesktopSetup?: () => void;
  onOpenDesktopSetupGuide?: () => void;
  onRetrySetup?: () => void;
  preparing: boolean;
  saving: boolean;
  blocked: boolean;
  hotkey: string;
  /** The keys the last screen says to press; null where VOCO can't know them. */
  keys?: string | null;
  microphoneControls?: (onSelected: () => void) => ReactNode;
  desktopReady?: boolean;
  onStart: () => void;
  onStop: () => void;
  onFinish: () => Promise<void>;
  /** Why Done couldn't save; choosing it again saves again. */
  finishError?: string | null;
  /** The test's suggested sentence shows this spelling. */
  spelling?: EnglishSpelling;
  /** After the spelling question, focus moves straight to Start test. */
  focusPrimary?: boolean;
  /** Setup's words step is behind; the passed test then hands off with Done. */
  wordsDone?: boolean;
  /** Whether the person said a word in that step and left words listed; if
   * not, Done reminds them where My words is. */
  wordsChecked?: boolean;
  /** Leaves the passed voice test for the words step. */
  onContinue?: () => void;
  /** While the focused app also gets the shortcut: what that does, and the fix. */
  shortcutNote?: string | null;
  /** While the shortcut reaches nothing, what it waits for; pressing it now
   * would do nothing, so the last step doesn't say to. */
  shortcutWaitsFor?: "login" | "setup" | null;
  /** An X11 session where something else holds the shortcut, so pressing it
   * would do nothing here either. */
  shortcutHeld?: boolean;
  /** VOCO will start at login once setup is done: the setting is on and this
   * installation can. */
  startsAtLogin?: boolean;
  /** Sway or Hyprland, where VOCO's login entry starts nothing. */
  startByHand?: LoginStartByHand | null;
}

export function Onboarding({ microphone, status, passed: testPassed,
  failed, preparing, saving, blocked, hotkey, keys = hotkey, microphoneControls, desktopReady = false,
  onStart, onStop, onFinish, finishError = null, attempted, setupError, onRetrySetup, desktopSetupError, desktopSetupArea = null,
  shortcutArea = null, storeSetup = false,
  checkingDesktopSetup, onCheckDesktopSetup, onOpenDesktopSetupGuide, spelling = "british", focusPrimary = false,
  wordsDone = true, wordsChecked = true, onContinue, shortcutNote = null, shortcutWaitsFor = null, shortcutHeld = false, startsAtLogin = false, startByHand = null }: OnboardingProps) {
  // Only this view shows recognition text, so only it re-renders per hypothesis.
  const transcript = useStore((state) => state.dictationPurpose === "onboarding" ? state.transcript : "");
  const [changingMicrophone, setChangingMicrophone] = useState(false);
  // The snap's GNOME setup on the last screen: undefined until it has
  // answered, null when it couldn't be read.
  const [gnome, setGnome] = useState<PortalSetupStatus | null | undefined>(undefined);
  const [shortcutRefused, setShortcutRefused] = useState(false);
  const primaryRef = useRef<HTMLButtonElement>(null);
  const previousPhase = useRef("");
  const recording = status === "recording";
  const busy = Boolean(checkingDesktopSetup || preparing || status === "starting" || status === "processing" || saving);
  const problem = setupError || (failed || status === "error" ? "The voice test couldn't finish. Try again." : null);
  // After a recording that failed since, as one from the shortcut, the voice
  // test runs again before setup goes on.
  const passed = testPassed && !problem;
  const tested = passed && !recording && !busy;
  const ready = tested && desktopReady;
  // A passed test moves on to the words step whatever desktop setup needs; the
  // last screen checks it before Done hands off.
  const toWords = tested && !wordsDone;
  const handoff = ready && wordsDone;
  // In the snap on GNOME Wayland nothing but GNOME's own shortcut reaches
  // VOCO, so Done waits until GNOME holds it. Setup adds it by itself; when
  // GNOME refuses every choice, the person may still finish without one.
  const gnomeSetup = storeSetup || Boolean(shortcutNote && shortcutArea === "portal");
  const awaitingShortcut = handoff && gnomeSetup && (gnome === undefined
    || Boolean(gnome?.applies && gnome.shortcutAvailable && !shortcutReady(gnome)));
  // The test's own words and controls, until the words step is behind.
  const testing = !wordsDone || !passed;
  // The microphone's own step opens and closes from its row, so it is never
  // left open where setup has moved on and the row is gone.
  const microphoneRow = testing && !toWords;
  const choosing = changingMicrophone && microphoneRow;
  const phase = choosing ? "microphone" : handoff ? "ready" : toWords ? "passed" : busy ? "working" : recording ? "listening" : desktopSetupError ? "desktop" : "test";
  useEffect(() => {
    if (previousPhase.current && previousPhase.current !== phase && !busy) primaryRef.current?.focus();
    previousPhase.current = phase;
  }, [phase, busy]);
  const initialFocus = useRef(focusPrimary);
  useEffect(() => { if (initialFocus.current) primaryRef.current?.focus(); }, []);
  const suggestion = spelling === "as-recognised" ? "This is my voice, typed." : ENGLISH_VARIETIES[spelling].prompt;
  const statusText = checkingDesktopSetup ? "Checking desktop setup…"
    : preparing || status === "starting" ? "Getting ready…"
    : recording ? problem ? "Finish the test, then try again." : "Listening…"
    : status === "processing" ? "Finishing your test…"
    : problem ? problem
    : desktopSetupError ? passed ? "Your voice test worked. Desktop setup needs one more step." : "Desktop setup needs one more step."
    : passed ? "Voice test complete."
    : attempted ? "No speech detected. Try speaking a little closer."
    : "Ready when you are.";
  const state = problem || desktopSetupError ? "attention" : busy ? "working" : recording ? "listening" : passed ? "success" : "idle";

  return <section className="voco-panel__content voco-setup" aria-label="Voice setup" data-phase={phase}>
    <div className="voco-setup__intro"><h2>{choosing ? "Choose your microphone." : handoff ? "Your voice, ready." : toWords ? "VOCO heard you."
      : wordsDone && passed ? "One more step." : "Say something. See it here."}</h2></div>
    {microphoneRow ? <div className="voco-setup__devices">
      <div><span className="voco-setup__device-label">Microphone</span><strong>{microphone}</strong></div>
      {microphoneControls ? <button className="voco-button voco-button--ghost" disabled={recording || busy}
        aria-expanded={changingMicrophone} aria-controls="voco-setup-microphone"
        onClick={() => setChangingMicrophone(value => !value)}>{changingMicrophone ? "Back to test" : "Change microphone"}</button> : null}
    </div> : null}
    {choosing ? <div id="voco-setup-microphone" className="voco-setup__microphone">{microphoneControls?.(() => setChangingMicrophone(false))}</div> : <>
    <div className="voco-setup__status" role={problem || desktopSetupError ? "alert" : "status"}>
      <StatusMark state={state} /><span>{statusText}</span>
    </div>
    {/* When the panel or GNOME's permissions are the fix, their own step says
        so and offers it; the details and the general guide would only repeat it. */}
    {desktopSetupError && desktopSetupArea === "portal" ? <PortalSetup hotkey={hotkey} disabled={busy || blocked} typingOnly onChanged={() => onCheckDesktopSetup?.()} />
      : desktopSetupError && desktopSetupArea === "panel" ? <PanelSetup disabled={busy || blocked} /> : desktopSetupError ? <>
      <details className="voco-setup__details"><summary>Details</summary><p>{desktopSetupError}</p></details>
      {onOpenDesktopSetupGuide ? <button className="voco-button voco-button--ghost" onClick={onOpenDesktopSetupGuide}>Open setup instructions</button> : null}
    </> : null}
    {testing ? <div className="voco-setup__transcript" role="region" aria-label="Test transcript" tabIndex={0}>
      {transcript && transcript !== "(no speech detected)" ? transcript : <span>Try saying “{suggestion}”</span>}
    </div> : null}
    {handoff ? <div className="voco-setup__handoff">
      {/* While the focused app also acts on the shortcut, as before a fresh install's panel loads at the next login, the fix comes first. */}
      {/* The snap's GNOME permissions come first, with what the orange icon
          means; its setup never offers the panel. */}
      {gnomeSetup ? <PortalSetup hotkey={hotkey} disabled={busy || blocked} addShortcut
          onStatus={setGnome} onShortcutRefused={setShortcutRefused} />
        : shortcutNote ? <PanelSetup disabled={busy || blocked} note={shortcutNote} /> : null}
      {/* Not while GNOME holds no shortcut for VOCO: the keys would do nothing. */}
      {/* While the shortcut reaches nothing, Done comes before what it waits
          for: signing out first would leave setup unfinished. */}
      {awaitingShortcut ? null : shortcutHeld
        ? <p>Your desktop or another program may already use {hotkey}, so it does nothing in VOCO now. Choose Done, then open VOCO again and choose another shortcut in Settings, under Shortcut.</p>
        : shortcutNote && shortcutWaitsFor && shortcutArea !== "portal"
        ? shortcutWaitsFor === "login"
          ? <p>Choose Done first. After you sign back in, click where you want the text and press <kbd className="voco-glass voco-shortcut">{hotkey}</kbd>. Press again to finish.{superKeyHint(hotkey) ? ` ${superKeyHint(hotkey)}` : null}</p>
          // Which keys will reach VOCO is the desktop's to say, so none is named.
          : <p>Choose Done first. Once a shortcut reaches VOCO, click where you want the text and press it. Press again to finish.</p>
        : <p>{shortcutNote && shortcutArea !== "portal" ? "Then choose" : "Choose"} Done, click where you want the text and press {keys ? <kbd className="voco-glass voco-shortcut">{keys}</kbd> : BOUND_KEY}. Press again to finish.{keys && superKeyHint(keys) ? ` ${superKeyHint(keys)}` : null}</p>}
      {/* Never "starts by itself" where the session runs no startup apps. */}
      <p>{startByHand ? <>VOCO is running now. <StartByHand compositor={startByHand} /></>
        : startsAtLogin ? "VOCO is running now, and starts by itself each time you sign in. You can turn that off in Settings."
        : "VOCO keeps running until you quit it or sign out. After you sign in again, open it from your app launcher."}</p>
      {shortcutNote || storeSetup ? null : <PanelSetup disabled={busy || blocked} />}
      {!wordsChecked ? <p className="voco-setup__later">You can always come back and personalise VOCO in Settings, under My words.</p> : null}
    </div> : testing ? <p className="voco-setup__privacy">{!passed && !recording && !busy ? "Start test turns on your microphone. " : ""}Speech stays on this computer; this test only displays words here.</p> : null}
    {handoff && finishError ? <p className="voco-inline-note voco-inline-note--error" role="alert">{finishError}</p> : null}
    <div className="voco-setup__actions">
      {/* GNOME's permission step carries its own button; checking again
          without it would only repeat the step. */}
      {passed && !recording && desktopSetupError && desktopSetupArea === "portal" && !handoff && !toWords ? null
      : passed && !recording ? <>
        <button ref={primaryRef} className="voco-button voco-button--primary" disabled={busy || blocked || awaitingShortcut}
          onClick={handoff ? () => void onFinish() : toWords ? onContinue : onCheckDesktopSetup}>
          {saving ? "Saving…" : checkingDesktopSetup ? "Checking setup…" : handoff ? "Done" : toWords ? "Continue" : "Check desktop setup"}</button>
        {!wordsDone ? <button className="voco-button voco-button--ghost" disabled={busy || blocked} onClick={onStart}>Test again</button> : null}
        {awaitingShortcut && shortcutRefused ? <button className="voco-button voco-button--ghost" disabled={busy || blocked}
          onClick={() => void onFinish()}>Finish without a shortcut</button> : null}
      </> : <div className="voco-voice-control" data-recording={recording}>
        <button ref={primaryRef} className="voco-button voco-button--primary voco-voice-pill" disabled={recording ? busy : busy || blocked}
          onClick={recording ? onStop : problem && onRetrySetup ? onRetrySetup : onStart}><SettingsIcon name="microphone" /><span>{status === "processing" ? "Finishing…" : busy ? "Preparing…" : recording ? "Finish test" : problem && onRetrySetup ? "Retry microphone setup" : attempted || problem ? "Test again" : "Start test"}</span></button>
        <span className="voco-voice-pill__reveal"><RecordingVoiceSignal active={recording} /></span>
      </div>}
    </div>
    </>}
  </section>;
}
