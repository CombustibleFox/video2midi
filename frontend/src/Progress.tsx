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
  ["reading", "Read video"],
  ["detecting", "Find notes"],
  ["finishing", "Prepare result"],
];

const TITLES: Record<string, string> = {
  queued: "Starting",
  downloading: "Downloading",
  finding: "Finding the keyboard",
  reading: "Reading the video",
  detecting: "Finding notes",
  finishing: "Preparing the result",
};

export default function Progress({ job, theme, isLink }: { job: JobState | null; theme: ThemeInfo; isLink: boolean }) {
  const [cancelling, setCancelling] = useState(false);
  const [pref, setPref] = useStored("v2m.livePreview", { on: true });
  const pct = Math.round((job?.progress ?? 0) * 100);
  const status = job?.status === "done" ? "finishing" : job?.status ?? "queued"; // done, but the page is still loading it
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
      <h2>{TITLES[status] ?? status}…{pct > 0 && pct < 100 && ` ${pct}%`}</h2>
      <div className={"track" + (theme.playful ? " playful" : "")} role="progressbar" aria-label={TITLES[status] ?? status}
        aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
        <div className="fill" style={{ width: `${pct}%` }} />
        {theme.playful && (
          <div className="rider" style={{ left: `${pct}%` }}><Mascot kind={theme.playful} size={44} /></div>
        )}
      </div>
      <ul className="stages">
        {stages.map(([s, label], i) => (
          <li key={s} className={i < at ? "done" : i === at ? "now" : ""}>{i < at ? "✓ " : ""}{label}</li>
        ))}
      </ul>
      {(status === "reading" || status === "detecting" || status === "finishing") && job && (
        <>
          <div className="row">
            {status === "reading" && <button type="button" onClick={cancel} disabled={cancelling}>{cancelling ? "Stopping…" : "Cancel"}</button>}
            <label className="inline" title="A rough first pass; the result is more accurate">
              <input type="checkbox" checked={pref.on} onChange={(e) => setPref({ on: e.target.checked })} /> Live preview
            </label>
          </div>
          {pref.on && <LivePreview jobId={job.id} />}
        </>
      )}
    </div>
  );
}
