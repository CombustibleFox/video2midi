import type { Grid, Options } from "./api";

const OPTIONS: { value: Grid; label: string; hint: string }[] = [
  { value: "off", label: "Exact timing", hint: "Notes keep the times they were played at. The file still carries the tempo, so bars line up in a music program." },
  { value: "1/32", label: "Snap to 1/32", hint: "Tidy rhythm for sheet music apps. The finest grid, keeps fast notes." },
  { value: "1/16", label: "1/16", hint: "Tidier, but fast ornaments get nudged." },
  { value: "1/8", label: "1/8", hint: "Very tidy; only for simple rhythms." },
];

/** Whether notes keep their exact times or snap to the beat grid. */
export default function TimingChips({ value, onChange }: { value: Options; onChange: (o: Options) => void }) {
  const current = OPTIONS.find((o) => o.value === value.grid) ?? OPTIONS[0];
  return (
    <div className="timing">
      <div className="chips" role="radiogroup" aria-label="Timing">
        {OPTIONS.map((o) => (
          <button key={o.value} type="button" role="radio" aria-checked={o.value === current.value}
            className={"chip" + (o.value === current.value ? " on" : "")} onClick={() => onChange({ ...value, grid: o.value })}>
            {o.label}
          </button>
        ))}
      </div>
      <p className="muted">{current.hint}</p>
    </div>
  );
}
