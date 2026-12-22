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
      <label title="Above 1 catches fainter bars (missed notes); below 1 is stricter (ghost notes).">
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
      <label title="Leave empty to find the tempo in the music. With exact timing, notes keep their times and only the tempo written in the file changes.">
        Tempo (BPM)
        <input type="number" min={20} max={400} placeholder="find it" value={value.tempo ?? ""}
          onChange={(e) => set({ tempo: e.target.value.trim() === "" ? null : num(e.target.value, 120) })} />
      </label>
      <label className="check" title="Follow slowing down, speeding up and new sections with tempo changes in the file. Off writes one steady tempo. A fixed tempo also turns this off.">
        <input type="checkbox" checked={value.tempo_changes && value.tempo == null} disabled={value.tempo != null}
          onChange={(e) => set({ tempo_changes: e.target.checked })} />
        Follow tempo changes
      </label>
      <label className="check" title="Start the file on the bar line of the first note rather than at the start of the video (which may have an intro).">
        <input type="checkbox" checked={value.trim} onChange={(e) => set({ trim: e.target.checked })} />
        Start the file at the first note
      </label>
      <label className="check" title="Play the melody louder than the rest instead of every note equally loud. Can be changed on the result page too.">
        <input type="checkbox" checked={value.dynamics} onChange={(e) => set({ dynamics: e.target.checked })} />
        Bring out the melody
      </label>
      <label className="check" title="Add a sustain pedal that changes with the harmony. Can be changed on the result page too.">
        <input type="checkbox" checked={value.pedal} onChange={(e) => set({ pedal: e.target.checked })} />
        Add a pedal
      </label>
    </div>
  );
}
