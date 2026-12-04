import { useEffect, useState } from "react";
import { getJob, JobState, ping, WORKING } from "./api";

/**
 * Follows a job on the server: quickly while it works, slowly otherwise.
 * The polling also tells the server the page is still open (it may exit when nobody is looking).
 */
export function useJob(id: string | null): [JobState | null, string | null, (s: JobState) => void] {
  const [state, setState] = useState<JobState | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setState(null);
    setError(null);
    if (!id) {
      const t = window.setInterval(ping, 30000);
      return () => window.clearInterval(t);
    }
    let stop = false;
    let timer = 0;
    const poll = async () => {
      window.clearTimeout(timer);
      let working = true;
      try {
        const s = await getJob(id);
        if (stop) return;
        working = WORKING.includes(s.status);
        setState((old) => (old && old.version === s.version && old.status === s.status ? old : s));
        setError(null);
      } catch (e) {
        if (stop) return;
        setError((e as Error).message);
      }
      window.clearTimeout(timer);
      timer = window.setTimeout(poll, working ? 300 : 3000);
    };
    poll();
    window.addEventListener("v2m-refresh", poll);
    return () => {
      stop = true;
      window.clearTimeout(timer);
      window.removeEventListener("v2m-refresh", poll);
    };
  }, [id]);

  return [state, error, setState];
}

/** Ask useJob to check the job now (after starting a step). */
export const refreshJob = () => window.dispatchEvent(new Event("v2m-refresh"));
