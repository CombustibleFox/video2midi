"""Locate an on-screen piano keyboard and work out where every key is.

Works on a single, clean image of the keyboard (usually the per-pixel median of
frames sampled across the video, which erases falling notes, glow and particles).

1. Find the band of rows that looks like black keys: many narrow, evenly sized
   dark runs on a bright background.
2. Below it, find the white-only band (bright rows) that ends at the keyboard's
   bottom edge.
3. Fit a regular grid of white keys to the thin separator lines in that band,
   seeded with the octave spacing taken from the black keys.
4. Label every key: the gaps without a black key are E|F and B|C, which fixes
   the note names; the C nearest the middle becomes C4, which is right for
   88/76/61/49-key keyboards and a sensible guess for cropped ones.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import cv2
import numpy as np

WHITE_STEPS = (0, 2, 4, 5, 7, 9, 11)  # semitones of C D E F G A B above C
HAS_BLACK_AFTER = (True, True, False, True, True, True, False)  # C# D# - F# G# A# -
NOTE_NAMES = ('C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B')


def note_name(note: int) -> str:
	return f'{NOTE_NAMES[note % 12]}{note // 12 - 1}'


def parse_note(text: str) -> int:
	"""Parse `60`, `C4`, `c#3` or `Bb2` into a MIDI note number."""
	text = text.strip()
	if text.lstrip('-').isdigit():
		return int(text)
	name = text[0].upper()
	rest = text[1:]
	semitone = NOTE_NAMES.index(name)
	if rest[:1] in ('#', 'b'):
		semitone += 1 if rest[0] == '#' else -1
		rest = rest[1:]
	return 12 * (int(rest) + 1) + semitone


@dataclass
class Key:
	note: int
	black: bool
	x0: int  # sample columns [x0, x1)
	x1: int

	@property
	def name(self) -> str:
		return note_name(self.note)


@dataclass
class Keyboard:
	top: int  # first row of the keys
	black_bottom: int  # row where black keys end
	bottom: int  # one past the last row of the keys
	left: int
	right: int
	white_width: float
	keys: list[Key] = field(default_factory=list)
	confidence: float = 1.0

	@property
	def white_rows(self) -> tuple[int, int]:
		h = self.bottom - self.black_bottom
		y0 = self.black_bottom + int(round(h * 0.25))
		y1 = self.bottom - int(round(h * 0.2))
		return y0, max(y1, y0 + 1)

	@property
	def black_rows(self) -> tuple[int, int]:
		h = self.black_bottom - self.top
		y0 = self.top + int(round(h * 0.4))
		y1 = self.top + int(round(h * 0.85))
		return y0, max(y1, y0 + 1)

	def shifted(self, octaves: int) -> Keyboard:
		"""A copy with every key moved by whole octaves."""
		if not octaves:
			return self
		return replace(self, keys=[replace(k, note=k.note + 12 * octaves) for k in self.keys])

	def colors(self, frame: np.ndarray) -> np.ndarray:
		"""Mean BGR colour of every key's sample area: shape (keys, 3), float32."""
		rows = []
		for y0, y1 in (self.white_rows, self.black_rows):
			band = frame[y0:y1].mean(axis=0, dtype=np.float32)
			rows.append(np.vstack([np.zeros((1, 3), np.float32), np.cumsum(band, axis=0)]))
		cs = np.stack(rows)
		idx = self._index()
		return (cs[idx[0], idx[2]] - cs[idx[0], idx[1]]) / (idx[2] - idx[1])[:, None]

	def _index(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
		cache = getattr(self, '_idx', None)
		if cache is None:
			band = np.array([int(k.black) for k in self.keys])
			x0 = np.array([k.x0 for k in self.keys])
			x1 = np.array([k.x1 for k in self.keys])
			cache = (band, x0, x1)
			self._idx = cache
		return cache


class KeyboardNotFoundError(RuntimeError):
	pass


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
	"""Start/end (exclusive) of every run of True in a 1-D mask."""
	padded = np.concatenate([[False], mask, [False]]).astype(np.int8)
	edges = np.flatnonzero(np.diff(padded))
	return list(zip(edges[::2].tolist(), edges[1::2].tolist()))


def _black_band(gray: np.ndarray) -> tuple[int, int]:
	"""Rows [top, bottom) that cross the black keys."""
	height, width = gray.shape
	lo = np.percentile(gray, 5, axis=1)
	hi = np.percentile(gray, 95, axis=1)
	scores = np.zeros(height)
	min_w, max_w = max(2, width * 0.003), width * 0.06
	for y in range(height):
		if hi[y] - lo[y] < 40:
			continue
		dark = gray[y] < (lo[y] + hi[y]) / 2
		frac = dark.mean()
		if not 0.12 < frac < 0.75:
			continue
		widths = np.array([b - a for a, b in _runs(dark)])
		widths = widths[(widths >= min_w) & (widths <= max_w)]
		if len(widths) >= 5 and widths.std() / widths.mean() < 0.35:
			scores[y] = len(widths)
	if scores.max() == 0:
		msg = 'no keyboard found (no row looks like a row of black keys)'
		raise KeyboardNotFoundError(msg)
	good = scores >= max(5, 0.6 * scores.max())
	# Close small gaps, then keep the tallest band.
	for a, b in _runs(~good):
		if b - a <= 2 and a > 0 and b < height:
			good[a:b] = True
	return max(_runs(good), key=lambda r: (r[1] - r[0]) * scores[r[0] : r[1]].mean())


def _fit_grid(
	sep: np.ndarray,
	black_centers: np.ndarray,
	w0: float,
	left: int,
	right: int,
) -> tuple[float, float]:
	"""Find white-key width and phase so key edges land on separator lines."""
	widths = w0 * (1 + np.linspace(-0.04, 0.04, 161))
	best = (-np.inf, w0, 0.0)
	xs = np.arange(sep.size)
	for w in widths:
		phases = np.arange(0, w, 0.25)
		ks = np.arange(np.floor((left - w) / w), np.ceil(right / w) + 1)
		lines = phases[:, None] + ks[None, :] * w
		inside = (lines >= left) & (lines < right - 1)
		vals = np.interp(lines, xs, sep) * inside
		score = vals.sum(1) / np.maximum(inside.sum(1), 1)
		if black_centers.size:
			# Black keys straddle the edges between C-D, D-E, F-G, G-A and A-B.
			d = (black_centers[None, :] - phases[:, None]) % w
			d = np.minimum(d, w - d) / w
			score = score + 0.5 * np.exp(-((d / 0.15) ** 2)).mean(1)
		i = int(np.argmax(score))
		if score[i] > best[0]:
			best = (score[i], w, phases[i])
	return best[1], best[2]


def find_keyboard(image: np.ndarray, rows: tuple[int, int] | None = None, octave_shift: int = 0) -> Keyboard:
	"""Detect the keyboard in a clean BGR image.

	`rows` optionally restricts the search to a band of rows (top, bottom).
	"""
	gray_full = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
	offset = 0
	if rows is not None:
		offset = max(0, rows[0])
		gray_full = gray_full[offset : rows[1]]
	gray = gray_full
	height = gray.shape[0]

	top, black_bottom = _black_band(gray)
	band = gray[top:black_bottom]
	lo, hi = np.percentile(band, 5), np.percentile(band, 95)
	thr = (lo + hi) / 2
	white_level = float(np.median(band[band > thr]))

	# White-only band: walk down while rows stay bright.
	bright_level = max(thr, 0.6 * white_level)
	bottom, misses = black_bottom, 0
	for y in range(black_bottom, height):
		if (gray[y] > bright_level).mean() >= 0.6:
			bottom, misses = y + 1, 0
		else:
			misses += 1
			if misses > 2:
				break
	if bottom - black_bottom < 3:
		msg = 'found black keys but no white keys below them'
		raise KeyboardNotFoundError(msg)

	h = bottom - black_bottom
	white_band = gray[black_bottom + int(h * 0.2) : bottom - int(h * 0.2) or bottom]
	bright_cols = (white_band > bright_level).mean(0) > 0.5
	cols = np.flatnonzero(bright_cols)
	left, right = int(cols[0]), int(cols[-1]) + 1

	# Black keys: dark columns in the lower part of the black band.
	bh = black_bottom - top
	core = gray[top + int(bh * 0.3) : top + max(int(bh * 0.8), int(bh * 0.3) + 1)]
	dark_cols = (core < thr).mean(0) > 0.5
	dark_cols[:left] = False
	dark_cols[right:] = False
	runs = np.array(_runs(dark_cols), dtype=float).reshape(-1, 2)
	if len(runs):
		bw = runs[:, 1] - runs[:, 0]
		runs = runs[(bw > 0.5 * np.median(bw)) & (bw < 1.8 * np.median(bw))]
	black_w = float(np.median(runs[:, 1] - runs[:, 0])) if len(runs) else 0.0
	centers = runs.mean(1) if len(runs) else np.zeros(0)

	# Separator lines between white keys show up as narrow dips in brightness.
	profile = white_band.mean(0)
	if len(centers) >= 6:
		w0 = float(np.median(centers[5:] - centers[:-5])) / 7
	else:
		dips = np.flatnonzero(cv2.blur(profile[None], (9, 1))[0] - profile > 8)
		gaps = np.diff(dips)
		gaps = gaps[gaps > 3]
		if not len(gaps):
			msg = 'could not measure the key width'
			raise KeyboardNotFoundError(msg)
		w0 = float(np.median(gaps))
	k = max(3, int(w0 * 0.6) | 1)
	sep = np.clip(cv2.blur(profile[None], (k, 1))[0] - profile, 0, None)
	if sep.max() > 0:
		sep /= np.percentile(sep[left:right], 99) or sep.max()
	ww, phase = _fit_grid(np.clip(sep, 0, 1), centers, w0, left, right)

	# White keys on the grid, keeping those mostly visible.
	k_lo = int(np.floor((left - phase) / ww))
	k_hi = int(np.ceil((right - phase) / ww))
	whites = []
	for k in range(k_lo, k_hi):
		a, b = phase + k * ww, phase + (k + 1) * ww
		if min(b, right) - max(a, left) >= 0.6 * ww:
			whites.append(k)
	if len(whites) < 7:
		msg = f'only {len(whites)} white keys found'
		raise KeyboardNotFoundError(msg)

	# Which grid edges have a black key over them?
	def edge_has_black(j: int) -> bool:
		return bool(len(centers)) and float(np.min(np.abs(centers - (phase + j * ww)))) < 0.4 * ww

	observed = {j: edge_has_black(j) for j in range(whites[0] + 1, whites[-1] + 1)}
	best_letter, best_hits = 0, -1
	for letter in range(7):  # letter of white key k=0 (0=C .. 6=B)
		hits = sum(HAS_BLACK_AFTER[(j - 1 + letter) % 7] == has for j, has in observed.items())
		if hits > best_hits:
			best_letter, best_hits = letter, hits
	confidence = best_hits / max(len(observed), 1)

	# Real keyboards have black keys several white-key widths tall, and the
	# black keys follow the 2-3 pattern; anything else is a false find.
	if black_bottom - top < ww or bottom - top < 1.5 * ww:
		msg = 'found something keyboard-like, but it is too flat to be a keyboard'
		raise KeyboardNotFoundError(msg)
	if confidence < 0.75:
		msg = f'the black keys do not follow the piano pattern ({confidence:.0%} match)'
		raise KeyboardNotFoundError(msg)

	# The C nearest the middle of the keyboard is C4 (ties go low).
	mid = (whites[0] + whites[-1]) / 2
	cs = [k for k in range(whites[0] - 7, whites[-1] + 8) if (k + best_letter) % 7 == 0]
	c4 = min(cs, key=lambda k: (abs(k - mid), k))

	def white_note(k: int) -> int:
		steps = k - c4
		return 60 + 12 * (steps // 7) + WHITE_STEPS[steps % 7] + 12 * octave_shift

	keys: list[Key] = []
	pad = 0.3 * ww
	for k in whites:
		a = max(phase + k * ww, left) + pad
		b = min(phase + (k + 1) * ww, right) - pad
		keys.append(Key(white_note(k), False, int(round(a)), max(int(round(b)), int(round(a)) + 1)))

	used = set()
	for c, (a, b) in zip(centers, runs):
		j = int(round((c - phase) / ww))
		if abs(c - (phase + j * ww)) > 0.45 * ww or j in used:
			continue
		if not HAS_BLACK_AFTER[(j - 1 + best_letter) % 7]:
			continue
		used.add(j)
		inset = 0.3 * (b - a)
		keys.append(
			Key(white_note(j - 1) + 1, True, int(round(a + inset)), max(int(round(b - inset)), int(round(a + inset)) + 1))
		)
	# Fill in black keys the image did not show clearly (held down, covered by a logo...).
	if black_w:
		for j in range(whites[0] + 1, whites[-1] + 1):
			if j in used or not HAS_BLACK_AFTER[(j - 1 + best_letter) % 7]:
				continue
			c = phase + j * ww
			a, b = c - black_w * 0.2, c + black_w * 0.2
			keys.append(Key(white_note(j - 1) + 1, True, int(round(a)), max(int(round(b)), int(round(a)) + 1)))

	keys.sort(key=lambda key: key.note)
	return Keyboard(
		top=top + offset,
		black_bottom=black_bottom + offset,
		bottom=bottom + offset,
		left=left,
		right=right,
		white_width=float(ww),
		keys=keys,
		confidence=confidence,
	)
