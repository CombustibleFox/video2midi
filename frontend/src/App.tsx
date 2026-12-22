import { useEffect, useRef, useState } from "react";
import { convertJob, createFromUrl, DEFAULT_OPTIONS, deleteJob, leaveJob, Options, Result, updateYtdlp, WORKING } from "./api";
import CheckView from "./CheckView";
import Progress from "./Progress";
import { prepareResult } from "./prepare";
import Projects from "./Projects";
import ResultView from "./ResultView";
import Scene from "./Scene";
import StartForm from "./StartForm";
import Stepper from "./Stepper";
import ThemeSwitcher from "./ThemeSwitcher";
import { useStored } from "./storage";
import { logoUrl, useTheme } from "./themes";
import { refreshJob, useJob } from "./useJob";

/** The open video lives in the address (#job=…), so a reload or a video opened from the command line finds it. */
const jobFromHash = () => /job=(\w{32})/.exec(window.location.hash)?.[1] ?? null;

export default function App() {
  const [theme, setTheme] = useTheme();
  const [jobId, setJobIdState] = useState<string | null>(jobFromHash);
  const [options, setOptions] = useStored<Options>("v2m-options", DEFAULT_OPTIONS);
  const [octave, setOctave] = useState(0);
  const [adjusting, setAdjusting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [updating, setUpdating] = useState<string | null>(null);
  const [job, lost, setJob] = useJob(jobId);
  const converted = useRef(false); // a conversion was seen running

  const setJobId = (id: string | null) => {
    setJobIdState(id);
    converted.current = false;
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

  // a song opened again: go on with the options it was converted with
  useEffect(() => {
    if (!job || job.id !== jobId || !job.has_result) return;
    const { octave_shift, ...used } = job.options;
    setOctave(octave_shift ?? 0);
    setOptions({ ...options, ...used });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [job?.id]);

  useEffect(() => {
    document.title = job?.title ? `${job.title} – video2midi` : "video2midi";
  }, [job?.title]);

  const reset = () => {
    const old = jobId;
    setJobId(null);
    if (options.start || options.end) setOptions({ ...options, start: "", end: "" }); // which part to convert belongs to one video
    if (old) window.setTimeout(() => leaveJob(old), 500); // after any check on it that is under way
  };

  // A failed download: update yt-dlp (YouTube breaks old versions often) and try the link again.
  const updateAndRetry = async () => {
    if (!job?.url) return;
    setError(null);
    setUpdating(job.error_kind === "missing" ? "Installing yt-dlp…" : "Updating yt-dlp…");
    try {
      const { version } = await updateYtdlp();
      setUpdating(`yt-dlp ${version} is ready. Trying again…`);
      const next = await createFromUrl(job.url);
      const old = jobId;
      setJobId(next.id);
      if (old) deleteJob(old);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUpdating(null);
    }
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
  const showResult = job?.id === jobId && status === "done" && !adjusting;
  const failed = status === "error" && !checking;

  // what the result page needs is loaded first; after a conversion that is its last step
  const [ready, setReady] = useState<{ key: string; result?: Result; error?: string } | null>(null);
  if (status === "reading" || status === "detecting" || status === "finishing") converted.current = true;
  const resultKey = showResult ? `${jobId}-${job!.version}` : null;
  useEffect(() => {
    if (!resultKey) { setReady(null); return; } // (fixes made meanwhile are fetched again)
    let stop = false;
    const done = (r: { result?: Result; error?: string }) => { if (!stop) setReady({ key: resultKey, ...r }); converted.current = false; };
    prepareResult(jobId!, converted.current).then((result) => done({ result }), (e) => done({ error: e.message }));
    return () => { stop = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [resultKey]);
  const loaded = ready?.key === resultKey ? ready : null;
  const preparing = showResult && !loaded;
  const step: 1 | 2 | 3 =
    !jobId || status === "downloading" || status === "queued" || (status === "finding" && !checking) || (failed && !job?.has_image) ? 1 : checking || failed ? 2 : 3;

  return (
    <>
      <Scene theme={theme.id} />
      <main>
        <header className="top">
          <div className="brand">
            <img className="logo" src={logoUrl(theme)} alt="" />
            <h1>video2midi</h1>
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
            {job!.url && job!.error_kind && job!.error_kind !== "unavailable" && (
              <p className="muted">
                Updating yt-dlp usually fixes this. If not, download the video another way and choose the file.
              </p>
            )}
            {updating && <p role="status"><strong>{updating}</strong></p>}
            <div className="row">
              {job!.url && job!.error_kind && job!.error_kind !== "unavailable" && (
                <button className="primary" disabled={!!updating} onClick={updateAndRetry}>
                  {job!.error_kind === "missing" ? "Install yt-dlp" : "Update yt-dlp"}
                </button>
              )}
              {job!.has_image && <button onClick={() => setAdjusting(true)}>Back</button>}
              <button className={job!.error_kind ? "" : "primary"} disabled={!!updating} onClick={reset}>Choose another video</button>
            </div>
          </div>
        )}

        {!jobId && <StartForm options={options} onOptions={setOptions} onStarted={setJobId} />}
        {!jobId && <Projects onOpen={setJobId} />}
        {((jobId && !job && !lost) || (preparing && !converted.current)) && <div className="card"><p className="muted">Loading…</p></div>}
        {((working && !checking) || (preparing && converted.current)) && <Progress job={job} theme={theme} isLink={!!job?.url} />}
        {checking && (
          <CheckView job={job!} options={options} onOptions={setOptions} octave={octave} onOctave={setOctave} onConvert={convert} onBack={reset} />
        )}
        {loaded?.error && <div className="card"><p className="notice err" role="alert">{loaded.error}</p></div>}
        {loaded?.result && <ResultView key={resultKey} jobId={jobId!} result={loaded.result} themeId={theme.id} onAdjust={() => setAdjusting(true)} onReset={reset}
          onSound={(s) => setOptions({ ...options, ...s })} />}
      </main>
    </>
  );
}
