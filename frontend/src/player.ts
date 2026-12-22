import type { NoteOut } from "./api";

const AHEAD = 1.5; // seconds of song scheduled ahead of the audio clock
const TICK = 250; // ms between scheduling passes (a hidden tab runs them about once a second)
const LEAD = 0.1; // seconds between pressing play and the first note

/** Minimal Web Audio piano-ish synth: two partials with a decaying envelope.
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
  }

  get position(): number {
    if (!this.playing || !this.ctx) return this.offset;
    return Math.min(this.duration, this.offset + (this.ctx.currentTime - this.startedAt) * this.rate);
  }

  /** Play from `from` seconds; `muted` holds the tracks to leave out. */
  async play(from: number, muted: Set<number>, rate = 1) {
    this.stop(from);
    this.ctx ??= new AudioContext({ latencyHint: "playback" });
    await this.ctx.resume();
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
    master.gain.value = 0.25;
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
        const start = Math.max(t0 + (n.start - from) / rate, ctx.currentTime);
        if (start > horizon) break;
        const ring = this.ring.get(n) ?? n.end;
        this.voice(ctx, master, n, start, t0 + (n.end - from) / rate, t0 + (ring - from) / rate);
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

  private voice(ctx: AudioContext, master: GainNode, n: NoteOut, start: number, end: number, ring: number) {
    const f = 440 * Math.pow(2, (n.pitch - 69) / 12);
    const g = ctx.createGain();
    const peak = 0.5 * Math.min(1, 1.6 - n.pitch / 90) * Math.pow(n.velocity / 80, 1.6);
    g.gain.setValueAtTime(0, start);
    g.gain.linearRampToValueAtTime(peak, start + 0.008);
    g.gain.exponentialRampToValueAtTime(peak * 0.25, start + 0.4);
    g.gain.setValueAtTime(peak * 0.25, Math.max(start + 0.4, end));
    if (ring > Math.max(start + 0.45, end + 0.05)) { // the string goes on by itself, dying away
      g.gain.exponentialRampToValueAtTime(peak * 0.25 * Math.exp(-(ring - end) / 1.5), ring);
      end = ring;
    }
    g.gain.linearRampToValueAtTime(0.0001, Math.max(start + 0.45, end + 0.15));
    g.connect(master);
    const stopAt = Math.max(start + 0.5, end + 0.2);
    for (const [type, mult, vol] of [["triangle", 1, 1], ["sine", 2, 0.3]] as const) {
      const o = ctx.createOscillator();
      const og = ctx.createGain();
      og.gain.value = vol;
      o.type = type;
      o.frequency.value = f * mult;
      o.connect(og).connect(g);
      o.onended = () => {
        og.disconnect();
        g.disconnect();
      };
      o.start(start);
      o.stop(stopAt);
    }
  }

  stop(position = 0) {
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
