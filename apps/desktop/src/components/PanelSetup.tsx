import { useEffect, useRef, useState } from "react";
import { enableGnomePanel, getPanelSetupStatus, openExternalUrl } from "@/lib/tauri";
import type { PanelSetupStatus } from "@/lib/tauri";
import { errorMessage } from "@/lib/dictationRecovery";

const unavailable: PanelSetupStatus = { status: "unavailable", canEnable: false,
  detail: "Panel status is unavailable. The shortcut that starts a dictation also stops it, and VOCO opens from the app menu." };

/** `note` stands in for the panel's own status line. */
export function PanelSetup({ disabled = false, note = null }: { disabled?: boolean; note?: string | null }) {
  const [status, setStatus] = useState<PanelSetupStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [notOpened, setNotOpened] = useState<string | null>(null);
  const pending = useRef(false);
  const mounted = useRef(false);
  useEffect(() => {
    mounted.current = true;
    let alive = true;
    void getPanelSetupStatus().then(value => {
      if (alive) setStatus(value);
    }).catch(() => { if (alive) setStatus(unavailable); });
    return () => { alive = false; mounted.current = false; };
  }, []);
  // The button stays enabled while it runs so keyboard focus never falls to
  // the page; `pending` blocks a second check.
  async function check(enable: boolean) {
    if (disabled || pending.current) return;
    pending.current = true;
    setBusy(true);
    try {
      const value = await (enable ? enableGnomePanel() : getPanelSetupStatus());
      if (mounted.current) setStatus(value);
    } catch { if (mounted.current) setStatus(unavailable); }
    finally { pending.current = false; if (mounted.current) setBusy(false); }
  }
  return <div className="voco-panel-setup" role="group" aria-label="Panel setup">
    <p role="status">{note ?? status?.detail ?? "Checking your panel…"}</p>
    {status?.url ?
      <button className="voco-button voco-button--secondary" disabled={disabled}
        onClick={() => void openExternalUrl(status.url!).then(() => setNotOpened(null), error => setNotOpened(errorMessage(error)))}>
        Get the VOCO panel
      </button> : null}
    {status && !["active", "other-desktop", "unsupported"].includes(status.status) ?
      <button className="voco-button voco-button--ghost" disabled={disabled}
        onClick={() => void check(status.canEnable)}>
        {busy ? "Checking panel…" : status.canEnable ? "Enable live panel" : "Check panel again"}
      </button> : null}
    {notOpened ? <p className="voco-inline-note voco-inline-note--error" role="alert">{notOpened}</p> : null}
  </div>;
}
