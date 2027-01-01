export type UpdateChannel = "stable" | "beta";
/** Only chooses which update instructions Settings shows. */
export type InstallChannel = "github-release" | "source";
/** How the speech worker spells words British and American English spell
 * differently. It changes spelling only. */
export type EnglishSpelling = "british" | "american" | "as-recognised";

export interface AppConfig {
  hotkey: string;
  selectedMic: string | null;
  onboardingCompleted: boolean;
  /** Start VOCO when the user signs in, once setup is complete; on until they
   * turn it off. Only the packages and the snap can. */
  startAtLogin: boolean;
  updateChannel: UpdateChannel;
  automaticUpdateChecks: boolean;
  installChannel: InstallChannel;
  /** null until someone chooses; dictation then spells British. */
  englishSpelling: EnglishSpelling | null;
  /** Names and terms dictation writes as listed; empty until the user adds one. */
  myWords: string[];
  /** The versions of entries the user taught VOCO, the way it heard them. */
  myWordsHeard: HeardVersion[];
}

/** The settings to save, or how to make them from the settings as they are
 * saved then, for a value that is saved whole. */
export type ConfigPatch = Partial<AppConfig> | ((saved: AppConfig) => Partial<AppConfig>);

/** What the recognizer wrote when the user said an entry, and the entry, or
 * the one word of it, dictation writes instead. */
export interface HeardVersion {
  heard: string;
  writes: string;
}

export interface ConfigSnapshot {
  revision: number;
  config: AppConfig;
}

export type DictationStatus = "idle" | "starting" | "recording" | "processing" | "error";

export type CursorDeliveryState = "inactive" | "owned";

/** "" means desktop-input diagnostics have not loaded yet; the tray shows its
 * initializing presentation for it, not setup needed. */
export type CursorSetupState = "ready" | "not-enabled" | "";

export type AppSurface = "hidden" | "onboarding" | "settings" | "popover" | "review";

export interface AudioDeviceOption {
  deviceId: string;
  label: string;
}

export interface ReleaseInfo {
  version: string;
  name: string;
  url: string;
  publishedAt: string | null;
  prerelease: boolean;
}

export type UpdateCheckStatus =
  | "idle"
  | "checking"
  | "up-to-date"
  | "available"
  | "error";

export interface UpdateCheckState {
  status: UpdateCheckStatus;
  currentVersion: string | null;
  latestRelease: ReleaseInfo | null;
  lastCheckedAt: string | null;
  error: string | null;
}

export interface CachedUpdateCheck {
  channel: UpdateChannel;
  state: UpdateCheckState;
}

export interface InsertionSupport {
  available: boolean;
  requiredCommands: string[];
  missingCommands: string[];
  detail: string;
}

export interface ShortcutDiagnostics {
  hotkey: string;
  /** `desktop-binding`: no panel can take a chord here, so the shortcut is the
   * key the person binds to `voco --toggle` in their desktop. VOCO never
   * learns that key, and `hotkey` isn't it. */
  route: "ibus" | "global-shortcut" | "evdev" | "gnome-panel" | "gnome-shortcut" | "desktop-binding" | null;
  state: "available" | "focus-required" | "unavailable" | "unknown";
  detail: string;
  /** Sway or Hyprland, which have no keyboard settings: a key for
   * `voco --toggle` is a line in the compositor's configuration there. */
  byHand?: "sway" | "hyprland" | null;
  /** False where no tray menu can offer Start dictation: the GNOME panel took
   * the tray's place, or nothing here shows VOCO's tray menu. */
  trayStart?: boolean;
}

export interface DesktopInputStatus {
  available: boolean;
  detail: string;
  /** Recommendation only: the GNOME Wayland companion is missing or outdated, so
   * the shortcut may also reach the focused app. It never blocks recording. */
  setupArea?: "panel" | "portal";
  /** Set while the shortcut reaches nothing at all: "login" when an enabled
   * panel only has to load at the next sign-in, "setup" when the person still
   * has something to do. Absent once pressing it toggles. */
  shortcutWaitsFor?: "login" | "setup";
}

/** Recording prerequisites only; each paste targets whatever has focus then. */
export interface DesktopPasteStatus {
  enabled: boolean;
  available: boolean;
  streamingEnabled: boolean;
  detail: string;
  /** The snap was updated under this VOCO, and only a restart helps. */
  updated?: boolean;
}

export interface RuntimeDiagnostics {
  desktopInput?: DesktopInputStatus;
  desktopPaste?: { enabled: boolean; available: boolean; detail: string };
  shortcut: ShortcutDiagnostics;
  sessionType: "wayland" | "x11-or-other";
  typeSimulation: InsertionSupport;
  clipboard: InsertionSupport;
  ibusShortcut: IbusShortcutStatus;
}

/** The optional IBus input source only takes the dictation shortcut. */
export interface IbusShortcutStatus {
  available: boolean;
  setupState:
    | "ready"
    | "not-enabled"
    | "not-installed"
    | "runtime-unavailable"
    | "incompatible"
    | "error";
  detail: string;
  error: string | null;
}

/** A Chromium exact-field receipt: only a matching receipt proves that the
 * field took the text. */
export interface BrowserFieldStatus {
  available: boolean;
  ready: boolean;
  setupState: "ready" | "safety-disabled";
  detail: string;
  sessionId: number | null;
  engineActive: boolean;
  focusLost: boolean;
  progressiveCommitActive: boolean;
  committedCharacterCount: number;
  ownershipIntact: boolean;
  finalizationOutcome: "uncertain" | null;
  error: string | null;
}

export type MicrophonePermission = "unknown" | "granted" | "denied";

export interface RuntimeStatusSnapshot {
  epoch: number;
  revision: number;
  runtimeInitialized: boolean;
  configurationError: boolean;
  microphoneReady: boolean;
  microphonePermission: MicrophonePermission;
  nativeMicrophoneReady?: boolean | null;
  dictationStatus: DictationStatus;
  dictationSessionId?: number;
  soundCheckOpen: boolean;
  cursorDelivery: CursorDeliveryState;
  cursorRequired: boolean;
  cursorSetupState: CursorSetupState;
}
