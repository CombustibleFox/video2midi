import type { Grid, Options } from "./api";

const OPTIONS: { value: Grid; label: string; hint: string }[] = [
  { value: "off", label: "Exact", hint: "Keep the times as played" },
  { value: "1/32", label: "Snap to 1/32", hint: "For sheet music; keeps fast notes" },
  { value: "1/16", label: "1/16", hint: "For sheet music; may move fast notes" },
  { value: "1/8", label: "1/8", hint: "For simple rhythms" },
];

/** Whether notes keep their exact times or snap to the beat grid. */
export default function TimingChips({ value, onChange }: { value: Options; onChange: (o: Options) => void }) {
  const current = OPTIONS.find((o) => o.value === value.grid) ?? OPTIONS[0];
  return (
    <div className="timing">
      <div className="chips" role="radiogroup" aria-label="Timing">
        {OPTIONS.map((o) => (
          <button key={o.value} type="button" title={o.hint} role="radio" aria-checked={o.value === current.value}
            className={"chip" + (o.value === current.value ? " on" : "")} onClick={() => onChange({ ...value, grid: o.value })}>
            {o.label}
          </button>
        ))}
      </div>
    </div>
  );
}
