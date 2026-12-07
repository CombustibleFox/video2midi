import { useEffect, useRef, useState } from "react";
import { frameUrl, NoteOut, Result, setSpot, Spot } from "./api";
import { fmtTime, noteName } from "./notes";
import { Player } from "./player";

interface Props {
  jobId: string;
  res: Result;
  onResult: (r: Result) => void;
  onSeek: (t: number) => void;
}

const BEFORE = 1.0; // seconds of music played before a spot when listening to it
const LENGTH = 3.0; // seconds played in all

/** The notes with a spot's notes started as `choice` says. */
function withChoice(notes: NoteOut[], spot: Spot, choice: Spot["choice"]): NoteOut[] {
  const now = spot.choice === "together" ? spot.apart.map(() => spot.together) : spot.apart;
  const want = choice === "together" ? spot.apart.map(() => spot.together) : spot.apart;
  return notes.map((n) => {
    const i = spot.pitches.findIndex((p, k) => p === n.pitch && Math.abs(now[k] - n.start) < 1e-3);
    return i < 0 ? n : { ...n, start: want[i], end: Math.max(n.end, want[i] + 0.01) };
  });
}

/** Chords the video shows starting a little unevenly: listen to both ways and pick one. */
export default function SpotsPanel({ jobId, res, onResult, onSeek }: Props) {
  const [open, setOpen] = useState<number | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const player = useRef<Player | null>(null);
  useEffect(() => () => player.current?.stop(), []);

  if (!res.spots.length) return null;
  const settled = res.spots.filter((s) => s.choice === "together").length;

  const listen = async (spot: Spot, choice: Spot["choice"]) => {
    player.current?.stop();
    const from = Math.max(0, spot.time - BEFORE);
    const notes = withChoice(res.notes, spot, choice).filter((n) => n.start < from + LENGTH);
    const p = new Player(notes.map((n) => ({ ...n, end: Math.min(n.end, from + LENGTH) })), from + LENGTH);
    player.current = p;
    await p.play(from, new Set());
  };

  const pick = async (spot: Spot, choice: Spot["choice"]) => {
    if (spot.choice === choice) return;
    setBusy(spot.id);
    setError(null);
    try {
      onResult(await setSpot(jobId, spot.id, choice));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <details className="clipbox spots" open>
      <summary>
        Check {res.spots.length} chord{res.spots.length > 1 ? "s" : ""} the video isn't sure about
        {settled > 0 && <span className="muted"> · {settled} set to together</span>}
      </summary>
      <p className="muted small">
        In these chords the keys light up a frame or two apart. That can be a chord rolled on purpose, or one struck
        together that the video shows unevenly. Listen to both and pick; the MIDI file changes straight away.
      </p>
      {error && <p className="notice err">{error}</p>}
      <ul className="spot-list">
        {res.spots.map((s) => {
          const order = s.pitches.map((p, i) => [p, s.apart[i]] as const).sort((a, b) => a[1] - b[1] || a[0] - b[0]);
          const late = s.apart.map((t) => Math.round((t - Math.min(...s.apart)) * 1000));
          return (
            <li key={s.id} className={"spot" + (s.choice === "together" ? " together" : "")}>
              <div className="spot-row">
                <button type="button" className="link" onClick={() => { onSeek(Math.max(0, s.time - 1)); setOpen(open === s.id ? null : s.id); }}
                  title="Show it in the piano roll and the video">
                  {fmtTime(s.time)}
                </button>
                <span className="spot-notes">
                  {order.map(([p, t]) => (
                    <span key={p} title={`${Math.round((t - Math.min(...s.apart)) * 1000)} ms after the first`}>
                      {noteName(p)}
                      {t > Math.min(...s.apart) + 1e-3 && <sup>+{Math.round((t - Math.min(...s.apart)) * 1000)}</sup>}
                    </span>
                  ))}
                </span>
                <span className="spacer" />
                <span className="seg" role="radiogroup" aria-label={`Chord at ${fmtTime(s.time)}`}>
                  {(["apart", "together"] as const).map((c) => (
                    <span key={c} className="seg-item">
                      <button type="button" className="icon" onClick={() => listen(s, c)} aria-label={`Listen: ${c === "apart" ? "as in the video" : "together"}`}>▶</button>
                      <button type="button" role="radio" aria-checked={s.choice === c} className={"chip" + (s.choice === c ? " on" : "")}
                        disabled={busy === s.id} onClick={() => pick(s, c)}>
                        {c === "apart" ? "As in the video" : "Together"}
                      </button>
                    </span>
                  ))}
                </span>
              </div>
              {open === s.id && (
                <div className="spot-frames">
                  <figure>
                    <img src={frameUrl(jobId, s.video_time)} alt={`The video as the first key lights up, at ${fmtTime(s.video_time)}`} />
                    <figcaption className="muted small">First key lights up</figcaption>
                  </figure>
                  <figure>
                    <img src={frameUrl(jobId, s.video_time + Math.max(...late) / 1000)} alt="The video as the last key lights up" />
                    <figcaption className="muted small">Last key lights up (+{Math.max(...late)} ms)</figcaption>
                  </figure>
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </details>
  );
}
