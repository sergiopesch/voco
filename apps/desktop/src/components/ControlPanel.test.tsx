import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  ControlPanel,
  saveErrorMessage,
  shouldOpenMicrophonePreview,
  isSuperKey,
  shortcutFromKeyboardEvent,
} from "@/components/ControlPanel";
import recordedShortcuts from "@/components/recordedShortcuts.json";
import { isDictationActive } from "@/lib/activityMode";
import { deriveStatusLabel } from "@/lib/dictationPresentation";
import { useStore } from "@/store/useStore";
import type { AppConfig } from "@/types";

// Static rendering reads zustand's initial state, so read the live store instead.
vi.mock("@/store/useStore", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/store/useStore")>();
  type State = ReturnType<typeof actual.useStore.getState>;
  const useLiveStore = <T,>(selector: (state: State) => T) => selector(actual.useStore.getState());
  return { ...actual, useStore: Object.assign(useLiveStore, actual.useStore) };
});

const config: AppConfig = {
  hotkey: "Alt+D",
  selectedMic: null,
  onboardingCompleted: true,
  startAtLogin: true,
  updateChannel: "stable",
  automaticUpdateChecks: true,
  installChannel: "github-release",
  englishSpelling: "british",
  myWords: [],
  myWordsHeard: [],
};

// Setup's spelling question has its own tests; the rest start at the voice test.
beforeEach(() => { useStore.setState({ onboardingSpellingConfirmed: true }); });

afterEach(() => {
  vi.unstubAllGlobals();
  useStore.setState({ transcript: "", dictationPurpose: "cursor", recovery: null });
});

function renderPanel(
  overrides: Partial<React.ComponentProps<typeof ControlPanel>> = {},
) {
  const asyncNoop = vi.fn(async () => {});
  return renderToStaticMarkup(
    <ControlPanel
      surface="popover"
      config={config}
      errorMessage={null}
      statusLabel="Ready to listen"
      updateState={{
        status: "idle",
        currentVersion: "2026.0.21",
        latestRelease: null,
        lastCheckedAt: null,
        error: null,
      }}
      runtimeDiagnostics={null}
      dictationStatus="idle"
      requestedSection="General"
      requestedSectionRequestId={0}
      selectedDeviceId={null}
      availableDevices={[]}
      microphonePermission="unknown"
      onSurfaceChange={vi.fn()}
      onConfigChange={asyncNoop}
      onRefreshDevices={asyncNoop}
      onRequestMicrophoneAccess={async () => true}
      onCheckForUpdates={asyncNoop}
      onOpenReleasePage={asyncNoop}
      onRefreshRuntimeDiagnostics={asyncNoop}
      onOpenSettings={asyncNoop}
      onOpenReview={vi.fn()}
      {...overrides}
    />,
  );
}

describe("Silver Lens output guidance", () => {
  it("preserves readiness warnings rather than replacing them with Ready", () => {
    const markup = renderPanel({ statusLabel: "Microphone needs permission" });
    expect(markup).toContain("Microphone needs permission");
    expect(markup).not.toContain('>Ready</strong>');
  });

  it("shows Ready for every ready label and sizes the lens from the heading", () => {
    const markup = renderPanel({ statusLabel: "Ready — microphone checks on first use" });
    expect(markup).toContain(">Ready</strong>");
    expect(markup).not.toContain("microphone checks on first use");
    expect(markup).not.toContain('data-priority="status"');
  });
});

describe("ControlPanel", () => {
  it("says once in the popover why the lock ended a start, where its notice gives the reason too", () => {
    const reason = "VOCO stopped listening when the screen locked.";
    const times = (markup: string) => markup.split(reason).length - 1;
    expect(times(renderPanel({ errorMessage: reason, captureNotice: `Dictation stopped. ${reason}` }))).toBe(1);
    expect(times(renderPanel({ errorMessage: reason, captureNotice: "Dictation copied to clipboard." }))).toBe(1);
    expect(renderPanel({ errorMessage: "Speech recognition stopped.", captureNotice: `Dictation stopped. ${reason}` })).toContain("Speech recognition stopped.");
  });

  it("comes back to setup's words step after a save that failed, not after a recording that did", () => {
    const wordsStep = (errorMessage: string | null, error: string | null) => {
      useStore.setState({ onboardingWordsStep: { draft: "" }, onboardingTestPassed: true, error });
      try {
        return renderPanel({ surface: "onboarding", errorMessage }).includes("Will VOCO get your name right?");
      } finally {
        useStore.setState({ onboardingWordsStep: null, onboardingTestPassed: false, error: null });
      }
    };
    expect(wordsStep("Couldn't save your settings.", null)).toBe(true);
    expect(wordsStep("Microphone startup failed.", "Microphone startup failed.")).toBe(false);
  });

  it("keeps popover dictation focus-safe and names the microphone clearly", () => {
    const markup = renderPanel();
    expect(markup).toContain("Click where you want the text, then start dictation.");
    expect(markup).not.toContain("Check shortcut setup in Help.");
    expect(markup).not.toContain("Press Alt+D to dictate at your cursor.");
    expect(markup).toContain("Alt+D");
    expect(markup).toContain("Alt+D");
    expect(markup).toContain("Microphone: System default");
    expect(markup).not.toContain("Start listening");
  });

  it("advertises the shortcut only with explicit current available diagnostics", () => {
    const support = { available: false, requiredCommands: [], missingCommands: [], detail: "Fixture" };
    const render = (state: "available" | "unavailable") => renderPanel({ runtimeDiagnostics: {
      shortcut: { hotkey: "Alt+D", route: state === "available" ? "global-shortcut" : null, state, detail: "Fixture shortcut" },
      sessionType: "wayland", typeSimulation: support, clipboard: support,
      ibusShortcut: { available: false, setupState: "not-installed", detail: "Fixture", error: null },
    } });
    const markup = render("available");
    expect(markup).toContain("Click where you want the text, then use your shortcut.");
    expect(markup).toContain("Alt+D");
    expect(markup).not.toContain("Start listening");
    // Only an explicit unavailable observation points to Help.
    expect(render("unavailable")).toContain("Check shortcut setup in Help.");
  });

  it("names no keys in the popover where only the desktop's own binding reaches VOCO", () => {
    const support = { available: false, requiredCommands: [], missingCommands: [], detail: "Fixture" };
    const render = (route: "desktop-binding" | "global-shortcut", state: "available" | "unavailable") => renderPanel({ runtimeDiagnostics: {
      shortcut: { hotkey: "Alt+D", route, state, detail: "Fixture shortcut" },
      sessionType: "wayland", typeSimulation: support, clipboard: support,
      ibusShortcut: { available: false, setupState: "not-installed", detail: "Fixture", error: null },
    } });
    expect(render("global-shortcut", "available")).toContain(">Alt+D</kbd>");
    // A binding that has reached VOCO works, whatever its keys are.
    const bound = render("desktop-binding", "available");
    expect(bound).toContain("Click where you want the text, then use your shortcut.");
    expect(bound).not.toContain(">Alt+D</kbd>");
    const waiting = render("desktop-binding", "unavailable");
    expect(waiting).toContain("Check shortcut setup in Help.");
    expect(waiting).not.toContain(">Alt+D</kbd>");
  });

  it("names the saved shortcut under How to dictate only where it can start a dictation", () => {
    const support = { available: false, requiredCommands: [], missingCommands: [], detail: "Fixture" };
    const diagnostics = (route: "desktop-binding" | "evdev", state: "available" | "unavailable") => ({
      shortcut: { hotkey: "Alt+D", route, state, detail: "Fixture shortcut" },
      sessionType: "wayland" as const, typeSimulation: support, clipboard: support,
      ibusShortcut: { available: false, setupState: "not-installed" as const, detail: "Fixture", error: null },
    });
    const help = (...shortcut: Parameters<typeof diagnostics>) =>
      renderPanel({ surface: "settings", requestedSection: "Advanced", runtimeDiagnostics: diagnostics(...shortcut) });
    expect(help("evdev", "available")).toContain("Click where you want your words and press <kbd>Alt+D</kbd>.");
    // Alt+D does nothing there, before the person binds a key and after.
    for (const state of ["available", "unavailable"] as const) {
      const bound = help("desktop-binding", state);
      expect(bound).toContain("Click where you want your words and press the key you bind to voco --toggle.");
      expect(bound).not.toContain("Alt+D");
    }
  });

  it("offers no keys to change in Settings where only the desktop's own binding reaches VOCO", () => {
    const support = { available: false, requiredCommands: [], missingCommands: [], detail: "Fixture" };
    const settings = (route: "desktop-binding" | "evdev", byHand: "sway" | "hyprland" | null = null, sessionType: "wayland" | "x11-or-other" = "wayland") => renderPanel({ surface: "settings", requestedSection: "Hotkeys", runtimeDiagnostics: {
      shortcut: { hotkey: "Alt+D", route, state: "available", detail: "Fixture shortcut", byHand },
      sessionType, typeSimulation: support, clipboard: support,
      ibusShortcut: { available: false, setupState: "not-installed", detail: "Fixture", error: null },
    } });
    const own = settings("evdev");
    expect(own).toContain(">Alt+D</kbd>");
    expect(own).toContain("Change shortcut");
    expect(own).toContain("The shortcut above and its status describe");
    // The saved shortcut is nothing the person presses there, so changing it would change nothing.
    const bound = settings("desktop-binding");
    expect(bound).not.toContain(">Alt+D</kbd>");
    expect(bound).not.toContain("Change shortcut");
    // Said before they have bound one too, so never that they did.
    expect(bound).toContain("The key you bind in your desktop&#x27;s keyboard settings");
    expect(bound).toContain("Press the key you bind to voco --toggle to dictate at your cursor.");
    expect(bound).not.toContain("The shortcut above");
    // On X11 VOCO grabs any shortcut that is free, so another one works.
    const x11 = settings("desktop-binding", null, "x11-or-other");
    expect(x11).toContain("The key you bind in your desktop&#x27;s keyboard settings");
    expect(x11).toContain("Change shortcut");
    // How to assign the command stays, for someone who wants another key.
    expect(bound).toContain("Desktop shortcut");
    expect(bound).toContain("in your desktop&#x27;s keyboard settings.");
    // Sway and Hyprland have no keyboard settings: the key is a line or two of their configuration.
    const sway = settings("desktop-binding", "sway");
    expect(sway).toContain("The key you bind in Sway&#x27;s configuration");
    expect(sway).toContain(" In Sway&#x27;s configuration add <code>bindsym F8 exec voco --toggle</code> and <code>bindsym Shift+F8 exec voco --toggle</code>.");
    expect(sway).not.toContain("keyboard settings");
    const hyprland = settings("desktop-binding", "hyprland");
    expect(hyprland).toContain("The key you bind in Hyprland&#x27;s configuration");
    expect(hyprland).toContain(" In hyprland.conf add <code>bind = , F8, exec, voco --toggle</code> and <code>bind = SHIFT, F8, exec, voco --toggle</code>"
      + "; in hyprland.lua add <code>hl.bind(&quot;F8&quot;, hl.dsp.exec_cmd(&quot;voco --toggle&quot;), { ignore_mods = true })</code>.");
    expect(hyprland).not.toContain("keyboard settings");
  });

  it("explains a leaking Wayland shortcut without blocking dictation", () => {
    const support = { available: true, requiredCommands: [], missingCommands: [], detail: "Fixture" };
    const runtimeDiagnostics = {
      desktopInput: { available: true, setupArea: "panel" as const, detail: "Alt+D also reaches the app you are dictating into. Enable the VOCO panel in Help to keep the shortcut out of other apps." },
      desktopPaste: { enabled: true, available: true, detail: "Ready" },
      shortcut: { hotkey: "Alt+D", route: "evdev" as const, state: "available" as const, detail: "Keyboard ready" },
      sessionType: "wayland" as const, typeSimulation: support, clipboard: support,
      ibusShortcut: { available: false, setupState: "not-enabled" as const, detail: "Not enabled", error: null },
    };
    const settings = renderPanel({ surface: "settings", runtimeDiagnostics });
    expect(settings).toContain("Alt+D also reaches the app you are dictating into. Enable the VOCO panel in Help to keep the shortcut out of other apps.");
    expect(settings).not.toContain("Desktop setup needed");
    const popover = renderPanel({ runtimeDiagnostics });
    expect(popover).toContain("Click where you want the text, then use your shortcut.");
    expect(popover).not.toContain("Open Help to finish desktop setup.");
    // Wayland also explains binding voco --toggle in the desktop's own settings.
    expect(renderPanel({ surface: "settings", requestedSection: "Hotkeys", runtimeDiagnostics })).toContain("Desktop shortcut");
    expect(renderPanel({ surface: "settings", requestedSection: "Hotkeys",
      runtimeDiagnostics: { ...runtimeDiagnostics, sessionType: "x11-or-other" } })).not.toContain("Desktop shortcut");
    const advanced = renderPanel({ surface: "settings", requestedSection: "Advanced", runtimeDiagnostics });
    expect(advanced).toContain("Panel setup");
    expect(advanced).not.toContain("Setup needed");
  });

  it("never exposes handled delivery text in the status popover", () => {
    useStore.setState({ transcript: "A transcript that stayed safely inside VOCO." });
    const markup = renderPanel({ statusLabel: "Needs attention" });
    expect(markup).not.toContain("Transcript kept safely in VOCO");
    expect(markup).not.toContain("A transcript that stayed safely inside VOCO.");
    expect(markup).not.toContain("Copy transcript");
  });

  it("shows errors without retaining a normal dictation transcript", () => {
    useStore.setState({ transcript: "A final transcript whose selected output failed." });
    const markup = renderPanel({
      dictationStatus: "error",
      errorMessage: "Local agent request failed.",
      statusLabel: "Needs attention",
    });
    expect(markup).toContain("voco-panel__error-slot");
    expect(markup).toContain("Local agent request failed.");
    expect(markup).not.toContain("The selected output did not complete");
    expect(markup).not.toContain("A final transcript whose selected output failed.");
    expect(markup).not.toContain("Copy transcript");
  });

  it("explains a failed voice test in the popover without claiming it was saved", () => {
    useStore.setState({ recovery: { reason: "Voice test stopped." }, dictationPurpose: "onboarding" });
    const markup = renderPanel({
      dictationStatus: "error",
      errorMessage: "Voice test stopped.",
      statusLabel: deriveStatusLabel({
        configurationError: false,
        cursorRequired: false,
        cursorSetupState: "ready",
        dictationStatus: "error",
        microphonePermission: "granted",
        microphoneReady: true,
      }),
    });
    expect(markup).toContain("Needs attention");
    expect(markup).toContain("Voice test stopped.");
    expect(markup).not.toContain("Dictation saved");
  });

  it("renders a compact, actionable settings navigation", () => {
    const markup = renderPanel({ surface: "settings" });
    expect(markup).toContain('aria-current="page"');
    expect(markup).toContain("Help");
    expect(markup).toContain('aria-label="App settings"');
    expect(markup).not.toContain("Accent-aware recognition is planned");
  });

  it("explains that words go to the focused app and the clipboard fallback", () => {
    const settingsMarkup = renderPanel({
      surface: "settings",
      requestedSection: "Advanced",
    });
    expect(settingsMarkup).toContain("VOCO pastes into whichever app has keyboard focus, including terminals and browsers.");
    expect(settingsMarkup).toContain("copies the rest of your words to the clipboard when you stop");
    expect(settingsMarkup).toContain("If the copy fails too, or VOCO closes while you dictate, open Review to get your words back.");
    expect(settingsMarkup).toContain(">Open Review</button>");
    expect(settingsMarkup).toContain("IBus shortcut (optional)");

    const onboardingMarkup = renderPanel({ surface: "onboarding" });
    expect(onboardingMarkup).not.toContain(">Done</button>");
    expect(onboardingMarkup).toContain("this test only displays words here");
  });
});

describe("Review in VOCO's own window", () => {
  const REVIEW = />\s*Review\s*<\/button>/;

  it("offers it on each page a launcher opens, only while words wait there", () => {
    for (const surface of ["popover", "onboarding", "settings"] as const) {
      expect(renderPanel({ surface })).not.toMatch(REVIEW);
      expect(renderPanel({ surface, reviewWaiting: true })).toMatch(REVIEW);
    }
    // Help names it where words are missing, so it opens it at any time.
    expect(renderPanel({ surface: "settings", requestedSection: "Advanced" })).toContain(">Open Review</button>");
  });

  it("waits for a dictation to end, as Review in VOCO's menus does", () => {
    for (const surface of ["popover", "onboarding", "settings"] as const) {
      const button = (dictationStatus: "idle" | "recording") => renderPanel({ surface, reviewWaiting: true, dictationStatus })
        .match(/<button[^>]*>\s*Review\s*<\/button>/)?.[0];
      expect(button("idle")).not.toContain("disabled");
      expect(button("recording")).toContain("disabled");
    }
  });
});

describe("Crystal Sidebar settings", () => {
  it("does not equate microphone permission with detected sound", () => {
    const markup = renderPanel({ surface: "settings", requestedSection: "Audio", microphonePermission: "granted" });
    expect(markup).toMatch(/<p[^>]*role="status"[^>]*>Waiting for sound<\/p>/);
    expect(markup).toContain("This checks microphone sound, not transcription");
    expect(markup).not.toContain("Audio detected during this check");
    expect(markup).not.toContain("Retry microphone access");
  });

  it("immediately explains denied microphone access and exposes recovery", () => {
    const markup = renderPanel({ surface: "settings", requestedSection: "Audio", microphonePermission: "denied" });
    expect(markup).toContain("Microphone access needs attention");
    expect(markup).toContain("Retry microphone access");
    expect(markup).not.toContain("Waiting for sound");
    expect(markup).not.toContain("Speak a few words");
  });

  it.each(["starting", "recording", "processing"] as const)("pauses the sound check during %s", (dictationStatus) => {
    const markup = renderPanel({ surface: "settings", requestedSection: "Audio", dictationStatus });
    expect(markup).toContain("Microphone check paused during dictation");
    expect(markup).not.toContain("Waiting for sound");
    expect(markup).toMatch(/<button[^>]*role="combobox"[^>]*disabled=""/);
  });

  it.each([false, true])("uses glass regardless of the retired reduced-effects preference %s", (reduced) => {
    const getItem = vi.fn(() => String(reduced));
    vi.stubGlobal("window", { localStorage: { getItem }, matchMedia: () => ({ matches: true }) });
    for (const requestedSection of ["General"] as const) {
      const markup = renderPanel({ surface: "settings", requestedSection });
      expect(markup).not.toContain("data-visual-effects");
      expect(markup).not.toContain('role="switch"');
      expect(markup).not.toContain("Glass effects");
      expect(markup).not.toContain("Reduce motion");
    }
    expect(getItem).not.toHaveBeenCalled();
    expect(renderPanel({ surface: "popover" })).not.toContain("Reduce visual effects");
  });

  it.each(["General", "Audio", "Hotkeys", "Updates", "Advanced"] as const)("keeps Hide to tray available in %s", (requestedSection) => {
    const markup = renderPanel({ surface: "settings", requestedSection });
    expect(markup.match(/>Hide to tray</g)).toHaveLength(1);
  });
});

describe("microphone preview gating", () => {
  it("opens only on the Audio settings page", () => {
    expect(shouldOpenMicrophonePreview("onboarding", "General")).toBe(false);
    expect(shouldOpenMicrophonePreview("settings", "Audio")).toBe(true);
    expect(shouldOpenMicrophonePreview("settings", "General")).toBe(false);
    expect(shouldOpenMicrophonePreview("popover", "Audio")).toBe(false);
  });
});

describe("guided dictation and settings journeys", () => {
  it("requires a successful voice test before completing onboarding", () => {
    const markup = renderPanel({ surface: "onboarding", microphonePermission: "granted", onStartTest: vi.fn() });
    expect(markup).not.toContain(">Done</button>");
    expect(markup).toContain("Start test");
    expect(markup).not.toContain("Set up later");
    expect(markup).not.toContain("Hide and try dictation");
  });

  it("offers one voice test with system defaults and a signal meter", () => {
    const markup = renderPanel({ surface: "onboarding" });
    expect(markup).toContain('aria-label="Voice setup"');
    expect(markup).toContain('aria-label="Microphone signal"');
    expect(markup).toContain('aria-label="Test transcript"');
    expect(markup).toContain("System default");
    expect(markup).not.toContain("Test speaker");
  });

  it("keeps configured shortcuts in the core guide and output instructions", () => {
    const custom = { ...config, hotkey: "Ctrl+Shift+V" };
    expect(renderPanel({ config: custom })).toContain("Ctrl+Shift+V");
    const output = renderPanel({ surface: "settings", requestedSection: "Advanced", config: custom });
    expect(output).toContain("Ctrl+Shift+V");
    expect(output).not.toContain("Alt+D");
  });

  it("puts update status and action before optional preferences", () => {
    const markup = renderPanel({ surface: "settings", requestedSection: "Updates" });
    expect(markup.indexOf("Check for updates")).toBeLessThan(markup.indexOf("Update settings"));
    expect(markup.match(/>Check for updates</g)).toHaveLength(1);
  });

  it("never opens audio preview while dictation is starting or running", () => {
    for (const status of ["starting", "recording", "processing"] as const) {
      expect(shouldOpenMicrophonePreview("onboarding", "General", isDictationActive(status))).toBe(false);
      expect(shouldOpenMicrophonePreview("settings", "Audio", isDictationActive(status))).toBe(false);
    }
  });
});

describe("shortcut recording", () => {
  type Press = { key: string; code: string; ctrlKey?: boolean; altKey?: boolean; shiftKey?: boolean; metaKey?: boolean; altGraph?: boolean };
  const press = ({ altGraph = false, ...keys }: Press, superHeld = false) => {
    const event = {
      ctrlKey: false, altKey: false, shiftKey: false, metaKey: false, ...keys, nativeEvent: { altGraph },
      // Like React's synthetic event, this reads the native event through `this`,
      // so calling it apart from its event throws.
      getModifierState(modifier: string) { return modifier === "AltGraph" && this.nativeEvent.altGraph; },
    };
    return shortcutFromKeyboardEvent(event, superHeld);
  };
  // lib.rs checks that Rust's parser accepts exactly the recordings marked accepted.
  it.each(recordedShortcuts)("records $shortcut", ({ event, shortcut }) => {
    expect(press(event)).toBe(shortcut);
  });
  it("does not accept unmodified typing, shift-only typing or a bare modifier", () => {
    expect(press({ key: "a", code: "KeyA" })).toBeNull();
    expect(press({ key: "A", code: "KeyA", shiftKey: true })).toBeNull();
    expect(press({ key: "Control", code: "ControlLeft", ctrlKey: true })).toBeNull();
    for (const key of ["Meta", "OS", "Super"]) expect(press({ key, code: "MetaLeft", metaKey: true })).toBeNull();
  });
  // WebKitGTK: Super arrives as a key of its own, and the keys pressed with
  // it carry no modifier at all.
  it("records a Super chord from the recorder's own count of the Super key", () => {
    expect(isSuperKey({ key: "Super", code: "OSLeft" })).toBe(true);
    expect(isSuperKey({ key: "Unidentified", code: "OSRight" })).toBe(true);
    expect(isSuperKey({ key: "Meta", code: "MetaLeft" })).toBe(true);
    expect(isSuperKey({ key: "x", code: "KeyX" })).toBe(false);
    expect(press({ key: "Super", code: "OSLeft" }, true)).toBeNull();
    expect(press({ key: "x", code: "KeyX" })).toBeNull();
    expect(press({ key: "x", code: "KeyX" }, true)).toBe("Super+X");
    expect(press({ key: "X", code: "KeyX", shiftKey: true }, true)).toBe("Shift+Super+X");
    expect(press({ key: "k", code: "KeyK", altKey: true }, true)).toBe("Alt+Super+K");
  });
});

describe("settings save errors", () => {
  it("show the reason the native save gave, which Tauri passes as a string", () => {
    const reason = "Dictation hotkey must include Alt, Control, or Super in addition to the main key";
    expect(saveErrorMessage(reason)).toBe(reason);
    expect(saveErrorMessage(new Error("Disk full"))).toBe("Disk full");
    for (const unknown of ["", undefined, { outcome: "uncertain" }]) {
      expect(saveErrorMessage(unknown)).toBe("VOCO could not save those settings.");
    }
  });
});

describe("dictation-only product", () => {
  it("offers one cursor path and no assistant, enhancement or appearance controls", () => {
    for (const requestedSection of ["General", "Audio", "Hotkeys", "Updates", "Advanced"] as const) {
      const markup = renderPanel({ surface: "settings", requestedSection });
      for (const retired of ["OpenClaw", "Ask local", "Realtime", "Live cursor mode", "Transcript enhancement", "Appearance", "Integrations"]) expect(markup).not.toContain(retired);
    }
    const output = renderPanel({ surface: "settings", requestedSection: "Advanced" });
    expect(output).toContain("How to dictate");
    expect(output).toContain("never presses Enter");
    expect(output).not.toContain("<select");
  });
  it("provides a dedicated accessible window move surface", () => {
    expect(renderPanel({ surface: "settings" })).toContain('aria-label="Move VOCO window"');
  });
});

describe("English spelling", () => {
  beforeEach(() => { useStore.setState({ onboardingSpellingConfirmed: false }); });
  const radios = (markup: string) => [...markup.matchAll(/<input type="radio"[^>]*>/g)].map(([input]) => ({
    value: /value="([^"]+)"/.exec(input)?.[1], checked: input.includes("checked"), label: /aria-label="([^"]+)"/.exec(input)?.[1],
  }));

  it("opens setup with the question, British preselected and its sample sentence", () => {
    const markup = renderPanel({ surface: "onboarding", config: { ...config, onboardingCompleted: false, englishSpelling: null } });
    expect(markup).toContain("Which English do you write?");
    expect(markup).toContain('role="radiogroup" aria-labelledby="voco-spelling-title"');
    expect(radios(markup)).toEqual([
      { value: "british", checked: true, label: "British English" },
      { value: "american", checked: false, label: "American English" },
    ]);
    expect(markup).toContain('src="/flags/gb.svg"');
    expect(markup).toContain('src="/flags/us.svg"');
    expect(markup).toContain("<mark>organised</mark>");
    expect(markup).toContain('aria-live="polite"');
    expect(markup).toContain("never changes names or what you mean");
    expect(markup).toContain(">Continue</button>");
    expect(markup).not.toContain("Start test");
  });

  it("keeps an American choice and spells the voice test's sentence in it", () => {
    const american = { ...config, onboardingCompleted: false, englishSpelling: "american" as const };
    expect(radios(renderPanel({ surface: "onboarding", config: american })).find(radio => radio.checked)?.value).toBe("american");
    expect(renderPanel({ surface: "onboarding", config: american })).toContain("<mark>organized</mark>");
    useStore.setState({ onboardingSpellingConfirmed: true });
    const test = renderPanel({ surface: "onboarding", config: american, onStartTest: vi.fn() });
    expect(test).toContain("Try saying “My favorite color is blue.”");
    expect(renderPanel({ surface: "onboarding", config: { ...american, englishSpelling: "british" } }))
      .toContain("Try saying “My favourite colour is blue.”");
  });

  it("offers all three spellings in Settings with what the choice changes", () => {
    const markup = renderPanel({ surface: "settings", config: { ...config, englishSpelling: "as-recognised" } });
    expect(markup).toContain('id="voco-settings-spelling">Spelling</h3>');
    expect(radios(markup).map(({ value, checked }) => [value, checked])).toEqual([
      ["british", false], ["american", false], ["as-recognised", true],
    ]);
    expect(markup).toContain("Changes spelling only, never names or meaning.");
    expect(radios(renderPanel({ surface: "settings", config: { ...config, englishSpelling: null } }))[0]?.checked).toBe(true);
  });

  it("tells someone set up before the choice existed, until they choose, in place of the lens", () => {
    const earlier = renderPanel({ config: { ...config, englishSpelling: null } });
    expect(earlier).toContain("VOCO now spells in British English.");
    expect(earlier).toContain(">Use American English</button>");
    expect(earlier).toContain(">Keep British</button>");
    expect(earlier).not.toContain('class="voco-lens"');
    const chosen = renderPanel({ config: { ...config, englishSpelling: "british" } });
    expect(chosen).not.toContain("VOCO now spells in British English.");
    expect(chosen).toContain('class="voco-lens"');
  });
});

describe("Start at login", () => {
  const loginSwitch = (markup: string) => /<input type="checkbox" role="switch"[^>]*>/.exec(markup)?.[0] ?? null;

  it("has no switch where VOCO can't start at login, as in a source build", () => {
    const markup = renderPanel({ surface: "settings" });
    expect(markup).not.toContain("Start VOCO when you sign in");
    expect(loginSwitch(markup)).toBeNull();
  });

  it("shows the setting as a switch on the main settings page", () => {
    const on = renderPanel({ surface: "settings", loginStartAvailable: true });
    expect(on).toContain(">Startup</h3>");
    expect(on).toContain("<span>Start VOCO when you sign in</span>");
    expect(loginSwitch(on)).toContain('checked=""');
    expect(loginSwitch(on)).toContain('aria-describedby="voco-login-start-helper"');
    expect(on).toContain("VOCO starts without opening a window, ready for your shortcut.");
    const off = renderPanel({ surface: "settings", loginStartAvailable: true, config: { ...config, startAtLogin: false } });
    expect(loginSwitch(off)).not.toContain("checked");
    expect(off).toContain("After you sign in, open VOCO from your app launcher before you dictate.");
    // It waits for setup, and says so.
    const unfinished = renderPanel({ surface: "settings", loginStartAvailable: true, config: { ...config, onboardingCompleted: false } });
    expect(unfinished).toContain("Once you finish setup, VOCO starts when you sign in, without opening a window.");
  });

  it("gives the line to add, and no switch, where the session runs no startup apps", () => {
    const sway = renderPanel({ surface: "settings", loginStartAvailable: true, loginStartByHand: "sway" });
    expect(sway).toContain(">Startup</h3>");
    expect(sway).toContain("Sway runs no startup apps, so VOCO won&#x27;t start when you sign in. To have it ready then, add <code>exec voco</code> to Sway&#x27;s configuration.");
    expect(loginSwitch(sway)).toBeNull();
    expect(sway).not.toContain("Start VOCO when you sign in");
    const hyprland = renderPanel({ surface: "settings", loginStartAvailable: true, loginStartByHand: "hyprland" });
    expect(hyprland).toContain("<code>exec-once = voco</code> to hyprland.conf");
    expect(loginSwitch(hyprland)).toBeNull();
    // A source build starts at no login, whatever it runs in.
    expect(renderPanel({ surface: "settings", loginStartByHand: "sway" })).not.toContain(">Startup</h3>");
  });
});
