import { useState } from "react";
import { clipUrl, downloadFile, frameUrl } from "./api";
import { fmtTime } from "./notes";

interface Props {
  jobId: string;
  /** Piano-roll playhead (video seconds), to start the clip there. */
  playhead?: number;
}

/** Save a short clip or one frame of the original video, e.g. to show someone a spot that came out wrong. */
export default function ClipDownload({ jobId, playhead }: Props) {
  const [start, setStart] = useState(0);
  const [length, setLength] = useState(20);
  const [busy, setBusy] = useState<"clip" | "frame" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const run = async (kind: "clip" | "frame") => {
    setError(null);
    setBusy(kind);
    try {
      if (kind === "clip") await downloadFile(clipUrl(jobId, start, length), `clip_${Math.round(start)}s.mp4`);
      else await downloadFile(frameUrl(jobId, start), `frame_${start.toFixed(1)}s.png`);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <details className="clipbox">
      <summary>Tools: save a clip or frame of the video</summary>
      <div className="grid">
        <label>
          Video time (seconds)
          <input type="number" min={0} step={0.1} value={start} onChange={(e) => setStart(Math.max(0, Number(e.target.value) || 0))} />
        </label>
        <label>
          Clip length (seconds, up to 60)
          <input type="number" min={1} max={60} value={length} onChange={(e) => setLength(Math.min(60, Math.max(1, Number(e.target.value) || 20)))} />
        </label>
      </div>
      <p className="muted">Starts at {fmtTime(start)} in the video. Piano-roll times are video times.</p>
      <div className="row">
        {playhead !== undefined && (
          <button type="button" onClick={() => setStart(Math.max(0, Math.round((playhead - 1) * 10) / 10))}>Use playhead (1 s earlier)</button>
        )}
        <button type="button" disabled={busy !== null} onClick={() => run("clip")}>{busy === "clip" ? "Cutting clip…" : "Download clip (.mp4)"}</button>
        <button type="button" disabled={busy !== null} onClick={() => run("frame")}>{busy === "frame" ? "Grabbing frame…" : "Download frame (.png)"}</button>
      </div>
      {error && <p className="notice err" role="alert">{error}</p>}
    </details>
  );
}
