"""Read the notes off the rebuilt piano roll (see roll.py).

Every cell of the roll is compared with the roll's background there (a running median, so
slowly changing backgrounds are fine), which says how likely a bar covers it. Each key draws
its bar as a rectangle: a white key's about as wide as the key, a black key's narrower and on
top, reaching over the edges of the white keys either side. For every row of the roll the set
of keys whose rectangles best explain the cells is found exactly (each cell lies under at most
a white key and a black key next to it, so a Viterbi pass along the keyboard does it), and the
widths of the rectangles are learnt from the video. A run of rows where a key is on is a note;
two bars of one key in a row are told apart by the gap between them.
"""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

from .roll import CELLS

if TYPE_CHECKING:
	from .keyboard import Keyboard
	from .roll import Roll


@dataclass
class Note:
	pitch: int
	start: float
	end: float
	color: tuple[int, int, int] = (200, 200, 200)  # BGR as seen in the video
	track: int = 0
	doubt: str = ''  # why the note may be wrong, if it may (DOUBTS: comma-separated)

	@property
	def duration(self) -> float:
		return self.end - self.start


@dataclass
class Settings:
	sensitivity: float = 1.0  # >1 detects fainter bars, <1 is stricter
	min_duration: float = 0.03  # seconds; shorter blips are dropped
	hue_tolerance: float = 30.0  # degrees; bar colours closer than this are one track
	split_at: int | None = None  # put notes below this pitch on their own track
	single_track: bool = False
	follow_bars: bool = True  # kept for compatibility: notes always come from the bars now


def to_lab(bgr: np.ndarray) -> np.ndarray:
	shape = bgr.shape
	flat = bgr.reshape(-1, 1, 3).astype(np.float32)
	np.divide(flat, 255, out=flat)
	return cv2.cvtColor(flat, cv2.COLOR_BGR2LAB, dst=flat).reshape(shape)


BLOCK = 4096  # rows of the roll worked on at once, where a whole roll's worth would take much memory


def _from_background(lab: np.ndarray, rows_per_window: int) -> np.ndarray:
	"""How far each cell of the roll is from the colour behind the bars there, (rows, cells).

	At any moment most keys are not playing, so the median across all cells of a row is the
	background there, however it changes over time. On top of that each cell gets its own
	steady offset (lines drawn behind the bars, vignettes, a picture that differs across the
	roll), learnt over windows of the roll from the rows where that cell looks like background:
	a key held most of the time would otherwise make its own bar look like background. Worked
	out a block of rows at a time: the whole roll in colour takes several times its own memory."""
	n = len(lab)
	row = np.concatenate([np.median(lab[i : i + BLOCK], axis=1, keepdims=True) for i in range(0, n, BLOCK)])
	starts = np.arange(0, n, max(1, rows_per_window // 2))
	centres, offs = [], []
	for s in starts:
		a, b = max(0, s - rows_per_window // 2), min(n, s + rows_per_window // 2)
		d = lab[a:b:2] - row[a:b:2]
		m = np.linalg.norm(d, axis=2) < 12  # looks like the row's background
		cnt = m.sum(axis=0)
		masked = np.where(m[..., None], d, np.nan)
		with warnings.catch_warnings():
			warnings.simplefilter('ignore', RuntimeWarning)
			off = np.nanmedian(masked, axis=0)
		off[cnt < 5] = 0
		offs.append(np.nan_to_num(off))
		centres.append((a + b) / 2)
	out = np.empty(lab.shape[:2], np.float32 if len(offs) == 1 else np.float64)
	if len(offs) == 1:
		for i in range(0, n, BLOCK):
			out[i : i + BLOCK] = np.linalg.norm(lab[i : i + BLOCK] - (row[i : i + BLOCK] + offs[0][None]), axis=2)
		return out
	centres = np.array(centres)
	offs = np.stack(offs)
	for i in range(0, n, BLOCK):
		r = np.arange(i, min(n, i + BLOCK))
		idx = np.clip(np.searchsorted(centres, r) - 1, 0, len(centres) - 2)
		w = np.clip((r - centres[idx]) / np.maximum(centres[idx + 1] - centres[idx], 1e-6), 0, 1)[:, None, None]
		bg = row[r] + offs[idx] * (1 - w) + offs[idx + 1] * w
		out[r] = np.linalg.norm(lab[r] - bg, axis=2)
	return out


def _threshold(d: np.ndarray, sensitivity: float) -> float:
	"""Distance from the background that means a bar: the valley between the pile of
	background samples near zero and the bars further out (Otsu on what is not plainly
	background), not below a floor that compression noise never reaches."""
	vals = d[np.isfinite(d)].ravel()
	if len(vals) > 400000:
		vals = vals[:: len(vals) // 400000 + 1]
	floor = 8.0
	hist, edges = np.histogram(np.clip(vals, 0, 120), bins=240, range=(0, 120))
	centres = (edges[:-1] + edges[1:]) / 2
	# Otsu
	w0 = np.cumsum(hist)
	w1 = w0[-1] - w0
	m0 = np.cumsum(hist * centres) / np.maximum(w0, 1)
	m1 = (np.sum(hist * centres) - np.cumsum(hist * centres)) / np.maximum(w1, 1)
	between = w0 * w1 * (m0 - m1) ** 2
	t = float(centres[int(np.argmax(between))])
	dim = _dimmest_bars(d, t)
	if dim is not None:
		t = min(t, 0.6 * dim)
	t = float(np.clip(t, floor, 45.0))
	return t / max(sensitivity, 0.2)


SIDE_CELLS = 6  # cells from the middle of a bar to well outside it
STILL_ROWS = 5  # rows either way over which a bar, unlike its outline, looks the same


def _dimmest_bars(d: np.ndarray, t: float) -> float | None:
	"""Distance from the background of the dimmest kind of bar, if that is under or near the
	threshold `t`: with one bright and one dark hand, or black keys' bars in a darker shade, the
	widest valley can lie between two kinds of bar instead of between background and bars. A kind
	of bar is a pile of samples, where the light around bars only thins out with distance. Cells
	at the edge of a bar, partly covered by it, make piles too, and so do the outlines of bars: only
	the cells about as far from the background as any two cells either way, and that stay so for a
	few rows, count. A picture behind the bars fades in and out across the keys, where a bar ends
	within a key's width (SIDE_CELLS)."""
	still = np.ones((2 * STILL_ROWS + 1, 1), np.uint8)
	some = []
	for a in np.linspace(0, max(0, len(d) - 400), 20).astype(int) if len(d) > 8000 else range(0, len(d), 400):
		part = np.ascontiguousarray(d[a : a + 400], np.float32)
		core = part >= 0.9 * cv2.dilate(part, np.ones((1, 5), np.uint8))
		core &= cv2.dilate(part, still) - cv2.erode(part, still) <= 0.15 * part
		core &= cv2.erode(part, np.ones((1, 2 * SIDE_CELLS + 1), np.uint8)) <= 0.35 * part
		some.append(part[core & (part > 4)])
	some = np.concatenate(some)
	hist, edges = np.histogram(np.clip(some, 0, 120), bins=240, range=(0, 120))
	centres = (edges[:-1] + edges[1:]) / 2
	sm = np.convolve(hist.astype(float), np.ones(5) / 5, 'same')
	out = centres > 12
	total = sm[out].sum()
	step = centres[1] - centres[0]
	near = int(round(4 / step))
	for i in np.flatnonzero(out & (centres < 1.6 * t)):
		a, b = max(0, i - near), min(len(sm), i + near + 1)
		if sm[i] < sm[a:b].max():
			continue
		before = sm[int(np.searchsorted(centres, 8.0)) : i + 1].min()
		if sm[i] >= 3 * max(before, 1.0) and sm[a:b].sum() >= 0.02 * total:
			return float(centres[i])
	return None


def _fill_outlines(p: np.ndarray, cells_per_key: float, info: dict) -> np.ndarray:
	"""Some videos draw bars as outlines only. Their insides are holes in the map of what is
	bar: enclosed, and no wider than a key. When such holes make up a good part of the bars,
	the video is drawn that way and the holes are filled; otherwise nothing changes (a gap
	enclosed by other bars must stay a gap)."""
	# (a thin line at a corner may cover only part of a cell, and must not leave the outline open)
	mask = (p > 0.25).astype(np.uint8)
	on = int((p > 0.5).sum())
	if on == 0:
		return p
	_, labels, st, _ = cv2.connectedComponentsWithStats(1 - mask, connectivity=4)
	h, w = mask.shape
	hole = (st[:, 0] > 0) & (st[:, 1] > 0) & (st[:, 0] + st[:, 2] < w) & (st[:, 1] + st[:, 3] < h)
	hole &= st[:, 2] <= 1.3 * cells_per_key
	hole[0] = False
	area = int(st[hole, 4].sum())
	if area < 0.05 * on:
		return p
	info['outlined'] = 'yes'
	out = p.copy()
	out[hole[labels]] = 1.0
	return out


def _halo(lab: np.ndarray, d: np.ndarray, reach: int, ratio: float = 0.8, apart: float = 25.0, min_run: int = 3) -> np.ndarray:
	"""Cells lit by the glow around a bar rather than by a bar: weaker than the strongest cell
	within `reach` cells on the same row, and of another colour (glows are darker and more
	saturated than the bar that casts them, and fill the gaps between the bars of a chord).
	A black key's bar beside a white key's bar of the same hand is only a shade darker, so it
	is not taken for one."""
	n, nc = d.shape
	if n > 4096:  # in blocks of rows: the colours of the brightest cells take as much memory as the roll
		return np.concatenate(
			[_halo(lab[i : i + 4096], d[i : i + 4096], reach, ratio, apart, min_run) for i in range(0, n, 4096)]
		)
	best = d.copy()
	lit_by = np.tile(np.arange(nc, dtype=np.int32), (n, 1))  # the cell each one's strongest is
	for s in range(1, reach + 1):
		for sh in (s, -s):
			src = slice(max(0, -sh), nc - max(0, sh))
			dst = slice(max(0, sh), nc - max(0, -sh))
			better = d[:, src] > best[:, dst]
			np.copyto(best[:, dst], d[:, src], where=better)
			np.copyto(lit_by[:, dst], np.arange(nc, dtype=np.int32)[None, src], where=better)
	halo = d < ratio * best
	r, c = np.nonzero(halo)
	halo[r, c] = np.linalg.norm(lab[r, c] - lab[r, lit_by[r, c]], axis=1) > apart
	# the outline between two bars and the strokes of a letter on a bar are a cell or two wide;
	# a glow fills the gap between bars, most of a key
	if min_run > 1:
		k = np.ones((1, min_run), np.uint8)
		halo = cv2.morphologyEx(halo.astype(np.uint8), cv2.MORPH_OPEN, k, borderType=cv2.BORDER_REPLICATE).astype(bool)
	return halo


PRICE = 0.3  # share of a bar's area that must be explained for its key to be on
PRICE_BLACK = PRICE
GLOW_SHARE = 0.5  # a note whose bar is mostly another bar's glow is dropped
BACKGROUND = 0.15  # bar probability below which a row of a key is background
NAMED_LEVEL = 0.35  # a short bar under its name is lit at least this much
GAP_LEVEL = 0.1  # a note name can dim a bar to nearly this; the gap between two bars is darker
SAME_BAR = 5.0  # colour difference (CIE Lab) below which two cells show the same bar


@dataclass
class _Geometry:
	white_trim: float  # white bars leave this share of a white key free on either side
	black_scale: float  # black bars are this share of a black key's width
	cover: np.ndarray  # (keys, cells) share of each cell under each key's bar


def _coverage(kb: Keyboard, edges: np.ndarray, white_trim: float, black_scale: float) -> np.ndarray:
	ww = kb.white_width
	cover = np.zeros((len(kb.keys), len(edges) - 1))
	widths = np.diff(edges)
	for k, key in enumerate(kb.keys):
		if key.black:
			h = black_scale * (key.x1 - key.x0) / 2
			a, b = key.center - h, key.center + h
		else:
			a, b = key.x0 + white_trim * ww, key.x1 - white_trim * ww
		cover[k] = np.clip(np.minimum(b, edges[1:]) - np.maximum(a, edges[:-1]), 0, None) / widths
	return cover


class _Explainer:
	"""Finds, for rows of cell probabilities p (rows, cells), the keys whose bars explain them
		best in the squared-error sense, plus a price for every key that is on: a share of its bar's
	area, so a key needs a good part of its bar covered before it counts (glows and shadows at
	the edge of a neighbour's bar do not)."""

	def __init__(self, cover: np.ndarray, price: float | np.ndarray, relative: bool = True) -> None:
		nk, nc = cover.shape
		self.nk = nk
		self.price = price * cover.sum(axis=1) if relative else np.full(nk, price, float)
		only = np.zeros((nc, nk))
		pa = np.zeros((nc, max(nk - 1, 1)))  # shared with the next key: fraction of key k
		pb = np.zeros((nc, max(nk - 1, 1)))  # ... fraction of key k+1
		for c in range(nc):
			ks = np.flatnonzero(cover[:, c] > 0.02)
			if len(ks) == 1:
				only[c, ks[0]] = cover[ks[0], c]
			elif len(ks) == 2 and ks[1] == ks[0] + 1:
				pa[c, ks[0]] = cover[ks[0], c]
				pb[c, ks[0]] = cover[ks[1], c]
			elif len(ks) >= 2:  # unusual overlap: give the cell to the key covering most of it
				k = ks[np.argmax(cover[ks, c])]
				only[c, k] = cover[k, c]
		pm = np.maximum(pa, pb)
		self.only, self.pa, self.pb, self.pm = only, pa, pb, pm
		self.only_sq = (only**2).sum(axis=0)
		self.pa_sq, self.pb_sq, self.pm_sq = (pa**2).sum(axis=0), (pb**2).sum(axis=0), (pm**2).sum(axis=0)

	def solve(self, p: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
		"""(states (rows, keys) bool, cost (rows,))."""
		n = len(p)
		if n > BLOCK:  # rows are explained one by one: a block at a time takes less memory
			parts = [self.solve(p[i : i + BLOCK]) for i in range(0, n, BLOCK)]
			return np.concatenate([s for s, _ in parts]), np.concatenate([c for _, c in parts])
		# a key per row here, so each step below works along memory
		u1 = self.only_sq[:, None] - 2 * (p @ self.only).T + self.price[:, None]  # key on, its own cells
		ca = self.pa_sq[:, None] - 2 * (p @ self.pa).T  # k on, k+1 off, shared cells
		cb = self.pb_sq[:, None] - 2 * (p @ self.pb).T  # k off, k+1 on
		cm = self.pm_sq[:, None] - 2 * (p @ self.pm).T  # both on
		nk = self.nk
		back = np.zeros((nk, 2, n), bool)
		v0 = np.zeros(n)
		v1 = u1[0].copy()
		for k in range(1, nk):
			# from state s of key k-1 to state t of key k
			c10 = v1 + ca[k - 1]
			c01 = v0 + cb[k - 1]
			c11 = v1 + cm[k - 1]
			np.less(c10, v0, out=back[k, 0])
			np.less(c11, c01, out=back[k, 1])
			v0, v1 = np.minimum(c10, v0), np.minimum(c11, c01) + u1[k]
		states = np.zeros((nk, n), bool)
		s = v1 < v0
		cost = np.where(s, v1, v0)
		for k in range(nk - 1, -1, -1):
			states[k] = s
			if k:
				s = np.where(s, back[k, 1], back[k, 0])
		states = np.ascontiguousarray(states.T)
		return states, cost


def _learn_geometry(kb: Keyboard, edges: np.ndarray, p: np.ndarray) -> _Geometry:
	"""Try bar widths and keep the ones that explain the busiest rows best (with the same small
	price for every key, so that narrow bars are not favoured for being cheap)."""
	busy = np.flatnonzero((p > 0.5).sum(axis=1) >= 2)
	if len(busy) > 4000:
		busy = busy[np.linspace(0, len(busy) - 1, 4000).astype(int)]
	sample = p[busy] if len(busy) else p[:1]
	best = None
	for wt in (-0.1, -0.05, 0.0, 0.04, 0.08, 0.12, 0.16, 0.2, 0.28):
		for bs in (0.5, 0.7, 0.85, 1.0, 1.15):
			cover = _coverage(kb, edges, wt, bs)
			_, cost = _Explainer(cover, 0.5, relative=False).solve(sample)
			total = float(cost.sum())
			if best is None or total < best[0]:
				best = (total, wt, bs, cover)
	_, wt, bs, cover = best
	return _Geometry(wt, bs, cover)


def _segments(
	on: np.ndarray,
	level: np.ndarray,
	seam: np.ndarray,
	min_rows: int,
	letters: np.ndarray | None = None,
	cells: np.ndarray | None = None,
	near: int = 0,
	longest: int = 0,
	apart: np.ndarray | None = None,
) -> list[tuple[int, int, bool]]:
	"""Bars of one key: (first row, end row, whether it starts at a seam).

	Runs of `on` are joined when the key's own cells never look like background between them
	(`level`: their mean bar probability per row): a letter, an outline or a sparkle printed on a
	bar does not cut it in two, while the gap between two bars of a key is background. A note
	name printed across a dark bar can dim the whole of it, but its rows are uneven (`letters`,
	see _uneven: in the gap or within `near` rows or half a name's height of it, as the even
	outline along a name's edge is not), none of the key's cells (`cells`: their bar probability, (rows, cells)) is
	background all along it, and it is no taller than letters are (`longest` rows, about a key's
	width), so it does not cut the bar either; in a gap some cells stay background all along,
	however the bars beside it reach in, and a long gap is a gap whatever glows in it. Then they
	are cut at seams (`seam`): the darker outlines between two bars of a key struck again at
	once. Pieces shorter than `min_rows` are dropped.

	Bars are not cut where their colour changes: on the test videos that was nearly always a
	letter, a highlight or a texture on the bar, hardly ever the other hand's bar with no gap.
	Runs that start or end in `apart` (short bars found under their names, see _named_short)
	are never joined: the light between them and the key's other bars is a wider bar's beside."""
	on = on.astype(np.int8)
	edges = np.flatnonzero(np.diff(np.concatenate(([0], on, [0]))))
	merged: list[list[int]] = []
	for a, b in zip(edges[::2], edges[1::2]):
		gap = slice(merged[-1][1], a) if merged else None
		if (
			merged
			and not (apart is not None and (apart[a] or apart[merged[-1][1] - 1]))
			and (
				level[gap].min() >= 0.5
				or (a - merged[-1][1] <= longest and _lettered(gap, level, letters, cells, max(near, longest // 2)))
			)
		):
			merged[-1][1] = b
		else:
			merged.append([a, b])
	out = []
	for a, b in merged:
		inner = np.flatnonzero(seam[a:b]) + a
		cuts = [a]
		for r in inner:
			if r == cuts[-1]:
				cuts[-1] = r + 1  # the seam itself belongs to neither bar
			else:
				cuts += [r, r + 1]
		cuts.append(b)
		pieces = list(zip(cuts[::2], cuts[1::2]))
		for i, (x, y) in enumerate(pieces):
			if y - x >= min_rows:
				out.append((x, y, i > 0 or x > a))
	return out


def _lettered(gap: slice, level: np.ndarray, letters: np.ndarray | None, cells: np.ndarray | None, near: int) -> bool:
	"""Whether a gap between two runs of a key is a note name printed on one bar (see _segments)."""
	if letters is None or cells is None or not letters[max(0, gap.start - near) : gap.stop + near].any():
		return False
	return level[gap].min() >= GAP_LEVEL and cells[gap].max(axis=0).min() >= BACKGROUND


def _uneven(light: np.ndarray, level: np.ndarray) -> np.ndarray:
	"""Rows (of `light`: a key's own cells' lightness, (rows, cells)) much more uneven across
	the bar than the key's bars usually are (`level`: bar probability per row): letters. Only
	the inner cells count: a bar's rounded ends and the light of the bars beside it darken or
	brighten its sides, letters its middle."""
	if light.shape[1] >= 4:
		light = light[:, 1:-1]
	uneven = np.abs(light - np.median(light, axis=1, keepdims=True)).mean(axis=1)
	bar = level >= 0.9
	usual = float(np.median(uneven[bar])) if bar.any() else 0.0
	return uneven > max(3.0, 2.0 * usual)


def _seams(
	lab: np.ndarray,
	width: int,
	letters: np.ndarray | None = None,
	level: np.ndarray | None = None,
	depth: float | None = None,
	cells: np.ndarray | None = None,
	across: np.ndarray | None = None,
) -> np.ndarray:
	"""Rows (of `lab`: a key's own cells, (rows, cells, 3)) crossed by a narrow dark line, no
	more than `width` rows tall, over nearly all of the cells and in a darker shade of the bar
	around it: the outlines where one bar ends and the next of the same key begins. Letters and
	sparkles cover only part of a bar, and their outlines are grey.

	A note name printed across a narrow bar has a dark outline that crosses the whole bar too,
	but it is uneven like them (`letters`, see _uneven), and one side of it is the letters,
	where a bar is even and solid (`level`: the key's bar probability per row). Close to a name
	only lines that reach both edges of the bar count (`across`, see _nicks): a letter's strokes
	may cross its middle."""
	n = len(lab)
	if lab.shape[1] == 0 or n < 3:
		return np.zeros(n, bool)
	rows = np.arange(n)

	def sides(values: np.ndarray, sign: int) -> np.ndarray:
		"""values over the rows just beyond `width` on one side of each row"""
		return values[np.clip(rows[:, None] + sign * (width + 1 + np.arange(width + 1)), 0, n - 1)]

	# Where two bars with rounded corners meet, the key's edge cells (`cells`: bar probability,
	# (rows, cells)) show background while its middle stays lit: that is the line between them,
	# however thin, and whatever is printed beside it. A name is printed over the whole bar, so
	# its outline never shows that; a white key's name fits inside its bar, a black key's can be
	# wider.
	rounded = np.zeros(n, bool)
	if cells is not None and cells.shape[1] >= 6:
		lo, hi = np.minimum(cells[:, 0], cells[:, -1]), np.maximum(cells[:, 0], cells[:, -1])
		edge = (lo + hi) / 2
		rounded = (lo < 0.35) & (hi < 0.5) & (cells[:, 1:-1].mean(axis=1) >= 0.5)
		for sign in (-1, 1):  # in a dip: the bars on both sides of it reach the edges
			rounded &= np.median(sides(edge, sign), axis=1) >= 0.7
	light = np.ascontiguousarray(lab[..., 0], np.float32)
	kernel = np.ones((2 * width + 1, 1), np.uint8)
	closed = cv2.morphologyEx(light, cv2.MORPH_CLOSE, kernel, borderType=cv2.BORDER_REPLICATE)
	if depth is None:
		depth = _seam_depth(closed - light, level)
	seam = ((closed - light) > depth).mean(axis=1) >= 0.75
	if not seam.any():
		return rounded
	# and darker than the bar on both sides of it
	row_light = np.median(light, axis=1)
	seam &= row_light < np.minimum(np.median(sides(row_light, -1), axis=1), np.median(sides(row_light, 1), axis=1)) - depth
	ab = np.median(lab[..., 1:], axis=1)  # (rows, 2)
	around = (ab[np.clip(rows - width - 1, 0, n - 1)] + ab[np.clip(rows + width + 1, 0, n - 1)]) / 2
	chroma = np.linalg.norm(around, axis=1)
	along = (ab * around).sum(axis=1) / np.maximum(chroma, 1e-6)  # the seam's colour along the bar's hue
	same_hue = (chroma < 8) | (along >= 0.3 * chroma)
	seam &= same_hue
	if letters is None or level is None or not seam.any():
		return seam | rounded
	# Otherwise the line between two bars is even, where the outline of letters follows their
	# shapes, and the bars on both sides of it are plain and solid: at least for a few rows, as the
	# next note's name can start just above its bar's end. The outline of a name has its letters
	# right beside it.
	seam &= ~(letters | np.roll(letters, 1) | np.roll(letters, -1))
	plain = ~letters & (level >= 0.7) & ((closed - light) < 0.5 * depth).all(axis=1)
	for sign in (-1, 1):
		far = (sides(letters, sign).mean(axis=1) < 0.5) & (np.median(sides(level, sign), axis=1) >= 0.7)
		seam &= far if across is None else far | (across & _plain_beside(seam, plain, letters, width, sign))
	if across is not None:
		reach = np.ones((6 * width + 1, 1), np.uint8)
		seam &= across | (cv2.dilate(letters.astype(np.uint8)[:, None], reach)[:, 0] == 0)
	return seam | rounded


SEAM_DEPTH = (4.0, 10.0)  # how much darker (CIE Lab lightness) a line between two bars is, at least


def _seam_depth(dips: np.ndarray, level: np.ndarray | None) -> float:
	"""How deep a dark line across a key's bars must be to be the line between two of them. The
	roll is the median of many looks, so the plain part of a bar is nearly noiseless and a shallow
	line on it (dim bars, small videos) is still a line; textured bars need a deeper one.
	`dips`: how much darker each cell is than the bar just around it."""
	low, high = SEAM_DEPTH
	bar = _solid(level) if level is not None else None
	if bar is None or bar.sum() < 50:
		return high
	return float(np.clip(6 * np.percentile(np.median(dips[bar], axis=1), 80), low, high))


def _plain_beside(seam: np.ndarray, plain: np.ndarray, letters: np.ndarray, width: int, sign: int) -> np.ndarray:
	"""Seam rows followed (going `sign` rows at a time) by two plain rows of bar before any letters."""
	n = len(seam)
	out = np.zeros(n, bool)
	for r in np.flatnonzero(seam):
		run = 0
		for i in range(1, 2 * width + 2):
			at = r + sign * i
			if not 0 <= at < n or letters[at]:
				break
			run = run + 1 if plain[at] else 0
			if run == 2:
				out[r] = True
				break
	return out


NOTCH = 0.15  # share of a bar's contrast its edges lose, at least, where two rounded bars meet
NOTCH_LEAST = 4.0  # and how much darker (CIE Lab distance from the background) they are


def _solid(level: np.ndarray) -> np.ndarray:
	"""Rows where a key's bar is as sure as its bars get (`level`: bar probability per row): cells
	its bars only partly cover keep that below 1 on some keys."""
	on = level[level >= 0.5]
	return level >= 0.9 * (np.percentile(on, 90) if len(on) else 1.0)


def _nicks(d: np.ndarray, own: np.ndarray, level: np.ndarray, beside: np.ndarray, width: int) -> tuple[np.ndarray, np.ndarray]:
	"""Rows where both edges of a key's bar are nicked, and rows where a dark line reaches them.

	`d`: distance of every cell of the roll from the background; `own`: the key's cells; `beside`:
	rows where a key next to it has a bar. An edge is nicked where the key's outer cell, or the one
	just outside it (a bar can be wider than the cells that are the key's alone), briefly loses a
	good part of its contrast; a line reaches the edge where the outermost cell the bar touches does."""
	n = len(d)
	cols = np.flatnonzero(own)
	solid = _solid(level)
	if len(cols) < 4 or solid.sum() < 3:
		return np.zeros(n, bool), np.zeros(n, bool)
	kernel = np.ones((2 * width + 1, 1), np.uint8)
	usual = float(np.median(d[solid][:, cols[1:-1]]))
	nicked, reached = np.ones(n, bool), np.ones(n, bool)
	for cells in ((cols[0], cols[0] - 1), (cols[-1], cols[-1] + 1)):
		either, last = np.zeros(n, bool), np.zeros(n, bool)
		for i, c in enumerate(cells):
			if not 0 <= c < d.shape[1]:
				continue
			edge = np.ascontiguousarray(d[:, c : c + 1], np.float32)
			full = float(np.median(edge[solid]))
			if full < 0.3 * usual:  # the bar does not reach there
				continue
			edge = np.minimum(edge, full)  # the bar between two bright letters is not a nick
			closed = cv2.morphologyEx(edge, cv2.MORPH_CLOSE, kernel, borderType=cv2.BORDER_REPLICATE)
			dip = (closed - edge)[:, 0] >= max(NOTCH * full, NOTCH_LEAST)
			if i:
				dip &= ~beside
			either |= dip
			last = dip
		# the two edges may dip a row apart
		grow = np.ones((3, 1), np.uint8)
		nicked &= cv2.dilate(either.astype(np.uint8)[:, None], grow)[:, 0] > 0
		reached &= cv2.dilate(last.astype(np.uint8)[:, None], grow)[:, 0] > 0
	return nicked, reached


def _corners(rows: np.ndarray) -> bool:
	"""Whether a bar's cells over a few rows (distance from the background, (rows, cells)) look
	like rounded corners and no letters: brightest in the middle, and only ever darker from there
	to either side."""
	peak = int(np.argmax(np.median(rows, axis=0)))
	off = np.concatenate((np.diff(rows[:, : peak + 1], axis=1).ravel(), -np.diff(rows[:, peak:], axis=1).ravel()))
	return 0 < peak < rows.shape[1] - 1 and bool((off >= -3).mean() >= 0.95)


def _notches(
	nicked: np.ndarray, d: np.ndarray, own: np.ndarray, level: np.ndarray, letters: np.ndarray, width: int
) -> np.ndarray:
	"""Rows where both edges of a key's bar are nicked at once (`nicked`, see _nicks) while its
	middle stays solid: the corners of two rounded bars that meet. Glow, or cells wider than the
	corners, can keep the nicks from ever looking like background (see `rounded` in _seams). A bar
	beside this one only ever changes one edge, and a name wider than the bar leaves its middle
	uneven (`letters`)."""
	out = np.zeros(len(d), bool)
	if not nicked.any():
		return out
	cols = np.flatnonzero(own)
	middle = np.median(d[:, cols[1:-1]], axis=1)
	whole = middle > 0.6 * float(np.median(middle[_solid(level)]))
	# inside solid bar, not at the end of one
	whole &= cv2.erode(np.ascontiguousarray(level[:, None], np.float32), np.ones((2 * width + 3, 1), np.uint8))[:, 0] >= 0.6
	# one row for each notch, its deepest; corners make a few rows of a wide bar uneven, a name all
	edges = d[:, cols[0]] + d[:, cols[-1]]
	ends = np.flatnonzero(np.diff(np.concatenate(([0], nicked.astype(np.int8), [0]))))
	for a, b in zip(ends[::2], ends[1::2]):
		r = a + int(np.argmin(edges[a:b]))
		if b - a <= 2 * width + 1 and whole[r] and (letters[a:b].mean() < 0.5 or _corners(d[a:b][:, cols])):
			out[r] = True
	return out


def _bright_seams(light: np.ndarray, width: int) -> np.ndarray:
	"""In videos that draw bars as outlines only, the line between two bars of a key is a bright one
	across their dark insides (`light`: lightness of the key's cells)."""
	n = len(light)
	if light.shape[1] < 4:
		return np.zeros(n, bool)
	inner = np.ascontiguousarray(light[:, 1:-1], np.float32)
	kernel = np.ones((2 * width + 3, 1), np.uint8)
	opened = cv2.morphologyEx(inner, cv2.MORPH_OPEN, kernel, borderType=cv2.BORDER_REPLICATE)
	return ((inner - opened) > SEAM_DEPTH[1]).mean(axis=1) >= 0.75


def detect(roll: Roll, kb: Keyboard, settings: Settings, info: dict | None = None) -> list[Note]:
	info = info if info is not None else {}
	n = len(roll)
	if n == 0:
		return []
	lab = to_lab(roll.colors)  # (rows, cells, 3)
	window = int(max(200, 12.0 / roll.step))
	d = _from_background(lab, window)  # (rows, cells)
	d[roll.counts < 3] = 0
	base = _threshold(d, 1.0)
	thr = base / max(settings.sensitivity, 0.2)
	info['threshold'] = round(thr, 1)
	# sensitivity moves where a bar begins; how fast it becomes certain follows the bars' contrast
	scaled = d - 0.5 * thr  # (one copy: a roll's worth of distances is large)
	scaled /= base
	p = np.clip(scaled, 0, 1, out=scaled).astype(np.float32)
	del scaled
	halo = _halo(lab, d, CELLS)
	filled = _fill_outlines(p, CELLS, info)
	halo &= filled <= p  # the dark inside of an outlined bar is not a glow
	p = filled
	geo = _learn_geometry(kb, roll.edges, p)
	info['bars'] = f'white bars {1 - 2 * geo.white_trim:.0%} of a key wide, black bars {geo.black_scale:.0%} of a black key'
	# a black key's bar beside a white key's bar shows only in part: it pays for less of its area
	price = np.array([PRICE_BLACK if k.black else PRICE for k in kb.keys])
	states, _ = _Explainer(geo.cover, price).solve(p)
	# bars lose a row or two to their outlines and rounded ends: a little shorter still counts
	min_rows = max(2, int(round(0.6 * settings.min_duration / roll.step)))
	edge = max(2, int(round(0.03 / roll.step)))
	# the gap between two bars of one key can be a few frames wide, filled with glow; in outlined
	# bars the dark insides are not gaps, only the outlines between bars are
	seam_rows = max(2, int(round((0.012 if info.get('outlined') else 0.025) / roll.step)))
	# a note name printed on a bar is about as tall as a key is wide (0 if the speed is unknown)
	speed = float(info.get('speed') or 0.0)
	letter_rows = int(kb.white_width / (speed * roll.step)) if speed > 0 else 0
	notes: list[Note] = []
	times = roll.times
	owns = [_own_cells(geo.cover[k], key.black) for k, key in enumerate(kb.keys)]
	lights = _key_lights(roll, states, info)
	found: list[tuple[int, int, int, bool, np.ndarray]] = []  # key, rows, looks like a glow, colour
	keyed = []  # per key: its bar probability per row, short bars under names, bars, letters
	dark_cuts: set[tuple[int, int]] = set()  # (key, row) where a bar was cut as its key went dark
	rescued = []  # per key: rows of short bars found under their names, and by their key's light
	for k in range(len(kb.keys)):
		own = owns[k]
		level = p[:, own].mean(axis=1)
		letters = _uneven(lab[:, own, 0], level)
		if info.get('outlined'):
			letters = np.zeros(n, bool)  # the outlines would pass for letters
			seam = _bright_seams(lab[:, own, 0], seam_rows)
		else:
			beside = states[:, [j for j in (k - 2, k - 1, k + 1, k + 2) if 0 <= j < len(kb.keys)]].any(axis=1)
			nicked, across = _nicks(d, own, level, beside, seam_rows)
			seam = _seams(lab[:, own], seam_rows, letters, level, cells=p[:, own], across=across)
			# (the rows beside a dark line are a little nicked too)
			lines = cv2.dilate(seam.astype(np.uint8)[:, None], np.ones((2 * seam_rows + 1, 1), np.uint8))[:, 0] > 0
			seam |= _notches(nicked & ~lines, d, own, level, letters, seam_rows)
		named = _named_short(k, states, level, letters, geo.cover, own, min_rows, 2 * letter_rows) if letter_rows else None
		by_name = named
		lit = None
		if lights is not None:
			lit = _lit_short(k, states, level, lights, geo.cover, own, min_rows)
			named = lit if named is None else named | lit
		pieces = _segments(states[:, k], level, seam, min_rows, letters, p[:, own], seam_rows, letter_rows, named)
		if lights is not None:
			starts = {a for a, _, _ in pieces}
			pieces = [x for a, b, joined in pieces for x in _cut_where_dark(a, b, joined, k, lights, level, min_rows)]
			dark_cuts |= {(k, a) for a, _, _ in pieces if a not in starts}
		keyed.append((level, named, pieces, letters))
		rescued.append((by_name, lit))
	name_cuts: set[tuple[int, int]] = set()  # (key, row) where a bar was cut at a name
	named_video = bool(letter_rows) and _name_starts(
		keyed, states, letter_rows, min_rows, info, name_cuts, [key.black for key in kb.keys]
	)
	cuts = [{a for a, _, _ in pieces} for _, _, pieces, _ in keyed]  # bar starts before any rejoining
	if lights is not None:
		_rejoin_lit(
			[pieces for _, _, pieces, _ in keyed],
			lights,
			int(round(LIGHTS_SPAN / roll.step)),
			info,
			[letters for *_, letters in keyed],
			letter_rows,
			dark_cuts | name_cuts,
		)
	if named_video:  # a cut where the key went dark that a name confirms is no doubt
		dark_cuts = {(k, a) for k, a in dark_cuts if not keyed[k][3][a : a + letter_rows // 2].any()}
	nameless = 0
	# some videos name only the white keys' notes: which of white and black keys' bars carry names
	names_on = {
		black: named_video and _names_most(keyed, [key.black == black for key in kb.keys], letter_rows)
		for black in (False, True)
	}
	for k, key in enumerate(kb.keys):
		own = owns[k]
		level, named, pieces, letters = keyed[k]
		for a, b, joined in pieces:
			if names_on[key.black] and _nameless(a, b, letters, letter_rows):
				nameless += 1
				continue
			# a bar starts abruptly; a glow, a light or a picture in the background fades in
			if (
				not joined
				and a > 0
				and not (named is not None and named[a])
				and np.median(level[a : min(b, a + 2 * edge)]) - level[max(0, a - 2 * edge) : a].min() < 0.2
			):
				continue
			# lit only by the glow of the bars beside it, or (a black key) by a white bar's spill
			glow = bool(halo[a:b][:, own].mean() >= GLOW_SHARE) or (
				key.black and _spill(k, a, b, owns, states, geo.cover, p, halo, lab)
			)
			why = _doubts(k, a, b, level, rescued[k], cuts[k], dark_cuts, lights, roll.step)
			found.append((k, a, b, glow, np.median(lab[a:b][:, own].reshape(-1, 3), axis=0), why))
	# a glow comes and goes with the bar that casts it (a little inside its ends, where the
	# bar is rounded and glows less); a dim bar of its own does not
	tol = max(2, int(round(0.03 / roll.step)))
	inside = max(tol, int(round(0.15 / roll.step)))
	bars = [(k, a, b, col) for k, a, b, glow, col, _ in found if not glow]
	glows = 0
	for k, a, b, glow, col, why in found:
		if glow and any(
			abs(j - k) <= 2 and -tol <= a - c <= inside and -tol <= e - b <= inside and _same_hue(col, col2)
			for j, c, e, col2 in bars
		):
			glows += 1
			continue
		look = roll.colors[a:b][:, owns[k]].reshape(-1, 3)
		if info.get('outlined'):  # the colour is in the outline, not the dark inside
			far = d[a:b][:, owns[k]].ravel()
			look = look[far >= np.percentile(far, 85)]
		bgr = np.median(look, axis=0)
		notes.append(
			Note(kb.keys[k].note, float(times[a]), float(times[b - 1] + roll.step), tuple(int(x) for x in bgr), doubt=why)
		)
	info['glows'] = glows
	info['nameless'] = nameless
	# the roll goes on above the keys after the last frame that shows them; what starts there never
	# reached the keys, and is often the end screen's text over the last frames of the keyboard
	shown = getattr(roll, 'lights', None)
	if shown is not None and len(shown.times):
		last = float(shown.times[-1])
		unplayed = sum(x.start > last for x in notes)
		notes = [x for x in notes if x.start <= last]
		info['unplayed'] = unplayed
	notes.sort(key=lambda x: (x.start, x.pitch))
	notes = _drop_bursts(notes, info)
	_together(notes, 2.0 * roll.step)
	return notes


def _names_most(keyed: list, which: list[bool], rows: int) -> bool:
	"""Whether most bars of the keys `which` start with a name (`rows` tall) on them."""
	bars = named = 0
	for k, (_, _, pieces, letters) in enumerate(keyed):
		if which[k]:
			bars += len(pieces)
			named += sum(bool(letters[max(0, a - 2) : a + rows].any()) for a, _, _ in pieces)
	return bars > 0 and named >= NAMED_BARS * bars


def _nameless(a: int, b: int, letters: np.ndarray, rows: int) -> bool:
	"""Where every bar carries its name (`rows` tall), a bar on rows a-b shorter than a name
	with none on it or just past its end: something else falling past the keys, such as the
	marker that comes with a new key signature."""
	return b - a < rows and not letters[max(0, a - 2) : b + rows // 2].any()


DOUBTS = {  # why a note may be wrong, and what to look for in the video
	'label': ('Its bar is hard to see: it was found from the letter printed on it.', 'Is there really a bar here?'),
	'light': ('No bar was seen: it was found because its key lit up.', 'Does the video really play this note?'),
	'split': (
		"Split from the note before it, because the key's light blinked off between them.",
		'Should the two be one long note?',
	),
	'joined': (
		'Made from two bars: the key stayed lit across the gap between them.',
		'Does the bar have a gap? Then split it there.',
	),
	'short': ('Very short: under two frames of the video.', 'Is it a real note?'),
	'faint': ('Its bar is faint.', 'Is it a real note?'),
	'unlit': ('Its key hardly lit up while it played.', 'Does the video really play this note?'),
}
DOUBT_SHORT = 2.0  # frames of the video
DOUBT_FAINT = 0.4  # a bar's typical certainty (0-1) below which it is faint
DOUBT_UNLIT = 0.3  # share of a note's frames its key is lit, below which it is unlit
DOUBT_LIT = 0.5  # share of them, from which the key's light vouches for a short or name-only note


def _doubts(
	k: int,
	a: int,
	b: int,
	level: np.ndarray,
	rescued: tuple[np.ndarray | None, np.ndarray | None],
	starts: set[int],
	dark_cuts: set[tuple[int, int]],
	lights: _Lit | None,
	step: float,
) -> str:
	"""Why the note of key `k` on rows a-b may be wrong, as keys of DOUBTS joined by commas."""
	why = []
	by_name, by_light = rescued
	frame = lights.frame if lights is not None else 1 / (30 * step)
	usable = lights is not None and bool(lights.usable[k])
	# a key lit while the note plays vouches for it: grace notes are short, and short bars are
	# often found by their printed name only, but are right when the key lights up with them
	vouched = False
	if usable:
		near = (lights.rows >= a - 0.5 * frame) & (lights.rows < b + 0.5 * frame)
		vouched = bool(near.any()) and lights.bright[near, k].mean() >= DOUBT_LIT
	if by_name is not None and by_name[a:b].any():
		if not vouched:
			why.append('label')
	elif by_light is not None and by_light[a:b].any():
		why.append('light')
	if (k, a) in dark_cuts:
		why.append('split')
	if any(a < s < b for s in starts):
		why.append('joined')
	if b - a < DOUBT_SHORT * frame and not vouched:
		why.append('short')
	if np.median(level[a:b]) < DOUBT_FAINT:
		why.append('faint')
	if usable:
		inside = (lights.rows >= a + frame) & (lights.rows < b - frame)
		if inside.sum() >= 2 and lights.bright[inside, k].mean() < DOUBT_UNLIT:
			why.append('unlit')
	return ','.join(why)


@dataclass
class _Lit:
	rows: np.ndarray  # (frames,) roll row each frame of the keys shows
	dark: np.ndarray  # (frames, keys) the key plainly not lit
	bright: np.ndarray  # (frames, keys) the key plainly lit
	usable: np.ndarray  # (keys,) keys seen both lit and unlit
	frame: float  # rows from one frame to the next


LIGHTS_AGREE = 0.9  # the keys' lights are used where they agree this well with the bars
LIGHTS_DIP = 0.15  # and cut a bar only where it dims at least this much
LIGHTS_RELEASE = 0.9  # bars a key's light stays on across are joined where repeats show this often
LIGHTS_SPAN = 0.5  # seconds: the longest gap between two bars a key's light can join them across


def _key_lights(roll: Roll, states: np.ndarray, info: dict) -> _Lit | None:
	"""Where each key is plainly dark, frame by frame, if the keys light up with their notes.

	Most videos light a key while its note plays, and let it go dark, if only for a frame,
	before it is struck again, so a key going dark in the middle of a bar shows two notes (see
	_cut_where_dark). The lights are lined up with the bars (`states`, which keys' bars are on
	in each row) and used only where they agree with them: keys hidden by hands, or not lit at
	all, do not."""
	lights = getattr(roll, 'lights', None)
	if lights is None or len(lights.times) < 30 or not states.any():
		return None
	n = len(states)
	lab = to_lab(lights.colors).astype(np.float32)  # (frames, keys, 3)
	at = (lights.times - roll.t0) / roll.step
	seen = (at >= 0) & (at <= n - 1)
	if seen.sum() < 30:
		return None
	lab, at = lab[seen], at[seen]
	frame_rows = float(np.median(np.diff(at))) if len(at) > 1 else 1.0

	def on_at(shift: float) -> np.ndarray:
		return states[np.clip(np.round(at + shift).astype(int), 0, n - 1)]

	def looks(on: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
		"""distance of each key's look from its unlit look, how far its lit look is, usable keys"""
		off_n, on_n = (~on).sum(axis=0), on.sum(axis=0)
		idle = np.zeros((lab.shape[1], 3), np.float32)
		for j in np.flatnonzero(off_n > 0):
			idle[j] = np.median(lab[~on[:, j], j], axis=0)
		dist = np.linalg.norm(lab - idle[None], axis=2)
		lit = np.array([np.median(dist[on[:, j], j]) if on_n[j] else 0.0 for j in range(lab.shape[1])])
		return dist, lit, (on_n >= 5) & (off_n >= 5) & (lit >= 15)

	def agreement(on: np.ndarray, dist: np.ndarray, lit: np.ndarray, usable: np.ndarray, ends: bool = True) -> float:
		"""share of the frames lit or with a bar that are both; without the frames at the bars'
		ends unless `ends` (a key's light comes and goes a frame or so from them)"""
		shown = (dist > 0.5 * lit[None])[:, usable]
		on = on[:, usable]
		if not ends:
			change = np.zeros(on.shape, bool)
			change[1:] |= on[1:] != on[:-1]
			change[:-1] |= change[1:].copy()
			shown, on = shown & ~change, on & ~change
		either = (shown | on).sum()
		return float((shown & on).sum() / either) if either else 0.0

	dist, lit, usable = looks(on_at(0.0))
	if not usable.any():
		return None
	reach = int(np.ceil(0.3 / roll.step))  # look up to 0.3 s either way
	step = max(1, int(round(frame_rows / 4)))
	scores = {s: agreement(on_at(s), dist, lit, usable) for s in range(-reach, reach + 1, step)}
	shift = max(scores, key=scores.get)
	on = on_at(shift)
	dist, lit, usable = looks(on)
	agree = agreement(on, dist, lit, usable, ends=False)
	info['lights'] = round(agree, 3)
	if agree < LIGHTS_AGREE:
		return None
	return _Lit(at + shift, dist < 0.3 * lit[None], dist > 0.5 * lit[None], usable, frame_rows)


def _cut_where_dark(
	a: int, b: int, joined: bool, k: int, lights: _Lit, level: np.ndarray, shortest: int
) -> list[tuple[int, int, bool]]:
	"""Cut a bar of key k (rows a to b) where the key goes dark while lit before and after:
	two notes whose bars run into each other. The cut is the gap between the bars: the least lit
	rows between the frames that show the key lit (`level`: the key's bar probability per row),
	which must be a little dimmer than the bar. Each piece keeps at least `shortest` rows, and a
	frame and a half: the frames cannot show a shorter one. A key struck again as its bar starts
	or ends may flicker there: the bar's own ends explain that."""
	if not lights.usable[k]:
		return [(a, b, joined)]
	inside = np.flatnonzero((lights.rows >= a) & (lights.rows < b))
	if len(inside) < 3:
		return [(a, b, joined)]
	dark = lights.dark[inside, k].astype(np.int8)
	ends = np.flatnonzero(np.diff(np.concatenate(([0], dark, [0]))))
	out, start, first = [], a, joined
	bar = float(np.median(level[a:b]))
	shortest = max(shortest, int(np.ceil(1.5 * lights.frame)))
	for s, e in zip(ends[::2], ends[1::2]):
		if s == 0 or e == len(dark):  # at the bar's ends: it starts or ends there
			continue
		if lights.rows[inside[s]] - a < lights.frame or b - lights.rows[inside[e - 1]] < lights.frame:
			continue
		# the key goes dark a little before its bar ends, and may light again a frame before
		# the next one starts
		w0 = max(start + shortest, int(np.ceil(lights.rows[inside[s - 1]])))
		after = inside[e + 1] if e + 1 < len(inside) else inside[e]
		w1 = min(b - shortest, int(lights.rows[after]) + 1)
		if w1 <= w0:
			continue
		r = w0 + int(np.argmin(level[w0:w1]))
		if level[r] > bar - LIGHTS_DIP:  # no gap in the bar: a hand over the key, or a flicker
			continue
		c0, c1 = r, r + 1  # widen to the whole gap
		while c0 > w0 and level[c0 - 1] <= level[r] + 0.1:
			c0 -= 1
		while c1 < w1 and level[c1] <= level[r] + 0.1:
			c1 += 1
		if c0 - start < shortest:
			continue
		out.append((start, c0, first))
		start, first = c1, True
	out.append((start, b, first))
	return out


def _rejoin_lit(
	pieces: list[list[tuple[int, int, bool]]],
	lights: _Lit,
	span: int,
	info: dict,
	letters: list[np.ndarray] | None = None,
	name_rows: int = 0,
	keep: set[tuple[int, int]] | None = None,
) -> None:
	"""Join (in place) two bars of a key less than `span` rows apart where its light stays on
	all along: one bar cut in two by something drawn on it (or hidden under a name wider than
	it), not a note struck again. Only in videos whose keys go dark between nearly all of the
	bars that meet or nearly (LIGHTS_RELEASE): some renderers keep a key lit when it is struck
	again. Where the bars carry names (`letters`: rows of each key that look like letters; a
	name is about `name_rows` tall), not where the bar after the cut starts with one.
	`pieces`: each key's bars, as _segments returns them; bars starting at `keep` (key, row)
	were cut where the key went dark, and stay apart."""
	near = 1.5 * lights.frame
	pairs = []  # key, which bar, the bars meet, the light went out, the light stayed on
	for k, bars in enumerate(pieces):
		if not lights.usable[k]:
			continue
		for i in range(len(bars) - 1):
			end, start = bars[i][1], bars[i + 1][0]
			if start - end > max(span, near) or (keep and (k, start) in keep):
				continue
			seen = (lights.rows >= end - near) & (lights.rows < start + near)
			# around the gap (a key's light is a frame or so off its bar), but not the key's
			# release before it: where the bar before this one starts soon after another ends,
			# the key goes dark there, and a frame or two late (so it may show in the gap after
			# a short first piece)
			first = bars[i][0]
			released = first + 2.5 * lights.frame if i > 0 and first - bars[i - 1][1] <= span else -np.inf
			gap = (lights.rows >= max(end - near, released)) & (lights.rows < start + near)
			if seen.sum() < 2:
				continue
			# nothing left to see but the release: lit, if what comes before is a sliver of a bar
			lit = bool(lights.bright[gap, k].all()) if gap.any() else end - first < name_rows
			pairs.append((k, i, start - end <= near, bool(lights.dark[seen, k].any()), lit))
	meeting = [out for _, _, meet, out, _ in pairs if meet]
	if len(meeting) < 20:
		return
	released = float(np.mean(meeting))
	info['released'] = round(released, 3)
	if released < LIGHTS_RELEASE:
		return
	joins: dict[int, set[int]] = {}
	for k, i, _, _, on in pairs:
		if not on:
			continue
		if letters is not None and name_rows:
			# a name is printed where a bar starts: one just after the cut is a new bar's (a note
			# struck again as the last one ends, when a key's light may not go out); one just
			# before it is the bar's own, whose outline cut it. A sliver shorter than a name is
			# the end of a bar below its name, not a bar of its own.
			first, end, start = pieces[k][i][0], pieces[k][i][1], pieces[k][i + 1][0]
			before = float(letters[k][max(0, end - name_rows) : end].mean())
			after = float(letters[k][start : start + name_rows].mean())
			if before < after and end - first >= name_rows:
				continue
		joins.setdefault(k, set()).add(i)
	for k, which in joins.items():
		merged = [list(pieces[k][0])]
		for i in range(1, len(pieces[k])):
			if i - 1 in which:
				merged[-1][1] = pieces[k][i][1]
			else:
				merged.append(list(pieces[k][i]))
		pieces[k][:] = [(a, b, joined) for a, b, joined in merged]
	info['rejoined'] = sum(len(v) for v in joins.values())


NAMES_AT_STARTS = 0.75  # share of the names found that sit where a bar starts, from which every name marks a start
NAMED_BARS = 0.5  # and the share of the bars that must start with a name: a video that names its notes
NAME_ABOVE = 0.6  # names: a name less than this much of its height above a bar's start is that bar's


def _names(letters: np.ndarray, level: np.ndarray, rows: int) -> list[tuple[int, int]]:
	"""Rows (first, end) of the names printed on a key's bars: runs of uneven rows (`letters`,
	see _uneven) about as tall as a name (`rows`), over something lit (`level`)."""
	close = 3
	run = letters.astype(np.uint8)
	run = cv2.morphologyEx(run[:, None], cv2.MORPH_CLOSE, np.ones((2 * close + 1, 1), np.uint8))[:, 0] > 0
	edges = np.flatnonzero(np.diff(np.concatenate(([0], run.astype(np.int8), [0]))))
	runs: list[list[int]] = []
	for a, b in zip(edges[::2], edges[1::2]):
		# a letter open in the middle ("C") is uneven only at its top and bottom: runs on one
		# bar that fit in one name are one name (two names stacked are taller than one)
		if runs and b - runs[-1][0] <= rows and level[runs[-1][1] : a].min() >= NAMED_LEVEL:
			runs[-1][1] = int(b)
		else:
			runs.append([int(a), int(b)])
	return [(a, b) for a, b in runs if max(3, rows // 5) <= b - a <= 1.5 * rows and level[a:b].mean() >= NAMED_LEVEL]


def _name_starts(
	keyed: list,
	states: np.ndarray,
	rows: int,
	shortest: int,
	info: dict,
	keep: set[tuple[int, int]],
	black: list[bool],
) -> bool:
	"""In videos that print each note's name at the bottom of its bar, a name marks where a
	note starts, even where the bars of a note struck again meet with no gap to see (a name
	wider than the bar hides even their rounded corners), and even where the name's letters dim
	a dark bar so much that its bottom does not count as bar. So, once most of the names found
	sit where a bar starts (NAMES_AT_STARTS) and most bars start with one (NAMED_BARS), bars are cut at the names inside them, and a bar
	that starts on a name is moved down to the bottom of it. `keyed`: per key (level, named,
	pieces, letters), changed in place; cuts are added to `keep`, so they stay apart. A black
	key's name is wider than its bar, and a big name on a white key's bar can spill onto the black
	keys beside it: the faint sliver of it on the key beside is no note (`black`: which keys are
	black). Returns whether the video names its notes so."""
	near = 4
	found = []  # key, name rows, where it is
	for k, (level, _, pieces, letters) in enumerate(keyed):
		for a, b in _names(letters, level, rows):
			where = 'other'
			for x, y, _ in pieces:
				if a - near <= x <= b + near:
					where = 'start'
					break
				if x < a - near and y > a:
					where = 'inside'
			found.append((k, a, b, where))
	start = sum(w == 'start' for *_, w in found)
	inside = sum(w == 'inside' for *_, w in found)
	bars = sum(len(pieces) for _, _, pieces, _ in keyed)
	info['names'] = f'{start} at starts of {bars} bars, {inside} inside bars'
	if start < 30 or start < NAMES_AT_STARTS * (start + inside) or start < NAMED_BARS * bars:
		return False
	moved = cut = 0

	def split(k: int, pieces: list, i: int, at: int) -> None:
		"""Cut bar i of key k where a note starts. Where the bar ended inside that note's name
		(cut again at the name's outline, see _seams), the bar after it is the same note."""
		x, y, joined = pieces[i]
		pieces[i : i + 1] = [(x, at, joined), (at, y, True)]
		keep.add((k, at))
		if i + 2 < len(pieces) and pieces[i + 2][0] - y <= 2 * near and y - at < 0.6 * rows:
			pieces[i + 1 : i + 3] = [(at, pieces[i + 2][1], True)]

	for k, a, end, where in found:
		if where != 'inside':
			continue
		pieces = keyed[k][2]
		for i, (x, y, _) in enumerate(pieces):
			if x < a - near and y > a:
				# a name just above where a bar starts is its own: the bar's rounded bottom, or
				# the dim rows under the letters, show below it. The next note's name sits a whole
				# name above the start at least, over the bar of the note before it
				if a - x > NAME_ABOVE * rows and a - x >= shortest and y - a >= shortest and end < y:
					split(k, pieces, i, a)
					cut += 1
				break
	# where the next note's name dims a dark bar, it was joined to the bar before (a name can dim
	# a bar, see _segments): a dip after a stretch of plain bar, with letters just after it
	for k, (level, _, pieces, letters) in enumerate(keyed):
		i = 0
		while i < len(pieces):
			x, y, joined = pieces[i]
			solid = (level >= 0.75) & ~letters
			for r in range(x + shortest + 2, y - shortest):
				if level[r] >= 0.5 or level[r - 1] < 0.5:
					continue
				at = r
				while at > r - 4 and level[at - 1] < 0.75:  # the dip's slope
					at -= 1
				if solid[at - 3 : at].all() and letters[at : at + 3 * rows // 4].any() and (k, at) not in keep:
					split(k, pieces, i, at)
					cut += 1
					break
			i += 1
	# a bar whose name dims its bottom starts below the name: follow the lit rows under its
	# start down to the background, if there are letters among them
	for k, (level, _, pieces, letters) in enumerate(keyed):
		for i, (x, y, joined) in enumerate(pieces):
			floor = pieces[i - 1][1] if i else 0
			bottom = x
			while bottom > max(floor, x - rows) and level[bottom - 1] >= BACKGROUND:
				bottom -= 1
			# no taller than a name, ending on the background (not a glow under a bright bar), and lettered
			if (
				x - bottom >= 2
				and bottom > max(floor, x - rows)
				and level[bottom - 1] < BACKGROUND
				and letters[bottom : x + 1].any()
				and np.median(level[bottom:x]) >= NAMED_LEVEL
			):
				pieces[i] = (bottom, y, joined)
				states[bottom:x, k] = True
				moved += 1
	dropped = 0
	for k, (level, _, pieces, _) in enumerate(keyed):
		sides = [j for j in (k - 1, k + 1) if 0 <= j < len(keyed) and black[j] != black[k]]
		keep_ = []
		for x, y, joined in pieces:
			if (
				y - x <= rows
				and np.median(level[x:y]) < 0.5
				and any(x - rows <= a <= x + near for j in sides for a, _, _ in keyed[j][2])
			):
				dropped += 1
				continue
			keep_.append((x, y, joined))
		pieces[:] = keep_
	info['names'] += f'; {cut} bars cut at a name, {moved} starts moved to their name, {dropped} slivers of names dropped'
	return True


def _lit_short(
	k: int, states: np.ndarray, level: np.ndarray, lights: _Lit, cover: np.ndarray, own: np.ndarray, shortest: int
) -> np.ndarray:
	"""Turn key k on (in `states`) where its light shows a note its bars do not: lit for two
	frames or more with no bar of the key near, over a dim bar (a very short one, mostly hidden
	under its name or its outline) that no other key's bar explains, and that stands apart from
	the key's own bars (not the part of one under its name). Returns the rows turned on."""
	n = len(level)
	found = np.zeros(n, bool)
	if not lights.usable[k]:
		return found
	reach = int(np.ceil(lights.frame))
	on = states[:, k]
	# rows within a frame of one of the key's bars
	counts = np.concatenate(([0], np.cumsum(on)))
	at = np.clip(np.round(lights.rows).astype(int), 0, n - 1)
	near = counts[np.clip(at + reach + 1, 0, n)] - counts[np.clip(at - reach, 0, n)] > 0
	alone = (lights.bright[:, k] & ~near).astype(np.int8)
	others = [j for j in np.flatnonzero(cover[:, own].sum(axis=1) > 0) if j != k]
	clear = ~on
	if others:
		clear &= ~states[:, others].any(axis=1)
	ends = np.flatnonzero(np.diff(np.concatenate(([0], alone, [0]))))
	bright = lights.bright[:, k]
	for a, b in zip(ends[::2], ends[1::2]):
		# a light of its own, not one running on from (or into) a bar of the key
		if b - a < 2 or (a > 0 and bright[a - 1]) or (b < len(bright) and bright[b]):
			continue
		lo, hi = max(0, at[a] - reach), min(n, at[b - 1] + reach + 1)
		bar = clear[lo:hi] & (level[lo:hi] >= NAMED_LEVEL)
		if not bar.any():
			continue
		x, y = lo + int(np.argmax(bar)), hi - int(np.argmax(bar[::-1]))
		if (
			y - x >= max(shortest, reach)
			and clear[x:y].all()
			and np.median(level[x:y]) >= NAMED_LEVEL
			and not on[max(0, x - 2) : y + 2].any()
		):
			states[x:y, k] = True
			found[x:y] = True
	return found


def _named_short(
	k: int,
	states: np.ndarray,
	level: np.ndarray,
	letters: np.ndarray,
	cover: np.ndarray,
	own: np.ndarray,
	shortest: int,
	longest: int,
) -> np.ndarray:
	"""Turn key k on (in `states`) for the very short notes whose bars are mostly hidden under
	their names: too dim on the whole to count as a bar, as the name's dark outline covers much
	of it, but plainly lit, lettered, and with no other key's bar there to explain it. Returns
	the rows turned on."""
	others = [j for j in np.flatnonzero(cover[:, own].sum(axis=1) > 0) if j != k]
	on = states[:, k].astype(np.int8)
	ends = np.flatnonzero(np.diff(np.concatenate(([0], on, [0]))))
	solid = np.zeros(len(level), bool)  # its own bars (not a stray row or two)
	for a, b in zip(ends[::2], ends[1::2]):
		solid[a:b] = b - a >= shortest
	clear = ~solid
	if others:
		clear &= ~states[:, others].any(axis=1)
	# the whole lit stretch, which must stand apart from the key's own bars: under the name of a
	# bar that does count, only some rows are lit this much
	lit = clear & (level >= BACKGROUND)
	edges = np.flatnonzero(np.diff(np.concatenate(([0], lit.astype(np.int8), [0]))))
	n = len(level)
	named = np.zeros(n, bool)
	for a, b in zip(edges[::2], edges[1::2]):
		if (a > 0 and solid[a - 1]) or (b < n and solid[b]):
			continue
		run = level[a:b] >= NAMED_LEVEL
		if not run.any():
			continue
		x, y = a + int(np.argmax(run)), b - int(np.argmax(run[::-1]))
		if shortest <= y - x <= longest and letters[x:y].mean() >= 0.5:
			states[x:y, k] = True
			named[x:y] = True
	return named


def _same_hue(glow: np.ndarray, bar: np.ndarray) -> bool:
	"""Whether a glow (CIE Lab) can come from a bar: a glow has the hue of its bar, a bar of
	the other hand another one. Grey and white bars cast glows of any tint."""
	g, c = glow[1:], bar[1:]
	ng, nc = float(np.linalg.norm(g)), float(np.linalg.norm(c))
	if ng < 8 or nc < 8:
		return True
	return float(g @ c) / (ng * nc) > np.cos(np.radians(45))


def _own_cells(cover: np.ndarray, black: bool) -> np.ndarray:
	"""The cells of a key's bar (a black key's: its middle). A white key's include those a
	black key's bar may cover too: judged over the whole width, a letter or a black key's bar
	over part of it does not make it look like background."""
	own = cover >= (0.75 if black else 0.5 * cover.max())
	return own if own.any() else cover >= 0.5 * cover.max()


def _spill(
	k: int,
	a: int,
	b: int,
	owns: list[np.ndarray],
	states: np.ndarray,
	cover: np.ndarray,
	p: np.ndarray,
	halo: np.ndarray,
	lab: np.ndarray,
) -> bool:
	"""A black key's lane lies partly under its white neighbours' bars. While a neighbour is
	held, only the part of the lane outside that bar tells whether the black key's own bar is
	there: a white bar a little wider than its key, or its glow, lights the rest."""
	free = owns[k].copy()
	for j in (k - 1, k + 1):
		if 0 <= j < len(cover) and states[a:b, j].mean() > 0.5 and halo[a:b][:, owns[j]].mean() < GLOW_SHARE:
			under = owns[k] & (cover[j] >= 0.1)
			core = owns[j] & (cover[k] < 0.1)
			if under.any() and core.any():
				# where the lanes overlap, a black key's own bar shows in its own shade, drawn over
				# the white bar; the white bar's spill is the white bar's colour
				here = np.median(lab[a:b][:, under].reshape(-1, 3), axis=0)
				there = np.median(lab[a:b][:, core].reshape(-1, 3), axis=0)
				if np.linalg.norm(here - there) > SAME_BAR:
					return False
			free &= cover[j] < 0.1
	if free.all() or not free.any():
		return False
	return bool(halo[a:b][:, free].mean() >= GLOW_SHARE or p[a:b][:, free].mean() < 0.5)


def _together(notes: list[Note], within: float) -> None:
	"""Notes starting within `within` of one another (a row or two of the roll, a few ms) were
	struck together: what is left is how the bars' edges fell on the rows. They get one start,
	in place (`notes` sorted by start)."""
	i = 0
	while i < len(notes):
		j = i + 1
		while (
			j < len(notes) and notes[j].start - notes[j - 1].start <= within and notes[j].start - notes[i].start <= 2 * within
		):
			j += 1
		if j - i > 1:
			start = float(np.median([n.start for n in notes[i:j]]))
			for n in notes[i:j]:
				n.start = start
		i = j


def _drop_bursts(notes: list[Note], info: dict, window: float = 0.1, most: int = 12) -> list[Note]:
	"""Two hands never start more than about ten notes at once. Many more bars appearing
	together is a flash, a cut to another scene or a light sweeping over the picture."""
	starts = np.array([n.start for n in notes])
	if len(starts) <= most:
		return notes
	# how many notes start within `window` of each note
	lo = np.searchsorted(starts, starts - window / 2)
	hi = np.searchsorted(starts, starts + window / 2, 'right')
	bad = (hi - lo) > most
	if not bad.any():
		return notes
	# drop everything starting near a burst
	marks = starts[bad]
	near = np.zeros(len(starts), bool)
	for t in marks:
		near |= np.abs(starts - t) <= window
	info['bursts'] = int(near.sum())
	return [n for n, x in zip(notes, near) if not x]


# ------------------------------------------------------------------ hands


def _hue_sat(bgr: tuple[int, int, int]) -> tuple[float, float, float]:
	px = np.uint8([[bgr]])
	h, s, v = cv2.cvtColor(px, cv2.COLOR_BGR2HSV_FULL)[0, 0]
	return float(h) * 360 / 256, float(s) / 255, float(v) / 255


def _one_track(notes: list[Note], info: dict, why: str) -> list[Note]:
	for x in notes:
		x.track = 0
	info['tracks'] = why
	return notes


def _by_shade(notes: list[Note], info: dict) -> list[Note] | None:
	"""Two hands in shades a hue histogram does not tell apart: white and a pale tint, or a
	light and a dark blue. The bar colours fall in two tight, well separated groups (CIE Lab
	colour plane) that play in different ranges, and the darker group is not just the black
	keys (which many renderers draw a shade darker). None when there are no such groups."""
	if len(notes) < 20:
		return None
	bgr = np.array([x.color for x in notes], np.uint8).reshape(-1, 1, 3)
	ab = to_lab(bgr).reshape(-1, 3)[:, 1:].astype(np.float32)
	crit = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 0.1)
	cv2.setRNGSeed(1)
	_, lbl, cen = cv2.kmeans(ab, 2, None, crit, 5, cv2.KMEANS_PP_CENTERS)
	lbl = lbl.ravel()
	groups = [lbl == g for g in (0, 1)]
	if min(g.mean() for g in groups) < 0.1:
		return None
	apart = float(np.linalg.norm(cen[0] - cen[1]))
	spread = float(np.sqrt(np.mean([np.median(np.sum((ab[g] - cen[i]) ** 2, axis=1)) for i, g in enumerate(groups)])))
	pitches = np.array([x.pitch for x in notes])
	black = np.isin(pitches % 12, (1, 3, 6, 8, 10))
	low = [float(np.median(pitches[g])) for g in groups]
	if (
		apart < 6
		or apart < 5 * max(spread, 0.5)
		or abs(black[groups[0]].mean() - black[groups[1]].mean()) > 0.25
		or abs(low[0] - low[1]) < 5
	):
		return None
	first = int(np.argmin(low))  # the lower group is the left hand
	for x, g in zip(notes, lbl):
		x.track = 0 if g == first else 1
	info['tracks'] = 'two shades'
	return notes


def assign_tracks(notes: list[Note], settings: Settings, info: dict | None = None) -> list[Note]:
	"""Give every note a track: by the colour of its bar (one colour per hand), by a split
	point, or all on one."""
	info = info if info is not None else {}
	if not notes:
		return notes
	if settings.single_track:
		for x in notes:
			x.track = 0
		return notes
	if settings.split_at is not None:
		for x in notes:
			x.track = 0 if x.pitch < settings.split_at else 1
		return notes
	parts = _palettes(notes)
	if len(parts) == 1:
		return _by_colour(notes, settings, info)
	return _by_colour_in_parts(notes, parts, settings, info)


def _note_lab(notes: list[Note]) -> np.ndarray:
	"""Bar colours in CIE Lab, lightness halved: a black key's bar a shade darker than its
	hand's stays close to it."""
	lab = to_lab(np.array([x.color for x in notes], np.uint8).reshape(-1, 1, 3)).reshape(-1, 3)
	return lab * np.array([0.5, 1, 1], np.float32)


def _palettes(notes: list[Note], near: float = 15.0) -> list[np.ndarray]:
	"""Some videos change their colours on the way (a showreel of themes, a new section in new
	colours). The points where they do: the colours of the notes just after were not seen
	before, and those of the notes just before are not seen again. Returns the note indices of
	each stretch, in time order."""
	starts = np.array([x.start for x in notes])
	order = np.argsort(starts, kind='stable')
	if len(notes) < 40:
		return [order]
	lab = _note_lab(notes)
	ts = starts[order]

	def unseen(a: np.ndarray, b: np.ndarray) -> float:
		"""Share of the notes `a` whose colour is not among the notes `b` (a few strays of it
		do not count: a held note of the old colours lingers past the change)."""
		close = (np.linalg.norm(lab[a][:, None] - lab[b][None], axis=2) < near).sum(axis=1)
		return float((close < max(2, 0.05 * len(b))).mean())

	scores = []
	grid = np.arange(ts[0] + 6, ts[-1] - 3, 1.0)
	for t in grid:
		# the new colours were never seen before, and the old ones do not come back: not one
		# hand pausing while the other plays on
		recent = order[(ts >= t - 6) & (ts < t)]
		after = order[(ts >= t) & (ts < t + 6)]
		if len(recent) < 6 or len(after) < 6:
			scores.append(0.0)
			continue
		scores.append(min(unseen(after, order[ts < t]), unseen(recent, order[ts >= t])))
	cuts: list[float] = []
	for i, sc in enumerate(scores):
		if sc > 0.7 and sc >= max(scores[max(0, i - 4) : i + 5]) and (not cuts or grid[i] - cuts[-1] >= 5):
			cuts.append(float(grid[i]))
	edges = [-np.inf, *cuts, np.inf]
	return [order[(ts >= a) & (ts < b)] for a, b in zip(edges[:-1], edges[1:])]


def _by_colour_in_parts(notes: list[Note], parts: list[np.ndarray], settings: Settings, info: dict) -> list[Note]:
	"""Hands told apart in each stretch of one palette on its own: the lower colour is the
	left hand. A stretch in one colour takes the hand that colour had elsewhere, or, a colour
	not seen elsewhere, is split where the hands meet elsewhere."""
	hand = np.full(len(notes), -1)
	lab = _note_lab(notes)
	known: list[tuple[np.ndarray, int]] = []  # colour, hand
	single = []
	for part in parts:
		sub = [notes[i] for i in part]
		_by_colour(sub, settings, {})
		tracks = np.array([x.track for x in sub])
		k = int(tracks.max()) + 1
		if k == 1:
			single.append(part)
			continue
		h = (tracks >= k / 2).astype(int)  # more than two colours: the lower ones are the left hand
		hand[part] = h
		for g in (0, 1):
			known.append((np.median(lab[part][h == g], axis=0), g))
	pitches = np.array([x.pitch for x in notes])
	both = (hand == 0).any() and (hand == 1).any()
	split = (np.median(pitches[hand == 0]) + np.median(pitches[hand == 1])) / 2 if both else None
	for part in single:
		centre = np.median(lab[part], axis=0)
		dist = [float(np.linalg.norm(centre - c)) for c, _ in known]
		if dist and min(dist) < 15:
			hand[part] = known[int(np.argmin(dist))][1]
		elif split is not None:
			hand[part] = (pitches[part] >= split).astype(int)
		else:
			hand[part] = 0
	for x, h in zip(notes, hand):
		x.track = int(h)
	info['tracks'] = f'colours change {len(parts) - 1} times'
	return notes


HAND_SHARE = 0.04  # share of the notes a colour needs to be a hand's


def _by_colour(notes: list[Note], settings: Settings, info: dict) -> list[Note]:
	"""Tracks by the colours of the bars (one palette for the whole of `notes`), ordered from
	the lowest to the highest."""
	hsv = np.array([_hue_sat(x.color) for x in notes])
	sat = hsv[:, 1]
	colored = sat > 0.25
	if colored.mean() < 0.5:  # white or grey bars: one colour, unless two pale shades
		return _by_shade(notes, info) or _one_track(notes, info, 'one colour')
	hue = hsv[:, 0]
	# peaks of the circular hue histogram
	hist, _ = np.histogram(hue[colored], bins=72, range=(0, 360))
	hist = hist.astype(float)
	sm = np.convolve(np.concatenate((hist[-3:], hist, hist[:3])), np.ones(5), 'same')[3:-3]
	peaks = []
	tol = settings.hue_tolerance
	for i in np.argsort(-sm):
		if sm[i] < max(2, HAND_SHARE * colored.sum()):  # (five bins together: 25 degrees)
			break
		c = i * 5 + 2.5
		if all(min(abs(c - p), 360 - abs(c - p)) >= tol for p in peaks):
			peaks.append(c)
	if len(peaks) <= 1:  # one hue: maybe a light and a dark shade of it
		return _by_shade(notes, info) or _one_track(notes, info, 'one colour')
	# rainbow bars (colour follows pitch): one track
	pitches = np.array([x.pitch for x in notes])
	order = np.argsort(pitches[colored])
	hs = hue[colored][order]
	jumps = np.abs(np.diff(hs))
	jumps = np.minimum(jumps, 360 - jumps)
	if len(peaks) >= 4 and np.median(jumps) < 3:
		for x in notes:
			x.track = 0
		info['tracks'] = 'colour follows pitch'
		return notes
	peaks_arr = np.array(peaks)
	d = np.abs(hue[:, None] - peaks_arr[None, :])
	d = np.minimum(d, 360 - d)
	lab = d.argmin(axis=1)
	# uncoloured notes: nearest track by pitch
	for i in np.flatnonzero(~colored):
		near = np.argsort(np.abs(pitches - pitches[i]))
		lab[i] = next((lab[j] for j in near if colored[j]), 0)
	# order tracks from low to high
	means = [pitches[lab == t].mean() if np.any(lab == t) else 1e9 for t in range(len(peaks))]
	rank = {t: r for r, t in enumerate(np.argsort(means))}
	for x, t in zip(notes, lab):
		x.track = rank[int(t)]
	return notes
