import type { CSSProperties } from "react";
import { useStore } from "@/store/useStore";

const SIGNAL_WEIGHTS = [.45, .65, .85, 1, .85, .65, .45];

/** A level display, not simulated speech. Capture and its lifecycle stay with the owner. */
export function VoiceSignal({ level, active, label = "Microphone signal" }: {
  level: number; active: boolean; label?: string;
}) {
  const value = active && Number.isFinite(level) ? Math.min(1, Math.max(0, level)) : 0;
  // The bars collapse out of sight while nothing records, for a screen reader too.
  return <span className="voco-voice-signal" data-active={active} aria-hidden={!active} role="meter" aria-label={label}
    aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value * 100)}>
    {SIGNAL_WEIGHTS.map((weight, index) =>
      <span key={index} aria-hidden="true" style={{ "--signal": .12 + value * weight * .88 } as CSSProperties} />)}
  </span>;
}

/** Keep capture-frequency updates inside the meter, outside settings and setup. */
export function RecordingVoiceSignal({ active }: { active: boolean }) {
  const level = useStore(state => active ? state.audioLevel : 0);
  return <VoiceSignal level={level} active={active} />;
}
