import { getResult, NoteOut, Result, viewFrameUrl } from "./api";
import { loadSounds } from "./player";

const PATIENCE = 5000; // ms to wait for the picture and the sounds: the result can do without them

/** Where the result page starts: just before the first note. */
export const startTime = (notes: NoteOut[]) => (notes.length ? Math.max(0, Math.min(...notes.map((n) => n.start)) - 1) : 0);

/** The frame of the video at a time of the song. */
export function frameOf({ view, video_offset }: Result, time: number): number {
  const last = view.frames > 0 ? view.frames - 1 : Infinity;
  return Math.min(last, Math.max(0, Math.round((time + video_offset) * view.fps)));
}

/** The result, and with `all` also its first picture and its sounds, so the page opens ready to play. */
export async function prepareResult(jobId: string, all: boolean): Promise<Result> {
  const res = await getResult(jobId);
  if (all) {
    const work: Promise<unknown>[] = [loadSounds(res.notes)];
    if (res.has_video) {
      const img = new Image();
      img.src = viewFrameUrl(jobId, frameOf(res, startTime(res.notes)), res.view);
      work.push(img.decode());
    }
    await Promise.race([Promise.allSettled(work), new Promise((done) => window.setTimeout(done, PATIENCE))]);
  }
  return res;
}
