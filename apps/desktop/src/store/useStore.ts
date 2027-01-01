import { create } from "zustand";
import type { DictationRecovery } from "@/lib/dictationRecovery";
import type { CaptureBackendMode, NativeCaptureSource } from "@/lib/nativeCaptureSettings";
import type {
  AppConfig,
  AppSurface,
  AudioDeviceOption,
  DictationStatus,
  MicrophonePermission,
  UpdateCheckState,
} from "@/types";

export type DictationPurpose = "cursor" | "onboarding" | "words";

export function deriveSurfaceForConfig(
  currentSurface: AppSurface,
  previousConfig: AppConfig | null,
  nextConfig: AppConfig,
): AppSurface {
  if (!previousConfig) {
    return nextConfig.onboardingCompleted ? "hidden" : "onboarding";
  }

  if (currentSurface === "onboarding" && nextConfig.onboardingCompleted) {
    return "popover";
  }

  if (currentSurface === "hidden" && !nextConfig.onboardingCompleted) {
    return "onboarding";
  }

  return currentSurface;
}

/** Setup's words step as the person left it. It can hold a word they typed and
 * didn't add, so it is never saved. */
export interface WordsStep {
  savedName: string | null;
  /** The name field's text while it isn't saved. */
  name: string | null;
  edited: boolean;
  added: string[];
  draft: string;
  checked: boolean;
  failed: boolean;
}

interface AppState {
  captureBackendMode: CaptureBackendMode;
  nativeCaptureSource: NativeCaptureSource | null;
  /** The person picked `nativeCaptureSource` themselves. False while it is the
   * system default VOCO took for a start, which the next start reads again,
   * and whenever there is no source. */
  nativeCaptureSourceChosen: boolean;
  /** VOCO dropped the chosen microphone because it failed or disappeared;
   * cleared when another takes its place, chosen again or by a start. */
  nativeCaptureSourceLost: boolean;
  setCaptureBackendMode: (mode: CaptureBackendMode) => void;
  setNativeCaptureSource: (source: NativeCaptureSource | null, chosen?: boolean) => void;
  /** `chosen`: a choice was lost that this page never held, as one made in the
   * page it replaced. */
  loseNativeCaptureSource: (chosen?: boolean) => void;
  /** Who a recording's words are for: the focused app, setup's voice test, or
   * a Say it check of My words. Only the first pastes. */
  dictationPurpose: DictationPurpose;
  onboardingTestPassed: boolean;
  /** Setup asks which English to write until this is set; a saved choice
   * skips the question, and Run setup again asks it again. */
  onboardingSpellingConfirmed: boolean;
  confirmOnboardingSpelling: () => void;
  /** What the words step held when setup was put away in it: setup comes back
   * to that step, with what the person had typed. */
  onboardingWordsStep: Partial<WordsStep> | null;
  setOnboardingWordsStep: (step: Partial<WordsStep>) => void;
  /** Setup offers My words after the voice test until this is set, every time it runs. */
  onboardingWordsConfirmed: boolean;
  /** Whether the person said a word in that step; Done reminds them of My
   * words if they didn't. */
  onboardingWordsChecked: boolean;
  confirmOnboardingWords: (checked: boolean) => void;
  setDictationPurpose: (purpose: DictationPurpose) => void;
  setOnboardingTestPassed: (passed: boolean) => void;
  status: DictationStatus;
  transcript: string;
  error: string | null;
  recovery: DictationRecovery | null;
  captureNotice: string | null;
  selectedDeviceId: string | null;
  audioLevel: number;
  config: AppConfig | null;
  surface: AppSurface;
  availableDevices: AudioDeviceOption[];
  microphonePermission: MicrophonePermission;
  microphoneReady: boolean;
  updateState: UpdateCheckState;

  setRecovery: (recovery: DictationRecovery | null) => void;
  setCaptureNotice: (notice: string | null) => void;
  setStatus: (status: DictationStatus) => void;
  setTranscript: (transcript: string) => void;
  setError: (error: string | null) => void;
  setAudioLevel: (level: number) => void;
  setConfig: (config: AppConfig) => void;
  setSurface: (surface: AppSurface) => void;
  setAvailableDevices: (devices: AudioDeviceOption[]) => void;
  setSelectedDeviceId: (deviceId: string | null) => void;
  setMicrophonePermission: (state: MicrophonePermission) => void;
  setMicrophoneReady: (ready: boolean) => void;
  setUpdateState: (updateState: UpdateCheckState) => void;
  clearTranscript: () => void;
}

export const useStore = create<AppState>((set) => ({
  captureBackendMode: "pending",
  nativeCaptureSource: null,
  setCaptureBackendMode: (captureBackendMode) => set((state) => ({
    captureBackendMode,
    microphoneReady: captureBackendMode === "native" ? Boolean(state.nativeCaptureSource)
      : captureBackendMode === "pending" ? false : state.microphoneReady,
  })),
  nativeCaptureSourceLost: false,
  nativeCaptureSourceChosen: false,
  setNativeCaptureSource: (nativeCaptureSource, chosen = false) => set((state) => ({
    nativeCaptureSource,
    nativeCaptureSourceChosen: Boolean(nativeCaptureSource) && chosen,
    nativeCaptureSourceLost: nativeCaptureSource ? false : state.nativeCaptureSourceLost,
    microphoneReady: state.captureBackendMode === "native" ? Boolean(nativeCaptureSource) : state.microphoneReady,
  })),
  loseNativeCaptureSource: (chosen = false) => set((state) => ({
    nativeCaptureSource: null,
    nativeCaptureSourceChosen: false,
    // Only a choice asks for a new one: the next start takes the default anew.
    nativeCaptureSourceLost: chosen || state.nativeCaptureSourceChosen || state.nativeCaptureSourceLost,
    microphoneReady: state.captureBackendMode === "native" ? false : state.microphoneReady,
  })),
  dictationPurpose: "cursor",
  onboardingTestPassed: false,
  onboardingSpellingConfirmed: false,
  confirmOnboardingSpelling: () => set({ onboardingSpellingConfirmed: true }),
  onboardingWordsStep: null,
  // Left with Continue, the step is done with what it held.
  setOnboardingWordsStep: (step) => set((state) => ({ onboardingWordsStep: state.onboardingWordsConfirmed ? null : step })),
  onboardingWordsConfirmed: false,
  onboardingWordsChecked: false,
  confirmOnboardingWords: (onboardingWordsChecked) => set({ onboardingWordsConfirmed: true, onboardingWordsChecked }),
  setDictationPurpose: (dictationPurpose) => set({ dictationPurpose }),
  setOnboardingTestPassed: (onboardingTestPassed) => set({ onboardingTestPassed }),
  status: "idle",
  transcript: "",
  error: null,
  recovery: null,
  captureNotice: null,
  selectedDeviceId: null,
  audioLevel: 0,
  config: null,
  surface: "hidden",
  availableDevices: [],
  microphonePermission: "unknown",
  microphoneReady: false,
  updateState: {
    status: "idle",
    currentVersion: null,
    latestRelease: null,
    lastCheckedAt: null,
    error: null,
  },

  setRecovery: (recovery) => set({ recovery }),
  setCaptureNotice: (captureNotice) => set({ captureNotice }),
  setStatus: (status) => set({ status, error: null }),
  setTranscript: (transcript) => set({ transcript }),
  setError: (error) => set({ error }),
  setAudioLevel: (level) => set({ audioLevel: level }),
  setConfig: (config) =>
    set((state) => {
      const setupRestarted = Boolean(state.config?.onboardingCompleted && !config.onboardingCompleted);
      return {
        config,
        selectedDeviceId: config.selectedMic,
        onboardingTestPassed: setupRestarted ? false : state.onboardingTestPassed,
        onboardingSpellingConfirmed: setupRestarted ? false
          : state.config ? state.onboardingSpellingConfirmed : config.englishSpelling !== null,
        onboardingWordsStep: setupRestarted ? null : state.onboardingWordsStep,
        onboardingWordsConfirmed: setupRestarted ? false : state.onboardingWordsConfirmed,
        onboardingWordsChecked: setupRestarted ? false : state.onboardingWordsChecked,
        surface: deriveSurfaceForConfig(state.surface, state.config, config),
      };
    }),
  setSurface: (surface) => set({ surface }),
  setAvailableDevices: (devices) => set({ availableDevices: devices }),
  setSelectedDeviceId: (selectedDeviceId) => set({ selectedDeviceId }),
  setMicrophonePermission: (microphonePermission) => set({ microphonePermission }),
  setMicrophoneReady: (microphoneReady) => set({ microphoneReady }),
  setUpdateState: (updateState) => set({ updateState }),
  clearTranscript: () => set({ transcript: "" }),
}));
