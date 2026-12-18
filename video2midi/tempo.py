"""Tempo: find it (steady or changing), snap notes to a beat grid, start the file at the first note.

Note times never depend on the tempo; it only decides where the beats and bar lines fall, so the
file lines up with the music in notation software and DAWs. Snapping to a grid (`quantize`) is the
one step that moves notes.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
	from .notes import Note

GRIDS = {'1/4': 1.0, '1/8': 0.5, '1/16': 0.25, '1/32': 0.125}  # note value -> grid step in beats
BAR = 4  # beats in a bar: the file is in 4/4, with an odd bar where the downbeat moves


def _resultant(t: np.ndarray, period: float) -> tuple[float, float]:
	"""How well onsets `t` fit a lattice of `period` (0-1), and the lattice's phase in seconds."""
	z = np.exp(2j * np.pi * t / period).mean()
	return float(abs(z)), float(np.angle(z) / (2 * np.pi) * period)


def onset_times(notes: list[Note], merge: float = 0.03) -> np.ndarray:
	"""Note starts, with the notes of one chord (or a quick roll) counted once."""
	t = np.sort(np.array([n.start for n in notes]))
	if len(t) == 0:
		return t
	keep = [t[0]]
	for x in t[1:]:
		if x - keep[-1] > merge:
			keep.append(x)
	return np.array(keep)


def onset_accents(notes: list[Note], merge: float = 0.03) -> tuple[np.ndarray, np.ndarray]:
	"""Onsets as `onset_times` gives them, with how much each one stands out. Chords, long notes and
	above all bass notes mark the beats; the quick notes of a run fall between them, and in syncopated
	music so do some long ones."""
	ns = sorted(notes, key=lambda n: n.start)
	if not ns:
		return np.array([]), np.array([])
	low = np.percentile([n.pitch for n in ns], 25)
	t: list[float] = []
	length: list[float] = []
	bass: list[int] = []
	for n in ns:
		if not t or n.start - t[-1] > merge:
			t.append(n.start)
			length.append(0.0)
			bass.append(0)
		length[-1] += min(n.end - n.start, ACCENT_CAP)
		bass[-1] += n.pitch <= low
	return np.array(t), np.maximum(np.array(length), 1e-3) * (1 + np.array(bass))


def _beat_phase(t: np.ndarray, w: np.ndarray, bpm: float) -> tuple[float, float]:
	"""Where the beats fall, from the accented onsets: (clarity 0-1, phase in seconds)."""
	if len(t) == 0:
		return 0.0, 0.0
	period = 60.0 / bpm
	z = (w * np.exp(2j * np.pi * t / period)).sum() / w.sum()
	return float(abs(z)), float(np.angle(z) / (2 * np.pi) * period)


def _score(t: np.ndarray, bpm: float) -> float:
	beat = 60.0 / bpm
	return sum(w * _resultant(t, beat * m)[0] for w, m in ((1.0, 1.0), (0.5, 0.5), (0.25, 0.25)))


def estimate_tempo(notes: list[Note], lo: float = 60, hi: float = 180, step: float = 0.25) -> tuple[float, float]:
	"""One tempo for the whole piece: (bpm, phase seconds); grid points are phase + k * step beats."""
	t = onset_times(notes)
	if len(t) < 4:
		return 120.0, 0.0
	best = max(np.arange(lo, hi + 1e-9, 0.5), key=lambda b: _score(t, b))
	bpm = float(max(np.arange(best - 1, best + 1.001, 0.05), key=lambda b: _score(t, b)))
	return _polish(t, bpm, _resultant(t, 60.0 / bpm * step)[1], step)


class TempoMap:
	"""Piecewise-linear mapping between seconds and beats.

	Anchor i says "beat B[i] happens at time T[i]"; between anchors the tempo is constant, and after
	the last one it continues at `last_bpm`.
	"""

	def __init__(self, T, B, last_bpm: float, bars: list[tuple[float, int]] | None = None) -> None:
		self.T = np.asarray(T, float)
		self.B = np.asarray(B, float)
		self.last_bpm = float(last_bpm)
		dt, db = np.diff(self.T), np.diff(self.B)
		self.bpms = [60.0 * b / d for b, d in zip(db, dt)] + [self.last_bpm]
		# meter: (beat a bar starts on, beats per bar from there on); the first bar line is at its beat
		self.bars = list(bars) if bars else [(float(self.B[0]), BAR)]
		# beats where a new section starts (its tempo changes); None: at every anchor
		self.sections: list[float] | None = None

	def bar_line(self, beat: float) -> float:
		"""The bar line at or just before `beat`."""
		at, n = self.bars[0]
		for a, m in self.bars:
			if a <= beat + 1e-9:
				at, n = a, m
		return at + np.floor((beat - at) / n + 1e-9) * n

	def bars_list(self) -> list[dict]:
		return [{'beat': float(b), 'beats': int(n)} for b, n in self.bars]

	@classmethod
	def constant(cls, bpm: float, t0: float = 0.0) -> TempoMap:
		return cls([t0], [0.0], bpm)

	def to_list(self) -> list[dict]:
		return [
			{'time': round(float(t), 4), 'beat': float(b), 'bpm': round(float(m), 2)}
			for t, b, m in zip(self.T, self.B, self.bpms)
		]

	@property
	def bpm(self) -> float:
		"""The tempo most of the piece is played at (by duration)."""
		if len(self.T) == 1:
			return round(self.last_bpm, 2)
		spans = np.append(np.diff(self.T), np.diff(self.T).mean())
		order = np.argsort(self.bpms)
		cum = np.cumsum(spans[order])
		return round(float(np.asarray(self.bpms)[order][np.searchsorted(cum, cum[-1] / 2)]), 2)

	def beat_at(self, t: float) -> float:
		if t >= self.T[-1]:
			return float(self.B[-1] + (t - self.T[-1]) * self.last_bpm / 60.0)
		if t < self.T[0]:
			return float(self.B[0] + (t - self.T[0]) * self.bpms[0] / 60.0)
		return float(np.interp(t, self.T, self.B))

	def beats_at(self, t: np.ndarray) -> np.ndarray:
		"""`beat_at` for many times at once."""
		t = np.asarray(t, float)
		out = np.interp(t, self.T, self.B)
		out = np.where(t >= self.T[-1], self.B[-1] + (t - self.T[-1]) * self.last_bpm / 60.0, out)
		return np.where(t < self.T[0], self.B[0] + (t - self.T[0]) * self.bpms[0] / 60.0, out)

	def bpms_at(self, t: np.ndarray) -> np.ndarray:
		"""The tempo at each of times `t`."""
		i = np.clip(np.searchsorted(self.T, np.asarray(t, float), side='right') - 1, 0, len(self.T) - 1)
		return np.asarray(self.bpms)[i]

	def time_at(self, beat: float) -> float:
		if beat >= self.B[-1]:
			return float(self.T[-1] + (beat - self.B[-1]) * 60.0 / self.last_bpm)
		if beat < self.B[0]:
			return float(self.T[0] + (beat - self.B[0]) * 60.0 / self.bpms[0])
		return float(np.interp(beat, self.B, self.T))

	def from_zero(self) -> TempoMap:
		"""The same tempos with beat 0 at time 0, for notes that may start before the first grid point."""
		b0 = self.beat_at(0.0)
		if self.T[0] <= 0.0:
			keep = self.T > 0.0
			T = np.concatenate([[0.0], self.T[keep]])
			B = np.concatenate([[0.0], self.B[keep] - b0])
		else:
			T = np.concatenate([[0.0], self.T])
			B = np.concatenate([[0.0], self.B - b0])
		bars = [(a - b0, n) for a, n in self.bars]
		first = max([i for i, (a, _) in enumerate(bars) if a <= 1e-9], default=0)
		bars = bars[first:]
		tm = TempoMap(T, B, self.last_bpm, bars)
		# a new anchor in the middle of one steady tempo adds nothing
		keep = [0] + [i for i in range(1, len(T)) if abs(tm.bpms[i] - tm.bpms[i - 1]) > 0.01]
		return TempoMap(T[keep], B[keep], self.last_bpm, bars) if len(keep) < len(T) else tm

	def shifted(self, dt: float) -> TempoMap:
		return TempoMap(self.T + dt, self.B, self.last_bpm, self.bars)


CHANGE_COST = 0.8  # score a tempo change must earn before it is believed (a window scores 0-1.75)
CHANGE_SLOPE = 12.0  # ...plus this much per unit of ln(bpm ratio): gradual drift is cheap, jumps are costly
OCTAVE_BONUS = 0.9  # a tempo and its double fit the onsets alike; prefer the slower reading
MIN_SEGMENT = 6.0  # seconds
WINDOW, HOP = 10.0, 2.0  # seconds
ANCHOR_REACH = 2.5  # seconds either side of the rough change point
ANCHOR_SPAN = 3.0  # seconds of onsets either side of a candidate change point that must fit its grids
BEAT_SPAN = 8.0  # seconds of music after a change that say where its beats are
ACCENT_CAP = 0.75  # seconds; a note held longer stands out no more
RESYNC_GAP = 2.0  # seconds without a new note...
RESYNC_BEATS = 2.5  # ...and at least this many beats: the count may have slipped
RESYNC_CLARITY = 0.3  # how clearly the accents after the gap must say where the beats are
RESYNC_MIN = 0.15  # beats; a smaller slip is left to the least-squares fit
NORMALISE = True


def _refine(t: np.ndarray, bpm: float, step: float, span: float = 2.0) -> tuple[float, float]:
	best = float(max(np.arange(bpm - span, bpm + span + 1e-9, 0.05), key=lambda b: _score(t, b)))
	return _polish(t, best, _resultant(t, 60.0 / best * step)[1], step)


def _polish(t: np.ndarray, bpm: float, phase: float, step: float) -> tuple[float, float]:
	"""Least-squares fit of the grid to the onsets near it. Over a long section a tempo that is off
	by a twentieth of a BPM puts the later beats a sixteenth out; this gets it right."""
	ss = 60.0 / bpm * step
	k = np.round((t - phase) / ss)
	near = np.abs(t - phase - k * ss) < 0.3 * ss
	if near.sum() < 8 or np.ptp(k[near]) < 8:
		return bpm, phase
	slope, intercept = np.polyfit(k[near], t[near], 1)
	if not 0.9 < slope / ss < 1.1:
		return bpm, phase
	return 60.0 * step / slope, float(intercept)


def estimate_tempo_map(notes: list[Note], step: float = 0.25, lo: float = 55, hi: float = 140) -> TempoMap:
	"""Tempo changes included.

	Slide a window over the onsets, score every candidate tempo in each, and let a Viterbi pass pick
	the best path where each change costs something. A piece that never changes tempo comes back
	exactly as `estimate_tempo` gives it.
	"""
	t = onset_times(notes)
	bpm0, phase0 = estimate_tempo(notes, lo, hi, step)
	if len(t):
		# count beats from the first note's grid point (most pieces start on a beat)
		ss0 = 60.0 / bpm0 * step
		phase0 += round((t[0] - phase0) / ss0) * ss0
	if len(t) < 16 or t[-1] - t[0] < 2 * MIN_SEGMENT + WINDOW:
		return TempoMap.constant(bpm0, phase0)

	cands = np.arange(lo, hi + 1e-9, 0.5)
	periods = 60.0 / cands
	centres = np.arange(t[0], t[-1] + 1e-9, HOP)
	S = np.zeros((len(centres), len(cands)))
	for i, c in enumerate(centres):
		w = t[(t >= c - WINDOW / 2) & (t < c + WINDOW / 2)]
		if len(w) < 6:
			continue
		for wt, m in ((1.0, 1.0), (0.5, 0.5), (0.25, 0.25)):
			S[i] += wt * np.abs(np.exp(2j * np.pi * w[:, None] / (periods * m)[None, :]).mean(axis=0))
	# Runs of even notes (all sixteenths, say) fit only the finest lattice and score low everywhere;
	# what counts is how much better one tempo fits than the others, so every window gets the same say.
	if NORMALISE:
		top = S.max(axis=1, keepdims=True)
		S = np.where(top > 0, S * (1.75 / np.maximum(top, 1e-9)), 0.0)
	S += OCTAVE_BONUS * (cands <= 120)
	trans = CHANGE_COST * (1 - np.eye(len(cands))) + CHANGE_SLOPE * np.abs(np.log(cands[None, :] / cands[:, None]))
	acc = S[0].copy()
	back = np.zeros((len(centres), len(cands)), int)
	for i in range(1, len(centres)):
		tot = acc[:, None] - trans
		back[i] = tot.argmax(axis=0)
		acc = tot.max(axis=0) + S[i]
	path = np.zeros(len(centres), int)
	path[-1] = int(acc.argmax())
	for i in range(len(centres) - 1, 0, -1):
		path[i - 1] = back[i, path[i]]

	# runs of one tempo -> segments [start, end) in seconds; short ones fold into a neighbour
	segs: list[list[float]] = []  # [start time, bpm]
	for i, k in enumerate(path):
		if not segs or abs(cands[k] - segs[-1][1]) > 1e-9:
			segs.append([t[0] if i == 0 else (centres[i - 1] + centres[i]) / 2, float(cands[k])])
	ends = [s[0] for s in segs[1:]] + [t[-1] + 1e-6]
	keep: list[list[float]] = []
	for (st, b), en in zip(segs, ends):
		if keep and en - st < MIN_SEGMENT:
			continue
		keep.append([st, b, en])
	for a, b in zip(keep, keep[1:]):
		a[2] = b[0]
	keep[-1][2] = t[-1] + 1e-6
	tw, w = onset_accents(notes)
	# Nothing tells how many beats a fermata or a stretch of slow, free chords lasted, so counting
	# straight through one can leave all the music after it a sixteenth or an eighth off its beats.
	# After such a gap the count starts again from the accents (see below).
	resync = set()
	long_gap = np.diff(t) > RESYNC_GAP
	split: list[list[float]] = []
	for st0, b, en in keep:
		st = st0
		gaps = np.flatnonzero(long_gap & (np.diff(t) > RESYNC_BEATS * 60.0 / b)) + 1
		for g in gaps:
			x = t[g]
			if not (st < t[g - 1] and x < en) or any(x < t[h] < x + BEAT_SPAN for h in gaps):
				continue  # another gap soon after: pick the beat up after that one
			if ((t >= x) & (t < x + BEAT_SPAN)).sum() >= 8:
				split.append([st, b, x])
				st = x
				resync.add(x)
		split.append([st, b, en])
	keep = split
	if len(keep) == 1:
		return follow_beats(notes, TempoMap.constant(bpm0, phase0), step)

	fits = []
	for st, b, en in keep:
		seg_t = t[(t >= st) & (t < en)]
		if len(seg_t) >= 6:
			fits.append(_refine(seg_t, b, step))
		else:
			fits.append((b, _resultant(seg_t, 60.0 / b * step)[1] if len(seg_t) else 0.0))
	# Anchors: where one tempo hands over to the next. The windows only roughly say where. Before the
	# change the onsets sit on the old tempo's grid and after it on the new one's, and the two grids
	# only meet now and then; pick the meeting point that fits the onsets around it best, preferring
	# one a whole number of beats on from the previous change and on a beat of the new tempo. Counting
	# the beats through a change from the wrong meeting point puts every later note a sixteenth or so
	# past its beat.
	T, B = [], []
	for i, ((st, _, _), (b, ph)) in enumerate(zip(keep, fits)):
		ss = 60.0 / b * step
		if i == 0:
			# count beats from the first note (most pieces start on a beat), not from an arbitrary
			# grid point: tempo changes fall a whole number of beats on from here
			T.append(ph + round((t[0] - ph) / ss) * ss)
			B.append(0.0)
			continue
		pb, pph = fits[i - 1]
		pss = 60.0 / pb * step
		if st in resync:
			# start counting again on the first note after the gap, on the beat its accents say
			at = ph + round((st - ph) / ss) * ss
			elapsed = (at - T[-1]) * pb / 60.0
			after = (tw >= at - 0.25 * ss) & (tw < at + BEAT_SPAN)
			strength, bph = _beat_phase(tw[after] - at, w[after], b)
			count = B[-1] + elapsed  # the beat counting straight on puts `at` on
			beat = round(count / step) * step
			if strength >= RESYNC_CLARITY:
				frac = (-bph * b / 60.0) % 1.0  # where `at` falls in its beat, by the accents
				cand = np.floor(count) + frac + np.array([-1.0, 0.0, 1.0])
				want = round(float(cand[np.argmin(np.abs(cand - count))]) / step) * step
				if abs(want - count) >= RESYNC_MIN:
					beat = want
			if at > T[-1] and beat > B[-1] and abs(beat - count) >= RESYNC_MIN:
				# the gap gets a tempo of its own: the music before it keeps its beats
				last = t[t < st][-1]
				end = pph + round((last - pph) / pss) * pss
				end_beat = B[-1] + round((end - T[-1]) * pb / 60.0 / step) * step
				if T[-1] < end < at and B[-1] < end_beat < beat:
					T.append(end)
					B.append(end_beat)
				T.append(at)
				B.append(beat)
			continue
		k0 = round((st - ph) / ss)
		reach = int(np.ceil(ANCHOR_REACH / ss))
		best = None
		for k in range(k0 - reach, k0 + reach + 1):
			at = ph + k * ss
			if at <= T[-1]:
				continue
			near = (t > at - ANCHOR_SPAN) & (t < at + ANCHOR_SPAN)
			x = t[near]
			before = x < at - 0.25 * min(ss, pss)
			miss = np.where(before, _miss(x, pph, pss), _miss(x, ph, ss))
			fit = float(np.minimum(miss, 0.25).mean()) * 4 if len(x) else 0.0
			elapsed = (at - T[-1]) * pb / 60.0
			# is the change on a beat of the new tempo, going by the accents just after it?
			after = (tw >= at - 0.25 * ss) & (tw < at + BEAT_SPAN)
			strength, bph = _beat_phase(tw[after] - at, w[after], b)
			off_beat = abs(bph * b / 60.0)
			cost = 2 * fit + abs(elapsed - round(elapsed)) + strength * off_beat + 0.02 * abs(at - st)
			if best is None or cost < best[0]:
				best = (cost, at, elapsed)
		if best is None:
			continue
		_, at, elapsed = best
		beats = round(elapsed) if abs(elapsed - round(elapsed)) < 0.1 else round(elapsed / step) * step
		T.append(at)
		B.append(B[-1] + beats)
	# drop anchors that ended up out of order (a very short segment collapsed onto its neighbour)
	clean = [(T[0], B[0])]
	for a, b in zip(T[1:], B[1:]):
		if a > clean[-1][0] + 1e-6 and b > clean[-1][1]:
			clean.append((a, b))
	tm = TempoMap([a for a, _ in clean], [b for _, b in clean], fits[-1][0])
	return follow_beats(notes, _fit_anchors(t, tm, step), step)


FOLLOW_FRAME = 0.02  # seconds: where a beat may fall
FOLLOW_SPREAD = 0.02  # seconds: how far off a note may be and still count as on the beat
FOLLOW_BEATS = (0.25, 1.6)  # seconds: the shortest and longest beat
FOLLOW_WEIGHT = 8.0  # the most one onset counts, against a typical one
FOLLOW_EVEN = 300.0  # cost of a beat longer or shorter than the one before (per ln(ratio)^2)
FOLLOW_STEP = 3.0  # the most a change of tempo costs: the music may change tempo at a stroke
FOLLOW_JUMP = 0.05  # share of those costs left where the tempo map itself changes tempo
FOLLOW_LEVEL = 5.0  # cost of a beat longer or shorter than the tempo map's (per ln(ratio)^2)
FOLLOW_MAP = 1.0  # what a beat on one of the tempo map's beats earns
FOLLOW_TRUST = 2.0  # seconds of notes either side that say whether the map is still on them
FOLLOW_SMOOTH = 3  # beats either side that smooth a beat's time
FOLLOW_STEADY = 0.08  # ln of how far a beat may be off the others nearby before the tempo is taken to change
FOLLOW_TOL = 0.04  # beats a tempo map may be off the beats followed before it gets a new anchor


def follow_beats(notes: list[Note], tm: TempoMap, step: float) -> TempoMap:
	"""Follow the beats one by one, through slowdowns the windows can only see as one tempo.

	The sections of `estimate_tempo_map` each have one tempo, so a ritardando comes out as a step,
	and a slow passage with few notes fits more than one tempo; either way the count can slip by a
	fraction of a beat, putting every note after it off its beat. Here each beat is placed in turn,
	on the notes (long notes and chords most of all), with each beat about as long as the one before
	it: slowing down gradually is cheap, a sudden change costs more (least at the map's own tempo
	changes), and jumping half a beat costs twice. The tempo map found so far keeps the count at the
	same level (quarter notes stay quarter notes) and decides where the notes leave it free. The
	beats are then written as tempo changes, as few as follow them closely.
	"""
	t, w = _onset_lengths(notes)
	t0 = float(tm.T[0])
	keep = t >= t0 - FOLLOW_FRAME
	t, w = t[keep], w[keep]
	if len(t) < 16:
		return tm
	w[-1] = min(w[-1], float(np.median(w)))  # the last chord is held because the piece ends, wherever it falls
	F = FOLLOW_FRAME
	n = int((t[-1] - t0) / F) + 3
	times = t0 + np.arange(n) * F
	# what a beat earns on each frame: the notes starting near it...
	x = (t - t0) / F
	near = np.round(x).astype(int)[:, None] + np.arange(-3, 4)[None, :]
	ok = (near >= 0) & (near < n)
	gain = np.minimum(w / np.median(w), FOLLOW_WEIGHT)[:, None] * np.exp(
		-(((near - x[:, None]) * F) ** 2) / (2 * FOLLOW_SPREAD**2)
	)
	earn = np.zeros(n)
	np.add.at(earn, near[ok], gain[ok])
	# ...and a little for being on a beat of the map so far, where the notes leave it open
	# (only where the notes sit on the map's grid: in a slowdown it has fallen behind them)
	q = tm.beats_at(t) / step
	on = (np.abs(q - np.round(q)) < 0.15).astype(float)
	edges = np.searchsorted(t, np.stack([times - FOLLOW_TRUST, times + FOLLOW_TRUST]))
	cum = np.concatenate([[0.0], np.cumsum(on)])
	count = edges[1] - edges[0]
	fit = np.where(count > 0, (cum[edges[1]] - cum[edges[0]]) / np.maximum(count, 1), 1.0)
	trust = np.clip((fit - 0.5) / 0.4, 0.0, 1.0)
	b = tm.beats_at(times)
	earn += FOLLOW_MAP * trust * np.exp(-((b - np.round(b)) ** 2) / (2 * 0.06**2))
	period = 60.0 / tm.bpms_at(times) / F
	d = np.arange(int(FOLLOW_BEATS[0] / F), int(FOLLOW_BEATS[1] / F) + 1)  # beat lengths in frames
	D = len(d)
	slack = 1.0 / np.minimum(d[:, None], d[None, :])  # a frame either way is only rounding
	even = np.minimum(FOLLOW_EVEN * np.maximum(np.abs(np.log(d[:, None] / d[None, :])) - slack, 0) ** 2, FOLLOW_STEP)
	# Viterbi: state (frame of a beat, length of the beat that ends there)
	C = np.full((n, D), -np.inf, np.float32)
	back = np.zeros((n, D), np.int16)
	# where the map changes tempo, the music may well have changed it at a stroke
	free = np.ones(n, np.float32)
	for a in tm.T[1:]:
		free[np.abs(times - a) < 60.0 / tm.bpms_at(np.array([a]))[0]] = FOLLOW_JUMP
	C[0] = earn[0] - FOLLOW_LEVEL * np.log(d / period[0]) ** 2
	rows = np.arange(D)
	for i in range(1, n):
		prev = i - d
		valid = prev >= 0
		if not valid.any():
			continue
		M = np.full((D, D), -np.inf, np.float32)
		M[valid] = C[prev[valid]]
		M -= free[i] * even
		k = M.argmax(axis=1)
		C[i] = M[rows, k] - FOLLOW_LEVEL * np.log(d / period[i]) ** 2 + earn[i]
		back[i] = k
	start = max(int(round(x[-1] - period[-1])), 0)  # the last beat: within a beat of the last note
	i, k = np.unravel_index(int(np.argmax(C[start:])), C[start:].shape)
	i += start
	frames = [int(i)]
	while i > 0:
		i, k = i - d[k], back[i, k]
		if i < 0:
			break
		frames.append(int(i))
	if frames[-1] != 0 or len(frames) < 8:
		return tm
	beats = t0 + np.array(frames[::-1]) * F
	# the map's own tempo changes, where the beats followed agree with them, stay anchors (and new
	# sections for the bar lines); in between, as few anchors as follow the beats closely
	length = np.gradient(beats)
	seeds = []
	for a in tm.T[1:]:
		j = int(np.argmin(np.abs(beats - a)))
		if abs(beats[j] - a) < 0.3 * length[j]:
			seeds.append(j)
	out = _fit_anchors(onset_times(notes), _beats_to_map(beats, float(tm.B[0]), seeds), step)
	out.sections = [float(tm.B[0] + j) for j in seeds]
	return out


def _beats_to_map(beats: np.ndarray, b0: float, seeds: list[int]) -> TempoMap:
	"""A tempo map through beat times: anchors at `seeds` (indices) and as many more as keep it within
	FOLLOW_TOL beats of them. The beats are smoothed first (between the seeds, where the tempo may
	change at a stroke): notes in a video are only timed to a frame."""
	k = np.arange(len(beats), dtype=float)
	beats = _smooth(beats, sorted({0, len(beats) - 1, *seeds}))
	slope, at = np.polyfit(k, beats, 1)
	if not seeds and np.max(np.abs(beats - (slope * k + at))) < FOLLOW_TOL * slope:
		return TempoMap([at], [b0], 60.0 / slope)
	length = np.gradient(beats)
	keep = sorted({0, len(beats) - 1, *seeds})
	while True:
		idx = np.array(sorted(keep))
		off = np.abs(beats - np.interp(k, k[idx], beats[idx])) / length
		j = int(np.argmax(off))
		if off[j] < FOLLOW_TOL:
			break
		keep.append(j)
	idx = np.array(sorted(keep))
	last = 60.0 / (beats[idx[-1]] - beats[idx[-2]]) * (idx[-1] - idx[-2])
	return TempoMap(beats[idx[:-1]], b0 + k[idx[:-1]], last)


def _smooth(beats: np.ndarray, breaks: list[int], reach: int = FOLLOW_SMOOTH) -> np.ndarray:
	"""Each beat time from a straight line through the beats either side of it, not across `breaks`."""
	out = beats.copy()
	gaps = np.diff(beats)
	for a, b in zip(breaks, breaks[1:]):
		for i in range(a + 1, b):
			lo, hi = max(a, i - reach), min(b, i + reach)
			g = gaps[lo:hi]
			if np.max(np.abs(np.log(g / np.median(g)))) > FOLLOW_STEADY:
				continue  # the tempo is changing here, not just the notes a frame off
			j = np.arange(lo, hi + 1)
			out[i] = np.polyfit(j - i, beats[j], 1)[1]
	return out


def _onset_lengths(notes: list[Note], merge: float = 0.03) -> tuple[np.ndarray, np.ndarray]:
	"""Onsets as `onset_times` gives them, each with the summed length of its notes (capped)."""
	t: list[float] = []
	w: list[float] = []
	for n in sorted(notes, key=lambda n: n.start):
		if not t or n.start - t[-1] > merge:
			t.append(n.start)
			w.append(0.0)
		w[-1] += min(n.end - n.start, ACCENT_CAP)
	return np.array(t), np.maximum(np.array(w), 1e-3)


def _miss(x: np.ndarray, phase: float, ss: float) -> np.ndarray:
	"""How far onsets `x` are from a grid of step `ss` seconds, in steps (0-0.5)."""
	q = (x - phase) / ss
	return np.abs(q - np.round(q))


def _fit_anchors(t: np.ndarray, tm: TempoMap, step: float, rounds: int = 3) -> TempoMap:
	"""Least-squares fit of the anchor times (and the last tempo) to the onsets, keeping the beat
	numbers. Each section's tempo comes out of its own onsets with the grid running on continuously
	through the changes, so the beats sit in the middle of the notes played on them instead of drifting
	ahead or behind over a section."""
	n = len(tm.T)
	if n < 2:
		return tm
	for _ in range(rounds):
		beats = np.array([tm.beat_at(x) for x in t]) / step
		k = np.round(beats)
		good = np.abs(beats - k) < 0.3
		target = k[good] * step
		x = t[good]
		if len(x) < 2 * (n + 1):
			return tm
		# time_at(beat) is linear in the anchor times and the last tempo's seconds per beat
		A = np.zeros((len(x), n + 1))
		j = np.clip(np.searchsorted(tm.B, target, side='right') - 1, 0, n - 1)
		last = j == n - 1
		inner = ~last
		ji = j[inner]
		f = (target[inner] - tm.B[ji]) / (tm.B[ji + 1] - tm.B[ji])
		rows = np.flatnonzero(inner)
		A[rows, ji] = 1 - f
		A[rows, ji + 1] = f
		rows = np.flatnonzero(last)
		A[rows, n - 1] = 1.0
		A[rows, n] = target[last] - tm.B[n - 1]
		sol, *_ = np.linalg.lstsq(A, x, rcond=None)
		T, spb = sol[:n], sol[n]
		if np.any(np.diff(T) <= 0) or not 0.25 < spb < 1.5:
			return tm
		new = TempoMap(T, tm.B, 60.0 / spb)
		if max(abs(a - b) for a, b in zip(new.bpms, tm.bpms)) > 5:
			return tm  # a section with too few onsets to say; keep what the windows found
		tm = new
	return tm


BAR_BLOCK = 16  # beats of music weighed together when looking for the downbeat
BAR_CHANGE_COST = 0.8  # evidence (a block scores 0-1 per beat) needed to move the downbeat
SECTION_BONUS = 0.3  # for a bar line where the tempo changes
BAR_NOISE = 0.4  # a beat must stand out this much in a block to count as a downbeat there
PICKUP_DOUBT = 0.75  # evidence needed before the first note is taken for a pickup


def find_bars(notes: list[Note], tm: TempoMap) -> list[tuple[float, int]]:
	"""Where the bars start: on the beat where the bass and the chords come in.

	The first bar line goes on the beat that has the most weight early in the piece (the first note,
	unless the music says it is a pickup). Further on the downbeat can move, after a bar of another
	length or a stretch of free time the tempo could not follow; then one odd bar (2/4, 3/4 or 5/4)
	brings the bar lines back onto it.
	"""
	if len(notes) < 8:
		return [(0.0, BAR)]
	t, w = onset_accents(notes)
	beats = np.array([tm.beat_at(x) for x in t])
	k = np.round(beats).astype(int)
	on = np.abs(beats - k) < 0.12
	if not on.any():
		return [(0.0, BAR)]
	k, w = k[on], w[on]
	first = int(k.min())
	blocks = (int(k.max()) - first) // BAR_BLOCK + 1
	S = np.zeros((blocks, BAR))
	row = (k - first) // BAR_BLOCK
	np.add.at(S, (row, k % BAR), w)
	top = S.max(axis=1, keepdims=True)
	# how much more each beat carries than the average one; a block with only a few notes on beats
	# (slow chords, say) says little
	# (the beat half a bar on counts too: the bass on beats 1 and 3 says where the bars are, though
	# not which of the two starts them)
	C = (S - S.mean(axis=1, keepdims=True)) / np.maximum(top, 1e-9)
	S = np.maximum(C + 0.5 * np.roll(C, -BAR // 2, axis=1) - BAR_NOISE, 0.0)
	S *= np.minimum(np.bincount(row, minlength=blocks) / 8, 1)[:, None]
	sections = list(tm.B[1:]) if tm.sections is None else tm.sections
	for b in sections:  # a new tempo most often starts a new section, on a bar line
		if abs(b - round(b)) < 1e-6 and 0 <= (round(b) - first) // BAR_BLOCK < blocks:
			S[(round(b) - first) // BAR_BLOCK, round(b) % BAR] += SECTION_BONUS
	# Viterbi over the blocks; the state is which beat (mod BAR) the bars start on
	acc = S[0].copy()
	acc[first % BAR] += PICKUP_DOUBT  # most pieces start on a downbeat
	back = np.zeros((blocks, BAR), int)
	trans = BAR_CHANGE_COST * (1 - np.eye(BAR))
	for j in range(1, blocks):
		tot = acc[:, None] - trans
		back[j] = tot.argmax(axis=0)
		acc = tot.max(axis=0) + S[j]
	path = np.zeros(blocks, int)
	path[-1] = int(acc.argmax())
	for j in range(blocks - 1, 0, -1):
		path[j - 1] = back[j, path[j]]

	start = first - ((first - path[0]) % BAR)
	bars: list[tuple[float, int]] = [(float(start), BAR)]
	for j in range(1, blocks):
		p, q = path[j - 1], path[j]
		if p == q:
			continue
		# move the downbeat where the tempo changes, if it does near here (sections start on a bar)
		at = first + j * BAR_BLOCK
		near = [b for b in [tm.B[0], *sections] if abs(b - at) <= BAR_BLOCK]
		if near:
			at = int(np.ceil(min(near, key=lambda b: abs(b - at)) - 1e-9))
		d = at + (q - at) % BAR  # the first new bar line
		n = (d - p - 1) % BAR + 1  # beats since the last old one: 1-3
		e = d - n
		if n == 1:
			e, n = e - BAR, BAR + 1
		if e <= bars[-1][0]:
			continue
		bars += [(float(e), n), (float(d), BAR)]
	return bars


def _fix_overlaps(notes: list[Note]) -> list[Note]:
	"""Same-key notes must not overlap or coincide after snapping."""
	by_pitch: dict[int, list[Note]] = {}
	for n in sorted(notes, key=lambda n: (n.start, n.end)):
		by_pitch.setdefault(n.pitch, []).append(n)
	out: list[Note] = []
	for ns in by_pitch.values():
		kept: list[Note] = []
		for n in ns:
			if kept and n.start <= kept[-1].start:
				continue  # snapped onto the same grid point
			if kept and kept[-1].end > n.start:
				kept[-1].end = n.start
			kept.append(n)
		out.extend(kept)
	out.sort(key=lambda n: (n.start, n.pitch))
	return out


def _ends_early(notes: list[Note], tm: TempoMap, step: float) -> float:
	"""How far before grid points the notes end, in grid steps (0 when they do not end on a grid).

	Falling-notes videos draw every bar a little shorter than its note, so that two notes of
	a key struck one after the other show apart: when the music was written on a grid, its
	notes' ends all fall the same fraction of a step early. Played music ends anywhere."""
	if len(notes) < 20:
		return 0.0
	r = np.array([tm.beat_at(n.end) / step for n in notes])
	z = np.exp(2j * np.pi * (r - np.round(r))).mean()
	if abs(z) < 0.5:
		return 0.0
	early = -float(np.angle(z)) / (2 * np.pi)  # in (-0.5, 0.5]
	return early + 1 if early < -0.25 else early  # bars are drawn shorter, hardly ever longer


def quantize(notes: list[Note], tm: TempoMap, grid: str) -> list[Note]:
	"""Snap note starts and ends to the grid (in beats, so it follows tempo changes). Ends are
	snapped allowing for how much shorter the video draws its bars (see _ends_early)."""
	step = GRIDS[grid]
	early = _ends_early(notes, tm, step)
	out = []
	for n in notes:
		a = round(tm.beat_at(n.start) / step)
		b = max(round(tm.beat_at(n.end) / step + early), a + 1)
		out.append(replace(n, start=tm.time_at(a * step), end=tm.time_at(b * step)))
	return _fix_overlaps(out)


def timing(
	notes: list[Note],
	bpm: float | None = None,
	tempo_changes: bool = True,
	grid: str = 'off',
	trim: bool = True,
) -> tuple[list[Note], TempoMap, float]:
	"""Tempo, grid and start of the file. Returns (notes, tempo map, offset).

	`bpm` fixes the tempo (None finds it, following changes unless `tempo_changes` is off). `grid`
	is a key of GRIDS or 'off' (notes keep the times they were played at). `trim` starts the file
	at the grid point of the first note, so bars line up with the music; otherwise it starts at the
	grid point just before the video starts. The offset is the video time of the file's time 0:
	video time = note time + offset.
	"""
	if grid != 'off' and grid not in GRIDS:
		msg = f'grid must be off or one of {", ".join(GRIDS)}'
		raise ValueError(msg)
	if not notes:
		return [], TempoMap.constant(bpm or 120.0), 0.0
	step = GRIDS.get(grid, GRIDS['1/16'])
	t = onset_times(notes)
	if bpm or not tempo_changes:
		if bpm:
			phase = _resultant(t, 60.0 / bpm * step)[1]
		else:
			bpm, phase = estimate_tempo(notes, step=step)
		ss = 60.0 / bpm * step
		tm = TempoMap.constant(bpm, phase + round((t[0] - phase) / ss) * ss)  # beat 0 at the first note
	else:
		tm = estimate_tempo_map(notes, step)
	if grid != 'off':
		notes = quantize(notes, tm, grid)
	tm.bars = find_bars(notes, tm)
	# The file starts on a bar line, so its bars are the music's bars.
	EARLY = 0.05  # seconds a first note may be ahead of its bar line and start with the file
	if trim:
		# the bar line at or before the first note (one a hair early for it starts with the file)
		first = min(n.start for n in notes)
		bar = tm.bar_line(round(tm.beat_at(first) / step) * step)
		if first < tm.time_at(bar) - EARLY:
			bar = tm.bar_line(bar - 1e-6)  # well ahead of the beat: keep it whole, start a bar before
		offset = tm.time_at(bar)
	else:
		# the bar line at or just before the start of the video (a negative offset)
		offset = min(tm.time_at(tm.bar_line(tm.beat_at(0.0))), 0.0)
	# a note a hair ahead of the file's start starts with it, keeping its length (a short one
	# would otherwise end at 0 too, and never sound)
	notes = [replace(n, start=max(0.0, n.start - offset), end=max(n.end - offset, n.end - n.start)) for n in notes]
	return notes, tm.shifted(-offset).from_zero(), offset
