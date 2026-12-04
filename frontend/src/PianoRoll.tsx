import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { BarStart, NoteOut, TempoPoint } from "./api";
import { isBlack, noteName } from "./notes";

interface Props {
  notes: NoteOut[];
  duration: number;
  time: number; // playhead, seconds
  zoom: number; // pixels per second
  colors: string[]; // one per track
  muted: Set<number>; // tracks drawn faded
  onSeek: (t: number) => void;
  redraw: string; // changes when the theme changes
  jumpTo?: number; // scroll here when the roll first appears
  tempo?: TempoPoint[]; // draws beat and bar lines
  bars?: BarStart[]; // where the bars start (4/4 from beat 0 when missing)
}

/** Is beat `b` on a bar line? */
function isBarLine(bars: BarStart[] | undefined, b: number): boolean {
  let at = 0, n = 4;
  for (const s of bars ?? []) if (s.beat <= b + 1e-6) { at = s.beat; n = s.beats; }
  const k = (b - at) / n;
  return Math.abs(k - Math.round(k)) < 1e-6;
}

/** Video times of the beats between t0 and t1 (with their beat numbers), from the tempo map. */
function beatsBetween(map: TempoPoint[], t0: number, t1: number): [number, number][] {
  const out: [number, number][] = [];
  for (let i = 0; i < map.length; i++) {
    const p = map[i];
    const spb = 60 / p.bpm;
    const until = i + 1 < map.length ? map[i + 1].time : Infinity;
    if (until < t0) continue;
    if (p.time > t1) break;
    let b = Math.ceil(p.beat + Math.max(0, (t0 - p.time) / spb) - 1e-6);
    for (let t = p.time + (b - p.beat) * spb; t <= t1 && t < until - 1e-6; b++, t = p.time + (b - p.beat) * spb) {
      if (b >= 0 && out.length < 5000) out.push([t, b]);
    }
  }
  return out;
}

/** Piano roll drawn only for the visible window, so long pieces stay sharp at any zoom. */
export default function PianoRoll({ notes, duration, zoom, time, colors, muted, onSeek, redraw, jumpTo, tempo, bars }: Props) {
  const scroller = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [scroll, setScroll] = useState(0);
  const [viewW, setViewW] = useState(800);
  const leftTime = useRef(jumpTo ?? 0); // time at the left edge, so zooming keeps your place

  const lo = Math.min(...notes.map((n) => n.pitch), 60) - 1;
  const hi = Math.max(...notes.map((n) => n.pitch), 60) + 1;
  const row = Math.max(5, Math.min(11, Math.floor(300 / (hi - lo + 1))));
  const height = (hi - lo + 1) * row;
  const total = Math.max(viewW, Math.ceil(duration * zoom) + 40);
  const y = (p: number) => (hi - p) * row;

  useLayoutEffect(() => {
    const el = scroller.current;
    if (el) el.scrollLeft = leftTime.current * zoom;
  }, [zoom]);

  useEffect(() => {
    const el = scroller.current!;
    const ro = new ResizeObserver(() => setViewW(el.clientWidth));
    ro.observe(el);
    setViewW(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const c = canvas.current!;
    const css = getComputedStyle(document.documentElement);
    const v = (name: string, fallback: string) => css.getPropertyValue(name).trim() || fallback;
    const dpr = window.devicePixelRatio || 1;
    c.width = viewW * dpr;
    c.height = height * dpr;
    const g = c.getContext("2d")!;
    g.scale(dpr, dpr);
    const rowA = v("--roll-a", "#232833"), rowB = v("--roll-b", "#1b1f27"), octave = v("--roll-octave", "#3b4252");
    const edge = v("--roll-edge", "transparent");
    g.clearRect(0, 0, viewW, height);
    for (let p = lo; p <= hi; p++) {
      g.fillStyle = isBlack(p) ? rowB : rowA;
      g.fillRect(0, y(p), viewW, row);
      if (p % 12 === 0) {
        g.fillStyle = octave;
        g.fillRect(0, y(p) + row - 1, viewW, 1);
      }
    }
    const t0 = scroll / zoom, t1 = (scroll + viewW) / zoom;
    if (tempo?.length && zoom * 60 / Math.max(...tempo.map((p) => p.bpm)) >= 6) {
      // beats, with the bar lines stronger
      for (const [t, b] of beatsBetween(tempo, t0, t1)) {
        g.fillStyle = octave;
        g.globalAlpha = isBarLine(bars, b) ? 0.9 : 0.35;
        g.fillRect(Math.round(t * zoom - scroll), 0, 1, height);
      }
      g.globalAlpha = 1;
    }
    for (const n of notes) {
      if (n.end < t0 || n.start > t1) continue;
      const x = n.start * zoom - scroll;
      const w = Math.max(2, (n.end - n.start) * zoom - 1);
      g.globalAlpha = muted.has(n.track) ? 0.22 : 1;
      g.fillStyle = colors[n.track] ?? "#888";
      g.fillRect(x, y(n.pitch) + 1, w, row - 2);
      if (edge !== "transparent" && row >= 8) {
        g.strokeStyle = edge;
        g.strokeRect(x + 0.5, y(n.pitch) + 1.5, Math.max(1, w - 1), row - 3);
      }
    }
    g.globalAlpha = 1;
  }, [notes, zoom, scroll, viewW, height, lo, hi, row, colors, muted, redraw, tempo, bars]);

  // keep the playhead in view while playing
  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const x = time * zoom;
    if (x < el.scrollLeft || x > el.scrollLeft + el.clientWidth - 60) el.scrollLeft = Math.max(0, x - 60);
  }, [time, zoom]);

  const labels = [];
  for (let p = lo; p <= hi; p++) if (p % 12 === 0) labels.push(p);

  return (
    <div className="roll-wrap">
      <div className="gutter" style={{ height }}>
        {labels.map((p) => (
          <span key={p} style={{ top: y(p) + row / 2 - 7 }}>{noteName(p)}</span>
        ))}
      </div>
      <div className="roll" ref={scroller} onScroll={(e) => { leftTime.current = e.currentTarget.scrollLeft / zoom; setScroll(e.currentTarget.scrollLeft); }}>
        <div className="roll-inner" style={{ width: total, height }}
          onClick={(e) => {
            const r = scroller.current!.getBoundingClientRect();
            onSeek(Math.max(0, (e.clientX - r.left + scroller.current!.scrollLeft) / zoom));
          }}>
          {/* sticky at left:0 (see CSS): it stays put while the notes scroll under it */}
          <canvas ref={canvas} style={{ width: viewW, height }} />
          <div className="playhead" style={{ left: time * zoom }} />
        </div>
      </div>
    </div>
  );
}
