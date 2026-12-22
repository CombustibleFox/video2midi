/** Talking to the local video2midi server (video2midi/server.py). */

export type Hands = "colour" | "one" | "split";
export type Grid = "off" | "1/8" | "1/16" | "1/32";

/** Conversion options. Remembered between visits (except the octave shift, which belongs to one video). */
export interface Options {
  hands: Hands;
  split_at: string; // e.g. "C4"; used when hands is "split"
  sensitivity: number; // >1 catches fainter bars, <1 is stricter
  min_duration: number; // seconds
  hue_tolerance: number; // degrees
  start: string; // "" or m:ss
  end: string;
  tempo: number | null; // fixed tempo in BPM; null finds it in the music
  tempo_changes: boolean; // follow tempo changes when finding the tempo
  grid: Grid; // snap notes to this note value; "off" keeps the times they were played at
  trim: boolean; // start the file at the first note
  pedal: boolean; // add a sustain pedal that changes with the harmony
}

export const DEFAULT_OPTIONS: Options = {
  hands: "colour",
  split_at: "C4",
  sensitivity: 1,
  min_duration: 0.03,
  hue_tolerance: 30,
  start: "",
  end: "",
  tempo: null,
  tempo_changes: true,
  grid: "off",
  trim: true,
  pedal: false,
};

export type Status = "queued" | "downloading" | "finding" | "ready" | "reading" | "detecting" | "finishing" | "done" | "error";
export const WORKING: Status[] = ["queued", "downloading", "finding", "reading", "detecting", "finishing"];

export interface JobState {
  id: string;
  title: string;
  status: Status;
  progress: number;
  message: string;
  error: string | null;
  error_kind: "missing" | "refused" | "unavailable" | "failed" | null; // why a download failed
  url: string | null;
  version: number;
  has_keyboard: boolean;
  has_image: boolean;
  has_result: boolean;
  saved: boolean; // kept in the list of songs
  options: Partial<Options> & { octave_shift?: number }; // of the last conversion
}

export interface Key {
  note: number;
  black: boolean;
  x0: number;
  x1: number;
}

export interface KeyboardInfo {
  found: boolean;
  error: string;
  rows: [number, number] | null; // the band the user marked
  image: { width: number; height: number; version: number };
  video: { width?: number; height?: number; fps?: number; duration?: number };
  keyboard: {
    top: number;
    black_bottom: number;
    bottom: number;
    left: number;
    right: number;
    white_rows: [number, number];
    black_rows: [number, number];
    confidence: number;
    keys: Key[];
  } | null;
}

export interface NoteOut {
  pitch: number;
  start: number; // seconds into the MIDI file (video time = this + Result.video_offset)
  end: number;
  track: number;
  color: string; // as seen in the video
  doubt?: string[]; // why the note may be wrong (keys of Result.doubts), if it may
}

export interface Track {
  name: string;
  color: string; // typical note colour in the video
  count: number;
}

/** Tempo anchors: from `time` (seconds into the file) on, beat `beat` of the file, at `bpm`. */
/** From this beat on, bars are `beats` long (4 = 4/4); the first bar line is on `beat`. */
export interface BarStart {
  beat: number;
  beats: number;
}

export interface TempoPoint {
  time: number;
  beat: number;
  bpm: number;
}

/** A conversion while it runs (GET api/jobs/{id}/live). Times are seconds of the video. */
export interface LiveState {
  time: number; // video time read up to
  start: number;
  end: number;
  rate: number; // video seconds read per second
  frame: number; // changes with every frame read
  count: number; // notes seen so far, roughly
  reading: boolean;
}

/** What to draw over the live picture, in its pixels. */
export interface LiveMarks {
  width: number;
  height: number;
  line: number; // row where the bars meet the keys
  bars: [x0: number, x1: number, y0: number, y1: number, atKeys: boolean][];
  keys: [x0: number, x1: number, y0: number, y1: number, name: string][]; // the ones being reached
}

/** How to draw the result over frames of the video (GET api/jobs/{id}/view/N.jpg). Rows and x are pixels of the video.
 * A note sounding from s to e (video time) shows in the frame at video time t from row hit - (s - t) * speed up to hit - (e - t) * speed. */
export interface ViewInfo {
  fps: number;
  frames: number; // in the video (0 if unknown)
  width: number;
  rows: [number, number]; // the rows the frames are cut to: the falling bars and the keyboard
  hit: number; // the row where the bars meet the keys
  speed: number; // pixels per second the bars fall
  white_rows: [number, number];
  black_rows: [number, number];
  keys: { pitch: number; black: boolean; x0: number; x1: number }[];
}

export interface Result {
  title: string;
  file_stem: string;
  duration: number; // of the video
  video_offset: number; // where the file starts in the video: the intro before the first note is trimmed off
  tracks: Track[];
  notes: NoteOut[];
  doubts?: Record<string, string>; // what each reason a note may be wrong means
  edits?: number; // fixes made by hand since the conversion
  pedal: [number, number][] | null; // when the pedal is held (down, up); null when there is none
  saved: boolean;
  save_error: string; // why the latest changes could not be saved
  has_video: boolean; // false when the video is not where it was
  keyboard: { low: number; high: number; low_name: string; high_name: string };
  tempo: { bpm: number; offset: number; map: TempoPoint[]; bars?: BarStart[] };
  view: ViewInfo;
  info: Record<string, number | string>;
  log: string[];
}

/** A song converted before, kept on this computer. */
export interface Project {
  id: string;
  title: string;
  created: number; // seconds since 1970
  changed: number;
  notes: number;
  seconds: number; // of music
  edits: number;
  size: number; // bytes, with the video if it was uploaded or downloaded
  has_video: boolean;
}

export interface ProjectList {
  projects: Project[]; // last worked on first
  folder: string;
  size: number;
  temporary: boolean; // they could not be kept: gone when video2midi stops
}

async function check(r: Response) {
  if (!r.ok) {
    let msg = r.statusText || `Error ${r.status}`;
    try {
      const body = await r.json();
      if (typeof body.detail === "string") msg = body.detail;
    } catch {
      /* not json */
    }
    throw new Error(msg);
  }
  return r;
}

async function call<T>(method: string, url: string, body?: unknown): Promise<T> {
  let r: Response;
  try {
    r = await fetch(url, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error("video2midi is not running any more. Start it again and reload this page.");
  }
  return (await check(r)).json();
}

export const createFromUrl = (url: string) => call<JobState>("POST", "api/jobs", { url });

export async function createFromFile(file: File): Promise<JobState> {
  const r = await fetch("api/jobs", { method: "POST", headers: { "X-Filename": encodeURIComponent(file.name) }, body: file });
  return (await check(r)).json();
}

export const getJob = (id: string) => call<JobState>("GET", `api/jobs/${id}`);
export const getKeyboard = (id: string) => call<KeyboardInfo>("GET", `api/jobs/${id}/keyboard`);
export const searchKeyboard = (id: string, rows: [number, number] | null) => call<JobState>("POST", `api/jobs/${id}/keyboard`, { rows });
export const convertJob = (id: string, options: Options, octaveShift: number) =>
  call<JobState>("POST", `api/jobs/${id}/convert`, { ...options, octave_shift: octaveShift });
export const cancelJob = (id: string) => call<JobState>("POST", `api/jobs/${id}/cancel`);
export const getLive = (id: string) => call<LiveState>("GET", `api/jobs/${id}/live`);

/** The frame being read, with what was found in it. */
export async function getLivePicture(id: string, frame: number): Promise<{ picture: Blob; marks: LiveMarks }> {
  const r = await fetch(`api/jobs/${id}/live.jpg?f=${frame}`);
  if (!r.ok) throw new Error(r.statusText);
  return { picture: await r.blob(), marks: JSON.parse(r.headers.get("X-Marks")!) };
}
export const getResult = (id: string) => call<Result>("GET", `api/jobs/${id}/result`);

/** A fix by hand: ok, delete, split {at}, join, set {start, end}, add {pitch, start, end, track}, or undo. */
export type NoteEdit =
  | { op: "ok" | "delete" | "join" | "align"; index: number }
  | { op: "delete"; indices: number[] }
  | { op: "split"; index: number; at: number }
  | { op: "set"; index: number; start?: number; end?: number }
  | { op: "add"; pitch: number; start: number; end: number; track: number }
  | { op: "undo" };
export const editNotes = (id: string, edit: NoteEdit) => call<Result & { selected: number | null }>("POST", `api/jobs/${id}/notes`, edit);
/** Install or update yt-dlp for the Python video2midi runs on. Takes effect without a restart. */
export const updateYtdlp = () => call<{ version: string; python: string }>("POST", "api/ytdlp/update", {});
export const ping = () => fetch("api/ping").catch(() => undefined);

export const getProjects = () => call<ProjectList>("GET", "api/projects");
export const deleteProject = (id: string) => call<unknown>("DELETE", `api/jobs/${id}`);
/** Shape the loudness, or add a pedal, without converting again. */
export const setSound = (id: string, sound: { pedal: boolean }) => call<Result>("POST", `api/jobs/${id}/sound`, sound);

/** Done with a video for now: a converted one stays in the list of songs, anything else is removed. */
export function leaveJob(id: string) {
  fetch(`api/jobs/${id}/leave`, { method: "POST", keepalive: true }).catch(() => undefined);
}

export function deleteJob(id: string) {
  fetch(`api/jobs/${id}`, { method: "DELETE", keepalive: true }).catch(() => undefined);
}

export const imageUrl = (id: string, version: number) => `api/jobs/${id}/image.png?v=${version}`;
export const midiUrl = (id: string, track: number | "all" = "all") => `api/jobs/${id}/midi?track=${track}`;
export const clipUrl = (id: string, start: number, duration: number) => `api/jobs/${id}/clip?start=${start}&duration=${duration}`;
/** The whole video, as downloaded or opened. */
export const videoUrl = (id: string) => `api/jobs/${id}/video`;
export const frameUrl = (id: string, t: number) => `api/jobs/${id}/frame?t=${t}`;
/** Frame N of the video, cut to the view's rows; `tag` tells cuts of different results apart. */
export const viewFrameUrl = (id: string, n: number, { rows, width }: Result["view"]) => `api/jobs/${id}/view/${n}.jpg?c=${rows[0]}-${rows[1]}-${width}`;

/** Download a file from the server and hand it to the browser as a save-as. */
export async function downloadFile(url: string, filename: string): Promise<void> {
  const r = await check(await fetch(url));
  const blob = await r.blob();
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
}
