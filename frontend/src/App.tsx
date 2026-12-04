import { useEffect, useState } from "react";
import { convertJob, DEFAULT_OPTIONS, deleteJob, Options, WORKING } from "./api";
import CheckView from "./CheckView";
import Mascot from "./Mascot";
import Progress from "./Progress";
import ResultView from "./ResultView";
import Scene from "./Scene";
import StartForm from "./StartForm";
import Stepper from "./Stepper";
import ThemeSwitcher from "./ThemeSwitcher";
import { useStored } from "./storage";
import { useTheme } from "./themes";
import { refreshJob, useJob } from "./useJob";

/** The open video lives in the address (#job=…), so a reload or a video opened from the command line finds it. */
const jobFromHash = () => /job=(\w{32})/.exec(window.location.hash)?.[1] ?? null;

export default function App() {
  const [theme, setTheme] = useTheme();
  const [jobId, setJobIdState] = useState<string | null>(jobFromHash);
  const [fromLink, setFromLink] = useState(false);
  const [options, setOptions] = useStored<Options>("v2m-options", DEFAULT_OPTIONS);
  const [octave, setOctave] = useState(0);
  const [adjusting, setAdjusting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [job, lost, setJob] = useJob(jobId);

  const setJobId = (id: string | null) => {
    setJobIdState(id);
    setOctave(0);
    setAdjusting(false);
    setError(null);
    window.history.replaceState(null, "", id ? `#job=${id}` : window.location.pathname);
  };

  useEffect(() => {
    const onHash = () => setJobIdState(jobFromHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    document.title = job?.title ? `${job.title} – video2midi` : "video2midi";
  }, [job?.title]);

  const reset = () => {
    const old = jobId;
    setJobId(null);
    if (old) window.setTimeout(() => deleteJob(old), 500); // after any check on it that is under way
  };

  const convert = async () => {
    if (!jobId) return;
    setError(null);
    try {
      setJob(await convertJob(jobId, options, octave)); // at once, so the old result is not shown meanwhile
      setAdjusting(false);
      refreshJob();
    } catch (e) {
      setError((e as Error).message);
    }
  };

  const status = job?.status;
  const working = !!status && WORKING.includes(status);
  // searching again for the keyboard happens in place, over the picture
  const checking = !!job && (status === "ready" || (status === "finding" && job.has_image) || (status === "done" && adjusting) || (status === "error" && adjusting && job.has_image));
  const showResult = status === "done" && !adjusting;
  const failed = status === "error" && !checking;
  const step: 1 | 2 | 3 = !jobId || status === "downloading" || status === "queued" || (status === "finding" && !checking) ? 1 : checking || failed ? 2 : 3;

  return (
    <>
      <Scene theme={theme.id} />
      <main>
        <header className="top">
          <div className="brand">
            {theme.playful ? <Mascot kind={theme.playful} size={38} /> : <span className="logo" aria-hidden="true">🎹</span>}
            <div>
              <h1>video2midi</h1>
              <p className="muted">Falling-notes piano video in, MIDI out</p>
            </div>
          </div>
          <ThemeSwitcher theme={theme} onChange={setTheme} />
        </header>

        <Stepper step={step} busy={working && !checking} />

        {lost && <p className="notice err" role="alert">{lost}</p>}
        {error && <p className="notice err" role="alert">{error}</p>}
        {failed && (
          <div className="card">
            <h2>That didn't work</h2>
            <p className="notice err" role="alert">{job!.error}</p>
            {fromLink && <p className="muted">If the download was refused, save the video with any downloader and drop the file in instead.</p>}
            <div className="row">
              {job!.has_image && <button onClick={() => setAdjusting(true)}>Back to the keyboard</button>}
              <button className="primary" onClick={reset}>Try another video</button>
            </div>
          </div>
        )}

        {!jobId && <StartForm options={options} onOptions={setOptions} onStarted={(id, link) => { setJobId(id); setFromLink(link); }} />}
        {jobId && !job && !lost && <div className="card"><p className="muted">Loading…</p></div>}
        {working && !checking && <Progress job={job} theme={theme} isLink={fromLink} />}
        {checking && (
          <CheckView job={job!} options={options} onOptions={setOptions} octave={octave} onOctave={setOctave} onConvert={convert} onBack={reset} />
        )}
        {showResult && <ResultView key={job!.version} jobId={jobId!} themeId={theme.id} onAdjust={() => setAdjusting(true)} onReset={reset} />}

        <footer>Everything runs on your computer. Videos are not sent anywhere.</footer>
      </main>
    </>
  );
}
