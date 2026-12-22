import type { Hands, Options } from "./api";

const OPTIONS: { value: Hands; label: string; hint: string }[] = [
  { value: "colour", label: "By colour", hint: "One track per note colour. Two colours become a left-hand and a right-hand track." },
  { value: "split", label: "Split at a key", hint: "For videos where both hands share a colour: notes below the key go to the left hand." },
  { value: "one", label: "One track", hint: "Ignore colours and put every note on one track." },
];

/** How notes are divided into tracks: the main choice for most videos. */
export default function HandsChips({ value, onChange }: { value: Options; onChange: (o: Options) => void }) {
  const current = OPTIONS.find((o) => o.value === value.hands);
  return (
    <div className="timing">
      <div className="chips" role="radiogroup" aria-label="Hands">
        {OPTIONS.map((o) => (
          <button key={o.value} type="button" role="radio" aria-checked={o.value === value.hands}
            className={"chip" + (o.value === value.hands ? " on" : "")} onClick={() => onChange({ ...value, hands: o.value })}>
            {o.label}
          </button>
        ))}
        {value.hands === "split" && (
          <label className="inline small">
            below
            <input className="note-input" value={value.split_at} aria-label="Split key, for example C4" size={4}
              onChange={(e) => onChange({ ...value, split_at: e.target.value })} />
          </label>
        )}
      </div>
      <p className="muted">{current?.hint}</p>
    </div>
  );
}
