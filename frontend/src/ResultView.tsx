import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { getResult, midiUrl, Result } from "./api";
import ClipDownload from "./ClipDownload";
import PianoRoll from "./PianoRoll";
import CompareView from "./CompareView";
import { Player } from "./player";
import { fmtTime } from "./notes";
import { useStored } from "./storage";
import { trackColors, trackVar } from "./tracks";

interface Props {
  jobId: string;
  themeId: string;
  onAdjust: () => void;
  onReset: () => void;
}

const SPEEDS = [0.5, 0.75, 1, 1.25, 1.5];
const INFO_LABELS: Record<string, string> = {
  speed: "Bars fall at (pixels per second)",
  threshold: "Bar threshold (colour distance)",
  bars: "Bar widths",
  outlined: "Bars drawn as outlines",
  bursts: "Flashes and cuts ignored (bars appearing at once)",
  tracks: "Hands",
};

export default function ResultView({ jobId, themeId, onAdjust, onReset }: Props) {
  const [res, setRes] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [time, setTime] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [muted, setMuted] = useState<Set<number>>(new Set());
  const [rate, setRate] = useState(1);
  const [zoom, setZoom] = useState(80);
  const player = useRef<Player | null>(null);
  const [pref, setPref] = useStored("v2m.videoColors", { on: false });
  const [tab, setTab] = useState<"video" | "roll">("video"); // the video with the notes over it comes first

  useEffect(() => {
    getResult(jobId)
      .then((r) => {
        setRes(r);
        if (r.notes.length) setTime(Math.max(0, Math.min(...r.notes.map((n) => n.start)) - 1));
      })
      .catch((e) => setError(e.message));
  }, [jobId]);

  const tracks = res?.tracks ?? [];
  const first = useMemo(() => (res?.notes.length ? Math.min(...res.notes.map((n) => n.start)) : 0), [res]);
  const duration = useMemo(() => (res?.notes.length ? Math.max(...res.notes.map((n) => n.end)) : 0), [res]);
  const colors = useMemo(() => (pref.on ? tracks.map((t) => t.color) : trackColors(tracks.length)), [pref.on, tracks, themeId]);
  const cssColor = (i: number) => (pref.on ? tracks[i].color : trackVar(i, tracks.length));
  const stem = res?.file_stem || "output";

  useEffect(() => {
    if (!res) return;
    const p = new Player(res.notes, duration);
    player.current = p;
    return () => p.stop();
  }, [res, duration]);

  useEffect(() => {
    if (!playing) return;
    let raf = 0;
    const tick = () => {
      const p = player.current!;
      setTime(p.position);
      if (!p.playing || p.position >= duration) setPlaying(false);
      else raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [playing, duration]);

  const toggle = useCallback(async () => {
    const p = player.current;
    if (!p || !duration) return;
    if (playing) {
      p.pause();
      setPlaying(false);
    } else {
      await p.play(time >= duration ? Math.max(0, first - 0.5) : time, muted, rate);
      setPlaying(true);
    }
  }, [playing, time, duration, first, muted, rate]);

  const seek = useCallback(async (t: number) => {
    const p = player.current;
    if (!p) return;
    const clamped = Math.min(Math.max(0, t), duration);
    setTime(clamped);
    if (playing) await p.play(clamped, muted, rate);
    else p.stop(clamped);
  }, [playing, muted, rate, duration]);

  // changing tracks or speed while playing takes effect immediately
  const restartWith = async (nextMuted = muted, nextRate = rate) => {
    if (playing && player.current) await player.current.play(player.current.position, nextMuted, nextRate);
  };

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (/^(INPUT|SELECT|TEXTAREA|BUTTON|SUMMARY|A)$/.test(el.tagName)) return;
      if (e.code === "Space") { e.preventDefault(); toggle(); }
      else if (e.code === "ArrowLeft") seek(time - 2);
      else if (e.code === "ArrowRight") seek(time + 2);
      else if (e.code === "Home") seek(Math.max(0, first - 1));
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggle, seek, time, first]);

  if (!res) return <div className="card">{error ? <p className="notice err">{error}</p> : <p className="muted">Loading…</p>}</div>;

  const flip = (i: number) => {
    const next = new Set(muted);
    if (next.has(i)) next.delete(i);
    else next.add(i);
    setMuted(next);
    restartWith(next);
  };
  const infoRows = Object.entries(res.info).filter(([k]) => k in INFO_LABELS && (typeof res.info[k] !== "number" || k === "threshold" || k === "speed" || Number(res.info[k]) > 0));
  const changes = res.tempo.map.length - 1;
  const tempoTitle = res.tempo.map.map((p) => `${fmtTime(p.time)}: ${Math.round(p.bpm)} BPM`).join("\n")
    + (res.video_offset >= 0.05 ? `\nThe file starts at ${fmtTime(res.video_offset)} of the video, on the first note.` : "");

  return (
    <div className="card result">
      <h2>{res.notes.length ? "Your MIDI is ready 🎉" : "No notes found"}</h2>
      {res.title && <p className="muted small" title="Downloads are named after the video">{res.title}</p>}
      {res.video_offset >= 0.5 && (
        <p className="muted small">
          The {fmtTime(res.video_offset)} before the first note is trimmed off: the MIDI file and the piano roll start with the music.
          (To keep it, untick <i>Start the file at the first note</i> under More options.)
        </p>
      )}

      <ul className="stats">
        <li><b>{res.notes.length}</b><span>notes</span></li>
        {tracks.length > 1 && tracks.map((t, i) => (
          <li key={i}><b style={{ color: cssColor(i) }}>{t.count}</b><span>{t.name.toLowerCase()}</span></li>
        ))}
        <li><b>{fmtTime(Math.max(0, duration - first))}</b><span>of music</span></li>
        <li title={tempoTitle}><b>{Math.round(res.tempo.bpm)}</b><span>BPM{changes ? ` · ${changes} tempo change${changes > 1 ? "s" : ""}` : ""}</span></li>
        <li><b>{res.keyboard.low_name}–{res.keyboard.high_name}</b><span>keyboard</span></li>
      </ul>

      <div className="downloads">
        <a className="button primary big" href={midiUrl(jobId)} download={`${stem}.mid`}>⬇ Download MIDI</a>
        {tracks.length > 1 && (
          <>
            <span className="muted small">{tracks.length} tracks in one file. Or just one:</span>
            {tracks.map((t, i) => (
              <a key={i} className="button" href={midiUrl(jobId, i)} download={`${stem} (${t.name.toLowerCase()}).mid`}>{t.name} only</a>
            ))}
          </>
        )}
      </div>

      {res.notes.length > 0 ? (
        <>
          <div className="transport">
            {tab === "roll" && ( // on the Video tab these sit in the editor's own toolbar
              <>
                <button className="primary play" onClick={toggle} aria-label={playing ? "Pause" : "Play"}>{playing ? "⏸ Pause" : "▶ Play"}</button>
                <button onClick={() => seek(Math.max(0, first - 1))} aria-label="Back to the first note">⏮</button>
                <span className="clock" aria-live="off">{fmtTime(time)} / {fmtTime(duration)}</span>
              </>
            )}
            <span className="spacer" />
            {tracks.length > 1 && tracks.map((t, i) => (
              <button key={i} type="button" className={"chip tchip" + (muted.has(i) ? "" : " on")} aria-pressed={!muted.has(i)}
                style={{ "--c": cssColor(i) } as React.CSSProperties} onClick={() => flip(i)} title={`Play ${t.name.toLowerCase()}`}>
                {t.name}
              </button>
            ))}
            <label className="inline" title="Draw the notes in the colours seen in the video">
              <input type="checkbox" checked={pref.on} onChange={(e) => setPref({ on: e.target.checked })} /> Video colours
            </label>
            <label className="inline">Speed
              <select value={rate} onChange={(e) => { const r = Number(e.target.value); setRate(r); restartWith(muted, r); }}>
                {SPEEDS.map((s) => <option key={s} value={s}>{s}×</option>)}
              </select>
            </label>
          </div>
          <div className="view-tabs" role="tablist" aria-label="How to see the notes">
            <button type="button" role="tab" aria-selected={tab === "video"} className={tab === "video" ? "on" : ""} onClick={() => setTab("video")}
              title="The video with your MIDI's notes drawn over it, to check and fix them">Video</button>
            <button type="button" role="tab" aria-selected={tab === "roll"} className={tab === "roll" ? "on" : ""} onClick={() => setTab("roll")}
              title="All the notes as a piano roll, with the beats and bars written to the file">Piano roll</button>
          </div>
          {tab === "video" ? (
            <CompareView jobId={jobId} res={res} time={time} duration={duration} playing={playing} colors={colors} onSeek={seek}
              onEdited={(r) => { setPlaying(false); setRes(r); }} onPlay={toggle} onRewind={() => seek(Math.max(0, first - 1))} />
          ) : (
            <>
              <PianoRoll notes={res.notes} duration={duration} time={time} zoom={zoom} colors={colors} muted={muted} onSeek={seek} tempo={res.tempo.map} bars={res.tempo.bars}
                redraw={themeId} jumpTo={Math.max(0, first - 1)} />
              <div className="roll-tools">
                <label className="inline">Zoom
                  <input type="range" min={20} max={240} value={zoom} onChange={(e) => setZoom(Number(e.target.value))} />
                </label>
                <span className="muted small">Lines mark the beats and bars written to the file · Click the roll to jump · Space plays/pauses · ←/→ skip 2 s</span>
              </div>
            </>
          )}
        </>
      ) : (
        <p className="notice err">No notes were found. Go back and check the keyboard, or raise the sensitivity under More options.</p>
      )}

      <div className="row">
        <button
          onClick={() => {
            if (!res.edits || window.confirm(`Converting again starts from the video and loses your ${res.edits} fix${res.edits === 1 ? "" : "es"}. Go on?`)) onAdjust();
          }}
        >
          Adjust and convert again
        </button>
        <button onClick={onReset}>Convert another video</button>
      </div>

      <details className="clipbox">
        <summary>Details</summary>
        {infoRows.length > 0 && (
          <ul className="facts">{infoRows.map(([k, v]) => <li key={k}>{INFO_LABELS[k]}: <b>{v}</b></li>)}</ul>
        )}
        <pre className="log">{res.log.join("\n")}</pre>
      </details>
      <ClipDownload jobId={jobId} playhead={time} offset={res.video_offset} />
    </div>
  );
}
