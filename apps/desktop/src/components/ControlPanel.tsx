import { DeviceSelect } from "./DeviceSelect";
import { StatusMark } from "./StatusMark";
import { UpdateInstall } from "./UpdateInstall";
import { Tooltip } from "./Tooltip";
import { Fragment, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { KeyboardEvent, PointerEvent } from "react";
import { getCurrentWindow } from "@tauri-apps/api/window";
import type {
  AppConfig,
  AudioDeviceOption,
  ConfigPatch,
  DictationStatus,
  DesktopInputStatus,
  EnglishSpelling,
  HeardVersion,
  MicrophonePermission,
  RuntimeDiagnostics,
  UpdateCheckState,
} from "@/types";
import { isDictationActive } from "@/lib/activityMode";
import { calculateVisualAudioLevelFromSamples } from "@/lib/audioLevel";
import { openMicrophoneStream, stopMicrophoneStream } from "@/lib/audioInput";
import { createAnimationFrameLease } from "@/lib/animationFrameLease";
import { microphoneAccessFailure } from "@/lib/microphoneRefresh";
import { BIND_BY_HAND, BOUND_KEY, DEFAULT_HOTKEY, DIAGNOSTICS_TIMEOUT_MS, microphoneLabel, shortcutPresentation, withTimeout } from "@/lib/shortcutPresentation";
import { getDesktopInputStatus, openProblemReport, traceHotkeyEvent, type LoginStartByHand } from "@/lib/tauri";
import { StartByHand } from "@/components/StartByHand";
import { Onboarding } from "@/components/Onboarding";
import { PanelSetup } from "@/components/PanelSetup";
import { PortalSetup } from "@/components/PortalSetup";
import { useStore } from "@/store/useStore";
import { NativeMicrophoneSettings } from "@/components/NativeMicrophoneSettings";
import type { NativeMicrophoneControls } from "@/hooks/useNativeCaptureSettings";
import { SettingsIcon } from "@/components/SettingsIcon";
import { useGlassPointer } from "@/hooks/useGlassPointer";
import { isWaylandSession } from "@/lib/windowRemap";
import { englishSpelling, type EnglishVariety } from "@/lib/englishSpelling";
import { withChange } from "@/lib/myWords";
import { EnglishSpellingChoice, EnglishSpellingNotice, EnglishSpellingStep } from "@/components/EnglishSpellingChoice";
import { MyWords } from "@/components/MyWords";
import { SetupWords } from "@/components/SetupWords";
import type { StartWordCheck } from "@/hooks/useWordCheck";
import vocoBrandImage from "../../../../assets/voco-symbol-ui.png";

interface ControlPanelProps {
  nativeMicrophone?: NativeMicrophoneControls;
  onStartTest?: () => void;
  onStopTest?: () => void;
  onFinishTest?: () => Promise<boolean>;
  /** Say it in setup and My words: resolves to why it couldn't start, or null. */
  onStartWordsCheck?: StartWordCheck;
  onStopWordsCheck?: () => void;
  /** The account's full name, setup's first My words entry. */
  accountName?: string | null;
  testPreparing?: boolean;
  surface: "onboarding" | "settings" | "popover";
  config: AppConfig;
  errorMessage: string | null;
  /** The person left, or gave up, what a failed save was about. */
  onClearSaveError?: () => void;
  statusLabel: string;
  updateState: UpdateCheckState;
  /** The snap: the Snap Store updates VOCO, so Settings has no update controls. */
  updatesByStore?: boolean;
  /** The packages and the snap can start at login; a source build can't, so
   * Settings has no switch and setup doesn't say it does. */
  loginStartAvailable?: boolean;
  /** Sway or Hyprland, where VOCO's login entry starts nothing. */
  loginStartByHand?: LoginStartByHand | null;
  runtimeDiagnostics: RuntimeDiagnostics | null;
  dictationStatus: DictationStatus;
  captureNotice?: string | null;
  lateNotices?: string[];
  onPrepareDictation?: () => void;
  onDraftStateChange?: (dirty: boolean) => void;
  onShortcutCaptureChange?: (active: boolean) => void;
  closeRequestId?: number;
  /** Goes up when the microphone test must close its microphone. */
  soundCheckStops?: number;
  /** Says when the microphone test starts and stops holding its microphone. */
  onSoundCheckChange?: (open: boolean) => void;
  requestedSection: PanelSection;
  requestedSectionRequestId: number;
  selectedDeviceId: string | null;
  availableDevices: AudioDeviceOption[];
  microphonePermission: MicrophonePermission;
  onSurfaceChange: (surface: "hidden" | "onboarding" | "settings" | "popover") => void;
  onConfigChange: (patch: ConfigPatch) => Promise<void>;
  onRefreshDevices: () => Promise<void>;
  onRequestMicrophoneAccess: () => Promise<boolean>;
  onCheckForUpdates: () => Promise<void>;
  onOpenReleasePage: (url: string) => Promise<void>;
  onRefreshRuntimeDiagnostics: () => Promise<void>;
  onOpenSettings: (section?: PanelSection) => Promise<void>;
  /** Words wait in Review: every page VOCO can open on then offers it. */
  reviewWaiting?: boolean;
  onOpenReview?: () => void;
}

const DESKTOP_SETUP_GUIDE = "https://github.com/sergiopesch/voco/blob/master/docs/platform/README.md#wayland-paste-keys";
// The snap's own section: the packages' guide is about /dev/uinput, which the snap doesn't use.
const SNAP_SETUP_GUIDE = "https://github.com/sergiopesch/voco/blob/master/docs/install.md#snap-store";
const noWordsCheck = async () => "Say it isn't available here.";
const noop = () => {};
// Setup's steps, for its progress: spelling, the voice test, your words, ready.
const SETUP_STEPS = 4;

export type PanelSection = "General" | "Audio" | "Words" | "Hotkeys" | "Updates" | "Advanced";

export function shouldOpenMicrophonePreview(
  surface: ControlPanelProps["surface"],
  activeSection: PanelSection,
  dictationBusy = false,
): boolean {
  return !dictationBusy && surface === "settings" && activeSection === "Audio";
}

const PANEL_SECTION_LABELS: Record<PanelSection, string> = {
  General: "Settings",
  Audio: "Microphone",
  Words: "My words",
  Hotkeys: "Shortcut",
  Updates: "Updates",
  Advanced: "Help",
};

type ShortcutKeyEvent = Pick<KeyboardEvent, "key" | "code" | "altKey" | "ctrlKey" | "shiftKey" | "metaKey" | "getModifierState">;

// The single characters Rust's shortcut parser accepts as they are.
const PARSER_CHARACTERS = /^[A-Za-z0-9`\\[\],=\-.';/]$/;
// A US Shift symbol and the key that types it, which the parser names by code.
const US_SHIFTED_CODES: Record<string, string> = {
  "_": "Minus", "+": "Equal", "{": "BracketLeft", "}": "BracketRight", "|": "Backslash", ":": "Semicolon",
  "\"": "Quote", "<": "Comma", ">": "Period", "?": "Slash", "~": "Backquote",
};

/** A shifted symbol or a non-Latin letter names its physical key, which the
 * desktop resolves through the layout. Any other key stays as typed, for Rust to
 * accept or reject: another layout's symbol position could bind a different key. */
function shortcutKey(event: ShortcutKeyEvent): string {
  const { key, code } = event;
  // A number pad key types what a main key does, or with Num Lock off has its
  // name, but the desktop tells the two apart: 7 there is Numpad7.
  if (code.startsWith("Numpad")) return code;
  if (key === " ") return "Space";
  if (key.length !== 1) return key;
  if (PARSER_CHARACTERS.test(key)) return key.toUpperCase();
  // A layout with é or Turkish ı has its own Latin letters, so the code's can be
  // on another key: BÉPO types é on KeyW and w elsewhere. Rust refuses these
  // letters and says so. A digit is on the key of its code, as 2 is on the
  // French é, except in Hungarian, which types ö on Digit0 and 0 elsewhere.
  if (/^\p{Script=Latin}$/u.test(key) && (!code.startsWith("Digit") || /ö/i.test(key))) return key;
  // AltGr chose the character; the physical key alone is a different chord.
  // Call it on the event: React's getModifierState reads the event through `this`.
  if (!event.getModifierState("AltGraph")) {
    if (/^(?:Key[A-Z]|Digit[0-9])$/.test(code)) return code.slice(-1);
    // US layouts type these only with Shift. Unshifted, another layout typed it,
    // and the key's name can bind a different key there: Croatian types "+" on
    // Equal, but X11 looks Equal up by "=", which Croatian puts on 0.
    if (event.shiftKey && US_SHIFTED_CODES[key] === code) return code;
  }
  return key.toUpperCase();
}

/** The Super key itself, which engines name Meta, OS or Super. WebKitGTK
 * reports it only as this key of its own, never as a modifier of the keys
 * pressed with it: with Super held, `metaKey` and `getModifierState` stay
 * false. So a recording counts Super as held from this key's press to its
 * release. */
export function isSuperKey(event: Pick<ShortcutKeyEvent, "key" | "code">): boolean {
  return ["Meta", "OS", "Super"].includes(event.key) || /^(?:OS|Meta)(?:Left|Right)$/.test(event.code);
}

/** The chord a key press makes. `superHeld` is the recorder's own count of
 * the Super key, for engines that don't report it with the event. */
export function shortcutFromKeyboardEvent(event: ShortcutKeyEvent, superHeld = false): string | null {
  if (isSuperKey(event) || ["Alt", "Control", "Shift", "Hyper"].includes(event.key)) return null;
  const withSuper = event.metaKey || superHeld;
  const modifiers = [event.ctrlKey && "Ctrl", event.altKey && "Alt", event.shiftKey && "Shift", withSuper && "Super"].filter(Boolean);
  return event.ctrlKey || event.altKey || withSuper ? [...modifiers, shortcutKey(event)].join("+") : null;
}

/** Why a settings save failed. A Tauri command rejects with its error text. */
export function saveErrorMessage(error: unknown): string {
  if (error instanceof Error) return error.message;
  return typeof error === "string" && error ? error : "VOCO could not save those settings.";
}

export function ControlPanel({
  nativeMicrophone,
  onStartTest,
  onStopTest,
  onFinishTest,
  onStartWordsCheck = noWordsCheck,
  onStopWordsCheck = noop,
  accountName = null,
  testPreparing = false,
  surface,
  config,
  errorMessage,
  onClearSaveError,
  statusLabel,
  updateState,
  updatesByStore = false,
  loginStartAvailable = false,
  loginStartByHand = null,
  runtimeDiagnostics,
  dictationStatus,
  captureNotice,
  lateNotices,
  onPrepareDictation,
  onDraftStateChange,
  onShortcutCaptureChange,
  closeRequestId = 0,
  soundCheckStops = 0,
  onSoundCheckChange,
  requestedSection,
  requestedSectionRequestId,
  selectedDeviceId,
  availableDevices,
  microphonePermission,
  onSurfaceChange,
  onConfigChange,
  onRefreshDevices,
  onRequestMicrophoneAccess,
  onCheckForUpdates,
  onOpenReleasePage,
  onRefreshRuntimeDiagnostics,
  onOpenSettings,
  reviewWaiting = false,
  onOpenReview = noop,
}: ControlPanelProps) {
  async function handleHeaderPointerDown(event: PointerEvent<HTMLElement>) {
    if (event.button !== 0) {
      return;
    }

    const target = event.target as HTMLElement | null;
    if (target?.closest("button, input, select, textarea, a, label")) {
      return;
    }

    try {
      await getCurrentWindow().startDragging();
    } catch (error) {
      console.warn("Failed to start window drag:", error);
    }
  }

  const glassPointer = useGlassPointer();
  const isPopover = surface === "popover";
  const isOnboarding = surface === "onboarding";
  const [activeSection, setActiveSection] = useState<PanelSection>(() =>
    surface === "settings" ? requestedSection : "General",
  );
  const [savingCount, setSavingCount] = useState(0);
  const [finishingTest, setFinishingTest] = useState(false);
  const [finishError, setFinishError] = useState<string | null>(null);
  const [saveFeedback, setSaveFeedback] = useState<string | null>(null);
  const [saveOutcome, setSaveOutcome] = useState<"idle" | "success" | "attention">("idle");
  // A page the browser couldn't be opened for is said where a failed save is,
  // before anything else there: an unsaved shortcut would hide it.
  const [notOpened, setNotOpened] = useState<{ message: string } | null>(null);
  const feedbackRef = useRef<HTMLParagraphElement>(null);
  // Help is longer than its window, so that line may be out of sight. Each
  // failure is a new object, so another click brings it back into sight.
  useLayoutEffect(() => {
    if (notOpened) feedbackRef.current?.scrollIntoView({ block: "nearest" });
  }, [notOpened]);
  const [confirmHide, setConfirmHide] = useState(false);
  const [microphoneChecked, setMicrophoneChecked] = useState(false);
  const [editingShortcut, setEditingShortcut] = useState(false);
  /** A key was pressed that needs a modifier to be a shortcut. */
  const [needsModifier, setNeedsModifier] = useState(false);
  const [recordingShortcut, setRecordingShortcut] = useState(false);
  // Super is down, by the recorder's own count of its key (isSuperKey).
  const superHeld = useRef(false);
  const shortcutEditButtonRef = useRef<HTMLButtonElement>(null);
  const wasEditingShortcut = useRef(false);
  const headingContainerRef = useRef<HTMLElement>(null);
  const saving = savingCount > 0;
  const mainSettings = ["General", "Audio"].includes(activeSection);
  const [microphoneSaveError, setMicrophoneSaveError] = useState<string | null>(null);
  const previousCloseRequestRef = useRef(closeRequestId);
  const microphoneSaveRequestRef = useRef(0);
  const [hotkeyDraft, setHotkeyDraft] = useState(config.hotkey);
  // In the snap on GNOME Wayland GNOME's keyboard shortcuts hold the chord,
  // and a saved change moves it there (AGENTS.md, Shortcut).
  const [gnomeHoldsShortcut, setGnomeHoldsShortcut] = useState(false);
  // A refused change can leave GNOME holding the earlier keys or none, so
  // the status above is asked again after every attempt.
  const [shortcutAsked, setShortcutAsked] = useState(0);
  const [hotkeyError, setHotkeyError] = useState<string | null>(null);
  const nativePreviewDisabled = Boolean(nativeMicrophone && nativeMicrophone.mode !== "webkit");
  const waylandDesktop = isWaylandSession(runtimeDiagnostics?.sessionType ?? null);
  const [inputReadiness, setInputReadiness] = useState<DesktopInputStatus | null>(null);
  const [checkingInput, setCheckingInput] = useState(false);
  const inputCheckRequest = useRef(0);
  const checkedVoiceTest = useRef(false);
  const previousMicrophone = useRef(nativeMicrophone?.selected?.selectionToken ?? selectedDeviceId);
  // Where the desktop shows no notifications, the popover's notice can give the
  // error's reason too, as for a start that the lock ended.
  const noticeSaysError = isPopover && Boolean(errorMessage && captureNotice?.includes(errorMessage));
  const desktopInput = isOnboarding ? inputReadiness ?? runtimeDiagnostics?.desktopInput : runtimeDiagnostics?.desktopInput;
  const desktopSetupError = desktopInput?.available === false ? desktopInput.detail : null;
  const setupGuide = updatesByStore ? SNAP_SETUP_GUIDE : DESKTOP_SETUP_GUIDE;
  // The once-a-second diagnostics follow a panel change, such as Enable live
  // panel or the companion attaching, without another setup check.
  const shortcutInput = runtimeDiagnostics?.desktopInput ?? desktopInput;
  const shortcutNote = shortcutInput?.available && shortcutInput.setupArea ? shortcutInput.detail : null;
  const testPassed = useStore(state => state.onboardingTestPassed);
  const testPurpose = useStore(state => state.dictationPurpose);
  const spellingConfirmed = useStore(state => state.onboardingSpellingConfirmed);
  const wordsConfirmed = useStore(state => state.onboardingWordsConfirmed);
  const wordsChecked = useStore(state => state.onboardingWordsChecked);
  // The words step opens from the passed voice test; leaving it confirms it. Put
  // away in it, setup comes back to it, unless a microphone that failed meanwhile,
  // as at a start from the shortcut, brings back the test.
  const wordsStep = useStore(state => state.onboardingWordsStep);
  const recordingError = useStore(state => state.error);
  const [wordsStepOpen, setWordsStepOpen] = useState(() => wordsStep !== null && testPassed
    && !(nativeMicrophone?.error ?? (testPurpose === "words" ? null : recordingError)));
  const setupStep = !spellingConfirmed ? 1 : wordsConfirmed ? 4 : wordsStepOpen ? 3 : 2;
  // The choice shows at once; a failed save puts the saved one back.
  const [spelling, setSpelling] = useState(() => englishSpelling(config));
  const [spellingSaveError, setSpellingSaveError] = useState<string | null>(null);
  const spellingSaveRequest = useRef(0);
  // The switch moves at once; a failed save puts the saved setting back.
  const [loginStartChoice, setLoginStartChoice] = useState<boolean | null>(null);
  const [loginStartError, setLoginStartError] = useState<string | null>(null);
  const loginStartRequest = useRef(0);
  const startsAtLogin = loginStartChoice ?? config.startAtLogin;
  const askedSpelling = useRef(false);
  // The popover's note for earlier setups stays until they choose, then says
  // what they chose until the popover closes.
  const [spellingAnswer, setSpellingAnswer] = useState<EnglishVariety | null>(null);
  const hideToTrayRef = useRef<HTMLButtonElement>(null);
  useEffect(() => { if (!isPopover) setSpellingAnswer(null); }, [isPopover]);
  const spellingNotice = isPopover && config.onboardingCompleted && (config.englishSpelling === null || spellingAnswer !== null);
  const hotkeyDirty = hotkeyDraft !== config.hotkey;
  const dictationBusy = isDictationActive(dictationStatus);
  const soundCheckOpen = shouldOpenMicrophonePreview(surface, activeSection, dictationBusy) && !nativePreviewDisabled;
  // The live level goes straight to the meter; a state update per animation
  // frame would re-render the whole panel.
  const meterFillRef = useRef<HTMLDivElement>(null);
  const setPreviewLevel = useCallback((level: number) => {
    if (meterFillRef.current) meterFillRef.current.style.transform = `scaleX(${level})`;
  }, []);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [microphoneRetryRevision, setMicrophoneRetryRevision] = useState(0);
  const previewRetryRequest = useRef(0);
  useEffect(() => {
    previewRetryRequest.current += 1;
    return () => { previewRetryRequest.current += 1; };
  }, [selectedDeviceId, surface, activeSection]);
  const retryMicrophone = async () => {
    const request = ++previewRetryRequest.current;
    if (await onRequestMicrophoneAccess() === true && request === previewRetryRequest.current) {
      setMicrophoneRetryRevision((revision) => revision + 1);
    }
  };
  const selectedDeviceLabel = microphoneLabel(nativeMicrophone?.mode, nativeMicrophone?.selected, selectedDeviceId, availableDevices);
  const deviceOptions = useMemo(() => [
    { value: "", label: "System default" },
    ...availableDevices.map((device) => ({ value: device.deviceId, label: device.label })),
  ], [availableDevices]);
  const shortcut = shortcutPresentation(config.hotkey, runtimeDiagnostics?.shortcut, desktopInput);
  // The popover heading stays short; the tray menu's status line carries the full label.
  const statusHeading = desktopSetupError ? "Setup needed" : statusLabel.startsWith("Ready") ? "Ready" : statusLabel;
  const updateInstallCopy = config.installChannel === "source"
    ? "You build VOCO from source. To update, check out the newer release tag and rebuild."
    : "Install update downloads the newer release from GitHub, checks its signature and installs it after your password. You can also run the release's installer from its release page.";
  const updateStatusCopy = useMemo(() => {
    switch (updateState.status) {
      case "checking":
        return "Checking GitHub Releases for a newer VOCO build.";
      case "available":
        return `VOCO ${updateState.latestRelease?.version ?? ""} is available on the ${config.updateChannel} channel.`;
      case "up-to-date":
        return "This installation is current for the selected update channel.";
      case "error":
        return updateState.error ?? "VOCO could not complete the update check.";
      default:
        return "Not checked yet.";
    }
  }, [config.updateChannel, updateState.error, updateState.latestRelease?.version, updateState.status]);
  const upgradePrompt = useMemo(() => {
    if (updateState.status !== "available" || !updateState.latestRelease) {
      return null;
    }

    return config.installChannel === "source"
      ? `Check out voco.${updateState.latestRelease.version} and rebuild.`
      : `Install update installs ${updateState.latestRelease.version} for you. You can also run its installer from the release page, which upgrades VOCO in place and keeps your settings.`;
  }, [config.installChannel, updateState.latestRelease, updateState.status]);
  const lastCheckedLabel = useMemo(() => {
    if (!updateState.lastCheckedAt) {
      return "Not checked yet";
    }
    return new Date(updateState.lastCheckedAt).toLocaleString();
  }, [updateState.lastCheckedAt]);
  const runtimeSessionLabel = useMemo(() => {
    switch (runtimeDiagnostics?.sessionType) {
      case "wayland":
        return "Wayland";
      case "x11-or-other":
        return "X11 or other";
      default:
        return "Unavailable";
    }
  }, [runtimeDiagnostics?.sessionType]);
  const typeSimulationLabel = useMemo(() => {
    if (!runtimeDiagnostics) {
      return "Runtime checks unavailable.";
    }
    const keys = runtimeDiagnostics.typeSimulation;
    if (keys.available) {
      return "Ready";
    }
    // Wayland's virtual keyboard is not a command, so it reports a reason instead.
    return keys.missingCommands.length > 0 ? `Missing: ${keys.missingCommands.join(", ")}` : keys.detail;
  }, [runtimeDiagnostics]);
  const clipboardLabel = useMemo(() => {
    if (!runtimeDiagnostics || !desktopInput) {
      return "Runtime checks unavailable.";
    }
    if (desktopSetupError) return "Setup needed";
    return "Ready";
  }, [runtimeDiagnostics, desktopInput, desktopSetupError]);
  const ibusShortcutLabel = useMemo(() => {
    if (!runtimeDiagnostics) {
      return "Runtime checks unavailable.";
    }
    switch (runtimeDiagnostics.ibusShortcut.setupState) {
      case "ready":
        return "Ready";
      case "not-enabled":
        return "Input source not enabled";
      case "not-installed":
        return "Input source not installed";
      case "incompatible":
        return "Package refresh required";
      case "runtime-unavailable":
        return "Desktop session unavailable";
      default:
        return runtimeDiagnostics.ibusShortcut.available
          ? "Ready"
          : "Unavailable";
    }
  }, [runtimeDiagnostics]);
  useEffect(() => {
    if (confirmHide) headingContainerRef.current?.querySelector<HTMLElement>('[aria-label="Unsaved changes"]')?.focus();
  }, [confirmHide]);

  useEffect(() => {
    onDraftStateChange?.(hotkeyDirty);
    return () => onDraftStateChange?.(false);
  }, [hotkeyDirty, onDraftStateChange]);

  useEffect(() => {
    if (previousCloseRequestRef.current !== closeRequestId && hotkeyDirty) setConfirmHide(true);
    previousCloseRequestRef.current = closeRequestId;
  }, [closeRequestId, hotkeyDirty]);

  useEffect(() => () => onShortcutCaptureChange?.(false), [onShortcutCaptureChange]);

  // Before the next page is painted, so it never shows with the last one's error.
  useLayoutEffect(() => {
    setSaveFeedback(null);
    setNotOpened(null);
    setMicrophoneSaveError(null);
    setSpellingSaveError(null);
    setLoginStartError(null);
    setFinishError(null);
    onClearSaveError?.();
  }, [activeSection, surface, onClearSaveError]);

  // Every page starts at its top, with its heading focused for a screen reader.
  // The focus itself must not scroll: on X11 a page renders while its window is
  // still the small hidden one, and grew with Hide to tray scrolled off it.
  useEffect(() => {
    const panel = headingContainerRef.current;
    const page = panel?.querySelector(".voco-preferences__content");
    if (page) page.scrollTop = 0;
    panel?.querySelector<HTMLElement>("h2")?.focus({ preventScroll: true });
  }, [surface, activeSection]);

  useEffect(() => { setMicrophoneChecked(false); }, [selectedDeviceId]);

  // The same page, with Test microphone in the test's place.
  useEffect(() => { setActiveSection((section) => section === "Audio" ? "General" : section); }, [soundCheckStops]);

  useEffect(() => {
    onSoundCheckChange?.(soundCheckOpen);
    return () => onSoundCheckChange?.(false);
  }, [soundCheckOpen, onSoundCheckChange]);

  useEffect(() => {
    if (surface === "settings") {
      setActiveSection(requestedSection);
    }
  }, [requestedSection, requestedSectionRequestId, surface]);

  useEffect(() => {
    if (surface === "onboarding") {
      void onRefreshDevices();
    }
  }, [onRefreshDevices, surface]);

  useEffect(() => {
    if (editingShortcut) headingContainerRef.current?.querySelector<HTMLInputElement>('input[aria-describedby="voco-hotkey-feedback"]')?.focus();
    else if (wasEditingShortcut.current) shortcutEditButtonRef.current?.focus();
    wasEditingShortcut.current = editingShortcut;
  }, [editingShortcut]);

  // Leaving the page takes the field away, so it can't still be recording when
  // the person comes back: it would ask for keys without the keyboard.
  const shortcutPageOpen = surface === "settings" && activeSection === "Hotkeys";
  useEffect(() => {
    if (shortcutPageOpen) return;
    superHeld.current = false;
    setNeedsModifier(false);
    setRecordingShortcut(false);
    onShortcutCaptureChange?.(false);
  }, [shortcutPageOpen, onShortcutCaptureChange]);

  // The desktop's own binding leaves no Change shortcut button, except on X11.
  // Where that had the keyboard, the heading takes it, never from where the
  // person has gone.
  const desktopShortcutOnly = shortcut.keys === null && !editingShortcut;
  useEffect(() => {
    if (shortcutPageOpen && desktopShortcutOnly && document.activeElement === document.body) headingContainerRef.current?.querySelector<HTMLElement>("h2")?.focus();
  }, [shortcutPageOpen, desktopShortcutOnly]);

  useEffect(() => {
    setHotkeyDraft(config.hotkey);
    setHotkeyError(null);
  }, [config.hotkey]);

  // Wait for queued saves, so a quick second choice never flickers back.
  useEffect(() => { if (!saving) setSpelling(englishSpelling({ englishSpelling: config.englishSpelling })); }, [config.englishSpelling, saving]);

  useEffect(() => {
    if (isOnboarding && !spellingConfirmed) askedSpelling.current = true;
  }, [isOnboarding, spellingConfirmed]);

  useEffect(() => {
    if (!soundCheckOpen) {
      setPreviewLevel(0);
      setPreviewError(null);
      return;
    }
    setMicrophoneChecked(false);

    let cancelled = false;
    let stream: MediaStream | null = null;
    let audioContext: AudioContext | null = null;
    let analyser: AnalyserNode | null = null;
    let source: MediaStreamAudioSourceNode | null = null;
    let data: Float32Array | null = null;
    const animationFrame = createAnimationFrameLease(
      (callback) => window.requestAnimationFrame(callback),
      (frameId) => window.cancelAnimationFrame(frameId),
    );

    const releasePreview = () => {
      animationFrame.stop();
      const ownedSource = source;
      const ownedAnalyser = analyser;
      const ownedContext = audioContext;
      const ownedStream = stream;
      source = null;
      analyser = null;
      audioContext = null;
      stream = null;
      data = null;
      ownedSource?.disconnect();
      ownedAnalyser?.disconnect();
      void ownedContext?.close().catch(() => {});
      stopMicrophoneStream(ownedStream);
    };

    const tick = () => {
      if (cancelled || !animationFrame.isActive() || !analyser || !data) {
        return;
      }
      analyser.getFloatTimeDomainData(data as unknown as Float32Array<ArrayBuffer>);
      const level = calculateVisualAudioLevelFromSamples(data);
      setPreviewLevel(level);
      if (level > 0.02) setMicrophoneChecked(true);
      animationFrame.schedule(tick);
    };

    void openMicrophoneStream(selectedDeviceId)
      .then(async (nextStream) => {
        if (cancelled) {
          stopMicrophoneStream(nextStream);
          return;
        }
        stream = nextStream;
        const nextContext = new AudioContext();
        audioContext = nextContext;
        if (nextContext.state !== "running") {
          await nextContext.resume();
        }
        if (cancelled || audioContext !== nextContext) {
          return;
        }
        if (nextContext.state !== "running") {
          throw new Error("Microphone preview audio context did not start.");
        }
        setPreviewError(null);
        analyser = nextContext.createAnalyser();
        analyser.fftSize = 512;
        data = new Float32Array(
          new ArrayBuffer(analyser.fftSize * Float32Array.BYTES_PER_ELEMENT),
        );
        source = audioContext.createMediaStreamSource(nextStream);
        source.connect(analyser);
        tick();
      })
      .catch((error) => {
        releasePreview();
        if (cancelled) {
          return;
        }
        setPreviewError(microphoneAccessFailure(error).message);
        setMicrophoneChecked(false);
        setPreviewLevel(0);
      });

    return () => {
      cancelled = true;
      releasePreview();
    };
  }, [soundCheckOpen, selectedDeviceId, microphoneRetryRevision, setPreviewLevel]);

  async function savePatch(
    patch: ConfigPatch,
  ): Promise<{ ok: true } | { ok: false; message: string }> {
    setSavingCount((count) => count + 1);
    setSaveFeedback(null);
    setSaveOutcome("idle");
    setNotOpened(null);
    try {
      await onConfigChange(patch);
      setSaveFeedback("Saved on this device.");
      setSaveOutcome("success");
      return { ok: true };
    } catch (error) {
      setSaveFeedback("Changes could not be saved. Review the error and try again.");
      setSaveOutcome("attention");
      setNotOpened(null);
      const message = saveErrorMessage(error);
      // Settings and the popover say above the page that a save failed; setup
      // has only the step's own reason.
      return { ok: false, message: isOnboarding ? `Failed to save settings: ${message}` : message };
    } finally {
      setSavingCount((count) => Math.max(0, count - 1));
    }
  }

  const showNotOpened = (error: unknown) => setNotOpened({ message: saveErrorMessage(error) });
  const openPage = (url: string) => onOpenReleasePage(url).catch(showNotOpened);

  /** Saves what changed between the list shown here and this one. */
  async function saveMyWords(words: string[], heard: HeardVersion[]): Promise<string | null> {
    const shown = { words: config.myWords, heard: config.myWordsHeard };
    const result = await savePatch(saved => {
      const list = withChange(shown, { words, heard }, { words: saved.myWords, heard: saved.myWordsHeard });
      return { myWords: list.words, myWordsHeard: list.heard };
    });
    return result.ok ? null : result.message;
  }

  async function selectMicrophone(deviceId: string | null): Promise<boolean> {
    const requestId = microphoneSaveRequestRef.current + 1;
    microphoneSaveRequestRef.current = requestId;
    setMicrophoneSaveError(null);
    const result = await savePatch({ selectedMic: deviceId });
    if (microphoneSaveRequestRef.current !== requestId) {
      return false;
    }
    if (!result.ok) {
      setMicrophoneSaveError(result.message);
    }
    return result.ok;
  }

  async function chooseSpelling(value: EnglishSpelling): Promise<boolean> {
    const request = ++spellingSaveRequest.current;
    setSpelling(value);
    setSpellingSaveError(null);
    const result = await savePatch({ englishSpelling: value });
    if (request === spellingSaveRequest.current && !result.ok) {
      setSpelling(englishSpelling(useStore.getState().config ?? config));
      setSpellingSaveError(result.message);
    }
    return result.ok;
  }

  async function chooseLoginStart(value: boolean) {
    const request = ++loginStartRequest.current;
    setLoginStartChoice(value);
    setLoginStartError(null);
    const result = await savePatch({ startAtLogin: value });
    if (request !== loginStartRequest.current) return;
    setLoginStartChoice(null);
    if (!result.ok) setLoginStartError(result.message);
  }

  async function confirmSpelling() {
    // After a failed save, saving the shown choice again clears that error, or
    // keeps the person here with its reason.
    const saved = useStore.getState().config?.englishSpelling;
    if ((saved !== spelling || spellingSaveError) && !(await chooseSpelling(spelling))) return;
    useStore.getState().confirmOnboardingSpelling();
  }

  async function answerSpellingNotice(value: EnglishVariety) {
    if (!(await chooseSpelling(value))) return;
    setSpellingAnswer(value);
    // The answered note has no buttons left, so focus moves on.
    hideToTrayRef.current?.focus();
  }

  async function retryMicrophonePreview() {
    try { await retryMicrophone(); }
    catch (error) { setPreviewError(error instanceof Error ? error.message : "Microphone access failed."); }
  }

  function endShortcutCapture() {
    superHeld.current = false;
    setNeedsModifier(false);
    setRecordingShortcut(false);
    onShortcutCaptureChange?.(false);
  }

  /** Change shortcut: the editor opens already recording, in the same render
   * as it appears, so the next keys pressed are the new shortcut. */
  function openShortcutEditor() {
    superHeld.current = false;
    onShortcutCaptureChange?.(true);
    setRecordingShortcut(true);
    setEditingShortcut(true);
  }

  function beginShortcutCapture() {
    superHeld.current = false;
    onShortcutCaptureChange?.(true);
    setRecordingShortcut(true);
    headingContainerRef.current?.querySelector<HTMLInputElement>('input[aria-describedby="voco-hotkey-feedback"]')?.focus();
  }

  function hidePanel() {
    onDraftStateChange?.(false);
    onSurfaceChange("hidden");
  }

  function prepareDictation() {
    if (hotkeyDirty) { setConfirmHide(true); return; }
    onDraftStateChange?.(false);
    if (onPrepareDictation) onPrepareDictation();
    else onSurfaceChange("hidden");
  }

  function captureShortcut(event: KeyboardEvent<HTMLInputElement>) {
    if (!recordingShortcut) return;
    // Tab leaves the field as it always does, so recording never traps focus.
    if (event.key === "Tab") { endShortcutCapture(); return; }
    event.preventDefault();
    if (isSuperKey(event)) { superHeld.current = true; return; }
    if (event.key === "Escape") { endShortcutCapture(); return; }
    const shortcut = shortcutFromKeyboardEvent(event, superHeld.current);
    if (!shortcut) {
      if (!["Alt", "AltGraph", "Control", "Shift", "Hyper"].includes(event.key)) setNeedsModifier(true);
      return;
    }
    endShortcutCapture();
    // The keys just pressed are the choice: no second click to apply them.
    void saveHotkey(shortcut);
  }

  function requestHide() {
    if (isOnboarding && (dictationBusy || testPreparing)) return;
    if (hotkeyDirty) setConfirmHide(true);
    else hidePanel();
  }

  async function saveAndHide() {
    if (hotkeyDirty && !(await saveHotkey())) return;
    hidePanel();
  }

  const checkDesktopSetup = useCallback(async (): Promise<boolean> => {
    const request = ++inputCheckRequest.current;
    setCheckingInput(true);
    try {
      const result = await withTimeout(getDesktopInputStatus(), DIAGNOSTICS_TIMEOUT_MS);
      if (!result || typeof result.available !== "boolean") throw new Error("Missing readiness result");
      if (request !== inputCheckRequest.current) return false;
      setInputReadiness(result);
      return result.available;
    } catch {
      if (request === inputCheckRequest.current) setInputReadiness({ available: false, detail: "Couldn’t check desktop setup. Check again, or open the setup instructions." });
      return false;
    } finally {
      if (request === inputCheckRequest.current) setCheckingInput(false);
    }
  }, []);

  useEffect(() => () => { inputCheckRequest.current += 1; checkedVoiceTest.current = false; }, []);
  // Setup's own check answers once; the runtime poll keeps asking. When the
  // poll turns ready, as when the snap's panel attaches after setup sent the
  // user to install it, setup checks again by itself, so a failure it found
  // still stands until its own check passes.
  const liveInputReady = runtimeDiagnostics?.desktopInput?.available === true;
  const wasLiveInputReady = useRef(liveInputReady);
  useEffect(() => {
    const turnedReady = liveInputReady && !wasLiveInputReady.current;
    wasLiveInputReady.current = liveInputReady;
    if (turnedReady && isOnboarding && !checkingInput && inputReadiness?.available === false) void checkDesktopSetup();
  }, [liveInputReady, isOnboarding, checkingInput, inputReadiness, checkDesktopSetup]);
  useEffect(() => {
    if (!testPassed) {
      checkedVoiceTest.current = false;
      return;
    }
    if (isOnboarding && !dictationBusy && !checkedVoiceTest.current) {
      checkedVoiceTest.current = true;
      void checkDesktopSetup();
    }
  }, [testPassed, isOnboarding, dictationBusy, checkDesktopSetup]);
  useEffect(() => {
    const microphone = nativeMicrophone?.selected?.selectionToken ?? selectedDeviceId;
    if (microphone !== previousMicrophone.current && isOnboarding) useStore.getState().setOnboardingTestPassed(false);
    previousMicrophone.current = microphone;
  }, [nativeMicrophone?.selected?.selectionToken, selectedDeviceId, isOnboarding]);

  async function prepareFirstDictation() {
    if (saving || finishingTest || testPreparing || checkingInput) return;
    if (dictationBusy && (dictationStatus !== "recording" || !onFinishTest)) return;
    setFinishingTest(true);
    setFinishError(null);
    void traceHotkeyEvent("onboarding_handoff_requested").catch(() => {});
    try {
      const passed = onFinishTest ? await onFinishTest() : testPassed;
      if (!passed || !(await checkDesktopSetup())) return;
      const result = await savePatch({ onboardingCompleted: true });
      if (result.ok) {
        useStore.getState().clearTranscript();
        useStore.getState().setDictationPurpose("cursor");
        onDraftStateChange?.(false);
        onSurfaceChange("hidden");
      } else setFinishError(result.message);
    } finally { setFinishingTest(false); }
  }

  /** Saves the editor's shortcut, or `recorded`, which the recorder applies
   * without a second click. In the snap on GNOME Wayland the save moves
   * VOCO's GNOME shortcut first, and GNOME refusing the keys refuses it. */
  async function saveHotkey(recorded?: string): Promise<boolean> {
    const normalizedHotkey = (recorded ?? hotkeyDraft).trim() || DEFAULT_HOTKEY;
    setHotkeyDraft(normalizedHotkey);
    setHotkeyError(null);
    // The native shortcut parser validates supported aliases and reserved shortcuts.
    const result = await savePatch({ hotkey: normalizedHotkey });
    setShortcutAsked((count) => count + 1);
    if (result.ok) {
      setEditingShortcut(false);
      return true;
    }

    setHotkeyError(result.message);
    return false;
  }

  function renderSettingsNavigation(section: PanelSection) {
    return <button key={section} className="voco-preferences__nav-item"
      aria-current={(section === "General" ? mainSettings : activeSection === section) ? "page" : undefined}
      onClick={() => setActiveSection(section)}>
      <SettingsIcon name={section} /><span>{PANEL_SECTION_LABELS[section]}</span>
    </button>;
  }

  function keepEditing() {
    setConfirmHide(false);
    let selector = "input:not(:disabled), textarea:not(:disabled)";
    if (surface === "settings") {
      if (hotkeyDirty) {
        setActiveSection("Hotkeys");
        setEditingShortcut(true);
        selector = 'input[aria-describedby="voco-hotkey-feedback"]';
      }
    }
    requestAnimationFrame(() => {
      const container = headingContainerRef.current;
      const input = container?.querySelector<HTMLInputElement | HTMLTextAreaElement>(selector);
      const target = input && !input.disabled ? input : container?.querySelector<HTMLElement>("h2");
      target?.focus();
    });
  }

  return (
    <main className="voco-panel" data-surface={surface} ref={headingContainerRef}>
      <section className="voco-panel__shell">
        {surface !== "settings" ? <header
          className="voco-panel__hero"
          onPointerDown={(event) => void handleHeaderPointerDown(event)}
        >
          <div className="voco-panel__brand">
            {!isPopover ? <div className="voco-panel__brand-mark" aria-hidden="true">
              <img
                className="voco-panel__brand-mark-image"
                src={vocoBrandImage}
                alt=""
              />
            </div> : null}
            <div>
              {isOnboarding ? <p className="voco-panel__eyebrow">Setup<SetupProgress step={setupStep} /></p> : null}
              <h1 className="voco-panel__title">VOCO</h1>
            </div>
          </div>
          <div className="voco-panel__hero-actions">
            {reviewWaiting ? <Tooltip text="Copy words that didn’t reach your app" align="end"><button
              className="voco-button voco-button--ghost voco-button--compact"
              onClick={onOpenReview}
              disabled={dictationBusy || testPreparing}
            >
              Review
            </button></Tooltip> : null}
            {isPopover ? <Tooltip text="Open settings" align="end"><button className="voco-glass voco-icon-button" aria-label="Settings" onClick={() => void onOpenSettings()}>
              <img src="/icons/settings.svg" className="voco-ui-icon" alt="" />
            </button></Tooltip> : <button
              className="voco-button voco-button--ghost voco-button--compact"
              onClick={requestHide}
              disabled={isOnboarding && (dictationBusy || testPreparing)}
            >
              Hide to tray
            </button>}
          </div>
        </header> : null}

        <div className="voco-panel__error-slot">
        {confirmHide ? <section className="voco-unsaved-notice" role="alert" aria-label="Unsaved changes" tabIndex={-1}>
          <strong>You have an unsaved shortcut.</strong>
          <p>Save it before hiding VOCO, or discard it.</p>
          <div className="voco-settings__actions">
            <button className="voco-button voco-button--primary" disabled={saving} onClick={() => void saveAndHide()}>Save and hide</button>
            <button className="voco-button voco-button--secondary" disabled={saving} onClick={hidePanel}>Discard and hide</button>
            <button className="voco-button voco-button--ghost" onClick={keepEditing}>Keep editing</button>
          </div>
        </section> : null}
          {errorMessage && !isOnboarding && !(testPurpose === "words" && dictationBusy) && !noticeSaysError ? (
            <section className="voco-panel__error" aria-live="polite">
              {errorMessage}
            </section>
          ) : null}
        </div>

        {isPopover ? (
          <section className="voco-popover" data-priority={statusHeading.length > 30 ? "status" : undefined}>
            {spellingNotice ? <EnglishSpellingNotice answer={spellingAnswer} disabled={saving} onChoose={value => void answerSpellingNotice(value)} /> : captureNotice || lateNotices?.length ? null : <div className="voco-lens">
              <img src={vocoBrandImage} alt="" />
            </div>}
            {spellingNotice && spellingSaveError ? <p className="voco-inline-note voco-inline-note--error" role="alert">{spellingSaveError}</p> : null}
            <div className="voco-popover__state">
              <div className="voco-popover__state-main">
                <strong role="status" aria-live="polite"><StatusMark state={desktopSetupError || dictationStatus === "error" ? "attention" : "idle"} />{statusHeading}</strong>
                {shortcut.keys ? <kbd className="voco-glass voco-shortcut">{shortcut.keys}</kbd> : null}
              </div>
              <p>{desktopSetupError ? "Open Help to finish desktop setup." : shortcut.available ? "Click where you want the text, then use your shortcut." : shortcut.unavailable ? "Check shortcut setup in Help." : "Click where you want the text, then start dictation."}</p>
            </div>
            {captureNotice ? <div className="voco-inline-note" role="status">{captureNotice}</div> : null}
            {lateNotices?.map(notice => <div key={notice} className="voco-inline-note" role="status">{notice}</div>)}
            <div className="voco-popover__actions">
              <button {...glassPointer} ref={hideToTrayRef} className="voco-button voco-glass voco-glass--primary" disabled={saving}
                onClick={prepareDictation}>Hide to tray</button>
            </div>
            <div className="voco-popover__footer">
              <Tooltip text="Open microphone settings"><button className="voco-device-picker" aria-label={`Microphone: ${selectedDeviceLabel}`} onClick={() => void onOpenSettings("Audio")}>
                <span>{selectedDeviceLabel}</span><img src="/icons/chevron-right.svg" className="voco-ui-icon" alt="" />
              </button></Tooltip>
              <button className="voco-button voco-button--ghost voco-popover__help" onClick={() => void onOpenSettings("Advanced")}>Help</button>
            </div>
            {microphoneSaveError ? <p className="voco-inline-note voco-inline-note--error" role="alert">{microphoneSaveError}</p> : null}
          </section>
        ) : isOnboarding && !spellingConfirmed ? (
          <EnglishSpellingStep value={spelling} saving={saving} error={spellingSaveError}
            onChange={value => void chooseSpelling(value)} onContinue={() => void confirmSpelling()} />
        ) : isOnboarding && wordsStepOpen && !wordsConfirmed ? (
          <SetupWords accountName={accountName} words={config.myWords} heard={config.myWordsHeard} saving={saving}
            left={wordsStep ?? {}} onPutAway={useStore.getState().setOnboardingWordsStep}
            onSave={saveMyWords} onStartCheck={onStartWordsCheck} onStopCheck={onStopWordsCheck}
            onContinue={checked => useStore.getState().confirmOnboardingWords(checked)} />
        ) : isOnboarding ? (
          <Onboarding
            spelling={spelling}
            focusPrimary={askedSpelling.current || wordsConfirmed}
            wordsDone={wordsConfirmed}
            wordsChecked={wordsChecked && config.myWords.length > 0}
            onContinue={() => setWordsStepOpen(true)}
            microphone={nativeMicrophone?.mode === "native"
              ? nativeMicrophone.selected?.label || nativeMicrophone.sources?.sources.find(source => source.selectionToken === nativeMicrophone.sources?.defaultSelectionToken)?.label || "System default"
              : selectedDeviceLabel}
            status={dictationStatus}
            passed={testPassed}
            failed={Boolean(errorMessage)}
            attempted={testPurpose === "onboarding"}
            setupError={nativeMicrophone?.error ?? errorMessage}
            onRetrySetup={nativeMicrophone?.error ? () => void nativeMicrophone.initialize().catch(() => {}) : undefined}
            desktopSetupError={desktopSetupError}
            desktopSetupArea={desktopInput?.available === false ? desktopInput.setupArea ?? null : null}
            shortcutArea={shortcutNote ? shortcutInput?.setupArea ?? null : null}
            storeSetup={updatesByStore}
            onCheckDesktopSetup={() => void checkDesktopSetup()}
            onOpenDesktopSetupGuide={() => void openPage(setupGuide)}
            checkingDesktopSetup={checkingInput}
            preparing={testPreparing || finishingTest}
            saving={saving}
            blocked={!onStartTest || nativeMicrophone?.mode === "pending"}
            desktopReady={inputReadiness?.available === true}
            startsAtLogin={loginStartAvailable && config.startAtLogin}
            startByHand={loginStartAvailable ? loginStartByHand : null}
            shortcutNote={shortcutNote}
            shortcutWaitsFor={shortcutNote ? shortcutInput?.shortcutWaitsFor ?? null : null}
            shortcutHeld={!waylandDesktop && shortcut.unavailable && shortcut.keys !== null}
            microphoneControls={onSelected => nativePreviewDisabled && nativeMicrophone
              ? <NativeMicrophoneSettings controls={nativeMicrophone} disabled={dictationBusy || testPreparing} onSelected={onSelected} />
              : <div className="voco-preferences__form"><DeviceSelect label="Microphone" value={selectedDeviceId ?? ""} disabled={saving || dictationBusy || testPreparing}
                  onChange={value => void selectMicrophone(value || null).then(ok => { if (ok) onSelected(); })} options={deviceOptions} />
                <button className="voco-button voco-button--ghost" disabled={saving || dictationBusy || testPreparing} onClick={() => void onRefreshDevices()}>Refresh devices</button>
                {microphoneSaveError ? <p role="alert">{microphoneSaveError}</p> : null}</div>}
            hotkey={config.hotkey}
            keys={shortcut.keys}
            onStart={() => onStartTest?.()}
            onStop={() => onStopTest?.()}
            onFinish={prepareFirstDictation}
            finishError={finishError}
          />
        ) : (
          <section className="voco-settings voco-preferences">
            <aside className="voco-preferences__sidebar">
              <div className="voco-preferences__brand" onPointerDown={(event) => void handleHeaderPointerDown(event)}>
                <img src={vocoBrandImage} alt="" /><h1>VOCO</h1>
              </div>
              <nav className="voco-preferences__nav" aria-label="Settings sections">
                {renderSettingsNavigation("General")}
                {renderSettingsNavigation("Words")}
                {renderSettingsNavigation("Hotkeys")}
              </nav>
              <nav className="voco-preferences__nav-bottom" aria-label="App settings">
                {(["Updates", "Advanced"] as const).map(renderSettingsNavigation)}
              </nav>
            </aside>

            <div className="voco-preferences__content">
              <div className="voco-preferences__window-actions" onPointerDown={(event) => void handleHeaderPointerDown(event)} aria-label="Move VOCO window">{reviewWaiting ? <button className="voco-button voco-button--ghost voco-button--compact" disabled={dictationBusy || hotkeyDirty} onClick={onOpenReview}>Review</button> : null}{!config.onboardingCompleted ? <button className="voco-button voco-button--ghost voco-button--compact" disabled={saving || dictationBusy || hotkeyDirty} onClick={() => onSurfaceChange("onboarding")}>Back to setup</button> : null}<button className="voco-button voco-button--ghost voco-button--compact" disabled={testPurpose === "words" && dictationBusy} onClick={requestHide}>Hide to tray</button></div>
              {mainSettings ? <div className="voco-preferences__heading"><h2 tabIndex={-1}>Settings</h2></div> : null}
              {mainSettings ? <>
                  {desktopSetupError ? <div className="voco-inline-note" role="status">Desktop setup needed. <button className="voco-button voco-button--ghost" onClick={() => setActiveSection("Advanced")}>Open Help</button></div>
                    : desktopInput?.setupArea ? <div className="voco-inline-note" role="status">{desktopInput.detail} <button className="voco-button voco-button--ghost" onClick={() => setActiveSection("Advanced")}>Open Help</button></div> : null}
              </> : null}

              {mainSettings ? (
                <section className="voco-preferences__page">
                  <h3 className="voco-preferences__group-title">Microphone</h3>
                  {nativePreviewDisabled && nativeMicrophone ? <NativeMicrophoneSettings controls={nativeMicrophone} disabled={dictationBusy} /> : <>
                  <div className="voco-preferences__group">
                    <div className="voco-preferences__card voco-preferences__card--menu voco-preferences__form">
                      <div className="voco-field voco-preferences__field-row"><span>Input device</span>
                        <DeviceSelect label="Input device" value={selectedDeviceId ?? ""} disabled={saving || dictationBusy}
                          onChange={value => void selectMicrophone(value || null)}
                          options={deviceOptions} />
                      </div>
                      {microphoneSaveError ? <div className="voco-inline-note voco-inline-note--error" role="alert">{microphoneSaveError}</div> : null}
                      <div className="voco-preferences__actions"><button className="voco-button voco-button--ghost" disabled={saving || dictationBusy || testPreparing} onClick={() => void onRefreshDevices()}>Refresh devices</button></div>
                    </div>
                  </div>
                  {activeSection !== "Audio" ? <button className="voco-button voco-button--secondary" disabled={dictationBusy} onClick={() => setActiveSection("Audio")}>Test microphone</button> : <div className="voco-preferences__group"><h3 className="voco-preferences__group-title">Sound check</h3>
                    <div className="voco-preferences__card voco-preferences__form">
                      <p className="voco-preferences__status" role="status">{dictationBusy ? "Microphone check paused during dictation." : previewError || microphonePermission === "denied" ? "Microphone access needs attention." : microphoneChecked ? "Audio detected during this check" : "Waiting for sound"}</p>
                      {!dictationBusy && !previewError && microphonePermission !== "denied" ? <p className="voco-preferences__helper">Speak a few words. This checks microphone sound, not transcription.</p> : null}
                      <div className="voco-meter"><span className="voco-meter__label">Live level</span>
                        <div className="voco-meter__track" aria-hidden="true"><div ref={meterFillRef} className="voco-meter__fill" style={{ transform: "scaleX(0)" }} /></div>
                      </div>
                      {previewError ? <div className="voco-inline-note voco-inline-note--error" role="alert">{previewError}</div> : null}
                      {previewError || microphonePermission === "denied" ? <div className="voco-preferences__actions"><button className="voco-button voco-button--secondary" disabled={dictationBusy} onClick={() => void retryMicrophonePreview()}>Retry microphone access</button></div> : null}
                    </div>
                  </div>}
                  </>}
                  <h3 className="voco-preferences__group-title" id="voco-settings-spelling">Spelling</h3>
                  <div className="voco-preferences__group">
                    <div className="voco-preferences__card voco-preferences__form">
                      <EnglishSpellingChoice value={spelling} labelledBy="voco-settings-spelling" offerAsRecognised compact
                        unsaved={config.englishSpelling === null} onChange={value => void chooseSpelling(value)} />
                      <p className="voco-preferences__helper">Changes spelling only, never names or meaning. It applies from your next dictation.</p>
                      {spellingSaveError ? <div className="voco-inline-note voco-inline-note--error" role="alert">{spellingSaveError}</div> : null}
                    </div>
                  </div>
                  {/* No switch where the entry it keeps starts nothing. */}
                  {loginStartAvailable && loginStartByHand ? <>
                    <h3 className="voco-preferences__group-title">Startup</h3>
                    <div className="voco-preferences__group">
                      <div className="voco-preferences__card voco-preferences__form">
                        <p className="voco-preferences__helper"><StartByHand compositor={loginStartByHand} /></p>
                      </div>
                    </div>
                  </> : loginStartAvailable ? <>
                    <h3 className="voco-preferences__group-title">Startup</h3>
                    <div className="voco-preferences__group">
                      <div className="voco-preferences__card voco-preferences__form">
                        <label className="voco-field voco-preferences__field-row"><span>Start VOCO when you sign in</span>
                          <input type="checkbox" role="switch" checked={startsAtLogin} aria-describedby="voco-login-start-helper"
                            onChange={(event) => void chooseLoginStart(event.target.checked)} /></label>
                        <p className="voco-preferences__helper" id="voco-login-start-helper">{!startsAtLogin
                          ? "After you sign in, open VOCO from your app launcher before you dictate."
                          : config.onboardingCompleted ? "VOCO starts without opening a window, ready for your shortcut."
                          : "Once you finish setup, VOCO starts when you sign in, without opening a window."}</p>
                        {loginStartError ? <div className="voco-inline-note voco-inline-note--error" role="alert">{loginStartError}</div> : null}
                      </div>
                    </div>
                  </> : null}
                </section>
              ) : null}

              {activeSection === "Words" ? (
                <section className="voco-preferences__page">
                  <div className="voco-preferences__heading"><h2 tabIndex={-1}>My words</h2></div>
                  <MyWords words={config.myWords} heard={config.myWordsHeard} disabled={saving}
                    listeningElsewhere={dictationBusy && testPurpose !== "words"} onSave={saveMyWords}
                    onStartCheck={onStartWordsCheck} onStopCheck={onStopWordsCheck} />
                </section>
              ) : null}

              {activeSection === "Hotkeys" ? (
                <section className="voco-preferences__page">
                  <div className="voco-preferences__heading"><h2 tabIndex={-1}>Shortcut</h2></div>
                  <div className="voco-preferences__group">
                    <div className="voco-preferences__card voco-preferences__form">
                      {updatesByStore && waylandDesktop ? <PortalSetup key={`${config.hotkey}:${shortcutAsked}`} hotkey={config.hotkey} disabled={saving || dictationBusy} changeHint=""
                        onStatus={status => setGnomeHoldsShortcut(Boolean(status?.applies && status.shortcutBound))} /> : null}
                      {/* Where the desktop's own binding is the shortcut, VOCO knows no keys to show, and its saved
                          shortcut is nothing the person presses: there is nothing here to change, except on X11, where
                          VOCO can take any shortcut that nothing else uses. VOCO can learn that while the editor is
                          open. The editor then stays until the person closes it, since replacing it would take the
                          keyboard from a recording and hide a shortcut not yet saved.
                          A recording covers the typed shortcut, so Apply waits for it to end. A press on a disabled
                          button would end it first and then apply what nobody saw. */}
                      {!shortcut.keys && !editingShortcut ? <div className="voco-preferences__shortcut-summary"><span>Start and stop dictation</span><span>{`The key you bind in ${shortcut.byHand ? BIND_BY_HAND[shortcut.byHand].where : "your desktop's keyboard settings"}`}</span>
                          {waylandDesktop ? null : <button className="voco-button voco-button--secondary" ref={shortcutEditButtonRef} onClick={openShortcutEditor}>Change shortcut</button>}</div>
                        : !editingShortcut ? <div className="voco-preferences__shortcut-summary"><span>Start and stop dictation</span><kbd className="voco-glass voco-shortcut">{shortcut.keys}</kbd><button className="voco-button voco-button--secondary" ref={shortcutEditButtonRef} onClick={openShortcutEditor}>Change shortcut</button></div> : <div className="voco-preferences__shortcut-editor">
                        <label className="voco-field"><span>Start and stop dictation</span><input disabled={saving} value={recordingShortcut ? "Press your shortcut…" : hotkeyDraft} aria-invalid={Boolean(hotkeyError) && !recordingShortcut} aria-describedby="voco-hotkey-feedback"
                          onBlur={() => { if (recordingShortcut) endShortcutCapture(); }} onChange={(event) => { setHotkeyDraft(event.target.value); setHotkeyError(null); }}
                          onKeyDown={(event) => { if (recordingShortcut) { captureShortcut(event); return; } if (event.key === "Enter") { event.preventDefault(); void saveHotkey(); } }}
                          onKeyUp={(event) => { if (recordingShortcut && isSuperKey(event)) superHeld.current = false; }} /></label>
                        <Tooltip text="Press a modifier and key; Escape cancels."><button className="voco-button voco-button--secondary" disabled={saving} onClick={beginShortcutCapture}>Record keys</button></Tooltip>
                        {hotkeyDirty || hotkeyError ? <button className="voco-button voco-button--primary" disabled={saving} aria-disabled={recordingShortcut || undefined}
                          onMouseDown={(event) => { if (recordingShortcut) event.preventDefault(); }} onClick={() => { if (!recordingShortcut) void saveHotkey(); }}>Apply shortcut</button> : null}
                        <button className="voco-button voco-button--ghost" disabled={saving} onClick={() => { endShortcutCapture(); setHotkeyDraft(config.hotkey); setHotkeyError(null); setSaveFeedback(null); onClearSaveError?.(); setEditingShortcut(false); }}>Cancel</button>
                      </div>}
                      <p className="voco-preferences__helper" id="voco-hotkey-feedback" role="status">{recordingShortcut ? needsModifier ? "Hold Ctrl, Alt or Super and press that key. Escape cancels." : "Press a modifier and key. Escape cancels."
                        : hotkeyError ?? (!gnomeHoldsShortcut ? shortcut.instruction
                        : !editingShortcut ? "GNOME keeps this shortcut for VOCO, so the app you’re typing in never receives it."
                        : "VOCO changes it in GNOME’s keyboard shortcuts.")}</p>
                      <details className="voco-preferences__disclosure"><summary>Shortcut help</summary><p className="voco-preferences__helper">{shortcut.detail}</p>
                      {shortcut.setup ? <p className="voco-preferences__helper">{shortcut.setup}</p> : null}
                      {waylandDesktop ? <div className="voco-inline-note">
                        <strong>Desktop shortcut</strong>
                        {shortcut.byHand ? <p>You can give <code>voco --toggle</code> a key yourself.
                          {BIND_BY_HAND[shortcut.byHand].files.map(({ file, lines }, index) => <Fragment key={file}>
                            {index ? "; in " : " In "}{file} add {lines.map((line, at) => <Fragment key={line}>{at ? " and " : null}<code>{line}</code></Fragment>)}</Fragment>)}.
                          {" "}Any unused key can take the place of F8. Keep VOCO running and press that key to start and stop dictation.
                          VOCO briefly holds Shift while pasting, so the key has to work with Shift held too.</p>
                        : <p>You can assign <code>voco --toggle</code> to a key in your desktop's keyboard settings.
                          Keep VOCO running and press that key to start and stop dictation.
                          Use an unused key such as F8, and assign it with Shift too, as Shift+F8. VOCO briefly holds Shift while pasting, and your desktop would miss a press just then.</p>}
                        {shortcut.keys ? <p>The shortcut above and its status describe VOCO’s built-in keyboard handling.
                          Your desktop controls external bindings; VOCO cannot verify which keys you assigned.</p> : null}
                      </div> : null}</details>
                    </div>
                  </div>
                </section>
              ) : null}

              {activeSection === "Updates" ? (
                <section className="voco-preferences__page">
                  <div className="voco-preferences__heading"><h2 tabIndex={-1}>Updates</h2></div>
                  {updatesByStore ? (
                  <div className="voco-preferences__card voco-preferences__form">
                    <div className="voco-preferences__row"><span className="voco-preferences__row-copy"><strong>Installed version</strong></span><span className="voco-preferences__row-value">{updateState.currentVersion ?? "Checking…"}</span></div>
                    <p className="voco-preferences__status" role="status">The Snap Store keeps VOCO up to date.</p>
                  </div>
                  ) : (<>
                  <div className="voco-preferences__card voco-preferences__form">
                    <div className="voco-preferences__row"><span className="voco-preferences__row-copy"><strong>Installed version</strong></span><span className="voco-preferences__row-value">{updateState.currentVersion ?? "Checking…"}</span></div>
                    <p className="voco-preferences__status" role="status">{updateStatusCopy}</p>
                    <div className="voco-preferences__actions">
                      <button className="voco-button voco-button--primary" disabled={updateState.status === "checking"} onClick={() => void onCheckForUpdates()}>{updateState.status === "checking" ? "Checking…" : "Check for updates"}</button>
                      {updateState.latestRelease?.url ? <button className="voco-button voco-button--secondary" onClick={() => void openPage(updateState.latestRelease!.url)}>Open latest release</button> : null}
                    </div>
                    <UpdateInstall
                      availableVersion={updateState.status === "available" ? updateState.latestRelease?.version ?? null : null}
                      releaseUrl={updateState.latestRelease?.url ?? null}
                      dictating={dictationBusy}
                      onOpenReleasePage={openPage}
                    />
                  </div>
                  <details className="voco-preferences__card voco-preferences__disclosure"><summary>Update settings</summary>
                    <div className="voco-preferences__form">
                      <label className="voco-field voco-preferences__field-row"><span>Installation method for update instructions</span><select value={config.installChannel} onChange={(event) => void savePatch({ installChannel: event.target.value as AppConfig["installChannel"] })}>
                        <option value="github-release">GitHub Release</option><option value="source">Source build</option>
                      </select></label>
                      <p className="voco-preferences__helper">{updateInstallCopy}</p>
                      <label className="voco-field voco-preferences__field-row"><span>Update channel</span><select value={config.updateChannel} onChange={(event) => void savePatch({ updateChannel: event.target.value as AppConfig["updateChannel"] })}><option value="stable">Stable</option><option value="beta">Beta</option></select></label>
                      <p className="voco-preferences__helper">{config.updateChannel === "beta" ? "Beta releases change more often." : "Recommended for everyday use."}</p>
                      <label className="voco-field voco-preferences__field-row"><span>Update checks</span><select value={config.automaticUpdateChecks ? "automatic" : "manual"} onChange={(event) => void savePatch({ automaticUpdateChecks: event.target.value === "automatic" })}><option value="automatic">When VOCO starts</option><option value="manual">Only when I choose</option></select></label>
                      <p className="voco-preferences__helper">{config.automaticUpdateChecks ? "The check only reads GitHub's public list of releases; it downloads nothing." : "VOCO checks only when you choose Check for updates."}</p>
                      <p><strong>Last checked:</strong> {lastCheckedLabel}</p>
                      {updateState.latestRelease ? <p><strong>Latest release:</strong> <code>{updateState.latestRelease.version}</code></p> : null}
                      {upgradePrompt ? <p><strong>Upgrade path:</strong> {upgradePrompt}</p> : null}
                      {updateState.latestRelease?.url ? <p><strong>Release page:</strong> <code>{updateState.latestRelease.url}</code></p> : null}
                    </div>
                  </details>
                  </>)}
                </section>
              ) : null}

              {activeSection === "Advanced" ? (
                <section className="voco-preferences__page">
                  <div className="voco-preferences__heading"><h2 tabIndex={-1}>Help</h2></div>
                  {updatesByStore ? <PortalSetup hotkey={config.hotkey} disabled={saving || dictationBusy} /> : null}
                  <PanelSetup disabled={saving || dictationBusy} />
                  <details className="voco-preferences__card voco-preferences__disclosure"><summary>How to dictate</summary><p>Click where you want your words and press {shortcut.keys ? <kbd>{shortcut.keys}</kbd> : BOUND_KEY}. VOCO’s bars move once it is listening. Press again to finish.</p><p>VOCO pastes into whichever app has keyboard focus, including terminals and browsers. It replaces clipboard text and never presses Enter.</p><p>In a terminal, don’t dictate while a program waits for an answer, such as a permission prompt: it may read your words as typed keys.</p>{updatesByStore ? null : <p>In an enabled Chromium tab, use <kbd>Alt+Shift+V</kbd> for direct delivery to a plain text field.</p>}</details>
                  <details className="voco-preferences__card voco-preferences__disclosure"><summary>My microphone is not working</summary><p>Check the selected microphone and allow access for this session.</p><button className="voco-button voco-button--secondary" onClick={() => setActiveSection("Audio")}>Microphone settings</button></details>
                  <details className="voco-preferences__card voco-preferences__disclosure"><summary>My shortcut is not working</summary><p>{shortcut.detail}</p>{shortcut.setup ? <p>{shortcut.setup}</p> : null}<button className="voco-button voco-button--secondary" onClick={() => setActiveSection("Hotkeys")}>Shortcut settings</button></details>
                  <details className="voco-preferences__card voco-preferences__disclosure"><summary>My words are not appearing</summary><p>Keep the app you’re dictating into focused. If VOCO can’t paste there, it copies the rest of your words to the clipboard when you stop; check the field, then paste with Shift+Insert or Ctrl+V. If the copy fails too, or VOCO closes while you dictate, open Review to get your words back.</p>{desktopSetupError ? <p role="status">{desktopSetupError}</p> : null}<div className="voco-preferences__actions"><button className="voco-button voco-button--secondary" disabled={dictationBusy || hotkeyDirty} title={hotkeyDirty ? "Apply or cancel your shortcut before opening Review." : undefined} onClick={onOpenReview}>Open Review</button><button className="voco-button voco-button--secondary" onClick={() => void openPage(setupGuide)}>Open setup instructions</button></div></details>
                  <details className="voco-preferences__card voco-preferences__disclosure"><summary>Technical details</summary>
                  <div className="voco-preferences__group"><h3 className="voco-preferences__group-title">Runtime checks</h3>
                    <div className="voco-preferences__card">
                      <div className="voco-preferences__row"><span className="voco-preferences__row-copy"><strong>Session</strong></span><span className="voco-preferences__row-value">{runtimeSessionLabel}</span></div>
                      {updatesByStore ? null : <div className="voco-preferences__row"><span className="voco-preferences__row-copy"><strong>IBus shortcut (optional)</strong></span><span className="voco-preferences__row-value">{ibusShortcutLabel}</span></div>}
                      <div className="voco-preferences__row"><span className="voco-preferences__row-copy"><strong>Paste keys</strong></span><span className="voco-preferences__row-value">{typeSimulationLabel}</span></div>
                      <div className="voco-preferences__row"><span className="voco-preferences__row-copy"><strong>Clipboard</strong></span><span className="voco-preferences__row-value">{clipboardLabel}</span></div>
                    </div>
                  </div>
                  {runtimeDiagnostics ? <details className="voco-preferences__card voco-preferences__disclosure"><summary>Diagnostic details</summary>
                    <div className="voco-preferences__form">{updatesByStore ? null : <p><strong>IBus shortcut (optional):</strong> {runtimeDiagnostics.ibusShortcut.detail}</p>}<p><strong>Paste keys:</strong> {runtimeDiagnostics.typeSimulation.detail}</p><p><strong>Clipboard:</strong> {runtimeDiagnostics.clipboard.detail}</p></div>
                  </details> : null}
                  </details>
                  <div className="voco-preferences__actions">
                    <button className="voco-button voco-button--secondary" onClick={() => void onRefreshRuntimeDiagnostics()}>Refresh runtime checks</button>
                    <Tooltip text="Opens VOCO’s bug form in your browser with your version and desktop filled in. Nothing is sent until you submit it.">
                      <button className="voco-button voco-button--secondary" onClick={() => void openProblemReport().catch(showNotOpened)}>Report a problem</button>
                    </Tooltip>
                    {desktopSetupError ? <button className="voco-button voco-button--secondary" onClick={() => void openPage(setupGuide)}>Open setup instructions</button> : null}
                    <button className="voco-button voco-button--ghost" disabled={saving || hotkeyDirty} title={hotkeyDirty ? "Apply or cancel your shortcut before restarting setup." : undefined}
                      onClick={async () => { const result = await savePatch({ onboardingCompleted: false }); if (result.ok) onSurfaceChange("onboarding"); }}>Run setup again</button>
                  </div>
                </section>
              ) : null}
              {notOpened || saving || hotkeyDirty || saveFeedback ? <p ref={feedbackRef} className="voco-preferences__feedback voco-motion-feedback" role="status"><StatusMark state={notOpened ? "attention" : saving ? "working" : hotkeyDirty ? "idle" : saveOutcome} />{notOpened ? notOpened.message : saving ? "Saving…" : hotkeyDirty ? "Unsaved shortcut — apply or cancel it." : saveFeedback}</p> : null}
            </div>
          </section>
        )}

        {/* Each step of setup gives the reason its save failed, so nothing here
            still points at it once the person has moved on. */}
        {isOnboarding && (notOpened || saving || (saveFeedback && saveOutcome !== "attention")) ? (
          <footer className="voco-panel__footer">
            <span className="voco-save-status" role="status">{notOpened ? notOpened.message : saving ? "Saving…" : hotkeyDirty ? "Unsaved shortcut — apply or cancel it." : saveFeedback}</span>
          </footer>
        ) : null}
      </section>
    </main>
  );
}

/** Where setup is: one mark for each step, the ones done and the current one lit. */
function SetupProgress({ step }: { step: number }) {
  return <span className="voco-setup-progress">
    <span className="voco-visually-hidden">, step {step} of {SETUP_STEPS}</span>
    {Array.from({ length: SETUP_STEPS }, (_, index) =>
      <span key={index} aria-hidden="true" data-state={index + 1 < step ? "done" : index + 1 === step ? "current" : "next"} />)}
  </span>;
}
