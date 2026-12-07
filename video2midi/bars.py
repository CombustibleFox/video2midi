"""Follow the falling note bars above the keyboard.

The key lights say when a note sounds only to the nearest frame, and sparks, flares and keys
that glow on after release blur them further: two quick strokes of one key can look like one
long note, and a note can seem to end late. The bars falling onto the keys show the same notes
much more plainly. A bar's lower edge reaches the keys when its note starts and its upper edge
when it ends; two strokes of one key are two bars with a seam between them.

A band of pixel rows just above the keys (clear of the sparks right at the key line) is sampled
under every key in every frame. The bars move down the band at a steady speed, so every sample
is a look at the key's timeline a known fraction of a frame later. Votes from all the frames
and rows that saw the same moment are pooled into a timeline with a quarter of a frame's
resolution; sparks and glow, which do not fall with the bars, are outvoted.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

import numpy as np

from .notes import _threshold, to_lab

if TYPE_CHECKING:
	from collections.abc import Callable

	from .keyboard import Keyboard
	from .notes import Note

BAND_ROWS = 48  # pixel rows sampled above the keys
CLEARANCE = 0.1  # of the height above the keys left out next to the key line (sparks, flares)
MEMORY = 300e6  # bytes of samples to keep at most (fewer rows for long videos)
BIN = 4  # timeline steps per frame
MATCH = 2.0  # frames a bar may start from where the key lit up and still be the same note
SEAM_DIP = 0.9  # a bar this much darker than either side of it for a moment has a seam there
SEAM_SIDES = 0.8  # ...if both sides show the bar's full colour (of its 90th percentile)
SEAM_WIDTH = 1.25  # frames a seam may last at half its depth
TOUCH = 0.6  # frames; bars closer than this are one note following on from another
ALONE = 3.0  # frames a bar no key lit up for must last to be taken for a note
SOLID = 0.8  # ...and the share of the band's rows that must see it as bright as a bar all along
ECHO_COVER = 0.75  # ...and not mostly covered by the bars of the keys next to it
GAP_MAX = 4.0  # frames between two bars of one lit key that may be the gap drawn between strokes
SLIVER = 1.0  # frames; shorter stretches of a bar before a seam are not a stroke of their own
TAIL = 2.0  # frames a key must stay lit after a seam in its bar for that to be a new stroke
BAR_SHARE = 0.75  # of the colour distance of a key's bars, what shows a bar is there (not sparks)
HAZE_SEEN = 0.5  # share of the band's rows that must see that
HAZE_REACH = 1  # timeline steps around such a moment that count as part of a bar
RELEASE = 0.5  # frames a note may end after its key light goes dark
AGREE = 0.5  # share of the columns that must see the bars fall at about the same speed
MIN_RUN = 0.6  # frames; shorter lit stretches in the timeline are noise
BACKGROUND_NEAR = 18.0  # colour distance (CIE76) to the scene's background that still counts as it
LABEL_SPAN = 6  # frames after a bar's start searched for a printed note name
LABEL_DIP = 0.92  # of the bar's colour, where the name is
LABEL_SHARE = 0.5  # of the bars that show it
LABEL_AFTER = 4  # frames of even colour a bar must go on with after its name to be learnt from
CHORD = 1.0  # frames apart the notes of one chord may seem to start
HELD = 1.0  # frames they must all sound together after the last one starts
ROLL = 3.0  # frames after a bar starts that bars starting later, still held with it, may be a rolled chord
ROLL_SPREAD = 1.3  # frames from the first bar to the last of a rolled chord at least
LAGS = 1.5  # frames a key light may lag the bar of a note struck with it
TRUST = 0.6  # share of notes the bars must agree with before they are used


class BarBand:
	"""Samples of the band above the keys, frame by frame."""

	def __init__(self, kb: Keyboard, frames: int = 0) -> None:
		top = kb.top
		y1 = top - max(4, int(round(CLEARANCE * top)))
		rows = BAND_ROWS
		if frames:
			rows = int(min(rows, max(16, MEMORY / max(3 * frames * len(kb.keys), 1))))
		y0 = max(0, y1 - rows)
		self.rows = np.arange(y0, y1)
		self.usable = len(self.rows) >= 12
		x0, x1 = [], []
		for k in kb.keys:
			c, w = (k.x0 + k.x1) / 2, k.x1 - k.x0
			half = max(0.5, w * (0.12 if k.black else 0.15))  # the middle of the bar only
			a = int(np.floor(c - half))
			x0.append(max(a, 0))
			x1.append(max(int(np.ceil(c + half)), a + 1))
		self.x0, self.x1 = np.array(x0), np.array(x1)
		self.samples: list[np.ndarray] = []  # mean BGR of every (row, key), as uint8

	def add(self, frame: np.ndarray) -> None:
		if not self.usable:
			return
		band = frame[self.rows].astype(np.float32)
		cs = np.concatenate([np.zeros((len(self.rows), 1, 3), np.float32), np.cumsum(band, axis=1)], axis=1)
		mean = (cs[:, self.x1] - cs[:, self.x0]) / (self.x1 - self.x0)[None, :, None]
		self.samples.append(np.clip(mean + 0.5, 0, 255).astype(np.uint8))

	def distances(self, count: int) -> np.ndarray:
		"""How far every sample is from the background behind it (frames, rows, keys), as uint8.

		The background is what each spot shows most of the time that looks like the scene's
		background: a key held through much of the video still has its bars counted as bars.
		"""
		bgr = np.stack(self.samples[:count])
		pick = bgr[:: max(1, len(bgr) // 300)]
		lab = to_lab(pick.astype(np.float32))
		scene = np.median(lab.reshape(-1, 3), axis=0)
		close = np.linalg.norm(lab - scene, axis=-1) < BACKGROUND_NEAR
		bg = np.median(lab, axis=0)
		for r, k in zip(*np.nonzero(close.sum(axis=0) >= max(3, 0.05 * len(pick)))):
			bg[r, k] = np.median(lab[close[:, r, k], r, k], axis=0)
		out = np.empty(bgr.shape[:3], np.uint8)
		for i in range(0, len(bgr), 500):
			d = np.linalg.norm(to_lab(bgr[i : i + 500].astype(np.float32)) - bg, axis=-1)
			out[i : i + 500] = np.clip(d, 0, 255).astype(np.uint8)
		return out


def fall_speed(band_d: np.ndarray, lit: np.ndarray) -> tuple[float, float]:
	"""Pixels per frame the bars move down the band, and how much better that explains one frame
	from the one before than standing still does (0-1; near 0: nothing falls).

	In a scene with a busy background (sparks that hang in the air, glow over pressed keys, a
	picture that fades in and out) most of what changes in the band does not fall, and over the
	whole band standing still explains it best. Then the speed is judged key by key instead: only
	the columns where moving explains the change well get a say, each as much as any other.
	"""
	h = band_d.shape[1]
	active = np.flatnonzero(lit[:-1].sum(axis=(1, 2)) > 0.02 * lit.shape[1] * lit.shape[2])
	if len(active) < 10:
		return 0.0, 0.0
	pick = active[np.linspace(0, len(active) - 1, min(len(active), 400)).astype(int)]
	a = band_d[pick].astype(np.float32)
	b = band_d[pick + 1].astype(np.float32)
	y = np.arange(h, dtype=np.float32)

	def error(v: float, still: bool = False) -> np.ndarray:
		"""Mean difference per (frame, key) after moving the earlier frame down by v, over the rows
		it still covers (`still`: over those rows, without moving it)."""
		src = y - v  # the row a sample in the later frame was at one frame before
		ok = src >= 0
		if ok.sum() < h / 4:
			return np.full((a.shape[0], a.shape[2]), np.inf, np.float32)
		if still:
			return np.abs(a[:, ok] - b[:, ok]).mean(axis=1)
		lo = np.floor(src[ok]).astype(int)
		f = (src[ok] - lo)[None, :, None]
		hi = np.minimum(lo + 1, h - 1)
		moved = a[:, lo] * (1 - f) + a[:, hi] * f
		return np.abs(moved - b[:, ok]).mean(axis=1)

	def ratio(v: float) -> np.ndarray:
		"""How much of the change over the rows moving by v covers it explains away, per (frame, key);
		1 where there is no change there (a change in the rows it leaves out explains nothing)."""
		base = error(v, still=True)
		return np.where(base > 2.0, error(v) / np.maximum(base, 1e-6), 1.0)

	def best(
		score: Callable[[np.ndarray], float], step: float, of: Callable[[float], np.ndarray] = error
	) -> tuple[float, float, float]:
		"""(speed, its score, the score of standing still), lowest score first coarse then fine."""
		coarse = np.arange(0.0, 0.75 * h, step)
		errs = np.array([score(of(v)) for v in coarse])
		v = float(coarse[int(np.argmin(errs))])
		fine = np.arange(max(v - step, 0.05), v + step + 1e-4, 0.05)
		errs_f = np.array([score(of(x)) for x in fine])
		return float(fine[int(np.argmin(errs_f))]), float(errs_f.min()), float(errs[0])

	v, err, still = best(lambda e: float(e.mean()), 1.0)
	gain = 1 - err / still if still > 0 else 0.0
	if v >= 0.3 and gain >= 0.1:
		return v, gain
	speeds = np.arange(0.0, 0.75 * h, 0.5)
	ratios = np.stack([ratio(v) for v in speeds])  # (speeds, frames, keys)
	cells = (error(0.0) > 2.0) & (ratios[1:].min(axis=0) < 0.5)
	if cells.sum() < 20:
		return v, gain
	v, err, _ = best(lambda e: float(e[cells].mean()), 0.5, ratio)
	# Bars fall at one speed (give or take a video's uneven frame times); flickering sparks seem to
	# move by any amount at all.
	own = speeds[np.argmin(ratios, axis=0)][cells]
	if np.mean(np.abs(own - v) <= max(2.0, 0.15 * v)) < AGREE:
		return v, 0.0
	return v, 1 - err


def timelines(band_d: np.ndarray, thr: float | np.ndarray, v: float) -> tuple[np.ndarray, np.ndarray, float]:
	"""Pooled timeline of every key: (share of votes lit, mean colour distance) per step, and the
	frame (relative to the band's lowest row) of step 0. Step i is frame t0 + i / BIN."""
	n, h, keys = band_d.shape
	lead = (h - 1 - np.arange(h)) / v  # frames until a sample reaches the band's lowest row
	t0 = 0.0
	steps = int(np.ceil((n + lead.max()) * BIN)) + 2
	lit = np.zeros((steps, keys), np.float32)
	dist = np.zeros((steps, keys), np.float32)
	count = np.zeros(steps, np.float32)
	frames = np.arange(n)
	for r in range(h):
		idx = np.floor((frames + lead[r] - t0) * BIN).astype(int)
		col = band_d[:, r]
		np.add.at(lit, idx, (col > thr).astype(np.float32))
		np.add.at(dist, idx, col.astype(np.float32))
		np.add.at(count, idx, 1.0)
	seen = count > 0
	lit[seen] /= count[seen, None]
	dist[seen] /= count[seen, None]
	# fill steps no sample fell into (fast bars, few rows) from their neighbours
	if not seen.all():
		at = np.flatnonzero(seen)
		for k in range(keys):
			lit[:, k] = np.interp(np.arange(steps), at, lit[at, k])
			dist[:, k] = np.interp(np.arange(steps), at, dist[at, k])
	return lit, dist, t0


def label_zone(lit: np.ndarray, dist: np.ndarray, thr: float | np.ndarray) -> tuple[int, int] | None:
	"""Where the note names printed near the bottom of every bar are, in timeline steps after the
	bar's start, if the bars have them: the stretch where nearly every bar that starts after a clear
	gap is darker than its own colour. (A seam can be there too, but only in some bars.)"""
	profiles = []
	span = LABEL_SPAN * BIN
	thr_k = np.broadcast_to(thr, lit.shape[1:])
	for k in range(lit.shape[1]):
		on = lit[:, k] >= 0.5
		for s in np.flatnonzero(on[1:] & ~on[:-1]) + 1:
			if s < 2 * BIN or s + span + BIN > len(on) or not (dist[s - 2 * BIN : s, k] < thr_k[k]).all():
				continue
			after = slice(s + span, s + span + LABEL_AFTER * BIN)
			if after.stop > len(on) or not on[after].all() or on[s : s + span].mean() <= 0.4:
				continue
			# the bar goes on past it, evenly (seams of repeated notes would recur)
			level = np.percentile(dist[s : after.stop, k], 90)
			if (dist[after, k] >= LABEL_DIP * level).all():
				profiles.append(dist[s : s + span, k] / level)
	if len(profiles) < 8:
		return None
	p = np.array(profiles)
	darker = p < LABEL_DIP
	darker[:, 1:-1] |= darker[:, :-2] | darker[:, 2:]  # names sit a step higher or lower on some bars
	where = np.flatnonzero((darker.mean(axis=0) >= LABEL_SHARE) & (np.arange(span) > BIN // 2))
	if not len(where):
		return None
	return max(int(where[0]) - 1, 1), int(where[-1]) + 3


def _without_haze(lit: np.ndarray, band_d: np.ndarray, thr: float, v: float) -> tuple[np.ndarray, np.ndarray]:
	"""Clear the stretches of the timeline that nothing as bright as a bar fell through.

	Sparks and glow that drift about in the band can be bright enough to count as lit, but seldom
	as bright as a bar, and where they fill the gap between two bars of one key the strokes run
	together. Above a key its bars are the commonest bright thing (they are all one colour, or a
	few), so samples close to that brightness show where bars really are. Thin bars (quick notes)
	seldom reach it all along, so only stretches more than a few steps from any such sample are
	cleared. Returns that timeline, and how much of the band saw a bar's brightness at every step.
	"""
	keys = band_d.shape[2]
	high = np.full(keys, np.inf, np.float32)
	pick = band_d[:: max(1, len(band_d) // 1000)]
	for k in range(keys):
		col = pick[:, :, k]
		above = col[col > thr]
		if len(above) >= 100:
			hist, edges = np.histogram(above, bins=np.arange(thr, above.max() + 4.001, 4.0))
			high[k] = max(thr, BAR_SHARE * float(edges[np.argmax(hist)] + 2.0))
	if not np.isfinite(high).any():
		return lit, lit
	high = np.where(np.isfinite(high), high, thr)
	bright, _, _ = timelines(band_d, high, v)
	near = bright > HAZE_SEEN
	w = HAZE_REACH
	padded = np.pad(near, ((w, w), (0, 0)))
	seen = np.zeros_like(near)
	for d in range(2 * w + 1):
		seen |= padded[d : d + len(near)]
	return np.where(seen, lit, 0.0).astype(lit.dtype), bright


def runs(lit: np.ndarray, dist: np.ndarray, zone: tuple[int, int] | None = None) -> list[list[tuple[float, float]]]:
	"""Per key, the bars as (start, end) in timeline steps, split at seams. Bars that only a seam
	or a sliver of background parts touch in the middle of it: the notes follow on directly. Inside
	`zone` after every start (the note name printed on the bar) gaps and dips are bridged."""
	found = _runs(lit, dist)
	if zone is None:
		return found
	lit, dist = lit.copy(), dist.copy()
	z0, z1 = zone
	for k, bars in enumerate(found):
		for s, _ in bars:
			a, b = int(np.ceil(s)) + z0, int(np.ceil(s)) + z1
			# only where the bar goes on after the name; a shorter bar has none
			if b + BIN <= len(lit) and lit[b : b + BIN, k].mean() >= 0.5:
				lit[a:b, k] = 1.0
				dist[a:b, k] = np.maximum(dist[a:b, k], np.percentile(dist[b : b + 2 * BIN, k], 90))
	return _runs(lit, dist)


def _runs(lit: np.ndarray, dist: np.ndarray) -> list[list[tuple[float, float]]]:
	out = []
	w = int(1.5 * BIN)
	for k in range(lit.shape[1]):
		on = lit[:, k] >= 0.5
		padded = np.concatenate([[False], on, [False]]).astype(np.int8)
		edges = np.flatnonzero(np.diff(padded))
		bars: list[list[float]] = []
		for a, b in zip(edges[::2], edges[1::2]):
			# an edge falls part-way through the step next to it, as far as that step was lit
			cuts = [a - (lit[a - 1, k] if a > 0 else 0.0)]
			d = dist[a:b, k]
			level = np.percentile(d, 90) if len(d) else 0.0
			# A seam: a brief dip between two stretches of the bar's full colour. Letters printed on
			# the bars (note names) make dips too, but wide ones, and with no full colour inside.
			for i in range(1, len(d) - 1):
				if d[i] > d[i - 1] or d[i] > d[i + 1]:
					continue
				left, right = d[max(i - w, 0) : i].max(), d[i + 1 : i + 1 + w].max()
				side = min(left, right)
				if side < SEAM_SIDES * level or d[i] > SEAM_DIP * side:
					continue
				half = (d[i] + side) / 2
				lo, hi = i, i
				while lo > 0 and d[lo - 1] < half:
					lo -= 1
				while hi < len(d) - 1 and d[hi + 1] < half:
					hi += 1
				if hi - lo + 1 > SEAM_WIDTH * BIN:
					continue
				den = d[i - 1] - 2 * d[i] + d[i + 1]
				centre = a + i + 0.5 + (0.5 * (d[i - 1] - d[i + 1]) / den if den > 0 else 0.0)
				if centre - cuts[-1] >= MIN_RUN * BIN:
					cuts.append(centre)
			end = b + (lit[b, k] if b < len(lit) else 0.0)
			if end - cuts[-1] < MIN_RUN * BIN and len(cuts) > 1:
				cuts.pop()
			for s, e in zip(cuts, [*cuts[1:], end]):
				if e - s >= MIN_RUN * BIN:
					bars.append([float(s), float(e)])
		for prev, nxt in zip(bars, bars[1:]):
			if nxt[0] - prev[1] <= TOUCH * BIN:
				prev[1] = nxt[0] = (prev[1] + nxt[0]) / 2
		out.append([(s, e) for s, e in bars])
	return out


def _no_echo_seams(bars: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
	"""Join bars split where a neighbouring key's bar starts or ends: the edge of the neighbour's bar
	reaching into this key's column, not a stroke of this key. (A chord struck again has seams on
	all its keys, so neighbours that also have a seam there do not count.)"""
	near = 2.0  # steps

	def lone_edge(q: int, at: float) -> bool:
		if not 0 <= q < len(bars):
			return False
		starts = any(abs(s - at) <= near for s, _ in bars[q])
		ends = any(abs(e - at) <= near for _, e in bars[q])
		return starts != ends

	out = []
	for k, mine in enumerate(bars):
		joined: list[tuple[float, float]] = []
		for s, e in mine:
			if joined and joined[-1][1] == s and any(lone_edge(q, s) for q in (k - 2, k - 1, k + 1, k + 2)):
				joined[-1] = (joined[-1][0], e)
			else:
				joined.append((s, e))
		out.append(joined)
	return out


def _rolled(struck: dict[float, list[Note]], untimed: list[Note], dt: float) -> set[int]:
	"""Ids of the notes of rolled chords: keys that light up one after another, a frame or more
	apart, are held together after the last one, and whose bars say so too (the first key's bar is
	the first, the last bar comes well over a frame later). Their bars time each note on its own,
	finer than the key lights can, so they are not started together. A chord struck at once can
	light up a frame unevenly as well, but then its bars do not follow the key lights."""
	# (key-light start, note) in the order the bars start
	lights = sorted(
		[(t, m) for t, chord in struck.items() for m in chord] + [(m.start, m) for m in untimed], key=lambda x: x[1].start
	)
	rolled: set[int] = set()
	i = 0
	while i < len(lights):
		group = [lights[i]]
		for x in lights[i + 1 :]:
			if x[1].start - group[0][1].start > ROLL * dt:
				break
			if x[1].pitch not in {g[1].pitch for g in group}:
				group.append(x)
		keys = [g[0] for g in group]
		starts = [g[1].start for g in group]
		if (
			len(group) > 1
			and max(keys) - min(keys) >= 0.5 * dt
			and min(g[1].end for g in group) >= max(starts) + HELD * dt
			# the bars agree: the key that lit first has the first bar, the last a good while later
			and keys[0] - min(keys) < 0.5 * dt
			and max(starts) - starts[0] >= ROLL_SPREAD * dt
		):
			rolled.update(id(g[1]) for g in group)
			i += len(group)
		else:
			i += 1
	return rolled


def _chords_together(notes: list[Note], dt: float) -> None:
	"""Start together, in place, the notes struck as one chord that start up to CHORD frames apart."""
	order = sorted(notes, key=lambda n: n.start)
	i = 0
	while i < len(order):
		chord = [order[i]]
		for m in order[i + 1 :]:
			if m.start - chord[0].start > CHORD * dt:
				break
			if m.pitch not in {c.pitch for c in chord}:
				chord.append(m)
		last = max(c.start for c in chord)
		if len(chord) > 1 and last > chord[0].start and min(c.end for c in chord) >= last + HELD * dt:
			at = float(np.median([c.start for c in chord]))
			for c in chord:
				c.start = at
			i += len(chord)
		else:
			i += 1


def follow_bars(
	notes: list[Note],
	band: BarBand,
	times: np.ndarray,
	kb: Keyboard,
	info: dict | None = None,
) -> list[Note]:
	"""Refine the notes found from the key lights with the falling bars: exact starts and ends,
	and quick repeats of one key split where the bars have a seam. Notes are left as they are when
	the video has no bars the key lights agree with (no falling notes, or a 3D view)."""
	info = info if info is not None else {}
	if not band.usable or len(band.samples) < 20 or not notes:
		info['bars'] = 'not used (no band above the keys)'
		return notes
	band_d = band.distances(len(times))
	vals = band_d[:: max(1, len(band_d) // 2000)].ravel().astype(float)
	med = float(np.median(vals))
	sigma = 1.4826 * float(np.median(np.abs(vals - med))) + 0.5
	floor = max(med + 6 * sigma, 8.0)
	thr = max(_threshold(vals, floor), floor)
	v, gain = fall_speed(band_d, band_d > thr)
	if v < 0.3 or gain < 0.1:
		info['bars'] = 'not used (nothing falls onto the keys)'
		return notes
	lit, dist, t0 = timelines(band_d, thr, v)
	lit, bright = _without_haze(lit, band_d, thr, v)
	bars = _no_echo_seams(runs(lit, dist, label_zone(lit, dist, thr)))
	dt = float(np.median(np.diff(times)))
	first = float(times[0])

	# When the lowest band row's moment reaches the keys: line the bars up with the key lights.
	# A key lights on the first frame at or after its bar arrives, so on average half a frame late.
	index = {k.note: i for i, k in enumerate(kb.keys)}
	diffs = []
	by_pitch: dict[int, list[Note]] = {}
	for n in notes:
		by_pitch.setdefault(n.pitch, []).append(n)
	expected = (kb.top - 1 - band.rows[-1]) / v  # frames from the band's lowest row to the keys
	reach = max(3.0, 0.3 * expected)
	for p, ns in by_pitch.items():
		ns.sort(key=lambda n: n.start)
		starts = np.array([s for s, _ in bars[index[p]]]) / BIN + t0
		if not len(starts):
			continue
		for i, n in enumerate(ns):
			if i and n.start - ns[i - 1].end < 3 * dt:
				continue  # struck again: its key light starts unevenly
			f = (n.start - first) / dt
			near = starts[np.searchsorted(starts, f - expected - reach) : np.searchsorted(starts, f - expected + reach)]
			if len(near):
				# the bar nearest to where it should be (a quick run has others close by)
				diffs.append(f - near[np.argmin(np.abs(f - expected - near))])
	if len(diffs) < 5:
		info['bars'] = 'not used (bars and key lights do not agree)'
		return notes
	diffs = np.array(diffs)
	hist, edges = np.histogram(diffs, bins=np.arange(expected - reach, expected + reach + 0.5, 0.5))
	mode = edges[np.argmax(hist)] + 0.25
	# A key lights on the first frame at or after its bar arrives: half a frame late on average when
	# notes fall anywhere between frames (a spread of a frame), on time when they fall on frames.
	near = diffs[np.abs(diffs - mode) < 1.5]
	q1, q2, q3 = np.percentile(near, [25, 50, 75])
	delay = float(q2 - min(q3 - q1, 0.5))  # frames from the band's lowest row to the key line

	last = float(times[-1]) + dt  # bars still above the keys when the video stops have not sounded yet

	def to_time(step: float) -> float:
		return min(first + (step / BIN + t0 + delay) * dt, last)

	timed = {p: [(a, b) for a, b in ((to_time(s), to_time(e)) for s, e in bars[index[p]]) if a < last - dt / 2] for p in index}

	def solid(k: int, s: float, e: float) -> bool:
		"""Is the bar as bright as a bar through and through? Sparks and glow that hang about above a
		key light up only some of the rows that look at a moment, and seldom as brightly."""
		inside = bright[int(np.ceil(s)) + BIN // 2 : int(np.floor(e)) - BIN // 2, k]
		return len(inside) > 0 and float(inside.mean()) >= SOLID

	solid_bars = {(p, to_time(s), to_time(e)) for p in index for s, e in bars[index[p]] if solid(index[p], s, e)}

	def echoes(p: int, s: float, e: float) -> bool:
		"""Is this bar the edges of its neighbours' (wide bars reach over the next key's column)?
		Most of it is covered by bars of the keys next to it, give or take sparks around them."""
		spans = sorted((s2, e2) for q in (p - 2, p - 1, p + 1, p + 2) for s2, e2 in timed.get(q, []) if s2 < e and e2 > s)
		covered, reach = 0.0, s
		for s2, e2 in spans:
			lo, hi = max(s2 - MATCH * dt, reach), min(e2 + MATCH * dt, e)
			if hi > lo:
				covered += hi - lo
				reach = hi
		return covered >= ECHO_COVER * (e - s)

	out: list[Note] = []
	found: list[tuple[int, float, float]] = []
	matched = split = moved = dropped = 0
	claimed: dict[int, dict[int, list[tuple[float, float]]]] = {}
	untimed: list[Note] = []  # notes kept as the key lights show them
	struck: dict[float, list[Note]] = {}  # the first bar's note of every note timed by its bars, by key-light start
	for p, ns in by_pitch.items():
		mine = timed[p]
		# every bar goes to one note: the one lit when it arrived that started nearest to it
		claims: dict[int, list[tuple[float, float]]] = {}
		for s, e in mine:
			lit_then = [i for i, n in enumerate(ns) if n.start - MATCH * dt <= s < n.end - 0.25 * dt]
			if lit_then:
				claims.setdefault(min(lit_then, key=lambda i: abs(ns[i].start - s)), []).append((s, e))
		# bars no lit key took: notes the key lights missed (a run of strokes too quick to show, or
		# a key hidden by a flare). One that follows straight on from a claimed bar joins its note's
		# run; a long one on its own is a note of its own.
		owner = {b: i for i, c in claims.items() for b in c}
		for s, e in mine:
			if (s, e) in owner:
				continue
			near = [owner[b] for b in owner if abs(b[1] - s) <= TOUCH * dt or abs(e - b[0]) <= TOUCH * dt]
			if near and (p, s, e) in solid_bars:
				claims[near[0]].append((s, e))
				claims[near[0]].sort()
				owner[(s, e)] = near[0]
			elif (
				e - s >= ALONE * dt
				and (p, s, e) in solid_bars
				and not echoes(p, s, e)
				and not any(n.start < e and n.end > s for n in ns)
			):
				found.append((p, s, e))
		claimed[p] = claims

	# Some videos draw every bar a little shorter than its note, so that one stroke of a key and the
	# next are two bars with a gap between them, and the key stays lit across it. A key that glows
	# on after it is let go stays lit across a real gap too, but then a note's key light also goes
	# dark later after its bar's end than such gaps are wide. Where the two agree the gap is only
	# drawing, and what the bars lack is added back to every bar's end.
	gaps = [
		b[0] - a[1]
		for claims in claimed.values()
		for c in claims.values()
		for a, b in zip(c, c[1:])
		if 0 < b[0] - a[1] < GAP_MAX * dt
	]
	lags = [
		by_pitch[p][i].end - c[-1][1]
		for p, claims in claimed.items()
		for i, c in claims.items()
		if abs(c[0][0] - by_pitch[p][i].start) <= MATCH * dt
	]
	short = 0.0
	if len(gaps) >= 5 and len(lags) >= 5:
		gap, lag = float(np.median(gaps)), float(np.median(lags))
		if gap >= 0.75 * dt and abs(lag - gap) <= 0.75 * dt:
			short = lag
	for p, ns in by_pitch.items():
		mine = timed[p]
		claims = claimed[p]
		key_out: list[Note] = []
		for i, n in enumerate(ns):
			mine_here = claims.get(i, [])
			if not mine_here:
				# No bar of its own. Struck again inside an earlier note's bar (the key went dark, the
				# bars show no seam): split that bar here. The glow a released key keeps for a
				# moment after its bar has passed is dropped.
				host = next((m for m in key_out if m.start + 0.5 * dt < n.start < m.end - 0.5 * dt), None)
				glow = any(abs(n.start - e) <= MATCH * dt for _, e in mine) and not any(
					s < n.end - 0.5 * dt and e > n.start + 0.5 * dt for s, e in mine
				)
				if host is not None:
					key_out.append(replace(n, end=host.end))
					host.end = n.start
				elif glow:
					dropped += 1
				else:
					key_out.append(replace(n))
					untimed.append(key_out[-1])
				continue
			if abs(mine_here[0][0] - n.start) > MATCH * dt:
				key_out.append(replace(n))
				untimed.append(key_out[-1])
				continue
			# A stroke the bars show right as the key goes dark is sparks over the bar's end: the key
			# would have stayed lit for it.
			while len(mine_here) > 1 and mine_here[-1][0] > n.end - TAIL * dt:
				mine_here = [*mine_here[:-2], (mine_here[-2][0], mine_here[-1][1])]
			# Nor is a stretch of bar before the key lit up (sparks, a neighbour's bar ending there) when
			# the key lit up as the next stretch began, or a sliver at the start of a long bar: the
			# stroke starts at whichever end of it the key light agrees with. (A quick run of strokes
			# has slivers all along, and lights up with the first.)
			while len(mine_here) > 1 and (
				abs(mine_here[1][0] - n.start) < abs(mine_here[0][0] - n.start) - 0.5 * dt
				or ((a := mine_here[0][1] - mine_here[0][0]) < SLIVER * dt and mine_here[1][1] - mine_here[1][0] > 4 * a)
			):
				start = min(mine_here[0][0], mine_here[1][0], key=lambda t: abs(t - n.start))
				mine_here = [(start, mine_here[1][1]), *mine_here[2:]]
			matched += 1
			split += len(mine_here) - 1
			nxt = ns[i + 1].start if i + 1 < len(ns) else np.inf
			for j, (s, e) in enumerate(mine_here):
				if j + 1 < len(mine_here):
					end = min(e + short, mine_here[j + 1][0])  # struck again while lit
				else:
					end = e + short
					if s < n.end:
						# no later than the key light goes dark (sparks over a bar's end)
						end = min(end, n.end + RELEASE * dt)
					end = min(end, max(nxt, s + dt / 2))
				if j == len(mine_here) - 1 and abs(end - n.end) > 0.5 * dt:
					moved += 1
				key_out.append(replace(n, start=s, end=max(end, s + dt / 2)))
				if j == 0:
					struck.setdefault(n.start, []).append(key_out[-1])
		out += key_out
	# Keys that lit up on the same frame were struck together (a chord): their bars can seem to
	# start a little apart (sparks, a neighbour's bar, a key lit just before), so they all start
	# where most of their bars do. A rolled chord keeps the starts its bars give each note.
	rolled = _rolled(struck, untimed, dt)
	for chord in struck.values():
		if len(chord) > 1 and not rolled.intersection(map(id, chord)):
			at = float(np.median([m.start for m in chord]))
			for m in chord:
				m.start = at
				m.end = max(m.end, at + dt / 2)
	# A note the bars could not time that lit up with a chord they did (its key light up to a frame
	# late, as key lights are) is part of that chord.
	timed_starts = np.sort([m.start for chord in struck.values() for m in chord])
	for m in untimed:
		if id(m) in rolled:
			continue
		near = timed_starts[
			np.searchsorted(timed_starts, m.start - LAGS * dt) : np.searchsorted(timed_starts, m.start + 0.25 * dt)
		]
		if len(near):
			m.start = float(np.median(near))
			m.end = max(m.end, m.start + dt / 2)
	# What is left: notes a little under a frame apart that all sound on together for a while after
	# the last of them starts, on different keys, are one chord the bars spread a little. (A quick
	# run goes on from one key to the next and is not held like that.)
	_chords_together([n for n in out if id(n) not in rolled], dt)
	shown = sum(1 for n in notes if n.end - n.start >= 2 * dt)
	if matched < TRUST * max(shown, 1):
		info['bars'] = f'not used (bars agree with only {matched} of {len(notes)} notes)'
		return notes
	for p, s, e in found:
		# hand and colour from the nearest note in time, on this key or close to it
		like = min(notes, key=lambda n: abs(n.start - s) + 0.05 * abs(n.pitch - p))
		out.append(replace(like, pitch=p, start=s, end=e))
	out.sort(key=lambda n: (n.start, n.pitch))
	info['bars'] = f'{v:.1f} px per frame; {matched} notes timed by their bars'
	info['bar_splits'] = split
	info['bar_ends_moved'] = moved
	info['bar_dropped'] = dropped
	info['bar_added'] = len(found)
	info['bar_gap_frames'] = round(short / dt, 2)
	return out
