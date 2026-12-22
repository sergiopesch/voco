import { useEffect, useRef, useState } from "react";
import { errorMessage } from "@/lib/dictationRecovery";
import { setTextSharing, textSharing, type TextSharing as Sharing } from "@/lib/tauri";

/** The switch itself, for what the desktop says now. */
export function TextSharingSwitch({ sharing, wanted, changed, error, onChoose }: {
  sharing: Sharing;
  /** Where the person moved it, until the desktop has answered. */
  wanted: boolean | null;
  /** Moved since Settings opened: open apps haven't noticed yet. */
  changed: boolean;
  error: string | null;
  onChoose: (on: boolean) => void;
}) {
  const on = wanted ?? sharing.on;
  const kept = sharing.on && sharing.screenReader;
  return <>
    <h3 className="voco-preferences__group-title">Fixing text</h3>
    <div className="voco-preferences__group">
      <div className="voco-preferences__card voco-preferences__form">
        <label className="voco-field voco-preferences__field-row"><span>Fix text in more apps</span>
          <input type="checkbox" role="switch" checked={on} disabled={kept || wanted !== null} aria-describedby="voco-text-sharing-helper"
            onChange={event => onChoose(event.target.checked)} /></label>
        <p className="voco-preferences__helper" id="voco-text-sharing-helper">{kept
          ? "On, because your screen reader needs it."
          : on ? "Firefox and other apps that hid their text now share it with the programs you run, which can slow them a little."
          : "Firefox and some other apps hide their text, so VOCO can't fix it there. This turns on your desktop's accessibility support: apps then share their text with the programs you run, which can slow them a little."}</p>
        {changed ? <p className="voco-preferences__helper" role="status">Close your open apps and open them again for this to take effect.</p> : null}
        {error ? <div className="voco-inline-note voco-inline-note--error" role="alert">{error}</div> : null}
      </div>
    </div>
  </>;
}

/** Settings' switch for the desktop's accessibility support. It shows what the
 * desktop says, also when something else changed it, and nothing where there is
 * nothing to switch. */
export function TextSharing() {
  const [sharing, setSharing] = useState<Sharing | null>(null);
  const [wanted, setWanted] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const opened = useRef<boolean | null>(null);
  useEffect(() => {
    let left = false;
    const read = () => void textSharing().then(now => {
      if (left) return;
      opened.current ??= now?.on ?? null;
      setSharing(now);
    }, () => {});
    read();
    window.addEventListener("focus", read);
    return () => { left = true; window.removeEventListener("focus", read); };
  }, []);
  async function choose(on: boolean) {
    setWanted(on);
    setError(null);
    try {
      setSharing(await setTextSharing(on));
    } catch (cause) {
      setError(errorMessage(cause));
    }
    setWanted(null);
  }
  if (!sharing) return null;
  return <TextSharingSwitch sharing={sharing} wanted={wanted} error={error}
    changed={wanted === null && opened.current !== null && opened.current !== sharing.on} onChoose={on => void choose(on)} />;
}
