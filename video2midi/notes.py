"""Turn per-key colour traces into notes.

Every key is compared with its own idle appearance, so lighting gradients,
watermarks and labels printed on keys cancel out. A key counts as pressed when
its colour moves far enough from idle; the threshold comes from the video
itself (the gap between "idle noise" and "lit"), separately for white and black
keys. Hands/tracks come from clustering the hue of the lit keys.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
	from collections.abc import Callable

	from .bars import BarBand
	from .keyboard import Keyboard
	from .preview import LivePreview
	from .video import Video


@dataclass
class Note:
	pitch: int
	start: float
	end: float
	color: tuple[int, int, int] = (200, 200, 200)  # BGR as seen in the video
	track: int = 0

	@property
	def duration(self) -> float:
		return self.end - self.start


@dataclass
class Settings:
	sensitivity: float = 1.0  # >1 detects fainter presses, <1 is stricter
	min_duration: float = 0.03  # seconds; shorter blips are dropped
	hue_tolerance: float = 30.0  # degrees; lit colours closer than this are one track
	split_at: int | None = None  # put notes below this pitch on their own track
	single_track: bool = False
	follow_bars: bool = True  # time notes by the bars falling onto the keys, where the video has them


def extract(
	video: Video,
	kb: Keyboard,
	start: float = 0.0,
	end: float | None = None,
	progress: Callable[[float], None] | None = None,
	band: BarBand | None = None,
	live: LivePreview | None = None,
) -> tuple[np.ndarray, np.ndarray]:
	"""Decode the video and return (times, BGR colour of each key per frame). `band`, if given,
	also samples the falling bars above the keys; `live` is kept up to date with what was read."""
	times, colors = [], []
	total = ((end if end is not None else video.duration) - start) or 1
	for i, (t, frame) in enumerate(video.frames(start, end)):
		times.append(t)
		colors.append(kb.colors(frame))
		if live is not None:
			live.add(t, colors[-1], frame)
		if band is not None:
			band.add(frame)
		if progress and i % 50 == 0:
			progress(min((t - start) / total, 1.0))
	if progress:
		progress(1.0)
	if not times:
		return np.zeros(0), np.zeros((0, len(kb.keys), 3), np.float32)
	return np.array(times), np.stack(colors)


def to_lab(bgr: np.ndarray) -> np.ndarray:
	shape = bgr.shape
	flat = (bgr.reshape(-1, 1, 3) / 255).astype(np.float32)
	return cv2.cvtColor(flat, cv2.COLOR_BGR2LAB).reshape(shape)


def _threshold(values: np.ndarray, floor: float) -> float:
	"""Distance that separates idle keys from lit ones.

	Idle samples pile up near zero with a tail (compression noise, glow from
	neighbours); lit samples form one or more bumps further out (one per hand
	colour). Find the first clear bump above the noise floor and cut at the
	emptiest part of the histogram below it.
	"""
	top = float(np.percentile(values, 99.95))
	n = int(np.ceil(top)) + 2
	lo = int(np.ceil(floor))
	if n - lo < 6:
		return floor * 1.5  # nothing is ever clearly lit
	hist, _ = np.histogram(values, bins=n, range=(0, n))
	kernel = np.exp(-0.5 * (np.arange(-4, 5) / 1.5) ** 2)
	h = np.convolve(hist.astype(float), kernel / kernel.sum(), 'same')
	peaks = []  # (position, mass, valley height)
	for p in range(lo + 1, n - 1):
		if h[p] > h[p - 1] and h[p] >= h[p + 1]:
			valley = h[lo:p].min()
			if h[p] >= 3 * valley:
				peaks.append((p, hist[max(p - 3, 0) : p + 4].sum(), valley))
	if not peaks:
		return floor * 1.5
	biggest = max(m for _, m, _ in peaks)
	p, _, valley = next(pk for pk in peaks if pk[1] >= 0.2 * biggest)
	low = np.flatnonzero(h[lo:p] <= valley + 0.05 * (h[p] - valley))
	return float(lo + np.median(low))


def _baseline(lab: np.ndarray, black: np.ndarray) -> np.ndarray:
	"""Idle colour of every key: its median, unless the key is lit most of the time."""
	base = np.median(lab, axis=0)
	for cls in (False, True):
		idx = np.flatnonzero(black == cls)
		if not idx.size:
			continue
		ref = np.median(base[idx], axis=0)
		for k in idx:
			if np.linalg.norm(base[k] - ref) > 25:
				near = lab[np.linalg.norm(lab[:, k] - ref, axis=1) < 20, k]
				base[k] = np.median(near, axis=0) if len(near) > 0.05 * len(lab) else ref
	return base


def _hysteresis(dist: np.ndarray, on: float, off: float) -> np.ndarray:
	"""Boolean mask: above `off`, in stretches that reach `on` at least once."""
	weak = dist > off
	strong = np.concatenate([[0], np.cumsum(dist > on)])
	out = np.zeros_like(weak)
	padded = np.concatenate([[False], weak, [False]]).astype(np.int8)
	edges = np.flatnonzero(np.diff(padded))
	for a, b in zip(edges[::2], edges[1::2]):
		if strong[b] > strong[a]:
			out[a:b] = True
	return out


def _hue(lab: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
	a, b = lab[..., 1], lab[..., 2]
	return np.degrees(np.arctan2(b, a)) % 360, np.hypot(a, b)


def _cluster_hues(hues: np.ndarray, weights: np.ndarray, tolerance: float) -> np.ndarray:
	"""Centres of the hue groups (degrees), found as peaks of a circular histogram."""
	hist = np.bincount(np.round(hues).astype(int) % 360, weights=weights, minlength=360)
	kernel = np.exp(-0.5 * (np.arange(-30, 31) / (tolerance / 4)) ** 2)
	smooth = np.convolve(np.concatenate([hist[-30:], hist, hist[:30]]), kernel, 'same')[30:-30]
	peaks = []
	for h in np.argsort(smooth)[::-1]:
		if smooth[h] < 0.08 * smooth.max():
			break
		if all(min(abs(h - p), 360 - abs(h - p)) > tolerance for p in peaks):
			peaks.append(int(h))
	return np.array(peaks, dtype=float)


def _circ(a: np.ndarray, b: np.ndarray) -> np.ndarray:
	d = np.abs(a - b) % 360
	return np.minimum(d, 360 - d)


def _hand_groups(hue: np.ndarray, chroma: np.ndarray, pressed: np.ndarray, black: np.ndarray, tolerance: float) -> np.ndarray:
	"""Colour group of every (frame, key) sample.

	White and black keys are clustered separately because renderers usually
	light black keys in a darker or shifted shade of the same hand colour; each
	black-key group is then matched to the nearest white-key group. Lit samples
	with almost no colour (white/grey highlights) share one extra group.
	"""
	colourful = chroma > 12

	def centres(mask: np.ndarray) -> np.ndarray:
		sel = pressed & mask[None, :] & colourful
		return _cluster_hues(hue[sel], chroma[sel], tolerance) if sel.any() else np.zeros(0)

	white_c, black_c = centres(~black), centres(black)
	merged = list(white_c)
	black_map = []
	for c in black_c:
		if len(white_c) and _circ(white_c, c).min() <= 60:
			black_map.append(int(np.argmin(_circ(white_c, c))))
		else:
			merged.append(c)
			black_map.append(len(merged) - 1)
	grey = len(merged)
	groups = np.full(hue.shape, grey)
	# A hand that seldom plays black keys may have too few lit black-key samples to form a group of
	# its own; its black keys still take the white-key colour they are close to.
	extra = [i for i, c in enumerate(white_c) if i not in black_map and (not len(black_c) or _circ(black_c, c).min() > 60)]
	black_cs = np.array([*black_c, *(white_c[i] for i in extra)])
	black_map = [*black_map, *extra]
	for cls, cs, mapping in ((False, white_c, list(range(len(white_c)))), (True, black_cs, black_map)):
		idx = black == cls
		if len(cs) and idx.any():
			nearest = np.argmin(_circ(hue[:, idx, None], cs), axis=-1)
			groups[:, idx] = np.where(colourful[:, idx], np.array(mapping)[nearest], grey)
	return groups


def detect(
	times: np.ndarray,
	colors: np.ndarray,
	kb: Keyboard,
	settings: Settings | None = None,
	info: dict | None = None,
) -> list[Note]:
	"""Find notes in the per-key colour traces produced by `extract`.

	`info`, if given, is filled with the thresholds used and similar diagnostics.
	"""
	settings = settings or Settings()
	if len(times) < 2:
		return []
	black = np.array([k.black for k in kb.keys])
	lab = to_lab(colors)
	base = _baseline(lab, black)

	# Cancel whole-keyboard brightness changes (fades, pulsing glow) with the
	# per-frame median lightness shift; most keys are idle at any moment.
	for cls in (False, True):
		idx = black == cls
		if idx.any():
			lab[:, idx, 0] -= np.median(lab[:, idx, 0] - base[None, idx, 0], axis=1, keepdims=True)

	dist = np.linalg.norm(lab - base[None], axis=2)  # (frames, keys), CIE76 delta E

	on = np.zeros(len(kb.keys))
	off = np.zeros(len(kb.keys))
	for cls in (False, True):
		idx = black == cls
		if not idx.any():
			continue
		vals = dist[:, idx].ravel()
		med = float(np.median(vals))
		sigma = 1.4826 * float(np.median(np.abs(vals - med))) + 0.5
		floor = max(med + 6 * sigma, 8.0)
		t_on = max(_threshold(vals, floor), floor) / settings.sensitivity
		on[idx] = t_on
		off[idx] = max(0.75 * t_on, med + 3 * sigma)
		if info is not None:
			info['black_threshold' if cls else 'white_threshold'] = round(t_on, 1)

	pressed = np.zeros_like(dist, dtype=bool)
	for k in range(len(kb.keys)):
		pressed[:, k] = _hysteresis(dist[:, k], on[k], off[k])

	# Frames where most of the keyboard changed at once are cuts, fades or
	# overlays rather than music.
	bad = pressed.mean(1) > 0.5
	pressed[bad] = False
	if info is not None:
		info['skipped_frames'] = int(bad.sum())

	hue, chroma = _hue(lab)
	groups = np.zeros(dist.shape, int)
	if not settings.single_track:
		groups = _hand_groups(hue, chroma, pressed, black, settings.hue_tolerance)

	frame_dt = float(np.median(np.diff(times)))
	min_frames = max(1, int(round(settings.min_duration / frame_dt)))
	notes: list[Note] = []
	for k, key in enumerate(kb.keys):
		col = pressed[:, k]
		padded = np.concatenate([[False], col, [False]]).astype(np.int8)
		edges = np.flatnonzero(np.diff(padded))
		for a, b in zip(edges[::2], edges[1::2]):
			# Split where the colour switches hands for at least two frames
			# (one hand releases a key while the other strikes it).
			g = groups[a:b, k]
			cuts = [a]
			current = np.bincount(g[:2]).argmax()
			i = a
			while i < b - 1:
				if groups[i, k] != current and i + 2 <= b and (groups[i : i + 2, k] == groups[i, k]).all():
					current = groups[i, k]
					cuts.append(i)
				i += 1
			cuts.append(b)
			for s, e in zip(cuts[:-1], cuts[1:]):
				if e - s < min_frames:
					continue
				bgr = np.median(colors[s:e, k], axis=0)
				end_t = times[e] if e < len(times) else times[-1] + frame_dt
				notes.append(
					Note(
						key.note,
						float(times[s]),
						float(end_t),
						tuple(int(round(c)) for c in bgr),
						int(np.bincount(groups[s:e, k]).argmax()),
					)
				)

	notes = restrikes(notes, frame_dt, info)
	_assign_tracks(notes, settings)
	notes.sort(key=lambda n: (n.start, n.pitch))
	return notes


RESTRIKE_FRAMES = 2.5  # a key dark for at most this many frames between two notes was struck again
REJOIN_AFTER = 0.25  # seconds; see `restrikes`


def restrikes(notes: list[Note], frame_dt: float, info: dict | None = None) -> list[Note]:
	"""Fix up keys that were struck again while lit.

	Renderers show a repeated key as one or two dark frames, and the new note starts with the
	first dark frame, not when the key lights up again: start it there.

	When a key is struck again while its earlier note still sounds (overlapping notes, common in
	recorded performances), many renderers also darken the key for a moment when the earlier note
	ends, although the newer one is still held. That shows up as a second short gap soon after the
	first, exactly when the chord the earlier note belonged to is released. Such a gap is joined up
	instead of starting yet another note.
	"""
	gap_max = RESTRIKE_FRAMES * frame_dt
	tol = 1.5 * frame_dt
	by_pitch: dict[int, list[Note]] = {}
	for n in sorted(notes, key=lambda n: n.start):
		by_pitch.setdefault(n.pitch, []).append(n)
	starts = sorted(notes, key=lambda n: n.start)
	start_times = np.array([n.start for n in starts])

	# Onsets first, so notes struck together line up for the chord test below.
	struck_again: set[int] = set()
	for ns in by_pitch.values():
		for prev, n in zip(ns, ns[1:]):
			if 0 <= n.start - prev.end <= gap_max:
				n.start = prev.end
				struck_again.add(id(n))
	start_times = np.array([n.start for n in starts])
	order = np.argsort(start_times)
	starts = [starts[i] for i in order]
	start_times = start_times[order]

	def chord_released(first: Note, at: float) -> bool:
		"""Did a note struck together with `first` (other key) end at `at`?"""
		lo, hi = np.searchsorted(start_times, [first.start - tol, first.start + tol])
		return any(m.pitch != first.pitch and abs(m.end - at) <= tol for m in starts[lo:hi])

	out: list[Note] = []
	rejoined = 0
	for ns in by_pitch.values():
		kept: list[Note] = []
		for n in ns:
			if len(kept) >= 2 and id(n) in struck_again:
				a, b = kept[-2], kept[-1]
				if (
					id(b) in struck_again
					and b.end - b.start <= REJOIN_AFTER
					and b.track == n.track
					and b.start == a.end
					and chord_released(a, b.end)
				):
					b.end = n.end
					rejoined += 1
					continue
			kept.append(n)
		out.extend(kept)
	if info is not None:
		info['rejoined_notes'] = rejoined
	return out


def _assign_tracks(notes: list[Note], settings: Settings) -> None:
	"""Renumber colour groups 0..n by average pitch (lowest first), or split by pitch."""
	if settings.single_track:
		for n in notes:
			n.track = 0
		return
	groups = sorted({n.track for n in notes})
	if settings.split_at is not None and len(groups) <= 1:
		for n in notes:
			n.track = 0 if n.pitch < settings.split_at else 1
		return
	# Drop tiny groups (stray glow colours) into the nearest big one by count.
	counts = {g: sum(n.track == g for n in notes) for g in groups}
	big = [g for g in groups if counts[g] >= max(3, 0.02 * len(notes))] or groups
	mean_pitch = {g: np.mean([n.pitch for n in notes if n.track == g]) for g in big}
	order = {g: i for i, g in enumerate(sorted(big, key=lambda g: mean_pitch[g]))}
	for n in notes:
		if n.track not in order:
			n.track = min(big, key=lambda g: abs(mean_pitch[g] - n.pitch))
		n.track = order[n.track]
