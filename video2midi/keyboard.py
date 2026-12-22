"""Find the piano keyboard in a picture and work out which key is where.

Works for rendered keyboards (Synthesia and look-alikes) and for real pianos
filmed from above, on a clean picture of the keyboard: the per-pixel median of
frames from across the video, which wipes out falling bars, effects and most
of the hands.

1. The black keys are found as the band of rows with many narrow dark runs of
   about the same width on a bright background.
2. A piano template (white key width and position of C) is fitted to the
   centres of those runs by searching every scale and phase. Groups of two
   and three black keys only fit one way, which names every key, and the
   search does not mind a black key that was missed or an extra dark run.
3. The fit is refined with the thin lines between white keys where the
   picture shows them, allowing for the slight perspective of a camera.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import cv2
import numpy as np

NOTE_NAMES = ('C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B')
WHITE_STEPS = (0, 2, 4, 5, 7, 9, 11)  # semitones of C D E F G A B above C
# Black key centres in white key widths from the left edge of C, for a key
# laid out as twelve equal slots per octave (how pianos are built).
BLACK_POS = {1: 0.875, 3: 2.042, 6: 3.792, 8: 4.958, 10: 6.125}


MOST_KEYS = 128  # no keyboard has more keys than MIDI has notes (a grand piano has 88)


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


def is_black(note: int) -> bool:
	return note % 12 in BLACK_POS


class KeyboardNotFoundError(Exception):
	pass


@dataclass
class Key:
	note: int
	black: bool
	x0: int  # extent of the key on screen, at the top of the keyboard
	x1: int
	lane0: float = 0.0  # columns that only this key's falling bars cover
	lane1: float = 0.0

	@property
	def name(self) -> str:
		return note_name(self.note)

	@property
	def center(self) -> float:
		return (self.x0 + self.x1) / 2


@dataclass
class Keyboard:
	top: int  # first row of the keys: where the falling bars end
	black_bottom: int  # row where the black keys end
	bottom: int  # one past the last row of the white keys
	left: int
	right: int
	white_width: float
	keys: list[Key] = field(default_factory=list)
	confidence: float = 1.0
	score: float = 0.0

	@property
	def white_rows(self) -> tuple[int, int]:
		"""Rows of the white keys below the black keys (shown in the check view)."""
		h = self.bottom - self.black_bottom
		y0 = self.black_bottom + int(round(h * 0.25))
		y1 = self.bottom - int(round(h * 0.2))
		return y0, max(y1, y0 + 1)

	@property
	def black_rows(self) -> tuple[int, int]:
		h = self.black_bottom - self.top
		y0 = self.top + int(round(h * 0.35))
		y1 = self.black_bottom - int(round(h * 0.15))
		return y0, max(y1, y0 + 1)

	def shifted(self, octaves: int) -> Keyboard:
		if not octaves:
			return self
		return replace(self, keys=[replace(k, note=k.note + 12 * octaves) for k in self.keys])

	def key_at(self, note: int) -> Key | None:
		for k in self.keys:
			if k.note == note:
				return k
		return None


# ---------------------------------------------------------------- black keys


def _dark_runs(profile: np.ndarray, min_w: float, max_w: float) -> list[tuple[float, float, float]]:
	"""(centre, width, contrast) of runs darker than the midpoint of their surroundings' dark and
	bright levels. Local levels, so keys in a vignette or a dim corner still count."""
	p = profile.astype(np.float32).reshape(1, -1)
	win = int(max(9, 3 * max_w)) | 1
	kernel = np.ones((1, win), np.uint8)
	hi = cv2.dilate(p, kernel).ravel()
	lo = cv2.erode(p, kernel).ravel()
	contrast = hi - lo
	dark = (p.ravel() < (hi + lo) / 2) & (contrast > 30)
	edges = np.flatnonzero(np.diff(np.concatenate(([0], dark.astype(np.int8), [0]))))
	runs = []
	for a, b in zip(edges[::2], edges[1::2]):
		w = b - a
		if min_w <= w <= max_w and a > 0 and b < len(profile):
			runs.append(((a + b - 1) / 2, float(w), float(contrast[(a + b) // 2])))
	return runs


def _row_score(runs: list[tuple[float, float, float]]) -> tuple[int, float]:
	"""How much a row looks like it crosses black keys: the number of dark runs of a common
	width, evenly enough spaced. Returns (count, typical width)."""
	if len(runs) < 4:
		return 0, 0.0
	widths = np.array([r[1] for r in runs])
	med = float(np.median(widths))
	ok = [r[0] for r in runs if 0.6 * med <= r[1] <= 1.5 * med]
	if len(ok) < 4:
		return 0, med
	gaps = np.diff(ok)
	g = float(np.percentile(gaps, 25))
	# black keys are about half as wide as the space between them; the lines between white
	# keys, which are as regular, are much thinner
	if med < 0.25 * g:
		return 0, med
	# black keys are 1-2 white widths apart: no gap much bigger than twice the usual one
	count = 1 + int(np.sum((gaps > 0.6 * g) & (gaps < 2.6 * g)))
	return count, med


def _candidate_bands(gray: np.ndarray, rows: tuple[int, int] | None) -> list[tuple[int, int, float]]:
	"""Bands of rows that cross many black-key-like dark runs, best first: (top, bottom, run width)."""
	h, w = gray.shape
	y_lo, y_hi = rows if rows else (0, h)
	y_lo, y_hi = max(0, y_lo), min(h, y_hi)
	counts = np.zeros(h, int)
	widths = np.zeros(h)
	blur = cv2.blur(gray, (3, 1)).astype(np.float32)
	for y in range(y_lo, y_hi):
		counts[y], widths[y] = _row_score(_dark_runs(blur[y], 3, w * 0.07))
	good = counts >= 5
	bands, y = [], 0
	while y < h:
		if good[y]:
			y1 = y
			while y1 + 1 < h and (good[y1 + 1] or (y1 + 2 < h and good[y1 + 2])):
				y1 += 1
			if y1 + 1 - y >= 4:
				# trim the ends where fewer keys are seen (rounded tips, shadows)
				peak = np.percentile(counts[y : y1 + 1], 80)
				sel = np.flatnonzero(counts[y : y1 + 1] >= 0.7 * peak)
				t, b = y + int(sel[0]), y + int(sel[-1]) + 1
				ws = widths[t:b][widths[t:b] > 0]
				bands.append((t, b, float(np.median(ws)) if len(ws) else 0.0, float(counts[t:b].sum())))
			y = y1 + 1
		else:
			y += 1
	bands.sort(key=lambda b: -b[3])
	return [(t, b, wd) for t, b, wd, _ in bands[:6]]


# ------------------------------------------------------------ template fit


def _template(lo: float, hi: float, w: float, x0: float) -> tuple[np.ndarray, np.ndarray]:
	"""Black key centres (and their semitone numbers relative to the C at x0) between lo and hi."""
	first = int(np.floor((lo - x0) / (7 * w))) - 1
	last = int(np.ceil((hi - x0) / (7 * w))) + 1
	xs, semis = [], []
	for octv in range(first, last + 1):
		for s, p in BLACK_POS.items():
			x = x0 + w * (7 * octv + p)
			if lo <= x <= hi:
				xs.append(x)
				semis.append(12 * octv + s)
	return np.array(xs), np.array(semis)


def _fit_template(centers: np.ndarray, lo: float, hi: float) -> tuple[float, float, float]:
	"""Search white width w and the position x0 of some C for the template that best explains
	the black key centres. Returns (w, x0, score)."""
	gaps = np.diff(centers)
	small = float(np.percentile(gaps, 30))  # within a group: about 1.17 white widths
	pos = np.array(sorted(BLACK_POS.values()))
	span = centers.max() - centers.min()
	best = (0.0, 0.0, -1e9)
	for w in np.arange(small / 1.6, small / 0.8, max(small / 500, 0.02)):
		x0 = np.arange(0, 7 * w, max(w / 50, 0.1))
		phase = ((centers[None, :] - x0[:, None]) / w) % 7  # (x0, centre)
		d = np.abs(phase[:, :, None] - pos[None, None, :])
		d = np.minimum(d, 7 - d).min(axis=2)  # white widths to the nearest template key
		hit = np.exp(-0.5 * (d / 0.18) ** 2)
		# template keys in the span that no run explains cost a little
		expected = span / (7 * w) * 5 + 1
		score = hit.sum(axis=1) - 0.7 * np.maximum(expected - (d < 0.3).sum(axis=1), 0)
		k = int(score.argmax())
		if score[k] > best[2]:
			best = (float(w), float(x0[k]), float(score[k]))
	return best


class _Grid:
	"""x = a + b*u + c*u*u: screen column of u white key widths right of the reference C."""

	def __init__(self, coef: np.ndarray) -> None:
		coef = np.asarray(coef, float)
		if len(coef) == 2:
			coef = np.concatenate(([0.0], coef))
		self.coef = coef
		self._us = np.linspace(-80, 160, 9601)
		self._xs = np.polyval(coef, self._us)

	@property
	def width(self) -> float:
		return float(np.polyval(np.polyder(self.coef), 30.0)) if self.coef[0] else float(self.coef[1])

	def x(self, u: np.ndarray | float) -> np.ndarray | float:
		return np.polyval(self.coef, u)

	def u(self, x: np.ndarray | float) -> np.ndarray | float:
		return np.interp(x, self._xs, self._us)


def _label(centers: np.ndarray, w: float, x0: float) -> tuple[np.ndarray, np.ndarray]:
	"""Semitone (from the C at x0) of each black key centre the template explains, or -999."""
	xs, semis = _template(centers.min() - 2 * w, centers.max() + 2 * w, w, x0)
	d = np.abs(centers[:, None] - xs[None, :])
	j = d.argmin(axis=1)
	ok = d[np.arange(len(centers)), j] < 0.3 * w
	out = np.where(ok, semis[j], -999)
	# two runs on one template key: keep the nearer
	for s in np.unique(out[ok]):
		idx = np.flatnonzero(out == s)
		if len(idx) > 1:
			keep = idx[np.argmin(np.abs(centers[idx] - xs[semis == s][0]))]
			out[idx[idx != keep]] = -999
	return out, out != -999


def _black_u(semi: np.ndarray) -> np.ndarray:
	return 7 * (semi // 12) + np.array([BLACK_POS[s % 12] for s in semi])


def _white_lines(profile: np.ndarray, grid: _Grid) -> tuple[np.ndarray, np.ndarray]:
	"""The thin dark lines between white keys near where the grid puts them: (u, x)."""
	prof = profile.astype(np.float32)
	w = grid.width
	r = max(2, int(0.22 * w))
	found_u, found_x = [], []
	for u in range(int(np.ceil(grid.u(0))), int(np.floor(grid.u(len(prof) - 1))) + 1):
		x = int(round(float(grid.x(u))))
		a, b = x - r, x + r + 1
		if a < r or b + r >= len(prof):
			continue
		seg = prof[a:b]
		k = int(seg.argmin())
		around = np.concatenate((prof[a - r : a], prof[b : b + r]))
		if np.median(around) - seg[k] > 12:
			# sub-pixel: centre of the dip
			lo, hi = max(0, k - 1), min(len(seg), k + 2)
			wts = np.maximum(np.median(around) - seg[lo:hi], 0)
			found_u.append(u)
			found_x.append(a + float(np.sum(np.arange(lo, hi) * wts) / max(wts.sum(), 1e-6)))
	return np.array(found_u, float), np.array(found_x, float)


def _fit_grid(centers: np.ndarray, semis: np.ndarray, white_profile: np.ndarray | None) -> tuple[_Grid, float]:
	"""White key grid from the black keys, then from the lines between white keys if they show."""
	us = _black_u(semis)
	deg = 2 if len(us) >= 15 else 1
	grid = _Grid(np.polyfit(us, centers, deg))
	quality = 0.0
	if white_profile is not None:
		fu, fx = _white_lines(white_profile, grid)
		total = max(1, int(grid.u(len(white_profile) - 1) - grid.u(0)))
		if len(fu) >= max(6, 0.4 * total):
			for _ in range(2):
				c = np.polyfit(fu, fx, 2 if len(fu) >= 15 else 1)
				keep = np.abs(np.polyval(c, fu) - fx) < max(1.5, 0.1 * grid.width)
				fu, fx = fu[keep], fx[keep]
				if len(fu) < 6:
					break
			if len(fu) >= 6:
				grid = _Grid(np.polyfit(fu, fx, 2 if len(fu) >= 15 else 1))
				quality = min(1.0, len(fu) / total)
	return grid, quality


# ---------------------------------------------------------------- the search


def _white_band(gray: np.ndarray, top: int, black_bottom: int, left: int, right: int) -> int:
	"""Bottom of the white keys: where the band below the black keys stops being bright."""
	h = gray.shape[0]
	span = gray[:, left:right].astype(np.float32)
	ref = float(np.percentile(span[black_bottom : min(h, black_bottom + max(4, (black_bottom - top) // 3))], 60))
	y = black_bottom
	limit = min(h, black_bottom + 2 * (black_bottom - top) + 10)
	while y < limit and np.percentile(span[y], 60) > 0.55 * ref:
		y += 1
	return max(y, black_bottom + 2)


def find_keyboard(image: np.ndarray, rows: tuple[int, int] | None = None) -> Keyboard:
	"""Locate the keyboard in a clean BGR picture of it."""
	gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
	found, error = [], 'no keyboard found: no row crosses a row of black keys'
	for top, black_bottom, bw in _candidate_bands(gray, rows):
		try:
			found.append(_keyboard_at(gray, top, black_bottom, bw))
		except KeyboardNotFoundError as e:
			error = str(e)
	if not found:
		raise KeyboardNotFoundError(error)
	return max(found, key=lambda kb: kb.score)


def _keyboard_at(gray: np.ndarray, top: int, black_bottom: int, bw: float) -> Keyboard:
	h, w = gray.shape
	band_h = black_bottom - top
	# black key centres from the upper middle of the band, away from rounded ends and shadows
	y0 = top + int(band_h * 0.2)
	y1 = max(y0 + 1, top + int(band_h * 0.7))
	profile = cv2.blur(gray[y0:y1].astype(np.float32), (3, 1)).mean(axis=0)
	runs = [r for r in _dark_runs(profile, 3, w * 0.07) if 0.55 * bw <= r[1] <= 1.6 * bw]
	if len(runs) < 5:
		msg = 'no keyboard found: too few black keys'
		raise KeyboardNotFoundError(msg)
	centers = np.array([r[0] for r in runs])
	widths = np.array([r[1] for r in runs])
	contrast = float(np.median([r[2] for r in runs]))
	ww, x0, score = _fit_template(centers, 0, w - 1)
	if ww <= 0:
		msg = 'no keyboard found: the black keys do not follow the piano pattern'
		raise KeyboardNotFoundError(msg)
	semis, ok = _label(centers, ww, x0)
	if ok.sum() < 5:
		msg = 'no keyboard found: the black keys do not follow the piano pattern'
		raise KeyboardNotFoundError(msg)
	explained = float(ok.mean())
	centers, widths, semis = centers[ok], widths[ok], semis[ok]

	# white keys: below the black keys
	white_bottom = _white_band(gray, top, black_bottom, 0, w)
	wy0 = black_bottom + max(1, (white_bottom - black_bottom) // 4)
	wy1 = max(wy0 + 1, white_bottom - max(1, (white_bottom - black_bottom) // 4))
	white_profile = gray[wy0:wy1].astype(np.float32).mean(axis=0) if wy1 - wy0 >= 2 else None
	grid, line_quality = _fit_grid(centers, semis, white_profile)
	# where each kind of black key sits relative to the white keys (renderers differ)
	cls = semis % 12
	rel = grid.u(centers) - _black_u(semis)
	offset = {s: float(np.median(rel[cls == s])) if np.any(cls == s) else float(np.median(rel)) for s in BLACK_POS}

	# where the keyboard ends: whole white keys around the black keys found, while they are bright
	black_w = float(np.median(widths))
	white_row = gray[min(h - 1, (black_bottom + white_bottom) // 2)].astype(np.float32)

	def level(u: int) -> float:
		xa, xb = int(grid.x(u + 0.15)), int(grid.x(u + 0.85))
		xa, xb = max(xa, 0), min(xb, w - 1)
		if xb - xa < 0.25 * grid.width:  # mostly off the picture (a key cut by the edge still counts)
			return -1.0
		return float(np.median(white_row[xa : xb + 1]))

	# a white key is there if it is nearly as bright as its neighbour (allowing for vignettes)
	ul = int(np.floor(grid.u(centers.min())))
	while ul - 1 > grid.u(centers.min()) - 4 and level(ul - 1) > 0.6 * level(ul) > 0:
		ul -= 1
	ur = int(np.floor(grid.u(centers.max()))) + 1  # one past the last white key
	while ur < grid.u(centers.max()) + 4 and level(ur) > 0.6 * level(ur - 1) > 0:
		ur += 1

	measured = dict(zip(semis.tolist(), centers.tolist()))
	keys: list[Key] = []
	for u in range(ul, ur):
		octv, step = divmod(u, 7)
		xa, xb = float(grid.x(u)), float(grid.x(u + 1))
		keys.append(Key(12 * octv + WHITE_STEPS[step], False, int(round(max(xa, 0))), int(round(min(xb, w)))))
		nb = WHITE_STEPS[step] + 1
		if nb in BLACK_POS and u + 1 < ur:
			semi = 12 * octv + nb
			xc = measured.get(semi, float(grid.x(7 * octv + BLACK_POS[nb] + offset[nb])))
			keys.append(Key(semi, True, int(round(xc - black_w / 2)), int(round(xc + black_w / 2))))
	if len(keys) < 8:
		msg = 'no keyboard found: too few keys'
		raise KeyboardNotFoundError(msg)
	if len(keys) > MOST_KEYS:  # e.g. the row of note names printed on the white keys
		msg = 'no keyboard found: more keys than any piano has'
		raise KeyboardNotFoundError(msg)

	# octave: the C nearest the middle is C4, unless the whole of a standard keyboard shows
	whites = [k for k in keys if not k.black]
	nwhite = len(whites)
	lowest = whites[0].note % 12
	if nwhite == 52 and lowest == 9:  # 88 keys, A0..C8
		shift = 21 - whites[0].note
	elif nwhite == 45 and lowest == 4:  # 76 keys, E1..G7
		shift = 28 - whites[0].note
	elif nwhite in (36, 29, 22) and lowest == 0:  # 61, 49, 37 keys from C2 / C3
		shift = (36 if nwhite == 36 else 48) - whites[0].note
	else:
		mid = (keys[0].x0 + keys[-1].x1) / 2
		cs = [k for k in whites if k.note % 12 == 0]
		c = min(cs, key=lambda k: abs(k.center - mid)) if cs else whites[len(whites) // 2]
		shift = 60 - c.note if cs else 60 - c.note - (c.note % 12)
	keys = sorted((replace(k, note=k.note + shift) for k in keys), key=lambda k: k.note)
	_set_lanes(keys, grid.width)

	confidence = float(np.clip(explained, 0, 1)) * (0.85 + 0.15 * line_quality)
	# how sure this is the keyboard, for choosing between candidates: many black keys that fit
	# the piano pattern, in strong contrast
	score = len(centers) * explained * min(1.0, contrast / 120)
	return Keyboard(
		top=top,
		black_bottom=black_bottom,
		bottom=white_bottom,
		left=keys[0].x0,
		right=keys[-1].x1,
		white_width=grid.width,
		keys=keys,
		confidence=confidence,
		score=score,
	)


def _set_lanes(keys: list[Key], ww: float) -> None:
	"""The columns of each key that no other key's falling bar covers.

	Bars of white keys are about as wide as the key; bars of black keys about as wide as the
	black key and on top of the white keys either side. So a white key's lane is the part of it
	not under a black key, and a black key's lane its middle."""
	by_note = {k.note: k for k in keys}
	for k in keys:
		if k.black:
			half = (k.x1 - k.x0) * 0.3
			k.lane0, k.lane1 = k.center - half, k.center + half
		else:
			a, b = float(k.x0), float(k.x1)
			left, right = by_note.get(k.note - 1), by_note.get(k.note + 1)
			if left is not None and left.black:
				a = max(a, left.x1 + 0.06 * ww)
			if right is not None and right.black:
				b = min(b, right.x0 - 0.06 * ww)
			if b - a < 0.2 * ww:  # unusual layout: use the middle of the key
				c = k.center
				a, b = c - 0.15 * ww, c + 0.15 * ww
			else:
				pad = 0.12 * (b - a)
				a, b = a + pad, b - pad
			k.lane0, k.lane1 = a, b
