import type { NoteOut } from "./api";

const AHEAD = 1.5; // seconds of song scheduled ahead of the audio clock
const TICK = 250; // ms between scheduling passes (a hidden tab runs them about once a second)
const LEAD = 0.1; // seconds between pressing play and the first note
const VOLUME = 0.6;
const UNDAMPED = 90; // the strings of a piano's highest keys have no dampers: they ring on when let go
const TAIL = 0.5; // seconds over which a recording fades at its end

/** A recorded piano: every third key, by MIDI number (see public/credits.txt). */
const FILES = new Map(
  Object.entries(import.meta.glob<string>("./piano/*.mp3", { eager: true, query: "?url", import: "default" }))
    .map(([path, url]) => [Number(/(\d+)\.mp3$/.exec(path)![1]), url]),
);

interface Sample {
  buffer: AudioBuffer;
  /** Seconds of silence before the key is struck. */
  silence: number;
}

const samples = new Map<number, Promise<Sample>>();

/** The recorded key nearest to a pitch: at most a semitone away. */
const nearest = (pitch: number) => [...FILES.keys()].reduce((a, b) => (Math.abs(b - pitch) < Math.abs(a - pitch) ? b : a));

function load(key: number): Promise<Sample> {
  let sample = samples.get(key);
  if (!sample) {
    sample = fetchSample(FILES.get(key)!);
    sample.catch(() => samples.delete(key)); // so the next try asks again
    samples.set(key, sample);
  }
  return sample;
}

async function fetchSample(url: string): Promise<Sample> {
  const r = await fetch(url).catch(() => null);
  if (!r?.ok) throw new Error("The piano sound could not be loaded.");
  const buffer = await new OfflineAudioContext(2, 1, 48000).decodeAudioData(await r.arrayBuffer());
  const wave = buffer.getChannelData(0);
  const early = wave.subarray(0, buffer.sampleRate / 5);
  const loud = 0.02 * early.reduce((m, v) => Math.max(m, Math.abs(v)), 0);
  const struck = early.findIndex((v) => Math.abs(v) > loud);
  return { buffer, silence: Math.max(0, struck / buffer.sampleRate - 0.002) };
}

/** Load the recordings these notes need. */
export const loadSounds = (notes: NoteOut[]) =>
  Promise.all([...new Set(notes.map((n) => nearest(n.pitch)))].map(async (key) => [key, await load(key)] as const));

/** Plays the notes on a sampled piano.
 *
 * Notes are scheduled a little ahead as the song plays, not all at once: building the nodes of
 * a whole song stalls the page, so the first notes come late, and thousands of waiting nodes
 * load the audio thread until it crackles. */
export class Player {
  private ctx: AudioContext | null = null;
  private master: GainNode | null = null;
  private limiter: DynamicsCompressorNode | null = null;
  private startedAt = 0; // ctx time corresponding to song time `offset`
  private offset = 0;
  private rate = 1;
  playing = false;
  private stopTimer: number | undefined;
  private tickTimer: number | undefined;
  private sorted: NoteOut[];

  private sounds = new Map<number, Sample>(); // the recordings this song needs, by key
  private run = 0; // counts up at every play and stop

  private ring = new Map<NoteOut, number>(); // when a note held on by the pedal dies away

  /** `pedal`: when it is held, as (down, up) in order. */
  constructor(notes: NoteOut[], private duration: number, pedal: [number, number][] = []) {
    this.sorted = [...notes].sort((a, b) => a.start - b.start);
    const struck = new Map<number, number>(); // pitch -> when it is next struck, going back from the end
    for (let i = this.sorted.length - 1; i >= 0; i--) {
      const n = this.sorted[i];
      const held = pedal.find(([down, up]) => down <= n.end && n.end < up);
      if (held) this.ring.set(n, Math.min(held[1], struck.get(n.pitch) ?? Infinity));
      struck.set(n.pitch, n.start);
    }
    this.load().catch(() => undefined); // ready by the time play is pressed; a failure shows then
  }

  private async load() {
    this.sounds = new Map(await loadSounds(this.sorted));
  }

  get position(): number {
    if (!this.playing || !this.ctx) return this.offset;
    return Math.min(this.duration, this.offset + (this.ctx.currentTime - this.startedAt) * this.rate);
  }

  /** Play from `from` seconds; `muted` holds the tracks to leave out. */
  async play(from: number, muted: Set<number>, rate = 1) {
    this.stop(from);
    this.ctx ??= new AudioContext({ latencyHint: "playback" });
    const run = this.run;
    await Promise.all([this.ctx.resume(), this.load()]);
    if (run !== this.run) return; // stopped or started anew meanwhile
    const ctx = this.ctx;
    // a limiter: dense chords add up past full scale, which clips
    const limiter = ctx.createDynamicsCompressor();
    limiter.threshold.value = -6;
    limiter.knee.value = 6;
    limiter.ratio.value = 12;
    limiter.attack.value = 0.003;
    limiter.release.value = 0.15;
    limiter.connect(ctx.destination);
    this.limiter = limiter;
    const master = ctx.createGain();
    master.gain.value = VOLUME;
    master.connect(limiter);
    this.master = master;
    this.rate = rate;
    const t0 = ctx.currentTime + LEAD;
    const queue = this.sorted.filter((n) => !muted.has(n.track) && n.end > from);
    let next = 0;
    const schedule = () => {
      if (this.master !== master) return;
      const horizon = ctx.currentTime + AHEAD;
      while (next < queue.length) {
        const n = queue[next];
        const start = t0 + (n.start - from) / rate;
        if (start > horizon) break;
        const ring = this.ring.get(n) ?? n.end;
        this.voice(ctx, master, n.pitch, start, t0 + (Math.max(n.end, ring) - from) / rate);
        next++;
      }
      if (next >= queue.length) window.clearInterval(this.tickTimer);
    };
    schedule();
    this.tickTimer = window.setInterval(schedule, TICK);
    this.offset = from;
    this.startedAt = t0;
    this.playing = true;
    this.stopTimer = window.setTimeout(() => this.stop(this.duration), ((this.duration - from) / rate + 0.5) * 1000);
  }

  /** One note: struck at `start`, let go at `off`, both on the audio clock. */
  private voice(ctx: AudioContext, master: GainNode, pitch: number, start: number, off: number) {
    const key = nearest(pitch);
    const { buffer, silence } = this.sounds.get(key)!;
    const speed = Math.pow(2, (pitch - key) / 12);
    const now = Math.max(start, ctx.currentTime);
    const over = start + (buffer.duration - silence) / speed; // when the recording ends
    if (now >= over - TAIL) return;
    const g = ctx.createGain();
    if (now > start) { // begun in the middle of the note: go on from there, without striking it again
      g.gain.setValueAtTime(0, now);
      g.gain.linearRampToValueAtTime(1, now + 0.01);
    }
    let end = over;
    const damped = Math.max(off, now + 0.05);
    if (pitch < UNDAMPED && damped < over - TAIL) {
      const fall = 0.05 + 0.002 * Math.max(0, 72 - pitch); // seconds: low strings take longer to stop
      g.gain.setTargetAtTime(0, damped, fall);
      end = Math.min(over, damped + 8 * fall);
    } else {
      g.gain.setValueAtTime(1, over - TAIL);
      g.gain.linearRampToValueAtTime(0, over);
    }
    const s = ctx.createBufferSource();
    s.buffer = buffer;
    s.playbackRate.value = speed;
    s.connect(g).connect(master);
    s.onended = () => g.disconnect();
    s.start(now, silence + (now - start) * speed);
    s.stop(end);
  }

  stop(position = 0) {
    this.run++;
    window.clearTimeout(this.stopTimer);
    window.clearInterval(this.tickTimer);
    if (this.master) {
      this.master.disconnect(); // silences everything already scheduled
      this.master = null;
    }
    this.limiter?.disconnect();
    this.limiter = null;
    this.playing = false;
    this.offset = position;
  }

  pause() {
    this.stop(this.position);
  }
}
