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

	def __init__(self, T, B, last_bpm: float) -> None:
		self.T = np.asarray(T, float)
		self.B = np.asarray(B, float)
		self.last_bpm = float(last_bpm)
		dt, db = np.diff(self.T), np.diff(self.B)
		self.bpms = [60.0 * b / d for b, d in zip(db, dt)] + [self.last_bpm]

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
		tm = TempoMap(T, B, self.last_bpm)
		# a new anchor in the middle of one steady tempo adds nothing
		keep = [0] + [i for i in range(1, len(T)) if abs(tm.bpms[i] - tm.bpms[i - 1]) > 0.01]
		return TempoMap(T[keep], B[keep], self.last_bpm) if len(keep) < len(T) else tm

	def shifted(self, dt: float) -> TempoMap:
		return TempoMap(self.T + dt, self.B, self.last_bpm)


CHANGE_COST = 0.8  # score a tempo change must earn before it is believed (a window scores 0-1.75)
CHANGE_SLOPE = 12.0  # ...plus this much per unit of ln(bpm ratio): gradual drift is cheap, jumps are costly
OCTAVE_BONUS = 0.9  # a tempo and its double fit the onsets alike; prefer the slower reading
MIN_SEGMENT = 6.0  # seconds
WINDOW, HOP = 10.0, 2.0  # seconds
ANCHOR_REACH = 2.5  # seconds either side of the rough change point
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
	if len(keep) == 1:
		return TempoMap.constant(bpm0, phase0)

	fits, beat_phase = [], []
	for st, b, en in keep:
		seg_t = t[(t >= st) & (t < en)]
		if len(seg_t) >= 6:
			fits.append(_refine(seg_t, b, step))
		else:
			fits.append((b, _resultant(seg_t, 60.0 / b * step)[1] if len(seg_t) else 0.0))
		# where this section's beats fall, and how clearly (runs of even notes do not say)
		beat_phase.append(_resultant(seg_t, 60.0 / fits[-1][0]) if len(seg_t) else (0.0, 0.0))
	# Anchors: where one tempo hands over to the next. The window only roughly says where, so look a
	# couple of seconds either way for a point that is a whole number of the old tempo's beats after
	# the previous anchor and falls on a beat of the new tempo.
	T, B = [], []
	for i, ((st, _, _), (b, ph)) in enumerate(zip(keep, fits)):
		ss = 60.0 / b * step
		if i == 0:
			# count beats from the first note (most pieces start on a beat), not from an arbitrary
			# grid point: tempo changes fall a whole number of beats on from here
			T.append(ph + round((t[0] - ph) / ss) * ss)
			B.append(0.0)
			continue
		strength, bph = beat_phase[i]
		k0 = round((st - ph) / ss)
		reach = int(np.ceil(ANCHOR_REACH / ss))
		best = None
		for k in range(k0 - reach, k0 + reach + 1):
			at = ph + k * ss
			if at <= T[-1]:
				continue
			elapsed = (at - T[-1]) * fits[i - 1][0] / 60.0
			off_beat = abs(((at - bph) * b / 60.0 + 0.5) % 1.0 - 0.5)
			cost = abs(elapsed - round(elapsed)) + strength * off_beat + 0.02 * abs(at - st)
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
	return TempoMap([a for a, _ in clean], [b for _, b in clean], fits[-1][0])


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


def quantize(notes: list[Note], tm: TempoMap, grid: str) -> list[Note]:
	"""Snap note starts and ends to the grid (in beats, so it follows tempo changes)."""
	step = GRIDS[grid]
	out = []
	for n in notes:
		a = round(tm.beat_at(n.start) / step)
		b = max(round(tm.beat_at(n.end) / step), a + 1)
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
	if bpm:
		t = onset_times(notes)
		tm = TempoMap.constant(bpm, _resultant(t, 60.0 / bpm * step)[1] if len(t) else 0.0)
	elif tempo_changes:
		tm = estimate_tempo_map(notes, step)
	else:
		tm = TempoMap.constant(*estimate_tempo(notes, step=step))
	if grid != 'off':
		notes = quantize(notes, tm, grid)
	# The file starts on a grid point, so its beats are the music's beats.
	if trim:
		# the first note's grid point; if the note is a little early for it, the note itself
		first = min(n.start for n in notes)
		offset = min(tm.time_at(round(tm.beat_at(first) / step) * step), first)
	else:
		# the grid point at or just before the start of the video (a negative offset)
		offset = min(tm.time_at(np.floor(tm.beat_at(0.0) / step + 1e-9) * step), 0.0)
	notes = [replace(n, start=max(0.0, n.start - offset), end=max(0.0, n.end - offset)) for n in notes]
	return notes, tm.shifted(-offset).from_zero(), offset
