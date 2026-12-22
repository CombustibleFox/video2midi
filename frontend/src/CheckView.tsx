import { useEffect, useRef, useState } from "react";
import { getKeyboard, imageUrl, JobState, KeyboardInfo, Options, searchKeyboard } from "./api";
import ClipDownload from "./ClipDownload";
import HandsChips from "./HandsChips";
import TimingChips from "./TimingChips";
import { fmtTime, noteName } from "./notes";
import SettingsPanel from "./SettingsPanel";
import { refreshJob } from "./useJob";

interface Props {
  job: JobState;
  options: Options;
  onOptions: (o: Options) => void;
  octave: number;
  onOctave: (n: number) => void;
  onConvert: () => void;
  onBack: () => void;
}

const LABELS = 26; // image pixels below the keyboard for the C labels
const sentence = (t: string) => t[0].toUpperCase() + t.slice(1) + (t.endsWith(".") ? "" : ".");

export default function CheckView({ job, options, onOptions, octave, onOctave, onConvert, onBack }: Props) {
  const [info, setInfo] = useState<KeyboardInfo | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [whole, setWhole] = useState(false);
  const [drag, setDrag] = useState<[number, number] | null>(null);
  const svg = useRef<SVGSVGElement>(null);
  const busy = job.status === "finding";
  const pct = Math.round((job.progress ?? 0) * 100);

  useEffect(() => {
    if (busy || !job.has_image) return;
    getKeyboard(job.id).then(setInfo).catch((e) => setError(e.message));
  }, [job.id, job.version, busy, job.has_image]);

  if (!info) return <div className="card">{error ? <p className="notice err">{error}</p> : <p className="muted">Loading…</p>}</div>;

  const kb = info.keyboard;
  const W = info.image.width, H = info.image.height;
  const crop = kb && !whole;
  const y0 = crop ? Math.max(0, kb.top - (kb.bottom - kb.top)) : 0;
  const y1 = crop ? kb.bottom + LABELS : kb ? Math.max(H, kb.bottom + LABELS) : H;
  const font = Math.max(11, W / 100);

  const toImageY = (clientY: number) => {
    const r = svg.current!.getBoundingClientRect();
    return Math.round(y0 + ((clientY - r.top) / r.height) * (y1 - y0));
  };
  const mark = async (rows: [number, number] | null) => {
    setError(null);
    try {
      await searchKeyboard(job.id, rows);
      refreshJob();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const whites = kb ? kb.keys.filter((k) => !k.black).length : 0;
  const keys = kb?.keys ?? [];
  const low = keys.length ? noteName(keys[0].note + 12 * octave) : "";
  const high = keys.length ? noteName(keys[keys.length - 1].note + 12 * octave) : "";
  const v = info.video;

  return (
    <div className="card">
      <h2>{kb ? "Does this look right?" : "Where is the keyboard?"}</h2>
      {kb ? (
        <p className="muted">
          Every key has a small box where its colour is read: green on white keys, pink on black keys. The labels under the keyboard name each C.
        </p>
      ) : (
        <p className="notice err" role="alert">
          {sentence(info.error || "no keyboard found")} Drag across the keyboard in the picture to show where it is.
        </p>
      )}

      <ul className="facts">
        {kb && <li><b>{keys.length}</b> keys ({whites} white + {keys.length - whites} black)</li>}
        {kb && <li><b>{low}</b> to <b>{high}</b></li>}
        {kb && kb.confidence < 0.9 && <li className="warn" title="The pattern of black keys did not fully match a piano">Unsure about note names ({Math.round(kb.confidence * 100)}% match)</li>}
        {v.width && <li>{v.width}×{v.height} · {v.fps?.toFixed(0)} fps · {fmtTime(v.duration ?? 0)}</li>}
      </ul>

      <div className={"kbview" + (busy ? " busy" : "")}>
        <svg ref={svg} viewBox={`0 ${y0} ${W} ${y1 - y0}`} preserveAspectRatio="none" style={{ aspectRatio: `${W} / ${y1 - y0}` }}
          role="img" aria-label="A frame of the video with the detected keys drawn on it. Drag across the keyboard to mark where it is."
          onPointerDown={(e) => {
            if (busy) return;
            e.currentTarget.setPointerCapture(e.pointerId);
            const y = toImageY(e.clientY);
            setDrag([y, y]);
          }}
          onPointerMove={(e) => drag && setDrag([drag[0], toImageY(e.clientY)])}
          onPointerUp={() => {
            if (!drag) return;
            const [a, b] = [Math.min(...drag), Math.max(...drag)];
            setDrag(null);
            if (b - a >= 8) mark([Math.max(0, a), Math.min(H, b)]);
          }}>
          <rect x={0} y={y0} width={W} height={y1 - y0} fill="#111" />
          <image href={imageUrl(job.id, info.image.version)} x={0} y={0} width={W} height={H} preserveAspectRatio="none" />
          {kb && (
            <g fill="none" vectorEffect="non-scaling-stroke">
              <rect x={kb.left} y={kb.top} width={kb.right - kb.left} height={kb.bottom - kb.top} stroke="#ff4d4d" strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
              {keys.map((k) => {
                const [a, b] = k.black ? kb.black_rows : kb.white_rows;
                return <rect key={k.note} x={k.x0} y={a} width={Math.max(1, k.x1 - k.x0)} height={Math.max(1, b - a)}
                  stroke={k.black ? "#ff4dff" : "#18c718"} strokeWidth={1.5} vectorEffect="non-scaling-stroke" />;
              })}
              {keys.filter((k) => (k.note + 12 * octave) % 12 === 0).map((k) => (
                <text key={k.note} x={(k.x0 + k.x1) / 2} y={kb.bottom + font + 4} fontSize={font} textAnchor="middle" className="clabel">
                  {noteName(k.note + 12 * octave)}
                </text>
              ))}
            </g>
          )}
          {info.rows && !drag && (
            <rect x={1} y={info.rows[0]} width={W - 2} height={info.rows[1] - info.rows[0]} fill="none" stroke="#3af" strokeWidth={2}
              strokeDasharray="6 4" vectorEffect="non-scaling-stroke" />
          )}
          {drag && (
            <rect x={1} y={Math.min(...drag)} width={W - 2} height={Math.abs(drag[1] - drag[0])} fill="rgba(51,170,255,.18)" stroke="#3af"
              strokeWidth={2} vectorEffect="non-scaling-stroke" />
          )}
        </svg>
        {busy && (
          <div className="kbbusy" role="status">
            <span>Looking for the keyboard…{pct > 0 && ` ${pct}%`}</span>
            <div className="track" role="progressbar" aria-label="Looking for the keyboard" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
              <div className="fill" style={{ width: `${pct}%` }} />
            </div>
          </div>
        )}
      </div>
      <div className="row between">
        <span className="muted small">
          {kb ? "Wrong place? Drag across the keyboard in the picture to show where it is." : "Drag from the top of the black keys down to the bottom of the white keys."}
        </span>
        <span className="row">
          {info.rows && <button type="button" className="link" disabled={busy} onClick={() => mark(null)}>Search the whole picture again</button>}
          {kb && (
            <label className="inline small">
              <input type="checkbox" checked={whole} onChange={(e) => setWhole(e.target.checked)} /> Whole frame
            </label>
          )}
        </span>
      </div>

      {kb && (
        <div className="octave">
          <strong>Pitch</strong>
          <span className="muted">The C nearest the middle of the keyboard is taken as middle C (C4). If the result is an octave off, shift it:</span>
          <span className="row">
            <button type="button" onClick={() => onOctave(Math.max(-4, octave - 1))} aria-label="One octave lower">− Octave</button>
            <span className="clock">{octave === 0 ? "no shift" : `${octave > 0 ? "+" : ""}${octave} octave${Math.abs(octave) > 1 ? "s" : ""}`}</span>
            <button type="button" onClick={() => onOctave(Math.min(4, octave + 1))} aria-label="One octave higher">+ Octave</button>
          </span>
        </div>
      )}

      <div className="timing-row">
        <strong>Hands</strong>
        <HandsChips value={options} onChange={onOptions} />
      </div>
      <div className="timing-row">
        <strong>Timing</strong>
        <TimingChips value={options} onChange={onOptions} />
      </div>

      {error && <p className="notice err" role="alert">{error}</p>}
      <div className="row">
        <button className="primary big" disabled={!kb || busy} onClick={onConvert}>Looks right — convert →</button>
        <button type="button" className="link" onClick={onBack}>← Choose a different video</button>
      </div>

      <details>
        <summary>More options</summary>
        <SettingsPanel value={options} onChange={onOptions} />
      </details>
      <ClipDownload jobId={job.id} />
    </div>
  );
}
