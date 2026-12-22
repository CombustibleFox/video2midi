import { useEffect, useState } from "react";
import { getLive, getLivePicture, LiveMarks, LiveState } from "./api";
import { fmtTime } from "./notes";

const POLL = 350; // ms
const MAX_HEIGHT = 440; // pixels, of the picture

/** The frame being read with the bars and keys matched in it, and how far the conversion is. */
export default function LivePreview({ jobId }: { jobId: string }) {
  const [state, setState] = useState<LiveState | null>(null);
  const [shot, setShot] = useState<{ url: string; marks: LiveMarks } | null>(null);

  useEffect(() => {
    let stop = false;
    let timer = 0;
    let shown = -1;
    let loading = false;
    let url = "";
    const show = async (frame: number) => {
      const { picture, marks } = await getLivePicture(jobId, frame);
      if (stop) return;
      const next = URL.createObjectURL(picture);
      const img = new Image();
      img.src = next;
      await img.decode().catch(() => undefined); // off screen, so the one shown never blanks
      if (stop) return URL.revokeObjectURL(next);
      setShot({ url: next, marks });
      URL.revokeObjectURL(url);
      url = next;
      shown = frame;
    };
    const poll = async () => {
      try {
        const s = await getLive(jobId);
        if (stop) return;
        setState(s);
        if (s.frame > 0 && s.frame !== shown && !loading) {
          loading = true;
          show(s.frame).catch(() => undefined).finally(() => { loading = false; });
        }
      } catch {
        /* not started yet, or finished: keep what is shown */
      }
      if (!stop) timer = window.setTimeout(poll, POLL);
    };
    poll();
    return () => { stop = true; window.clearTimeout(timer); URL.revokeObjectURL(url); };
  }, [jobId]);

  const left = state ? Math.max(0, (state.end - state.time) / (state.rate || 1)) : 0;

  return (
    <div className="live" aria-live="off">
      {shot && (
        <div className="live-frame" style={{ maxWidth: (MAX_HEIGHT * shot.marks.width) / shot.marks.height }}>
          <img src={shot.url} alt="The video, with each bar and the key it reaches marked" />
          <Marks {...shot.marks} />
        </div>
      )}
      <p className="muted small live-stats">
        {state ? (
          <>
            <b>{state.count}</b> note{state.count === 1 ? "" : "s"} · {fmtTime(Math.max(0, state.time - state.start))} of {fmtTime(state.end - state.start)}
            {state.reading && state.rate > 0 && <> · about {fmtClock(left)} left</>}
          </>
        ) : "Starting…"}
      </p>
    </div>
  );
}

const fmtClock = (s: number) => (s < 60 ? `${Math.max(1, Math.round(s))} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`);

function Marks({ width, height, line, bars, keys }: LiveMarks) {
  return (
    <svg viewBox={`0 0 ${width} ${height}`} aria-hidden="true">
      <line className="line" x1={0} x2={width} y1={line} y2={line} />
      {bars.map(([x0, x1, y0, y1, atKeys], i) => (
        <g key={i} className={atKeys ? "bar at-keys" : "bar"}>
          <rect className="edge" x={x0} y={y0} width={x1 - x0} height={y1 - y0} />
          <rect x={x0} y={y0} width={x1 - x0} height={y1 - y0} />
        </g>
      ))}
      {keys.map(([x0, x1, y0, y1, name]) => (
        <g key={name} className="key">
          <rect x={x0} y={y0} width={x1 - x0} height={y1 - y0} />
          <text transform={`translate(${(x0 + x1) / 2} ${y1 - 4}) rotate(-90)`} fontSize={Math.min(12, (x1 - x0) * 0.95)}>{name}</text>
        </g>
      ))}
    </svg>
  );
}
