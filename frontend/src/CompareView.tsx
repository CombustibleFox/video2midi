import { useEffect, useMemo, useRef, useState } from "react";
import { NoteOut, Result, viewFrameUrl } from "./api";
import { fmtTime, noteName } from "./notes";
import { useStored } from "./storage";

interface Props {
  jobId: string;
  res: Result;
  /** The piano roll's playhead, in seconds of the MIDI file. */
  time: number;
  playing: boolean;
  /** Track colours, as values. */
  colors: string[];
  onSeek: (t: number) => void;
}

/**
 * The video at the playhead with the MIDI file's notes drawn over it, falling with the video's
 * own bars, so a person can see where the two disagree.
 */
export default function CompareView({ jobId, res, time, playing, colors, onSeek }: Props) {
  const view = res.view;
  const fps = view.fps;
  const offset = res.video_offset;
  const [open, setOpen] = useStored("v2m.compareOpen", { on: true });
  const [outlines, setOutlines] = useState(true);
  const [shown, setShown] = useState<{ n: number; src: string } | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);

  const lastFrame = view.frames > 0 ? view.frames - 1 : Infinity;
  const frameAt = (t: number) => Math.min(lastFrame, Math.max(0, Math.round((t + offset) * fps)));
  const want = frameAt(time);
  const [y0, y1] = view.rows;
  const W = view.width;

  // Load the frame asked for off screen, so the picture never blanks; while one loads, the
  // latest asked for is loaded next (during playback frames are skipped, not queued).
  const wanted = useRef(want);
  wanted.current = want;
  const inFlight = useRef<number | null>(null);
  const tag = `${y0}-${y1}-${W}`;
  useEffect(() => {
    if (!open.on || inFlight.current !== null) return;
    if (shown && shown.n === want) return;
    const load = (n: number) => {
      inFlight.current = n;
      setLoading(true);
      const img = new Image();
      const src = viewFrameUrl(jobId, n, tag);
      img.onload = () => {
        inFlight.current = null;
        setLoading(false);
        setFailed(null);
        setShown({ n, src });
        if (wanted.current !== n) load(wanted.current);
        else if (n + 1 <= lastFrame) new Image().src = viewFrameUrl(jobId, n + 1, tag); // the next step is likely forward
      };
      img.onerror = () => {
        inFlight.current = null;
        setLoading(false);
        setFailed("This frame could not be read from the video.");
      };
      img.src = src;
    };
    load(want);
  }, [want, open.on, jobId, tag, shown, lastFrame]);

  const byPitch = useMemo(() => new Map(view.keys.map((k) => [k.pitch, k])), [view.keys]);

  // notes the detector was unsure of, in time order, to step through
  const doubtful = useMemo(
    () => res.notes.map((note, i) => ({ note, i })).filter(({ note }) => note.doubt?.length).sort((a, b) => a.note.start - b.note.start),
    [res.notes],
  );
  const why = (note: NoteOut) => (note.doubt ?? []).map((d) => res.doubts?.[d] ?? d).join("; ");

  // frame/second steps; , and . step a frame like most video players
  const step = (frames: number) => {
    const n = Math.min(lastFrame, Math.max(0, want + frames));
    onSeek(n / fps - offset + 1e-4);
  };
  useEffect(() => {
    if (!open.on) return;
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (/^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName)) return;
      if (e.key === ",") step(-1);
      else if (e.key === ".") step(1);
      else if (e.key === "o" || e.key === "O") setOutlines((v) => !v);
      else if ((e.key === "n" || e.key === "N") && doubtful.length) jump(e.key === "n" ? 1 : -1);
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  // what to draw: the notes as they stand in the frame shown
  const n = shown?.n ?? want;
  const tf = n / fps - offset; // file time of that frame
  // the doubtful note after (or before) the one at the frame shown, with the bar just above the keys
  const lead = view.speed > 0 ? Math.min(0.5, (view.hit - y0) / view.speed / 3) : 0;
  const atDoubt = doubtful.findIndex(({ note }) => Math.abs(note.start - lead - tf) < 0.5 / fps);
  const jump = (dir: 1 | -1) => {
    const later = doubtful.filter(({ note }) => (dir > 0 ? note.start - lead > tf + 0.5 / fps : note.start - lead < tf - 0.5 / fps));
    const to = dir > 0 ? later[0] : later[later.length - 1];
    if (to) onSeek(Math.max(0, to.note.start - lead) + 1e-4);
  };
  const v = view.speed;
  const reach = v > 0 ? (view.hit - y0) / v : 0; // seconds of music above the keys
  const bars: { note: NoteOut; i: number; x: number; w: number; top: number; bottom: number }[] = [];
  const held: { note: NoteOut; i: number }[] = [];
  if (v > 0) {
    res.notes.forEach((note, i) => {
      if (note.end <= tf || note.start > tf + reach) return;
      const k = byPitch.get(note.pitch);
      if (!k) return;
      const inset = (k.x1 - k.x0) * (k.black ? 0.05 : 0.12);
      const bottom = Math.min(view.hit, view.hit - (note.start - tf) * v);
      const top = Math.max(y0, view.hit - (note.end - tf) * v);
      if (bottom - top >= 1) bars.push({ note, i, x: k.x0 + inset, w: Math.max(2, k.x1 - k.x0 - 2 * inset), top, bottom });
      if (note.start <= tf + 0.5 / fps) held.push({ note, i });
    });
  }
  const color = (note: NoteOut) => colors[note.track] ?? colors[0] ?? "#4cc38a";
  const hand = (note: NoteOut) => res.tracks[note.track]?.name.toLowerCase() ?? "";
  const tip = (note: NoteOut) =>
    `${noteName(note.pitch)}${res.tracks.length > 1 ? ` · ${hand(note)}` : ""} · starts ${fmtTime(note.start)} · ${(note.end - note.start).toFixed(2)} s long` +
    (note.doubt?.length ? `\nWorth checking: ${why(note)}` : "") +
    "\nClick to go to the frame it starts in";
  const font = Math.max(12, W / 80);

  return (
    <details className="clipbox compare" open={open.on} onToggle={(e) => setOpen({ on: (e.target as HTMLDetailsElement).open })}>
      <summary>Compare with the video</summary>
      {open.on && (
        <>
          <ul className="compare-help">
            <li>The picture is the video at the playhead. Your MIDI's notes are drawn on it as <b>outlines</b> that fall with the video's bars.</li>
            <li><span className="good">Bar inside an outline</span>: the note is right. <span className="bad">Bar with no outline</span>: the MIDI missed it. <span className="bad">Empty outline</span>: the MIDI has a note the video doesn't.</li>
            <li>Pick a moment by clicking the piano roll, or step through the video with the buttons (or the <kbd>,</kbd> and <kbd>.</kbd> keys). <kbd>O</kbd> hides the outlines to see the video underneath.</li>
            {doubtful.length > 0 && (
              <li><span className="doubt">Dashed amber outline</span>: a note the detector was unsure of. The ◀ ▶ buttons (or <kbd>N</kbd> and <kbd>Shift</kbd>+<kbd>N</kbd>) go from one to the next; hover it to see why.</li>
            )}
          </ul>

          <div className="compare-tools">
            <button type="button" onClick={() => step(-Math.round(fps))} title="One second back">−1 s</button>
            <button type="button" onClick={() => step(-1)} title="One frame back (,)">◀ Frame</button>
            <span className="clock" aria-live="polite">
              {fmtTime(Math.max(0, tf))} · frame {n}{loading && <span className="muted"> · loading…</span>}
            </span>
            <button type="button" onClick={() => step(1)} title="One frame on (.)">Frame ▶</button>
            <button type="button" onClick={() => step(Math.round(fps))} title="One second on">+1 s</button>
            <span className="spacer" />
            {doubtful.length > 0 && (
              <span className="doubt-nav" title="Notes the detector was unsure of, drawn dashed in amber (N / Shift+N)">
                <button type="button" onClick={() => jump(-1)}>◀</button>
                <span>
                  {atDoubt >= 0 ? `Note to check ${atDoubt + 1} of ${doubtful.length}` : `${doubtful.length} notes to check`}
                </span>
                <button type="button" onClick={() => jump(1)}>▶</button>
              </span>
            )}
            <label className="inline" title="Draw the MIDI notes over the video (O)">
              <input type="checkbox" checked={outlines} onChange={(e) => setOutlines(e.target.checked)} /> Show MIDI notes
            </label>
          </div>

          <div className={"compare-view" + (playing ? " playing" : "")}>
            <svg viewBox={`0 ${y0} ${W} ${y1 - y0}`} style={{ aspectRatio: `${W} / ${y1 - y0}` }} role="img"
              aria-label={`Frame ${n} of the video with ${bars.length} MIDI notes drawn over it`}>
              <rect x={0} y={y0} width={W} height={y1 - y0} fill="#000" />
              {shown && <image href={shown.src} x={0} y={y0} width={W} height={y1 - y0} preserveAspectRatio="none" />}
              {outlines && (
                <g>
                  {held.map(({ note, i }) => {
                    const k = byPitch.get(note.pitch)!;
                    const [a, b] = k.black ? view.black_rows : view.white_rows;
                    return <rect key={`k${i}`} x={k.x0} y={a} width={k.x1 - k.x0} height={b - a} fill={color(note)} opacity={0.55} />;
                  })}
                  {bars.map(({ note, i, x, w, top, bottom }) => (
                    <g key={i} className="mnote" onClick={() => onSeek(note.start + 1e-4)}>
                      <title>{tip(note)}</title>
                      <rect x={x} y={top} width={w} height={bottom - top} fill="transparent" stroke="#000" strokeWidth={5} opacity={0.6} vectorEffect="non-scaling-stroke" />
                      <rect x={x} y={top} width={w} height={bottom - top} fill="transparent" stroke={color(note)} strokeWidth={2.5} vectorEffect="non-scaling-stroke" />
                      {note.doubt?.length ? (
                        <rect x={x - 3} y={top - 3} width={w + 6} height={bottom - top + 6} fill="transparent" stroke="#ffb020" strokeWidth={2.5} strokeDasharray="7 4" vectorEffect="non-scaling-stroke" />
                      ) : null}
                    </g>
                  ))}
                  <line x1={0} x2={W} y1={view.hit} y2={view.hit} stroke="#fff" strokeOpacity={0.35} strokeDasharray="6 6" vectorEffect="non-scaling-stroke" />
                </g>
              )}
            </svg>
            {failed && <p className="notice err compare-failed">{failed}</p>}
          </div>
          <p className="muted small">
            Filled keys: what the MIDI plays at this moment. Dashed line: where the bars meet the keys. Hover an outline to see its note; click it to go to the frame it starts in.
          </p>

        </>
      )}
    </details>
  );
}
