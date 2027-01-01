import { afterEach, describe, expect, it, vi } from "vitest";
import {
  DEFAULT_HOTKEY,
  DIAGNOSTICS_TIMEOUT_MS,
  DiagnosticsRequestGate,
  microphoneLabel,
  sameJsonValue,
  shortcutPresentation,
  startLaunchDiagnostics,
  superKeyHint,
  unknownShortcut,
  withTimeout,
} from "./shortcutPresentation";
import type { ShortcutDiagnostics } from "@/types";

const available: ShortcutDiagnostics = { hotkey: "Alt+D", route: "evdev", state: "available", detail: "Current keyboard is open." };

describe("the default shortcut", () => {
  it("is Super+X, and setup names the Super key only for a Super chord", () => {
    expect(DEFAULT_HOTKEY).toBe("Super+X");
    for (const hotkey of ["Super+X", "super + x", "Cmd+X", "Ctrl+Super+V"]) {
      expect(superKeyHint(hotkey)).toBe("Super is the key with the Windows or logo symbol.");
    }
    for (const hotkey of ["Alt+D", "Alt+Shift+D", "Ctrl+Shift+S"]) expect(superKeyHint(hotkey)).toBeNull();
  });
});

describe("sameJsonValue", () => {
  it("compares diagnostics payloads structurally, ignoring key order", () => {
    expect(sameJsonValue({ a: 1, b: { c: [1, 2], d: null } }, { b: { d: null, c: [1, 2] }, a: 1 })).toBe(true);
    expect(sameJsonValue({ ...available }, available)).toBe(true);
    expect(sameJsonValue(available, { ...available, state: "unknown" })).toBe(false);
    expect(sameJsonValue({ c: [1, 2] }, { c: [2, 1] })).toBe(false);
    expect(sameJsonValue({ a: 1 }, { a: 1, b: undefined })).toBe(false);
    expect(sameJsonValue([1], { 0: 1 })).toBe(false);
    expect(sameJsonValue({ a: null }, { a: {} })).toBe(false);
  });
});

describe("withTimeout", () => {
  afterEach(() => { vi.useRealTimers(); });

  it("settles with the operation and leaves no timer behind", async () => {
    vi.useFakeTimers();
    await expect(withTimeout(Promise.resolve("ready"), DIAGNOSTICS_TIMEOUT_MS)).resolves.toBe("ready");
    await expect(withTimeout(Promise.reject(new Error("failed")), DIAGNOSTICS_TIMEOUT_MS)).rejects.toThrow("failed");
    expect(vi.getTimerCount()).toBe(0);
  });

  it("resolves null once a stalled operation runs out of time", async () => {
    vi.useFakeTimers();
    let result: string | null | undefined;
    void withTimeout(new Promise<string>(() => {}), DIAGNOSTICS_TIMEOUT_MS).then((value) => { result = value; });
    await vi.advanceTimersByTimeAsync(DIAGNOSTICS_TIMEOUT_MS - 1);
    expect(result).toBeUndefined();
    await vi.advanceTimersByTimeAsync(1);
    expect(result).toBeNull();
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe("shortcut presentation", () => {
  it("does not advertise missing, stale, unknown or route-less readiness", () => {
    for (const observation of [null, unknownShortcut("Alt+D"), { ...available, hotkey: "Alt+X" }, { ...available, route: null }]) {
      const result = shortcutPresentation("Alt+D", observation);
      expect(result.available).toBe(false);
      expect(result.instruction).toContain("Start dictation from the tray");
      expect(result.instruction).not.toContain("Press Alt+D");
    }
  });
  it("presents the IBus input source as an optional shortcut route", () => {
    expect(shortcutPresentation("Alt+D", { ...available, route: "ibus" }).instruction).toBe("Press Alt+D to dictate at your cursor.");
    const focused = shortcutPresentation("Alt+D", { ...available, route: "ibus", state: "focus-required" });
    expect(focused.available).toBe(false);
    expect(focused.setup).toContain("optional VOCO Dictation input source");
    expect(focused.setup).toContain("To dictate into other apps, start dictation from the tray");
  });
  it("points an unavailable shortcut at the tray and voco --toggle", () => {
    const unavailable = shortcutPresentation("Alt+D", null).setup;
    expect(unavailable).toContain("start dictation from the tray");
    expect(unavailable).toContain("voco --toggle");
    expect(unavailable).not.toContain("Input Sources");
    expect(unavailable).toContain("in your desktop's keyboard settings.");
  });
  it("names the compositor's configuration where the desktop has no keyboard settings", () => {
    const unknown = { hotkey: "Alt+D", route: null, state: "unknown", detail: "" } as const;
    expect(shortcutPresentation("Alt+D", { ...unknown, byHand: "sway", trayStart: false }).setup)
      .toBe("To dictate into other apps, add lines such as bindsym F8 exec voco --toggle and bindsym Shift+F8 exec voco --toggle to Sway's configuration.");
    expect(shortcutPresentation("Alt+D", { ...unknown, byHand: "hyprland" }).setup)
      .toBe('To dictate into other apps, start dictation from the tray or add lines such as bind = , F8, exec, voco --toggle and bind = SHIFT, F8, exec, voco --toggle to hyprland.conf, or a line such as hl.bind("F8", hl.dsp.exec_cmd("voco --toggle"), { ignore_mods = true }) to hyprland.lua.');
    expect(shortcutPresentation("Alt+D", { ...unknown, byHand: "sway" }).byHand).toBe("sway");
    expect(shortcutPresentation("Alt+D", unknown).byHand).toBeNull();
  });
  // The GNOME panel's menu has no Start dictation and takes the tray's place, and stock Debian and Fedora GNOME show no tray.
  it("sends nobody to a tray menu that isn't there", () => {
    const none = { ...available, hotkey: "Ctrl+Alt+V", route: null, state: "unavailable", trayStart: false } as const;
    const custom = shortcutPresentation("Ctrl+Alt+V", none);
    expect(custom.instruction).toBe("Shortcut configured: Ctrl+Alt+V. Shortcut help says how to start dictation.");
    expect(custom.setup).toBe("To dictate into other apps, assign the command voco --toggle to a shortcut in your desktop's keyboard settings.");
    expect(custom.ready).toBe("Click where you want the text, then press the key you bind to voco --toggle. VOCO's bars move once it is listening.");
    // Just changed, the shortcut has no answer of its own yet, but the tray is still not there.
    for (const asked of [none, unknownShortcut("Alt+D", none)]) {
      const changed = shortcutPresentation("Alt+D", asked);
      expect(changed.instruction).toBe("Shortcut configured: Alt+D. Shortcut help says how to start dictation.");
      expect(changed.setup).not.toContain("tray");
      // Nothing is known to start a dictation yet, so nothing is called ready.
      expect(changed.ready).toBeNull();
    }
    expect(shortcutPresentation("Alt+D", unknownShortcut("Alt+D", { ...none, byHand: "sway" })).byHand).toBe("sway");
    // Sway's own bar shows VOCO's icon without its menu.
    const sway = shortcutPresentation("Super+X", { ...none, hotkey: "Super+X", route: "desktop-binding", byHand: "sway" });
    expect(sway.instruction).toBe("Shortcut help says how to start dictation.");
    expect(sway.setup).toBeNull();
    // Where the tray's menu can be opened, it is still offered.
    const tray = shortcutPresentation("Super+X", { ...none, hotkey: "Super+X", route: "desktop-binding", trayStart: true });
    expect(tray.instruction).toBe("Start dictation from the tray.");
    expect(tray.setup).toBe("You can also start dictation from the tray.");
  });
  // A fresh package install on Debian 13 or Fedora 44: the panel loads at the next sign-in, and until then nothing takes Super+X.
  it("says what the shortcut waits for where no tray can stand in", () => {
    const none = { ...available, hotkey: "Super+X", route: null, state: "unavailable", trayStart: false } as const;
    const input = { available: true, setupArea: "panel", detail: "Super+X doesn't reach VOCO yet. Sign out and back in." } as const;
    const login = shortcutPresentation("Super+X", none, { ...input, shortcutWaitsFor: "login" });
    expect(login.setup).toBe("Super+X doesn't reach VOCO yet. Sign out and back in. Until then, you can assign the command voco --toggle to a shortcut in your desktop's keyboard settings.");
    // Nothing is ready to try, and VOCO's own notice says what the shortcut waits for.
    expect(login.ready).toBeNull();
    const setup = shortcutPresentation("Super+X", none, { ...input, shortcutWaitsFor: "setup" });
    expect(setup.setup).toBe("To dictate into other apps, assign the command voco --toggle to a shortcut in your desktop's keyboard settings.");
    expect(setup.ready).toBeNull();
    // A tray menu starts a dictation whatever the shortcut waits for.
    expect(shortcutPresentation("Super+X", { ...none, trayStart: true }, { ...input, shortcutWaitsFor: "login" }).ready)
      .toBe("Click where you want the text, then choose Start dictation in the VOCO tray menu.");
  });
  it("advertises the GNOME panel route", () => {
    expect(shortcutPresentation("Alt+D", { ...available, route: "gnome-panel" }).instruction).toBe("Press Alt+D to dictate at your cursor.");
  });
  // On a desktop where no panel can take a chord, the shortcut is whatever key
  // the person bound to voco --toggle: the saved one isn't theirs to press.
  it("names no keys where the desktop's own binding is the shortcut", () => {
    const bound = shortcutPresentation("Super+X", { ...available, hotkey: "Super+X", route: "desktop-binding" });
    expect(bound.available).toBe(true);
    expect(bound.keys).toBeNull();
    expect(bound.instruction).toBe("Press the key you bind to voco --toggle to dictate at your cursor.");
    // The command typed in a terminal reads the same to VOCO, so how to bind a key stays, after "or whether you have set one."
    expect(bound.setup).toBe("If you haven't, assign the command voco --toggle to a shortcut in your desktop's keyboard settings.");
    expect(shortcutPresentation("Super+X", { ...available, hotkey: "Super+X", route: "desktop-binding", byHand: "sway" }).setup)
      .toBe("If you haven't, add lines such as bindsym F8 exec voco --toggle and bindsym Shift+F8 exec voco --toggle to Sway's configuration.");
    const waiting = shortcutPresentation("Super+X", { ...available, hotkey: "Super+X", route: "desktop-binding", state: "unavailable" });
    expect(waiting.unavailable).toBe(true);
    expect(waiting.keys).toBeNull();
    expect(waiting.instruction).not.toContain("Super+X");
    // The route's own detail already says to assign the command.
    expect(waiting.setup).not.toContain("voco --toggle");
    expect(shortcutPresentation("Alt+D", available).keys).toBe("Alt+D");
    expect(shortcutPresentation("Alt+D", null).keys).toBe("Alt+D");
  });
  it("says after Hide to tray only what starts a dictation there", () => {
    const listening = "VOCO's bars move once it is listening.";
    expect(shortcutPresentation("Alt+D", available).ready).toBe(`Click where you want the text, then press Alt+D. ${listening}`);
    expect(shortcutPresentation("Super+X", { ...available, hotkey: "Super+X", route: "desktop-binding" }).ready)
      .toBe(`Click where you want the text, then press the key you bind to voco --toggle. ${listening}`);
    for (const route of ["desktop-binding", null] as const) {
      expect(shortcutPresentation("Alt+D", { ...available, route, state: "unavailable" }).ready)
        .toBe("Click where you want the text, then choose Start dictation in the VOCO tray menu.");
    }
    // Before VOCO's first answer, or once an answer no longer counts, it knows neither.
    for (const asked of [null, unknownShortcut("Alt+D"), unknownShortcut("Alt+D", available)])
      expect(shortcutPresentation("Alt+D", asked).ready).toBeNull();
  });
  it("advertises only the matching verified configured key", () => {
    expect(shortcutPresentation("Alt+D", available).instruction).toBe("Press Alt+D to dictate at your cursor.");
  });
});

it("does not promise dictation when the shortcut works but input setup is missing", () => {
  const result = shortcutPresentation("Alt+D", available, { available: false, detail: "Sign out and back in." });
  expect(result.instruction).toBe("Desktop setup needed. Sign out and back in.");
  expect(result.instruction).not.toContain("Press Alt+D");
});

describe("diagnostics request ownership", () => {
  it("rejects an older deferred response after a newer request", async () => {
    const gate = new DiagnosticsRequestGate();
    const first = gate.begin();
    const second = gate.begin();
    await Promise.resolve();
    expect(first()).toBe(false);
    expect(second()).toBe(true);
  });
  it("invalidates a request across config changes even when the key returns to its old value", () => {
    const gate = new DiagnosticsRequestGate();
    const original = gate.begin();
    gate.invalidate(); // Save admission, before the authoritative config response.
    gate.invalidate(); // Another config revision restoring the original key.
    expect(original()).toBe(false);
    expect(gate.begin()()).toBe(true);
  });
  it("does not revive prior requests after unmount and remount", () => {
    const gate = new DiagnosticsRequestGate();
    const original = gate.begin();
    gate.dispose();
    gate.activate();
    expect(original()).toBe(false);
    expect(gate.begin()()).toBe(true);
  });
});

describe("launch diagnostics", () => {
  afterEach(() => { vi.useRealTimers(); });

  function launch(results: boolean[]) {
    let loaded = false;
    const refresh = vi.fn(async () => { loaded = results.shift() ?? false; });
    const onFailed = vi.fn();
    const dispose = startLaunchDiagnostics(refresh, () => loaded, onFailed);
    return { refresh, onFailed, dispose, load: () => { loaded = true; } };
  }

  it("reports nothing when the first check loads", async () => {
    vi.useFakeTimers();
    const run = launch([true]);
    await vi.runAllTimersAsync();
    expect(run.refresh).toHaveBeenCalledTimes(1);
    expect(run.onFailed).not.toHaveBeenCalled();
  });

  it("reports a failed check and retries it exactly once", async () => {
    vi.useFakeTimers();
    const run = launch([false, false]);
    await vi.advanceTimersByTimeAsync(0);
    expect(run.onFailed).toHaveBeenCalledTimes(1);
    expect(run.refresh).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1999);
    expect(run.refresh).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(1);
    expect(run.refresh).toHaveBeenCalledTimes(2);
    await vi.runAllTimersAsync();
    expect(run.refresh).toHaveBeenCalledTimes(2);
    expect(run.onFailed).toHaveBeenCalledTimes(2);
  });

  it("skips the retry once another refresh has loaded diagnostics", async () => {
    vi.useFakeTimers();
    const run = launch([false]);
    await vi.advanceTimersByTimeAsync(0);
    run.load();
    await vi.runAllTimersAsync();
    expect(run.refresh).toHaveBeenCalledTimes(1);
  });

  it("cancels the retry when disposed", async () => {
    vi.useFakeTimers();
    const run = launch([false]);
    await vi.advanceTimersByTimeAsync(0);
    run.dispose();
    await vi.runAllTimersAsync();
    expect(run.refresh).toHaveBeenCalledTimes(1);
  });
});

describe("microphone footer", () => {
  it("uses only the approved native identity, never the browser default", () => {
    const source = { label: "Remapped voco_test_sink_long.monitor", name: "source" };
    expect(microphoneLabel("native", source, null, [])).toBe(source.label);
    expect(microphoneLabel("native", null, null, [])).toBe("System default");
    expect(microphoneLabel("pending", source, null, [])).toBe("Checking microphone setup");
    expect(microphoneLabel("webkit", source, null, [])).toBe("System default");
  });
});
