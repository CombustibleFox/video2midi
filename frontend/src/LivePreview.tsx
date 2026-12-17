import { useEffect, useRef, useState } from "react";
import { getLive, LiveNote, LiveState, liveFrameUrl } from "./api";
import { fmtTime, isBlack, noteName } from "./notes";

const POLL = 350; // ms
const WINDOW = 10; // seconds of music shown in the roll
const ROLL_H = 240;
const HELD_REACH = 0.3; // seconds

/** What the conversion has found so far: the frame being read and a rough piano roll of the notes. */
export default function LivePreview({ jobId }: { jobId: string }) {
  const [state, setState] = useState<LiveState | null>(null);
  const [frame, setFrame] = useState<string | null>(null);
  const notes = useRef<LiveNote[]>([]);
  const anchor = useRef({ time: 0, rate: 0, at: 0, reading: true }); // for moving smoothly between polls

  useEffect(() => {
    let stop = false;
    let timer = 0;
    let version: number | null = null;
    let shown = -1;
    let loading = false;
    const poll = async () => {
      try {
        const s = await getLive(jobId, version);
        if (stop) return;
        if (s.notes) notes.current = s.notes;
        version = s.version;
        anchor.current = { time: s.time, rate: s.reading ? s.rate : 0, at: performance.now(), reading: s.reading };
        setState(s);
        if (s.frame > 0 && s.frame !== shown && !loading) {
          // load the next picture off screen, so the one shown never blanks
          loading = true;
          const img = new Image();
          const frameNo = s.frame;
          img.onload = () => { loading = false; shown = frameNo; if (!stop) setFrame(img.src); };
          img.onerror = () => { loading = false; };
          img.src = liveFrameUrl(jobId, frameNo);
        }
      } catch {
        /* not started yet, or finished: keep what is shown */
      }
      if (!stop) timer = window.setTimeout(poll, POLL);
    };
    poll();
    return () => { stop = true; window.clearTimeout(timer); };
  }, [jobId]);

  const left = state ? Math.max(0, (state.end - state.time) / (state.rate || 1)) : 0;

  return (
    <div className="live" aria-live="off">
      <div className="live-view">
        <div className="live-frame">
          {frame ? <img src={frame} alt="The frame being read, with the bars about to reach the keys outlined" /> : <span className="muted small">Starting…</span>}
        </div>
        <LiveRoll notes={notes} anchor={anchor} low={state?.low ?? 21} high={state?.high ?? 108} />
      </div>
      <p className="muted small live-stats">
        {state ? (
          <>
            <b>{state.count}</b> note{state.count === 1 ? "" : "s"} so far · {fmtTime(Math.max(0, state.time - state.start))} of {fmtTime(state.end - state.start)} read
            {state.reading && state.rate > 0 && <> · {state.rate >= 1 ? `${state.rate.toFixed(1)}× real time` : `${state.rate.toFixed(2)}× real time`} · about {fmtClock(left)} left</>}
            {!state.reading && <> · checking against the falling bars and working out the tempo…</>}
          </>
        ) : "Waiting for the first frames…"}
        <span className="live-note"> A rough first pass: the finished notes are worked out once the whole video is read.</span>
      </p>
    </div>
  );
}

const fmtClock = (s: number) => (s < 60 ? `${Math.max(1, Math.round(s))} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`);

interface RollProps {
  notes: React.MutableRefObject<LiveNote[]>;
  anchor: React.MutableRefObject<{ time: number; rate: number; at: number; reading: boolean }>;
  low: number;
  high: number;
}

/** The last few seconds read, scrolling left as the video is read; the reading position is the right edge. */
function LiveRoll({ notes, anchor, low, high }: RollProps) {
  const canvas = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    let raf = 0;
    const draw = () => {
      raf = requestAnimationFrame(draw);
      const c = canvas.current;
      if (!c) return;
      const w = c.clientWidth, h = ROLL_H;
      const dpr = window.devicePixelRatio || 1;
      if (c.width !== Math.round(w * dpr)) { c.width = Math.round(w * dpr); c.height = Math.round(h * dpr); }
      const g = c.getContext("2d")!;
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      const css = getComputedStyle(document.documentElement);
      const v = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback;

      // smooth: move on at the reading speed between polls, but never more than a second ahead
      const a = anchor.current;
      const now = a.time + Math.min(1, (a.rate * (performance.now() - a.at)) / 1000);
      const t0 = now - WINDOW;
      const all = notes.current;

      // the pitch range fits the notes seen (two octaves at least), so rows stay readable
      let lo = all.length ? Infinity : 60, hi = all.length ? -Infinity : 60;
      for (const n of all) { lo = Math.min(lo, n[0]); hi = Math.max(hi, n[0]); }
      if (hi - lo < 24) { lo = Math.round((lo + hi) / 2 - 12); hi = lo + 24; }
      lo = Math.max(low, lo - 1); hi = Math.min(high, hi + 1);
      const row = h / (hi - lo + 1);
      const y = (p: number) => (hi - p) * row;
      const x = (t: number) => ((t - t0) / WINDOW) * (w - 6);

      g.clearRect(0, 0, w, h);
      const rowA = v("--roll-a", "#232833"), rowB = v("--roll-b", "#1b1f27"), octave = v("--roll-octave", "#3b4252");
      for (let p = lo; p <= hi; p++) {
        g.fillStyle = isBlack(p) ? rowB : rowA;
        g.fillRect(0, y(p), w, row + 0.5);
        if (p % 12 === 0) {
          g.fillStyle = octave;
          g.fillRect(0, y(p) + row - 1, w, 1);
          if (row * 12 > 40) {
            g.fillStyle = v("--muted", "#888");
            g.font = "10px system-ui, sans-serif";
            g.fillText(noteName(p), 4, y(p) + row - 3);
          }
        }
      }
      const edge = v("--roll-edge", "transparent");
      for (const [p, s, e, color, held] of all) {
        // a key still held when the notes were last worked out: draw it on a little, not to the reading position
        const end = held ? Math.min(now, e + HELD_REACH) : e;
        if (end < t0 || s > now || p < lo || p > hi) continue;
        const nx = Math.max(x(s), -2);
        const nw = Math.max(2, x(Math.min(end, now)) - nx - 1);
        g.fillStyle = color;
        g.fillRect(nx, y(p) + 0.5, nw, Math.max(1.5, row - 1));
        if (edge !== "transparent" && row >= 6) {
          g.strokeStyle = edge;
          g.strokeRect(nx + 0.5, y(p) + 1, Math.max(1, nw - 1), row - 2);
        }
      }
      const head = v("--playhead", "#ffd166");
      g.fillStyle = head;
      g.shadowColor = head;
      g.shadowBlur = a.reading ? 8 : 0;
      g.fillRect(w - 5, 0, 3, h);
      g.shadowBlur = 0;
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [notes, anchor, low, high]);

  return <canvas ref={canvas} className="live-roll" style={{ height: ROLL_H }} aria-label="Notes found so far" role="img" />;
}
