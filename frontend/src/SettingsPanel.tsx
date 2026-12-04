import type { Options } from "./api";

interface Props {
  value: Options;
  onChange: (o: Options) => void;
}

const num = (v: string, fallback: number): number => (v.trim() === "" || isNaN(Number(v)) ? fallback : Number(v));

/** The less common options. How hands are split lives in HandsChips. */
export default function SettingsPanel({ value, onChange }: Props) {
  const set = (patch: Partial<Options>) => onChange({ ...value, ...patch });
  const s = value.sensitivity;
  return (
    <div className="grid">
      <label title="Above 1 catches fainter key lighting (missed notes); below 1 is stricter (ghost notes).">
        Sensitivity: {s.toFixed(2)} ({s < 0.95 ? "stricter" : s > 1.05 ? "more notes" : "default"})
        <input type="range" min={0.5} max={2} step={0.05} value={s} onChange={(e) => set({ sensitivity: Number(e.target.value) })} />
      </label>
      <label title="Drop notes shorter than this. Raise it if you get short ghost notes.">
        Shortest note (seconds)
        <input type="number" min={0} max={1} step={0.01} value={value.min_duration} onChange={(e) => set({ min_duration: num(e.target.value, 0.03) })} />
      </label>
      <label title="How different two colours must be to count as separate hands. Lower it if the hands were merged into one track; raise it if one hand was split into several.">
        Colour difference between hands (degrees)
        <input type="number" min={5} max={180} step={5} value={value.hue_tolerance} onChange={(e) => set({ hue_tolerance: num(e.target.value, 30) })} />
      </label>
      <label title="Only convert part of the video, e.g. to skip an intro or an outro.">
        Start at (m:ss)
        <input placeholder="start of video" value={value.start} onChange={(e) => set({ start: e.target.value })} />
      </label>
      <label>
        Stop at (m:ss)
        <input placeholder="end of video" value={value.end} onChange={(e) => set({ end: e.target.value })} />
      </label>
      <label title="The tempo written to the file, so a music program's bars line up. Note timing is the same either way.">
        Tempo written to the file (BPM)
        <input type="number" min={20} max={400} value={value.bpm} onChange={(e) => set({ bpm: num(e.target.value, 120) })} />
      </label>
    </div>
  );
}
