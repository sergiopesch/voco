import type { AudioDeviceOption, DesktopInputStatus, ShortcutDiagnostics } from "@/types";

/** command_binding.rs's lines: where a desktop has no keyboard settings, the
 *  lines that give `voco --toggle` a key, in each file the compositor reads.
 *  VOCO holds Shift while it pastes, so a file's lines together take the key
 *  with Shift held too: a second line, or Hyprland's `ignore_mods`. */
export const BIND_BY_HAND = {
  sway: { where: "Sway's configuration", files: [
    { file: "Sway's configuration", lines: ["bindsym F8 exec voco --toggle", "bindsym Shift+F8 exec voco --toggle"] },
  ] },
  hyprland: { where: "Hyprland's configuration", files: [
    { file: "hyprland.conf", lines: ["bind = , F8, exec, voco --toggle", "bind = SHIFT, F8, exec, voco --toggle"] },
    { file: "hyprland.lua", lines: ['hl.bind("F8", hl.dsp.exec_cmd("voco --toggle"), { ignore_mods = true })'] },
  ] },
} as const;
export type BindByHand = keyof typeof BIND_BY_HAND;

function bindStep(byHand: BindByHand | null): string {
  return byHand
    ? `add ${BIND_BY_HAND[byHand].files.map(({ file, lines }) =>
      `${lines.length === 1 ? "a line" : "lines"} such as ${lines.join(" and ")} to ${file}`).join(", or ")}`
    : "assign the command voco --toggle to a shortcut in your desktop's keyboard settings";
}

/** What the person presses where only their desktop's binding reaches VOCO,
 *  which never learns the key, nor whether they have bound one yet. */
export const BOUND_KEY = "the key you bind to voco --toggle";

/** config.rs's DEFAULT_HOTKEY, for a config that hasn't loaded yet. */
export const DEFAULT_HOTKEY = "Super+X";

/** Many people don't know Super by name, so setup names the key it means. */
export function superKeyHint(hotkey: string): string | null {
  return hotkey.split("+").some((part) => /^\s*(super|cmd|command)\s*$/i.test(part))
    ? "Super is the key with the Windows or logo symbol."
    : null;
}

/** Until VOCO has an answer about these keys. What `last` said of the desktop
 *  rather than of its keys still holds: a tray that isn't there, or Sway. */
export function unknownShortcut(hotkey: string, last?: ShortcutDiagnostics | null): ShortcutDiagnostics {
  return { hotkey, route: null, state: "unknown", detail: "Shortcut availability has not been verified.",
    ...(last ? { byHand: last.byHand ?? null, trayStart: last.trayStart !== false } : null) };
}

export function shortcutPresentation(hotkey: string, observation?: ShortcutDiagnostics | null, desktopInput?: DesktopInputStatus | null) {
  const current = observation && observation.hotkey === hotkey ? observation : unknownShortcut(hotkey, observation);
  const available = current.state === "available" && current.route !== null;
  // Where only a desktop binding reaches VOCO, the saved shortcut isn't the
  // keys the person presses, so nothing names it as theirs.
  const desktopBinding = current.route === "desktop-binding";
  const keys = desktopBinding ? null : hotkey;
  const byHand = current.byHand ?? null;
  const trayStart = current.trayStart !== false;
  const waitsFor = desktopInput?.shortcutWaitsFor;
  const anyApp = !trayStart && waitsFor === "login"
    ? `${desktopInput?.detail} Until then, you can ${bindStep(byHand)}.`
    : `To dictate into other apps, ${trayStart ? "start dictation from the tray or " : ""}${bindStep(byHand)}.`;
  const start = trayStart ? "Start dictation from the tray." : "Shortcut help says how to start dictation.";
  const press = (key: string) => `Click where you want the text, then press ${key}. VOCO's bars move once it is listening.`;
  return {
    available,
    unavailable: current.state === "unavailable",
    /** The keys to show as the shortcut; null where VOCO can't know them. */
    keys,
    /** Sway or Hyprland: a desktop binding is a line of its configuration. */
    byHand,
    instruction: desktopInput?.available === false
      ? `Desktop setup needed. ${desktopInput.detail}`
      : available
      ? `Press ${keys ?? BOUND_KEY} to dictate at your cursor.`
      : desktopBinding
      ? start
      : `Shortcut configured: ${hotkey}. ${start}`,
    /** The notice after Hide to tray: what starts a dictation now. Null while
     *  VOCO doesn't know, and where nothing does yet: setup's last screen or, for
     *  someone who hasn't seen it since the start, Rust's own notice says what it
     *  waits for. */
    ready: available ? press(keys ?? BOUND_KEY)
      : current.state === "unknown" ? null
      : trayStart ? "Click where you want the text, then choose Start dictation in the VOCO tray menu."
      : waitsFor ? null
      : press(BOUND_KEY),
    detail: current.detail,
    // Text is pasted into the focused app whichever route starts dictation.
    setup: current.state === "focus-required"
      ? `The optional VOCO Dictation input source handles this shortcut only in supported text fields. ${anyApp}`
      : available
      // Rust's detail there ends with "or whether you have set one."
      ? desktopBinding ? `If you haven't, ${bindStep(byHand)}.` : null
      // The route's own detail already says how to bind a key.
      : desktopBinding
      ? trayStart ? "You can also start dictation from the tray." : null
      : anyApp,
  };
}

export function microphoneLabel(
  mode: "pending" | "native" | "webkit" | undefined,
  selected: { label: string; name: string } | null | undefined,
  deviceId: string | null,
  devices: AudioDeviceOption[],
): string {
  if (mode === "pending") return "Checking microphone setup";
  // No saved choice records from the system default microphone.
  if (mode === "native") return selected ? selected.label || selected.name : "System default";
  return devices.find((device) => device.deviceId === deviceId)?.label ?? "System default";
}

/** Invalidates outstanding observations without changing shortcut authority. */
export class DiagnosticsRequestGate {
  private generation = 0;
  private alive = true;

  activate() { this.alive = true; }
  invalidate() { this.generation += 1; }
  dispose() { this.alive = false; this.invalidate(); }
  begin() {
    const generation = ++this.generation;
    return () => this.alive && generation === this.generation;
  }
}

/** Structural equality for JSON-shaped IPC data, ignoring key order. */
export function sameJsonValue(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (typeof a !== "object" || typeof b !== "object" || a === null || b === null ||
      Array.isArray(a) !== Array.isArray(b)) return false;
  const left = a as Record<string, unknown>;
  const right = b as Record<string, unknown>;
  const keys = Object.keys(left);
  return keys.length === Object.keys(right).length && keys.every((key) =>
    Object.prototype.hasOwnProperty.call(right, key) && sameJsonValue(left[key], right[key]));
}

/** How long a desktop check may take before VOCO treats it as unanswered. */
export const DIAGNOSTICS_TIMEOUT_MS = 7500;

/** Settles with the operation, or resolves null if `timeoutMs` passes first. */
export async function withTimeout<T>(operation: Promise<T>, timeoutMs: number): Promise<T | null> {
  let timer: ReturnType<typeof setTimeout> | undefined;
  try {
    return await Promise.race([
      operation,
      new Promise<null>((resolve) => { timer = setTimeout(() => resolve(null), timeoutMs); }),
    ]);
  } finally {
    if (timer !== undefined) clearTimeout(timer);
  }
}

/**
 * Runs the launch diagnostics check. If it leaves diagnostics unloaded (timeout,
 * failure or a stale result), setup is reported conservatively and the check is
 * retried exactly once, unless a later refresh loads diagnostics first.
 * Returns a disposer that cancels the pending retry.
 */
export function startLaunchDiagnostics(
  refresh: () => Promise<void>,
  loaded: () => boolean,
  onFailed: () => void,
  retryDelayMs = 2000,
): () => void {
  let disposed = false;
  let retry: ReturnType<typeof setTimeout> | undefined;
  const attempt = async (retryOnFailure: boolean) => {
    await refresh();
    if (disposed || loaded()) return;
    onFailed();
    if (retryOnFailure) {
      retry = setTimeout(() => {
        if (!loaded()) void attempt(false);
      }, retryDelayMs);
    }
  };
  void attempt(true);
  return () => {
    disposed = true;
    if (retry !== undefined) clearTimeout(retry);
  };
}
