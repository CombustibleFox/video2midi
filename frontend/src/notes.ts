const NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
export const noteName = (m: number) => `${NAMES[m % 12]}${Math.floor(m / 12) - 1}`;
export const isBlack = (m: number) => [1, 3, 6, 8, 10].includes(m % 12);

const BLACK_AFTER = [1, 1, 0, 1, 1, 1, 0];
const WHITE_SEMIS = [0, 2, 4, 5, 7, 9, 11];

/** Pitch of the rightmost key of a keyboard with `whiteKeys` white keys starting at MIDI pitch `first`. */
export function lastMidi(first: number, whiteKeys: number): number {
  let idx = WHITE_SEMIS.indexOf(first % 12);
  if (idx < 0) idx = 0;
  let pitch = first;
  for (let i = 0; i < whiteKeys - 1; i++) pitch += BLACK_AFTER[(idx + i) % 7] ? 2 : 1;
  return pitch;
}

export const fmtSize = (b: number) => (b >= 1e9 ? `${(b / 1e9).toFixed(1)} GB` : b >= 1e5 ? `${(b / 1e6).toFixed(1)} MB` : `${Math.ceil(b / 1e3)} KB`);

/** When something happened (seconds since 1970), as people say it. */
export const fmtAgo = (at: number) => {
  const then = new Date(at * 1000);
  const minutes = Math.floor((Date.now() - then.getTime()) / 60000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const midnight = new Date().setHours(0, 0, 0, 0);
  if (then.getTime() >= midnight) return "today";
  if (then.getTime() >= midnight - 86400000) return "yesterday";
  return then.toLocaleDateString(undefined, { day: "numeric", month: "short", year: then.getFullYear() === new Date().getFullYear() ? undefined : "numeric" });
};

export const fmtTime = (s: number) => {
  const t = Math.round(s * 10) / 10; // so 59.97 reads 1:00.0, not 0:60.0
  return `${Math.floor(t / 60)}:${(t % 60).toFixed(1).padStart(4, "0")}`;
};
