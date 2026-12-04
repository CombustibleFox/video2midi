import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { NoteOut } from "./api";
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
}

/** Piano roll drawn only for the visible window, so long pieces stay sharp at any zoom. */
export default function PianoRoll({ notes, duration, zoom, time, colors, muted, onSeek, redraw, jumpTo }: Props) {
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
  }, [notes, zoom, scroll, viewW, height, lo, hi, row, colors, muted, redraw]);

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
