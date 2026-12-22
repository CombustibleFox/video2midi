import { useEffect, useMemo, useRef, useState } from "react";
import { editNotes, NoteEdit, NoteOut, Result, viewFrameUrl } from "./api";
import { fmtTime, noteName } from "./notes";
import { IconAlign, IconCheck, IconEnd, IconEye, IconEyeOff, IconFlag, IconFrameBack, IconFrameFwd, IconHelp, IconJoin, IconNext, IconPause, IconPlay, IconPlus, IconPrev, IconScissors, IconStart, IconToStart, IconTrash, IconUndo } from "./Icons";

interface Props {
  jobId: string;
  res: Result;
  /** The playhead, in seconds of the MIDI file. */
  time: number;
  /** Seconds of the MIDI file: where its last note ends. */
  duration: number;
  playing: boolean;
  /** Track colours, as values. */
  colors: string[];
  onSeek: (t: number) => void;
  /** After a fix by hand: the result as it now stands. */
  onEdited: (res: Result) => void;
  /** Play or pause (Space). */
  onPlay: () => void;
  /** Back to the first note. */
  onRewind: () => void;
}

/**
 * The video at the playhead with the MIDI file's notes drawn over it, falling with the video's
 * own bars, so a person can see where the two disagree.
 */
/** m:ss.ss, for the timecode */
const clock = (t: number) => {
  const x = Math.max(0, t);
  return `${Math.floor(x / 60)}:${(x % 60).toFixed(2).padStart(5, "0")}`;
};
const MIN_BAR_PX = 7; // the shortest outline drawn, in pixels on screen
const CHORD_REACH = 0.15; // seconds: as edits.CHORD_REACH
const CHORD_TOGETHER = 0.005; // and edits.CHORD_TOGETHER
const HOLD_MS = 300; // pressing the picture this long shows the video without the outlines

/** The roll's background colour: the commonest colour above the keys. */
function background(data: ImageData, rows: number): number[] {
  const counts = new Map<number, { n: number; sum: number[] }>();
  const stepX = Math.max(1, Math.floor(data.width / 64)), stepY = Math.max(1, Math.floor(rows / 48));
  for (let y = 0; y < rows; y += stepY)
    for (let x = 0; x < data.width; x += stepX) {
      const o = (y * data.width + x) * 4;
      const c = [data.data[o], data.data[o + 1], data.data[o + 2]];
      const k = (c[0] >> 4) * 256 + (c[1] >> 4) * 16 + (c[2] >> 4);
      const e = counts.get(k) ?? { n: 0, sum: [0, 0, 0] };
      e.n++;
      c.forEach((v, j) => (e.sum[j] += v));
      counts.set(k, e);
    }
  let best = { n: 0, sum: [0, 0, 0] };
  for (const e of counts.values()) if (e.n > best.n) best = e;
  return best.sum.map((v) => v / Math.max(1, best.n));
}

export default function CompareView({ jobId, res, time, duration, playing, colors, onSeek, onEdited, onPlay, onRewind }: Props) {
  const view = res.view;
  const fps = view.fps;
  const offset = res.video_offset;
  const [outlines, setOutlines] = useState(true);
  const [shown, setShown] = useState<{ n: number; src: string } | null>(null);
  const [loading, setLoading] = useState(false);
  const [failed, setFailed] = useState<string | null>(null);
  const [sel, setSel] = useState<number | null>(null); // the note being fixed (index into res.notes)
  const [more, setMore] = useState<number[]>([]); // more notes picked with it (Shift+click, or a box)
  useEffect(() => setMore([]), [res.notes]);
  const picks = sel === null ? more : [sel, ...more.filter((j) => j !== sel)];
  const multi = picks.length > 1;
  const pickOne = (i: number | null) => { setSel(i); setMore([]); };
  const togglePick = (i: number) => {
    if (!picks.includes(i)) { if (sel === null) setSel(i); else setMore([...more, i]); return; }
    const rest = picks.filter((j) => j !== i);
    setSel(rest[0] ?? null);
    setMore(rest.slice(1));
  };
  const [box, setBox] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null); // dragged on the picture
  const press = useRef<{ x: number; y: number; add: boolean } | null>(null);
  const [adding, setAdding] = useState(false); // the next click on a bar adds it as a note
  const [help, setHelp] = useState(false);
  const [peek, setPeek] = useState(false); // held down on the picture: the video alone
  const holdTimer = useRef(0);
  const peeked = useRef(false); // the press that ends a peek is not a click
  const [cutting, setCutting] = useState(false); // the next click on the picked note splits it there
  const [cutY, setCutY] = useState<number | null>(null); // where it would split, in picture rows
  useEffect(() => { setCutting(false); setCutY(null); }, [sel]);
  const [busy, setBusy] = useState(false);
  const [editError, setEditError] = useState<string | null>(null);
  const [hint, setHint] = useState<string | null>(null);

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
    if (inFlight.current !== null) return;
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
  }, [want, jobId, tag, shown, lastFrame]);

  const byPitch = useMemo(() => new Map(view.keys.map((k) => [k.pitch, k])), [view.keys]);

  // notes the detector was unsure of, in time order, to step through
  const doubtful = useMemo(
    () => res.notes.map((note, i) => ({ note, i })).filter(({ note }) => note.doubt?.length).sort((a, b) => a.note.start - b.note.start),
    [res.notes],
  );
  // why the detector was unsure of a note, then the question to answer by looking at the video
  const why = (note: NoteOut) => {
    const said = (note.doubt ?? []).map((d) => res.doubts?.[d]).filter((x): x is { why: string; check: string } => !!x);
    if (!said.length) return "";
    return [...said.map((x) => x.why), said[0].check].join(" ");
  };

  // what to draw: the notes as they stand in the frame shown
  const n = shown?.n ?? want;
  const tf = n / fps - offset; // file time of that frame: the moment at the keys
  const v = view.speed;
  // the doubtful note after (or before) the one at the frame shown, with the bar just above the keys
  const lead = v > 0 ? Math.min(0.5, (view.hit - y0) / v / 3) : 0;
  const aim = (note: NoteOut) => Math.max(0, note.start - lead); // the page does not go before 0:00
  const visited = useRef(-1); // the last one gone to, while the picture is still where it was
  const here = (j: number) => j >= 0 && j < doubtful.length && Math.abs(aim(doubtful[j].note) - tf) < 0.5 / fps;
  let picked = sel === null ? -1 : doubtful.findIndex((d) => d.i === sel);
  if (picked < 0 && sel === null && here(visited.current)) picked = visited.current;
  const atDoubt = picked >= 0 ? picked : doubtful.findIndex(({ note }) => Math.abs(aim(note) - tf) < 0.5 / fps);
  const jump = (dir: 1 | -1) => {
    // from the one picked (or just looked at) to the next in the list; otherwise from the time shown
    let to = picked >= 0 ? doubtful[picked + dir] : undefined;
    if (picked >= 0) visited.current = picked + dir;
    else {
      const later = doubtful.filter(({ note }) => (dir > 0 ? aim(note) > tf - 0.5 / fps : aim(note) < tf - 0.5 / fps));
      to = dir > 0 ? later[0] : later[later.length - 1];
      visited.current = to ? doubtful.indexOf(to) : -1;
    }
    if (!to) return;
    pickOne(to.i);
    setAdding(false);
    onSeek(aim(to.note) + 1e-4);
  };

  // fixes: each one goes to the server, which rewrites the MIDI file and says what is selected now
  // the one note the buttons work on (none while several are picked: then only Delete works)
  const selected = !multi && sel !== null && sel < res.notes.length ? res.notes[sel] : null;
  const removePicked = () => { if (picks.length) edit({ op: "delete", indices: picks }); };
  const edit = async (e: NoteEdit): Promise<Result | null> => {
    if (busy) return null;
    setBusy(true);
    setEditError(null);
    setHint(null);
    try {
      const r = await editNotes(jobId, e);
      onEdited(r);
      setSel(r.selected);
      return r;
    } catch (err) {
      setEditError(err instanceof Error ? err.message : String(err));
      return null;
    } finally {
      setBusy(false);
    }
  };
  // "looks right": on to the next note to check (or back to the first one left, after the last)
  const approve = async () => {
    if (sel === null) return;
    const next = (picked >= 0 ? doubtful[picked + 1] : undefined) ?? doubtful.find((d) => d.i !== sel);
    const r = await edit({ op: "ok", index: sel });
    if (!r || !next) return;
    const j = r.notes.findIndex((x) => x.pitch === next.note.pitch && Math.abs(x.start - next.note.start) < 1e-3 && x.doubt?.length);
    if (j < 0) return;
    setSel(j);
    onSeek(aim(next.note) + 1e-4);
  };
  const inside = selected !== null && tf > selected.start + 0.02 && tf < selected.end - 0.02;
  // lining a note up with the chord it is struck with (as the server does it: edits.chord_times)
  const chord = useMemo(() => {
    if (!selected) return null;
    const near = res.notes.filter((m) => m.pitch !== selected.pitch && Math.abs(m.start - selected.start) <= CHORD_REACH);
    if (!near.length) return null;
    // the start most of them share, then the one with most notes of its hand, then the nearest
    const together = (t: number) => near.filter((m) => Math.abs(m.start - t) < CHORD_TOGETHER);
    const score = (m: NoteOut) => {
      const c = together(m.start);
      return c.length * 1e6 + c.filter((x) => x.track === selected.track).length * 1e3 - Math.abs(m.start - selected.start);
    };
    const start = near.reduce((a, m) => (score(m) > score(a) ? m : a)).start;
    const with_ = together(start);
    const ends = with_.map((m) => m.end).filter((e) => Math.abs(e - selected.end) <= CHORD_REACH);
    const end = ends.length ? ends.reduce((a, e) => (Math.abs(e - selected.end) < Math.abs(a - selected.end) ? e : a)) : selected.end;
    const moves = Math.abs(start - selected.start) >= 1e-3 || Math.abs(end - selected.end) >= 1e-3;
    return moves ? { start, end, notes: [...with_, selected] } : null;
  }, [selected, res.notes]);
  const [showChord, setShowChord] = useState(false);
  const fix = (op: "delete" | "join" | "split" | "start" | "end" | "align") => {
    if (sel === null || !selected) return;
    if (op === "split") edit({ op, index: sel, at: tf });
    else if (op === "start") edit({ op: "set", index: sel, start: tf });
    else if (op === "end") edit({ op: "set", index: sel, end: tf });
    else if (op === "align") edit({ op: "align", index: sel });
    else edit({ op, index: sel });
  };

  // adding a missed note: the bar clicked, followed up and down its key in the frame shown
  const picture = useRef<{ src: string; data: ImageData } | null>(null);
  const pixels = async (): Promise<ImageData | null> => {
    if (!shown) return null;
    if (picture.current?.src === shown.src) return picture.current.data;
    const img = new Image();
    img.src = shown.src;
    await img.decode();
    const c = document.createElement("canvas");
    c.width = img.naturalWidth;
    c.height = img.naturalHeight;
    const g = c.getContext("2d", { willReadFrequently: true })!;
    g.drawImage(img, 0, 0);
    const data = g.getImageData(0, 0, c.width, c.height);
    picture.current = { src: shown.src, data };
    return data;
  };
  const svgRef = useRef<SVGSVGElement>(null);
  // picture rows per pixel on screen, for sizes that must stay visible however big the picture is
  const [unit, setUnit] = useState(1);
  useEffect(() => {
    const svg = svgRef.current;
    if (!svg) return;
    const ro = new ResizeObserver(() => { const h = svg.getBoundingClientRect().height; if (h > 0) setUnit((y1 - y0) / h); });
    ro.observe(svg);
    return () => ro.disconnect();
  }, [y0, y1]);
  const addAt = async (clientX: number, clientY: number) => {
    const svg = svgRef.current;
    if (!svg || v <= 0) return;
    const pt = new DOMPoint(clientX, clientY).matrixTransform(svg.getScreenCTM()!.inverse());
    if (pt.y >= view.hit) return setEditError("Click a bar above the keys.");
    const under = view.keys.filter((k) => pt.x >= k.x0 && pt.x <= k.x1);
    const key = under.find((k) => k.black) ?? under[0];
    const data = await pixels();
    if (!key || !data) return;
    // rows of the bar: from the click up and down while the colour stays the bar's somewhere across its
    // width (the note names printed on bars sit in the middle)
    const sx = data.width / W, sy = data.height / (y1 - y0);
    const cols = [0.2, 0.5, 0.8].map((f) => Math.min(data.width - 1, Math.max(0, Math.round((key.x0 + (key.x1 - key.x0) * f) * sx))));
    const rgb = (y: number, px: number) => {
      const o = (Math.min(data.height - 1, Math.max(0, y)) * data.width + px) * 4;
      return [data.data[o], data.data[o + 1], data.data[o + 2]];
    };
    const y = Math.round((pt.y - y0) * sy);
    const sat = (c: number[]) => Math.max(...c) - Math.min(...c);
    const near = Math.max(2, Math.round(0.01 * data.height));
    let c0 = rgb(y, cols[1]); // the bar's colour: the most colourful pixel near the click, not a printed letter
    for (let yy = y - near; yy <= y + near; yy++) for (const x of cols) if (sat(rgb(yy, x)) > sat(c0)) c0 = rgb(yy, x);
    const lum = (c: number[]) => c[0] + c[1] + c[2];
    const dist = (a: number[], b: number[]) => a.reduce((t, x, j) => t + Math.abs(x - b[j]), 0);
    const hitRow = Math.round((view.hit - y0) * sy);
    const bg = background(data, hitRow);
    const like = (c: number[]) =>
      (dist(c, c0) < 140 && dist(c, c0) < dist(c, bg)) || // bars are shaded; the gaps between them are background
      (sat(c) < 40 && lum(c) > lum(c0) + 30 && lum(c) > lum(bg) + 60); // or a letter printed on it, or glow
    const same = (yy: number) => cols.some((x) => like(rgb(yy, x)));
    const walk = (from: number, dir: 1 | -1, stop: number) => {
      let end = from;
      while (end !== stop && same(end + dir)) end += dir;
      return end;
    };
    const top = walk(y, -1, 0);
    const bottom = walk(y, 1, hitRow);
    const toY = (row: number) => y0 + row / sy;
    // already struck (or in the glow where bars meet the keys): where it started is out of sight
    const atKeys = bottom >= hitRow - Math.max(3, Math.round(0.025 * data.height));
    let start = atKeys ? tf : tf + (view.hit - toY(bottom + 1)) / v;
    let end = tf + (view.hit - toY(top)) / v;
    // never over a note of the same key: a bar runs into the next one with hardly a gap
    const at = tf + (view.hit - pt.y) / v;
    for (const o of res.notes) {
      if (o.pitch !== key.pitch) continue;
      if (o.start <= at && o.end >= at) return setEditError("That bar already has a note: click it to fix it.");
      if (o.end < at) start = Math.max(start, o.end);
      else end = Math.min(end, o.start);
    }
    // the hand: the track whose colour in the video is nearest the bar's
    const hex = (h: string) => [1, 3, 5].map((j) => parseInt(h.slice(j, j + 2), 16));
    const off = (h: string) => dist(hex(h), c0);
    const track = res.tracks.reduce((best, t, j) => (off(t.color) < off(res.tracks[best].color) ? j : best), 0);
    if (res.tracks.length && off(res.tracks[track].color) > 200) return setEditError("That doesn't look like a bar: click inside one.");
    setAdding(false);
    await edit({ op: "add", pitch: key.pitch, start, end, track });
    if (atKeys) setHint("This bar had already reached the keys, so its start is a guess: step back to where its bottom is on the dashed line and press Start.");
  };

  // splitting where the picture is clicked: at the break in the bar nearest the click, if it shows one
  const toSvg = (clientX: number, clientY: number) => {
    const svg = svgRef.current;
    return svg ? new DOMPoint(clientX, clientY).matrixTransform(svg.getScreenCTM()!.inverse()) : null;
  };
  const selBar = () => (sel === null ? undefined : bars.find((x) => x.i === sel));
  const breakNear = async (y: number): Promise<number> => {
    const bar = selBar();
    const data = await pixels();
    const key = selected ? byPitch.get(selected.pitch) : undefined;
    if (!bar || !data || !key) return y;
    const sx = data.width / W, sy = data.height / (y1 - y0);
    const cols = [0.3, 0.5, 0.7].map((f) => Math.min(data.width - 1, Math.round((key.x0 + (key.x1 - key.x0) * f) * sx)));
    const rgb = (row: number, x: number) => {
      const o = (Math.min(data.height - 1, Math.max(0, row)) * data.width + x) * 4;
      return [data.data[o], data.data[o + 1], data.data[o + 2]];
    };
    // the bar's colour: the middle value of each channel down the bar
    const r0 = Math.round((bar.top - y0) * sy), r1 = Math.round((bar.bottom - y0) * sy);
    const samples: number[][] = [];
    for (let r = r0; r < r1; r += Math.max(1, Math.floor((r1 - r0) / 40))) samples.push(rgb(r, cols[1]));
    if (samples.length < 3) return y;
    const med = [0, 1, 2].map((j) => samples.map((c) => c[j]).sort((a, b) => a - b)[samples.length >> 1]);
    const off = (row: number) => Math.min(...cols.map((x) => rgb(row, x).reduce((t, v2, j) => t + Math.abs(v2 - med[j]), 0)));
    const reach = Math.max(3, Math.round(0.015 * data.height));
    const at = Math.round((y - y0) * sy);
    let best = at, most = 0;
    for (let r = Math.max(r0 + 1, at - reach); r <= Math.min(r1 - 2, at + reach); r++) {
      const d = off(r);
      if (d > most) { most = d; best = r; }
    }
    if (most < 120) return y; // no break there: where it was clicked
    let top = best;
    while (top - 1 > r0 && off(top - 1) > most / 2) top--;
    return y0 + top / sy; // the top of the break: where the later note's bar starts
  };
  const cutAt = async (clientX: number, clientY: number) => {
    const pt = toSvg(clientX, clientY);
    const bar = selBar();
    if (!pt || !bar || sel === null || v <= 0) return;
    if (pt.y < bar.top || pt.y > bar.bottom) return setEditError("Click on the picked note, where it should split.");
    const y = await breakNear(pt.y);
    setCutting(false);
    setCutY(null);
    await edit({ op: "split", index: sel, at: tf + (view.hit - y) / v });
  };

  // frame/second steps; , and . step a frame like most video players
  const step = (frames: number) => {
    const m = Math.min(lastFrame, Math.max(0, want + frames));
    onSeek(m / fps - offset + 1e-4);
  };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (/^(INPUT|SELECT|TEXTAREA)$/.test(el.tagName)) return;
      const k = e.key;
      if ((e.ctrlKey || e.metaKey) && (k === "z" || k === "Z")) {
        if (res.edits) edit({ op: "undo" });
      } else if (e.ctrlKey || e.metaKey || e.altKey) return;
      else if (k === "," || k === "<") step(e.shiftKey ? -Math.round(fps) : -1);
      else if (k === "." || k === ">") step(e.shiftKey ? Math.round(fps) : 1);
      else if (k === "?") setHelp((x) => !x);
      else if (k === "o" || k === "O") setOutlines((x) => !x);
      else if ((k === "n" || k === "N") && doubtful.length) jump(k === "n" ? 1 : -1);
      else if (k === "a" || k === "A") { setAdding((x) => !x); setSel(null); }
      else if (k === "Escape") { if (cutting) setCutting(false); else { pickOne(null); setAdding(false); } }
      else if (multi && (k === "Delete" || k === "Backspace")) removePicked();
      else if (!selected) return;
      else if (k === "Delete" || k === "Backspace") fix("delete");
      else if (k === "k" || k === "K" || k === "Enter") { if (selected.doubt?.length) approve(); }
      else if (k === "S" && e.shiftKey) { if (inside) fix("split"); }
      else if (k === "s") { setCutting((x) => !x); setCutY(null); }
      else if (k === "j" || k === "J") fix("join");
      else if (k === "[") fix("start");
      else if (k === "]") fix("end");
      else if ((k === "c" || k === "C") && chord) fix("align");
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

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
      // a very short note still gets an outline big enough to see (and click), grown upwards from its start
      const short = note.start >= tf && bottom - top < MIN_BAR_PX * unit;
      const top2 = short ? Math.max(y0, bottom - MIN_BAR_PX * unit) : top;
      if (bottom - top2 >= 1) bars.push({ note, i, x: k.x0 + inset, w: Math.max(2, k.x1 - k.x0 - 2 * inset), top: top2, bottom });
      if (note.start <= tf + 0.5 / fps) held.push({ note, i });
    });
  }
  const color = (note: NoteOut) => colors[note.track] ?? colors[0] ?? "#4cc38a";
  const hand = (note: NoteOut) => res.tracks[note.track]?.name.toLowerCase() ?? "";
  const label = (note: NoteOut) => `${noteName(note.pitch)}${res.tracks.length > 1 ? ` · ${hand(note)}` : ""}`;
  const tip = (note: NoteOut) =>
    `${label(note)} · starts ${fmtTime(note.start)} · ${(note.end - note.start).toFixed(2)} s long` +
    (note.doubt?.length ? `\n${why(note)}` : "") +
    "\nClick to fix it, Shift+click to pick several; double-click to go to the frame it starts in";

  const doubtTimes = useMemo(() => doubtful.map(({ note }) => note.start), [doubtful]);

  return (
    <section className="compare" aria-label="Your MIDI over the video">
      <div className={"compare-view" + (playing ? " playing" : "") + (adding || cutting ? " adding" : "") + (peek ? " peek" : "")}
        onPointerDown={(e) => {
          if (e.button !== 0) return;
          peeked.current = false;
          press.current = adding || cutting ? null : { x: e.clientX, y: e.clientY, add: e.shiftKey || e.ctrlKey || e.metaKey };
          window.clearTimeout(holdTimer.current);
          holdTimer.current = window.setTimeout(() => { peeked.current = true; setPeek(true); }, HOLD_MS);
        }}
        onPointerMove={(e) => {
          // dragging across the picture draws a box: the notes it touches are picked
          const p0 = press.current;
          if (!p0 || peek || (!box && Math.hypot(e.clientX - p0.x, e.clientY - p0.y) < 6)) return;
          window.clearTimeout(holdTimer.current);
          if (!box) e.currentTarget.setPointerCapture(e.pointerId);
          const a = toSvg(p0.x, p0.y), b = toSvg(e.clientX, e.clientY);
          if (a && b) setBox({ x0: Math.min(a.x, b.x), y0: Math.min(a.y, b.y), x1: Math.max(a.x, b.x), y1: Math.max(a.y, b.y) });
        }}
        onPointerUp={() => {
          window.clearTimeout(holdTimer.current);
          setPeek(false);
          if (box && press.current) {
            const hit = bars.filter((r) => r.x < box.x1 && r.x + r.w > box.x0 && r.top < box.y1 && r.bottom > box.y0).map((r) => r.i);
            const all = press.current.add ? [...picks, ...hit.filter((j) => !picks.includes(j))] : hit;
            setSel(all[0] ?? null);
            setMore(all.slice(1));
            peeked.current = true; // the click that ends the drag is not a click
          }
          press.current = null;
          setBox(null);
        }}
        onPointerLeave={() => { window.clearTimeout(holdTimer.current); setPeek(false); }}
        onPointerCancel={() => { window.clearTimeout(holdTimer.current); setPeek(false); }}
        onClickCapture={(e) => { if (peeked.current) { peeked.current = false; e.stopPropagation(); e.preventDefault(); } }}
        onContextMenu={(e) => { if (peek || peeked.current) e.preventDefault(); }}>
        <svg ref={svgRef} viewBox={`0 ${y0} ${W} ${y1 - y0}`} style={{ aspectRatio: `${W} / ${y1 - y0}` }} role="img"
          aria-label={`Frame ${n} of the video with ${bars.length} MIDI notes drawn over it`}
          onClick={(e) => { if (adding) addAt(e.clientX, e.clientY); else if (cutting) cutAt(e.clientX, e.clientY); else if (!(e.shiftKey || e.ctrlKey || e.metaKey)) pickOne(null); }}
          onMouseMove={(e) => { if (cutting) setCutY(toSvg(e.clientX, e.clientY)?.y ?? null); }}
          onMouseLeave={() => setCutY(null)}>
          <rect x={0} y={y0} width={W} height={y1 - y0} fill="#000" />
          {shown && <image href={shown.src} x={0} y={y0} width={W} height={y1 - y0} preserveAspectRatio="none" />}
          {outlines && !peek && (
            <g>
              {held.map(({ note, i }) => {
                const k = byPitch.get(note.pitch)!;
                const [a, b] = k.black ? view.black_rows : view.white_rows;
                return <rect key={`k${i}`} x={k.x0} y={a} width={k.x1 - k.x0} height={b - a} fill={color(note)} opacity={0.55} />;
              })}
              {bars.map(({ note, i, x, w, top, bottom }) => (
                <g key={i} className={"mnote" + (picks.includes(i) ? " sel" : "")}
                  onClick={(e) => {
                    if (adding || cutting) return;
                    e.stopPropagation();
                    setEditError(null);
                    if (e.shiftKey || e.ctrlKey || e.metaKey) togglePick(i);
                    else pickOne(i);
                  }}
                  onDoubleClick={() => onSeek(note.start + 1e-4)}>
                  <title>{tip(note)}</title>
                  <rect x={x} y={top} width={w} height={bottom - top} fill="transparent" stroke="#000" strokeWidth={5} opacity={0.6} vectorEffect="non-scaling-stroke" />
                  <rect x={x} y={top} width={w} height={bottom - top} fill="transparent" stroke={color(note)} strokeWidth={2.5} vectorEffect="non-scaling-stroke" />
                  {note.doubt?.length ? (
                    <rect x={x - 3} y={top - 3} width={w + 6} height={bottom - top + 6} fill="transparent" stroke="#ffb020" strokeWidth={2.5} strokeDasharray="7 4" vectorEffect="non-scaling-stroke" />
                  ) : null}
                  {picks.includes(i) && (
                    <rect x={x - 6} y={top - 6} width={w + 12} height={bottom - top + 12} fill="transparent" stroke="#fff" strokeWidth={3} vectorEffect="non-scaling-stroke" />
                  )}
                  {i === sel && cutting && cutY !== null && cutY > top && cutY < bottom && (
                    <line x1={x - 14} x2={x + w + 14} y1={cutY} y2={cutY} stroke="#ff3b3b" strokeWidth={3} vectorEffect="non-scaling-stroke" />
                  )}
                </g>
              ))}
              <line x1={0} x2={W} y1={view.hit} y2={view.hit} stroke="#fff" strokeOpacity={0.35} strokeDasharray="6 6" vectorEffect="non-scaling-stroke" />
              {showChord && chord && v > 0 && (() => {
                // the chord's start and end, across the keys of its notes: where the picked note will go
                const xs = chord.notes.map((m) => byPitch.get(m.pitch)).filter((k): k is NonNullable<typeof k> => !!k);
                if (!xs.length) return null;
                const xa = Math.min(...xs.map((k) => k.x0)) - 10, xb = Math.max(...xs.map((k) => k.x1)) + 10;
                const yAt = (t: number) => view.hit - (t - tf) * v;
                return [chord.start, chord.end].filter((t, j) => j === 0 || Math.abs(t - (selected?.end ?? t)) >= 1e-3).map((t) => {
                  const y = yAt(t);
                  return y > y0 && y <= view.hit + 1 ? <line key={t} x1={xa} x2={xb} y1={y} y2={y} stroke="#3ad6ff" strokeWidth={3} strokeDasharray="10 5" vectorEffect="non-scaling-stroke" /> : null;
                });
              })()}
            </g>
          )}
          {box && <rect x={box.x0} y={box.y0} width={box.x1 - box.x0} height={box.y1 - box.y0} fill="rgba(58, 214, 255, .12)" stroke="#3ad6ff" strokeWidth={1.5} strokeDasharray="6 4" vectorEffect="non-scaling-stroke" />}
        </svg>
        {peek && <span className="peek-label">Video only: let go to see your notes</span>}
        {failed && <p className="notice err compare-failed">{failed}</p>}
      </div>

      <div className="editor">
        <Timeline duration={duration} time={tf} marks={doubtTimes} onSeek={onSeek} />

        <div className="toolbar" role="toolbar" aria-label="Playback">
          <div className="group">
            <button type="button" className="tool icon primary" onClick={onPlay} aria-label={playing ? "Pause" : "Play"} title={`${playing ? "Pause" : "Play"} · Space`}>
              {playing ? <IconPause /> : <IconPlay />}
            </button>
            <button type="button" className="tool icon" onClick={onRewind} aria-label="Back to the first note" title="Back to the first note · Home"><IconToStart /></button>
            <button type="button" className="tool icon" onClick={() => step(-1)} aria-label="Previous frame" title="Previous frame · , (Shift+, one second)"><IconFrameBack /></button>
            <button type="button" className="tool icon" onClick={() => step(1)} aria-label="Next frame" title="Next frame · . (Shift+. one second)"><IconFrameFwd /></button>
          </div>
          <span className="timecode" aria-live="off">
            <b>{clock(tf)}</b><span className="muted"> / {clock(duration)}</span>
            <span className="frame">Frame {n}</span>
            <span className={"loading" + (loading ? " on" : "")} aria-hidden title="Loading the frame" />
          </span>
          <span className="spacer" />
          {doubtful.length > 0 ? (
            <div className="review" title="Notes the detector was unsure of, outlined in dashed amber · N / Shift+N">
              <button type="button" className="tool icon" onClick={() => jump(-1)} aria-label="Previous note to check"><IconPrev /></button>
              <span className="count"><IconFlag size={14} /> {atDoubt >= 0 ? `${atDoubt + 1} / ${doubtful.length}` : `${doubtful.length} to check`}</span>
              <button type="button" className="tool icon" onClick={() => jump(1)} aria-label="Next note to check"><IconNext /></button>
            </div>
          ) : (res.edits ?? 0) > 0 ? (
            <span className="review done"><IconCheck size={14} /> All checked</span>
          ) : null}
          <button type="button" className={"tool icon" + (outlines ? "" : " on")} aria-pressed={!outlines} onClick={() => setOutlines((x) => !x)}
            aria-label={outlines ? "Hide MIDI notes" : "Show MIDI notes"} title={`${outlines ? "Hide" : "Show"} MIDI notes · O (or hold the picture)`}>
            {outlines ? <IconEye /> : <IconEyeOff />}
          </button>
          <button type="button" className={"tool icon" + (help ? " on" : "")} aria-pressed={help} aria-expanded={help} onClick={() => setHelp((x) => !x)}
            aria-label="Help and shortcuts" title="Help and shortcuts · ?"><IconHelp /></button>
        </div>

        <div className="toolbar edit" role="toolbar" aria-label="Edit notes">
          <button type="button" className="tool" disabled={busy || !selected?.doubt?.length} onClick={approve}
            title="Mark correct: clear the flag and go to the next note to check · K"><IconCheck /><span className="lbl">Correct</span></button>
          <span className="sep" />
          <button type="button" className={"tool" + (cutting ? " on" : "")} disabled={busy || !selected} aria-pressed={cutting}
            onClick={() => { setCutting((x) => !x); setCutY(null); }}
            title="Split: then click the note where it splits · S (Shift+S splits at the keyboard line)"><IconScissors /><span className="lbl">Split</span></button>
          <button type="button" className="tool" disabled={busy || !selected} onClick={() => fix("join")}
            title="Join with the next note of the same key · J"><IconJoin /><span className="lbl">Join</span></button>
          <button type="button" className="tool" disabled={busy || !selected || tf >= selected.end - 0.02} onClick={() => fix("start")}
            title="Start the note at the keyboard line · ["><IconStart /><span className="lbl">Start</span></button>
          <button type="button" className="tool" disabled={busy || !selected || tf <= selected.start + 0.02} onClick={() => fix("end")}
            title="End the note at the keyboard line · ]"><IconEnd /><span className="lbl">End</span></button>
          <button type="button" className="tool" disabled={busy || !chord} onClick={() => { setShowChord(false); fix("align"); }}
            onMouseEnter={() => setShowChord(true)} onMouseLeave={() => setShowChord(false)} onFocus={() => setShowChord(true)} onBlur={() => setShowChord(false)}
            title={chord ? "Align with the chord it is played with · C" : "Align with chord: no other note starts within 0.15 s"}><IconAlign /><span className="lbl">Align</span></button>
          <span className="sep" />
          <button type="button" className="tool danger" disabled={busy || (!selected && !multi)} onClick={() => (multi ? removePicked() : fix("delete"))}
            title={multi ? "Delete the selected notes · Delete" : "Delete the note · Delete"}><IconTrash /><span className="lbl">Delete</span></button>
          <span className="spacer" />
          <button type="button" className={"tool" + (adding ? " on" : "")} disabled={busy} aria-pressed={adding}
            onClick={() => { setAdding((x) => !x); pickOne(null); }} title="Add a missed note: then click its bar · A"><IconPlus /><span className="lbl">Add note</span></button>
          <button type="button" className="tool" disabled={busy || !res.edits} onClick={() => edit({ op: "undo" })}
            title={`Undo${res.edits ? ` (${res.edits} change${res.edits === 1 ? "" : "s"})` : ""} · Ctrl+Z`}><IconUndo /><span className="lbl">Undo</span></button>
        </div>

        <div className={"inspector" + (cutting || adding ? " mode" : "")} aria-live="polite">
          {multi ? (
            <span><b>{picks.length} notes selected</b><span className="muted"> · Delete removes them all</span></span>
          ) : cutting && selected ? (
            <span><b>Split</b><span className="muted"> · Click the note where it should split; it snaps to a gap in the bar. Esc to cancel.</span></span>
          ) : adding ? (
            <span><b>Add note</b><span className="muted"> · Click a bar with no outline; its length is read from the video. Esc to cancel.</span></span>
          ) : selected ? (
            <>
              <span className="note-id"><i className="dot" style={{ background: color(selected) }} /><b>{noteName(selected.pitch)}</b>
                {res.tracks.length > 1 && <span className="muted"> {res.tracks[selected.track]?.name}</span>}</span>
              <span className="times">{clock(selected.start)} – {clock(selected.end)}<span className="muted"> · {(selected.end - selected.start).toFixed(2)} s</span></span>
              {selected.doubt?.length ? <span className="flag"><IconFlag size={13} /> {why(selected)}</span> : null}
            </>
          ) : (
            <span className="muted">Select a note to edit it · Shift+click or drag to select several</span>
          )}
          {editError && <span className="err">{editError}</span>}
          {hint && !editError && <span className="hint">{hint}</span>}
        </div>

        {help && (
          <div className="help-panel">
            <dl className="legend">
              <dt><i className="sw outline" /></dt><dd>A note in your MIDI, falling with the video</dd>
              <dt><i className="sw good" /></dt><dd>Bar inside an outline: correct</dd>
              <dt><i className="sw missed" /></dt><dd>Bar without an outline: missed (use Add note)</dd>
              <dt><i className="sw extra" /></dt><dd>Outline without a bar: extra (use Delete)</dd>
              <dt><i className="sw flag" /></dt><dd>Dashed amber: the detector was unsure</dd>
              <dt><i className="sw line" /></dt><dd>Keyboard line: Start, End and Shift+S act here</dd>
            </dl>
            <table className="keys">
              <tbody>
                <tr><td><kbd>Space</kbd></td><td>Play / pause</td><td><kbd>K</kbd></td><td>Correct</td></tr>
                <tr><td><kbd>,</kbd> <kbd>.</kbd></td><td>Frame (Shift: second)</td><td><kbd>S</kbd> / <kbd>Shift</kbd>+<kbd>S</kbd></td><td>Split / at line</td></tr>
                <tr><td><kbd>←</kbd> <kbd>→</kbd></td><td>2 seconds</td><td><kbd>J</kbd></td><td>Join</td></tr>
                <tr><td><kbd>N</kbd> / <kbd>Shift</kbd>+<kbd>N</kbd></td><td>Next / previous to check</td><td><kbd>[</kbd> <kbd>]</kbd></td><td>Start / End at line</td></tr>
                <tr><td><kbd>O</kbd>, hold picture</td><td>Hide notes</td><td><kbd>C</kbd></td><td>Align with chord</td></tr>
                <tr><td>Shift+click, drag</td><td>Select several</td><td><kbd>Delete</kbd></td><td>Delete</td></tr>
                <tr><td><kbd>Esc</kbd></td><td>Deselect / cancel</td><td><kbd>A</kbd> · <kbd>Ctrl</kbd>+<kbd>Z</kbd></td><td>Add note · Undo</td></tr>
              </tbody>
            </table>
          </div>
        )}
      </div>
    </section>
  );
}

/** The whole piece: click or drag to go anywhere; amber ticks are the notes to check. */
function Timeline({ duration, time, marks, onSeek }: { duration: number; time: number; marks: number[]; onSeek: (t: number) => void }) {
  const bar = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState<number | null>(null);
  const span = Math.max(duration, 1e-3);
  const at = (clientX: number) => {
    const r = bar.current!.getBoundingClientRect();
    return Math.min(1, Math.max(0, (clientX - r.left) / r.width)) * span;
  };
  const pct = (t: number) => `${(Math.min(Math.max(t, 0), span) / span) * 100}%`;
  return (
    <div ref={bar} className="timeline" role="slider" tabIndex={-1} aria-label="Where in the piece"
      aria-valuemin={0} aria-valuemax={Math.round(span)} aria-valuenow={Math.round(Math.max(0, time))} aria-valuetext={fmtTime(Math.max(0, time))}
      onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); onSeek(at(e.clientX)); }}
      onPointerMove={(e) => { setHover(at(e.clientX)); if (e.currentTarget.hasPointerCapture(e.pointerId)) onSeek(at(e.clientX)); }}
      onPointerLeave={() => setHover(null)}>
      <div className="played" style={{ width: pct(time) }} />
      {marks.map((t, i) => <span key={i} className="mark" style={{ left: pct(t) }} />)}
      <div className="head" style={{ left: pct(time) }} />
      {hover !== null && <span className="tip" style={{ left: pct(hover) }}>{fmtTime(hover)}</span>}
    </div>
  );
}
