import { describe, it, expect, beforeEach } from "vitest";
import { deriveSurfaceForConfig, useStore } from "@/store/useStore";

describe("useStore", () => {
  beforeEach(() => {
    useStore.setState({
      status: "idle",
      transcript: "",
      error: null,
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
    });
  });

  it("starts in idle state", () => {
    const state = useStore.getState();
    expect(state.status).toBe("idle");
    expect(state.transcript).toBe("");
    expect(state.error).toBeNull();
  });

  it("setStatus updates status and clears error", () => {
    useStore.getState().setStatus("error");
    useStore.getState().setError("some error");
    expect(useStore.getState().status).toBe("error");

    useStore.getState().setStatus("recording");
    expect(useStore.getState().status).toBe("recording");
    expect(useStore.getState().error).toBeNull();
  });

  it("setError sets error and status to error", () => {
    useStore.getState().setStatus("error");
    useStore.getState().setError("mic failed");
    expect(useStore.getState().error).toBe("mic failed");
    expect(useStore.getState().status).toBe("error");
  });

  it("setError with null clears error without forcing idle", () => {
    useStore.getState().setStatus("recording");
    useStore.getState().setError("something");
    useStore.getState().setError(null);
    expect(useStore.getState().error).toBeNull();
    expect(useStore.getState().status).toBe("recording");
  });

  it("setTranscript updates transcript", () => {
    useStore.getState().setTranscript("hello world");
    expect(useStore.getState().transcript).toBe("hello world");
  });

  it("clearTranscript resets the transcript", () => {
    useStore.getState().setTranscript("hello");
    useStore.getState().clearTranscript();
    expect(useStore.getState().transcript).toBe("");
  });

  it("setAudioLevel updates level", () => {
    useStore.getState().setAudioLevel(0.75);
    expect(useStore.getState().audioLevel).toBe(0.75);
  });

  it("setConfig stores config", () => {
    const config = {
      hotkey: "Alt+D",
      selectedMic: null,
      onboardingCompleted: false,
      startAtLogin: true,
      updateChannel: "stable" as const,
      automaticUpdateChecks: true,
      installChannel: "github-release" as const,
      englishSpelling: null,
      myWords: [],
      myWordsHeard: [],
    };
    useStore.getState().setConfig(config);
    expect(useStore.getState().config).toEqual(config);
    expect(useStore.getState().surface).toBe("onboarding");
  });

  it("keeps the settings surface when saving an updated config", () => {
    const config = {
      hotkey: "Alt+D",
      selectedMic: null,
      onboardingCompleted: true,
      startAtLogin: true,
      updateChannel: "stable" as const,
      automaticUpdateChecks: true,
      installChannel: "github-release" as const,
      englishSpelling: null,
      myWords: [],
      myWordsHeard: [],
    };

    useStore.setState({
      config,
      surface: "settings",
    });

    useStore.getState().setConfig({
      ...config,
      updateChannel: "beta",
      automaticUpdateChecks: true,
    });

    expect(useStore.getState().surface).toBe("settings");
  });

  it("keeps a ready popover visible after onboarding is completed", () => {
    const previousConfig = {
      hotkey: "Alt+D",
      selectedMic: null,
      onboardingCompleted: false,
      startAtLogin: true,
      updateChannel: "stable" as const,
      automaticUpdateChecks: true,
      installChannel: "github-release" as const,
      englishSpelling: null,
      myWords: [],
      myWordsHeard: [],
    };

    expect(
      deriveSurfaceForConfig("onboarding", previousConfig, {
        ...previousConfig,
        onboardingCompleted: true,
      }),
    ).toBe("popover");
  });

  it("setUpdateState stores the latest release result", () => {
    const updateState = {
      status: "available" as const,
      currentVersion: "2026.0.6",
      latestRelease: {
        version: "2026.0.7",
        name: "VOCO 2026.0.7",
        url: "https://github.com/sergiopesch/voco/releases/tag/voco.2026.0.7",
        publishedAt: "2026-04-02T10:30:00Z",
        prerelease: false,
      },
      lastCheckedAt: "2026-04-02T11:00:00Z",
      error: null,
    };

    useStore.getState().setUpdateState(updateState);

    expect(useStore.getState().updateState).toEqual(updateState);
  });

  it("asks the spelling question until a choice is saved, and again on Run setup again", () => {
    const base = {
      hotkey: "Alt+D",
      selectedMic: null,
      onboardingCompleted: false,
      startAtLogin: true,
      updateChannel: "stable" as const,
      automaticUpdateChecks: true,
      installChannel: "github-release" as const,
      myWords: [],
      myWordsHeard: [],
    };
    useStore.setState({ config: null, onboardingSpellingConfirmed: false });
    useStore.getState().setConfig({ ...base, englishSpelling: null });
    expect(useStore.getState().onboardingSpellingConfirmed).toBe(false);
    // Saving the choice mid-step keeps the step open until Continue.
    useStore.getState().setConfig({ ...base, englishSpelling: "american" });
    expect(useStore.getState().onboardingSpellingConfirmed).toBe(false);
    useStore.getState().confirmOnboardingSpelling();
    useStore.getState().setConfig({ ...base, onboardingCompleted: true, englishSpelling: "american" });
    expect(useStore.getState().onboardingSpellingConfirmed).toBe(true);
    useStore.getState().setConfig({ ...base, englishSpelling: "american" });
    expect(useStore.getState().onboardingSpellingConfirmed).toBe(false);

    useStore.setState({ config: null, onboardingSpellingConfirmed: false });
    useStore.getState().setConfig({ ...base, englishSpelling: "british" });
    expect(useStore.getState().onboardingSpellingConfirmed).toBe(true);
  });

  it("offers My words every time setup runs, and remembers whether a word was said", () => {
    const base = {
      hotkey: "Alt+D", selectedMic: null, onboardingCompleted: false, startAtLogin: true, updateChannel: "stable" as const,
      automaticUpdateChecks: true, installChannel: "github-release" as const, englishSpelling: "british" as const,
      myWords: ["Siobhán"], myWordsHeard: [],
    };
    useStore.setState({ config: null, onboardingWordsConfirmed: false, onboardingWordsChecked: false });
    useStore.getState().setConfig(base);
    expect(useStore.getState().onboardingWordsConfirmed).toBe(false);
    useStore.getState().confirmOnboardingWords(true);
    expect(useStore.getState()).toMatchObject({ onboardingWordsConfirmed: true, onboardingWordsChecked: true });
    // A saved list doesn't skip the step: Run setup again offers it again.
    useStore.getState().setConfig({ ...base, onboardingCompleted: true });
    expect(useStore.getState().onboardingWordsConfirmed).toBe(true);
    useStore.getState().setConfig(base);
    expect(useStore.getState()).toMatchObject({ onboardingWordsConfirmed: false, onboardingWordsChecked: false });
  });

  it("keeps the words step while setup is put away in it, until it is done or setup runs again", () => {
    const base = {
      hotkey: "Alt+D", selectedMic: null, onboardingCompleted: false, startAtLogin: true, updateChannel: "stable" as const,
      automaticUpdateChecks: true, installChannel: "github-release" as const, englishSpelling: "british" as const,
      myWords: [], myWordsHeard: [],
    };
    useStore.setState({ config: null, onboardingWordsConfirmed: false, onboardingWordsStep: null });
    useStore.getState().setConfig(base);
    useStore.getState().setOnboardingWordsStep({ draft: "Oughterard" });
    useStore.getState().setConfig({ ...base, myWords: ["Siobhán"] });
    expect(useStore.getState().onboardingWordsStep).toEqual({ draft: "Oughterard" });
    useStore.getState().setConfig({ ...base, onboardingCompleted: true });
    useStore.getState().setConfig(base);
    expect(useStore.getState().onboardingWordsStep).toBeNull();
    useStore.getState().setOnboardingWordsStep({});
    useStore.getState().confirmOnboardingWords(false);
    useStore.getState().setOnboardingWordsStep({ draft: "Oughterard" });
    expect(useStore.getState().onboardingWordsStep).toBeNull();
  });
});
