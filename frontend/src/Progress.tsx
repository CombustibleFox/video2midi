import { useState } from "react";
import { cancelJob, JobState } from "./api";
import LivePreview from "./LivePreview";
import Mascot from "./Mascot";
import { useStored } from "./storage";
import type { ThemeInfo } from "./themes";
import { refreshJob } from "./useJob";

const STAGES: [string, string][] = [
  ["downloading", "Download"],
  ["finding", "Find keyboard"],
  ["reading", "Read every frame"],
  ["detecting", "Find notes"],
];

const TITLES: Record<string, string> = {
  queued: "Getting ready",
  downloading: "Downloading the video",
  finding: "Looking for the keyboard",
  reading: "Reading the falling bars in every frame",
  detecting: "Finding the notes",
};

export default function Progress({ job, theme, isLink }: { job: JobState | null; theme: ThemeInfo; isLink: boolean }) {
  const [cancelling, setCancelling] = useState(false);
  const [pref, setPref] = useStored("v2m.livePreview", { on: true });
  const pct = Math.round((job?.progress ?? 0) * 100);
  const status = job?.status ?? "queued";
  const stages = isLink ? STAGES : STAGES.slice(1);
  const at = stages.findIndex(([s]) => s === status);
  const cancel = async () => {
    if (!job) return;
    setCancelling(true);
    await cancelJob(job.id).catch(() => undefined);
    refreshJob();
  };
  return (
    <div className="card progress" role="status" aria-live="polite">
      <h2>{TITLES[status] ?? status}…</h2>
      <div className={"track" + (theme.playful ? " playful" : "")} role="progressbar" aria-label={TITLES[status] ?? status}
        aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
        <div className="fill" style={{ width: `${pct}%` }} />
        {theme.playful && (
          <div className="rider" style={{ left: `${pct}%` }}><Mascot kind={theme.playful} size={44} /></div>
        )}
      </div>
      <p className="muted">{job?.message} {pct > 0 && pct < 100 && <strong>{pct}%</strong>}</p>
      <ul className="stages">
        {stages.map(([s, label], i) => (
          <li key={s} className={i < at ? "done" : i === at ? "now" : ""}>{i < at ? "✓ " : ""}{label}</li>
        ))}
      </ul>
      {(status === "reading" || status === "detecting") && job && (
        <>
          <div className="row">
            {status === "reading" && <button type="button" onClick={cancel} disabled={cancelling}>{cancelling ? "Stopping…" : "Cancel"}</button>}
            <label className="inline" title="Watch the video being read and the notes being found">
              <input type="checkbox" checked={pref.on} onChange={(e) => setPref({ on: e.target.checked })} /> Live preview
            </label>
          </div>
          {pref.on && <LivePreview jobId={job.id} />}
        </>
      )}
    </div>
  );
}
