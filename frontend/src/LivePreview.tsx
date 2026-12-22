import { useEffect, useState } from "react";
import { getLive, LiveState, liveFrameUrl } from "./api";
import { fmtTime } from "./notes";

const POLL = 350; // ms

/** The frame being read, and how far the conversion is. */
export default function LivePreview({ jobId }: { jobId: string }) {
  const [state, setState] = useState<LiveState | null>(null);
  const [frame, setFrame] = useState<string | null>(null);

  useEffect(() => {
    let stop = false;
    let timer = 0;
    let shown = -1;
    let loading = false;
    const poll = async () => {
      try {
        const s = await getLive(jobId);
        if (stop) return;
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
      <div className="live-frame">
        {frame ? <img src={frame} alt="The frame being read, with the bars about to reach the keys outlined" /> : <span className="muted small">Starting…</span>}
      </div>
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
