import { useState } from "react";
import { clipUrl, downloadFile, frameUrl, videoUrl } from "./api";
import { fmtTime } from "./notes";

interface Props {
  jobId: string;
  /** Piano-roll playhead (seconds into the MIDI file), to start the clip there. */
  playhead?: number;
  /** Where the MIDI file starts in the video (the trimmed intro). */
  offset?: number;
}

/** Save the whole video, a short clip or one frame of it, e.g. to show someone a spot that came out wrong. */
export default function ClipDownload({ jobId, playhead, offset = 0 }: Props) {
  const [start, setStart] = useState(() => Math.max(0, Math.round(offset * 10) / 10));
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
      <summary>Tools: save the video, a clip or a frame</summary>
      <div className="row">
        {/* a plain link: the browser saves a large file as it arrives, not after holding all of it */}
        <a className="button" href={videoUrl(jobId)} download>Download full video</a>
      </div>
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
      <p className="muted">Starts at {fmtTime(start)} in the video.{playhead !== undefined && Math.abs(offset) >= 0.05
        ? ` The piano roll starts at the first note, ${fmtTime(Math.max(0, offset))} into the video.` : ""}</p>
      <div className="row">
        {playhead !== undefined && (
          <button type="button" onClick={() => setStart(Math.max(0, Math.round((playhead + offset - 1) * 10) / 10))}>Use playhead (1 s earlier)</button>
        )}
        <button type="button" disabled={busy !== null} onClick={() => run("clip")}>{busy === "clip" ? "Cutting clip…" : "Download clip (.mp4)"}</button>
        <button type="button" disabled={busy !== null} onClick={() => run("frame")}>{busy === "frame" ? "Grabbing frame…" : "Download frame (.png)"}</button>
      </div>
      {error && <p className="notice err" role="alert">{error}</p>}
    </details>
  );
}
