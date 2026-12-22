import { useEffect, useRef, useState, type ReactNode } from "react";
import { errorMessage } from "@/lib/dictationRecovery";
import { setTextSharing, textSharing, type TextSharing as Sharing } from "@/lib/tauri";

/** One text at a time: a second one stood below the window's edge, unseen,
 * when it told the person to open their apps again. */
function helper(on: boolean, kept: boolean, changed: boolean): string {
  if (kept) return "On, because your screen reader needs it.";
  if (changed) return on
    ? "Some apps you have open share their text at once. Where VOCO still can't fix it, close the app and open it again."
    : "Apps you have open still share their text until you close them.";
  return on
    ? "Firefox and other apps that hid their text now share it with the programs you run, which can slow them a little."
    : "VOCO can change words it typed when you say them again, but Firefox and some other apps hide their text from it. This turns on your desktop's accessibility support: apps then share their text with the programs you run, which can slow them a little.";
}

/** The switch itself, for what the desktop says now. */
export function TextSharingSwitch({ sharing, wanted, changed, error, onChoose }: {
  sharing: Sharing;
  /** Where the person moved it, until the desktop has answered. */
  wanted: boolean | null;
  /** Moved since Settings opened, also back again: most open apps haven't noticed. */
  changed: boolean;
  error: string | null;
  onChoose: (on: boolean) => void;
}) {
  const on = wanted ?? sharing.on;
  const kept = sharing.on && sharing.screenReader;
  return (
    <div className="voco-preferences__group">
      <div className="voco-preferences__card voco-preferences__form">
        <label className="voco-field voco-preferences__field-row"><span>Fix text in more apps</span>
          <input type="checkbox" role="switch" checked={on} disabled={kept || wanted !== null} aria-describedby="voco-text-sharing-helper"
            onChange={event => onChoose(event.target.checked)} /></label>
        <p className="voco-preferences__helper" id="voco-text-sharing-helper" aria-live="polite">{helper(on, kept, changed)}</p>
        {error ? <div className="voco-inline-note voco-inline-note--error" role="alert">{error}</div> : null}
      </div>
    </div>
  );
}

/** Lets VOCO fix text through the clipboard in apps that share none of it, off
 * until the person turns it on: it says what that puts at stake. */
export function ClipboardFixSwitch({ on, error, onChoose }: {
  on: boolean;
  error: string | null;
  onChoose: (on: boolean) => void;
}) {
  return (
    <div className="voco-preferences__group">
      <div className="voco-preferences__card voco-preferences__form">
        <label className="voco-field voco-preferences__field-row"><span>Fix text with the clipboard</span>
          <input type="checkbox" role="switch" checked={on} aria-describedby="voco-clipboard-fix-helper"
            onChange={event => onChoose(event.target.checked)} /></label>
        <p className="voco-preferences__helper" id="voco-clipboard-fix-helper">Where an app hides its text, VOCO selects and copies the text before the cursor, up to 16 pages, then pastes the fix. A clipboard history may keep that text. Don’t type until VOCO says it’s done.</p>
        {error ? <div className="voco-inline-note voco-inline-note--error" role="alert">{error}</div> : null}
      </div>
    </div>
  );
}

/** Settings' switch for the desktop's accessibility support. It shows what the
 * desktop says, also when something else changed it, and nothing where there is
 * nothing to switch. `children` are the other ways to fix text. */
export function TextSharing({ children = null }: { children?: ReactNode }) {
  const [sharing, setSharing] = useState<Sharing | null>(null);
  const [wanted, setWanted] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [moved, setMoved] = useState(false);
  const last = useRef<boolean | null>(null);
  function show(now: Sharing | null) {
    if (now && last.current !== null && last.current !== now.on) setMoved(true);
    last.current = now?.on ?? last.current;
    setSharing(now);
  }
  useEffect(() => {
    let left = false;
    const read = () => void textSharing().then(now => {
      if (!left) show(now);
    }, () => {});
    read();
    window.addEventListener("focus", read);
    return () => { left = true; window.removeEventListener("focus", read); };
  }, []);
  async function choose(on: boolean) {
    setWanted(on);
    setError(null);
    try {
      show(await setTextSharing(on));
    } catch (cause) {
      setError(errorMessage(cause));
    }
    setWanted(null);
  }
  if (!sharing && !children) return null;
  return <>
    <h3 className="voco-preferences__group-title">Fixing text</h3>
    {sharing ? <TextSharingSwitch sharing={sharing} wanted={wanted} error={error}
      changed={wanted === null && moved} onChoose={on => void choose(on)} /> : null}
    {children}
  </>;
}
