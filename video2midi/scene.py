"""Look over the whole video before reading it: where the keyboard is, how fast the bars fall,
and which rows above the keyboard show nothing but falling bars.

Everything here works on a few dozen frames spread through the video (and the frame right
after each, to see the bars move), so it takes the same time however long the video is. The
frames are read and measured on several threads.
"""

from __future__ import annotations

import os
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

from .keyboard import Keyboard, KeyboardNotFoundError, find_keyboard
from .median import median_picture
from .video import Video

if TYPE_CHECKING:
	from collections.abc import Callable
	from typing import Any

SAMPLES = 40
DEBUG = False
# Frames are read and measured on several threads (OpenCV and numpy let go of Python's lock
# while they work), each reading with its own copy of the video.
WORKERS = max(1, min(4, os.cpu_count() or 1))


def _parallel(fn: Callable, items: list) -> list:
	"""fn over items on WORKERS threads, results in order."""
	if WORKERS == 1 or len(items) < 2:
		return [fn(x) for x in items]
	with ThreadPoolExecutor(WORKERS) as pool:
		return list(pool.map(fn, items))


@dataclass
class Scene:
	keyboard: Keyboard
	image: np.ndarray  # clean picture of the keyboard and an empty roll (per-pixel median)
	speed: float  # pixels per second the bars fall; 0 when no falling bars were seen
	band: tuple[int, int]  # rows [y0, y1) that show the falling bars clearly
	hit: int  # row where the bars meet the keys
	signature: np.ndarray  # profile across the black keys, to tell keyboard frames from others
	fps: float


def keyboard_signature(frame: np.ndarray, kb: Keyboard) -> np.ndarray:
	"""Brightness across the keyboard through the black keys, less its mean: a frame shows the
	keyboard when this has much the same shape and strength as in the clean picture's."""
	y0, y1 = kb.black_rows
	x0, x1 = max(0, kb.left), min(frame.shape[1], kb.right)
	strip = frame[y0:y1, x0:x1]
	if strip.ndim == 3:
		strip = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY)
	p = strip.astype(np.float32).mean(axis=0)
	p = cv2.resize(p.reshape(1, -1), (512, 1), interpolation=cv2.INTER_AREA).ravel()
	return p - p.mean()


def _alike(sig: np.ndarray, ref: np.ndarray) -> bool:
	"""The same pattern of black and white keys, not a faint or flat one (a title card)."""
	a, b = float(np.linalg.norm(sig)), float(np.linalg.norm(ref))
	return a >= 0.4 * b > 0 and float(np.dot(sig, ref)) / (a * b) > 0.6


def shows_keyboard(frame: np.ndarray, kb: Keyboard, signature: np.ndarray) -> bool:
	return _alike(keyboard_signature(frame, kb), signature)


RUN = 10  # frames read at each sample time


@dataclass
class _Run:
	t: float
	edges: list[np.ndarray]  # of each frame, rows 0 to the keyboard (see _edges)


def _sample(
	video: Video,
	times: list[float],
	count: int,
	keep: Callable[[float, list[np.ndarray]], Any],
	tick: Callable[[], None] = lambda: None,
	gap: int = 0,
) -> list:
	"""keep(t, frames) of `count` frames (or, with `gap`, of two frames that far apart) from each
	time (left out where the video ends first, or
	keep gives None), calling tick after each. Each worker takes a share of the times with its
	own copy of the video, a stretch of it each: going to a time decodes from the key frame before it,
	which is most of the work, unless it is only a little further on. Only what keep makes of the frames is held: a full picture is several MB."""

	def read(part: int) -> list[tuple[int, Any]]:
		out = []
		with Video(video.path) as own:
			for i in range(len(times) * part // WORKERS, len(times) * (part + 1) // WORKERS):
				frames = own.apart(times[i], gap) if gap else own.run(times[i], count)
				kept = None if frames is None else keep(times[i], frames)
				tick()
				if kept is not None:
					out.append((i, kept))
		return out

	if WORKERS == 1:
		found = []
		for i, t in enumerate(times):
			frames = video.apart(t, gap) if gap else video.run(t, count)
			kept = None if frames is None else keep(t, frames)
			tick()
			if kept is not None:
				found.append((i, kept))
	else:
		found = [x for part in _parallel(read, list(range(WORKERS))) for x in part]
	return [kept for _, kept in sorted(found, key=lambda x: x[0])]


def _support(kb: Keyboard, image: np.ndarray, frames: list[np.ndarray]) -> np.ndarray:
	"""Which frames show this keyboard, as found in `image`."""
	ref = keyboard_signature(image, kb)
	return np.array([_alike(keyboard_signature(f, kb), ref) for f in frames])


def _locate(frames: list[np.ndarray], rows: tuple[int, int] | None) -> tuple[Keyboard, np.ndarray, np.ndarray]:
	"""Find the keyboard in the frames that show it.

	The median of all frames is tried first. Videos with a long intro, an advert or a
	screen recording in the middle get a muddled median, so the keyboard is then looked for in
	single frames too, and each layout found is judged by how many frames show it."""
	median = median_picture(frames)
	candidates: list[tuple[Keyboard, np.ndarray]] = []
	try:
		kb = find_keyboard(median, rows)
		if _support(kb, median, frames).mean() >= 0.75:
			candidates.append((kb, median))
	except KeyboardNotFoundError:
		pass
	if not candidates:
		step = max(1, len(frames) // 12)
		for f in frames[::step]:
			try:
				candidates.append((find_keyboard(f, rows), f))
			except KeyboardNotFoundError:
				continue
	if not candidates:
		msg = 'no keyboard found'
		raise KeyboardNotFoundError(msg)

	best = None
	for kb, image in candidates:
		support = _support(kb, image, frames)
		value = support.mean() * min(1.0, kb.score / 10) * kb.confidence
		if best is None or value > best[0]:
			best = (value, kb, support)
	_, kb, support = best
	keep = [f for f, s in zip(frames, support) if s] or frames
	clean = median if len(keep) == len(frames) else median_picture(keep)
	try:
		kb2 = find_keyboard(clean, rows)
		if kb2.score >= 0.8 * kb.score:
			kb = kb2
	except KeyboardNotFoundError:
		pass
	signature = keyboard_signature(clean, kb)
	return kb, clean, signature


def _foreground(frame: np.ndarray, background: np.ndarray) -> np.ndarray:
	"""How different each pixel is from the empty picture (0-255, float)."""
	b, g, r = cv2.split(cv2.absdiff(frame, background))
	return cv2.max(cv2.max(b, g), r).astype(np.float32)


EDGES = (12.0, 4.0)  # gradients that count as the end of a bar, and those tried where none do: dim bars


def _edges(
	frame: np.ndarray, background: np.ndarray, y0: int, y1: int, width: float = 9, least: float = EDGES[0]
) -> np.ndarray:
	"""Where bars start and end: the vertical gradient of the foreground, blurred across by
	about a key's width so sparks, smoke and noise fade and the straight ends of bars stand out.
	Gradients under `least` are dropped. Every 4th column."""
	fg = _foreground(frame[y0:y1], background[y0:y1])
	k = int(max(3, width)) | 1
	fg = cv2.blur(fg, (k, 1))[:, ::4]
	g = np.diff(fg, axis=0)
	return np.sign(g) * np.maximum(np.abs(g) - least, 0)


def _cost(ea: np.ndarray, eb: np.ndarray, shifts: np.ndarray) -> np.ndarray:
	"""Mismatch between eb and ea moved down by each shift: eb[y] against ea[y - s], with
	fractional shifts interpolated. Only rows both frames show are compared.

	The edge maps are mostly empty, so only the places where ea has something are looked at: the
	mismatch is all of eb there is, corrected at those places."""
	h, w = ea.shape
	out = np.full(len(shifts), np.inf)
	whole = np.floor(shifts).astype(int)
	total = np.concatenate(([0.0], np.cumsum(np.abs(eb).sum(axis=1, dtype=np.float64))))  # of eb's rows before each
	# what lands on row y + k is ea[y] * (1-f) + ea[y-1] * f, that is base + f * step
	some = ea != 0
	at = np.flatnonzero(some[1:] | some[:-1]) + w  # places (in reading order) in rows 1 on
	base = ea.ravel()[at]
	step = ea.ravel()[at - w] - base
	flat = eb.ravel()
	for k in np.unique(whole):
		if k < 0 or k + 9 >= h:
			continue
		n = int(np.searchsorted(at, (h - k) * w))  # those that stay in the picture
		there = flat[at[:n] + k * w]
		rest = total[h] - total[k + 1] - float(np.abs(there).sum(dtype=np.float64))
		miss = there - base[:n]
		buf = np.empty_like(miss)
		for i in np.flatnonzero(whole == k):
			f = float(shifts[i] - k)
			if f == 0:
				np.abs(miss, out=buf)
			else:
				np.multiply(step[:n], f, out=buf)
				np.subtract(miss, buf, out=buf)
				np.abs(buf, out=buf)
			out[i] = (rest + float(buf.sum(dtype=np.float64))) / ((h - k - 1) * w)
	return out


@dataclass
class _Motion:
	a: np.ndarray  # a frame
	b: np.ndarray  # a later frame with different content
	dt: float  # seconds between them


def _distinct(run: _Run, y0: int, y1: int, fps: float) -> list[tuple[float, np.ndarray]]:
	"""The frames of a run whose content changed since the frame before: (time, edges of rows
	y0 to y1). Videos made at a lower frame rate than they are stored at repeat frames, and a
	repeat shows an earlier moment than its time says."""
	out = []
	prev = None
	for i, full in enumerate(run.edges):
		e = full[y0 : y1 - 1]
		if prev is not None:
			# new content when a fair number of rows changed, measured against each row's own
			# edges (still parts of the picture, such as sheet music, must not drown the bars)
			change = np.abs(e - prev).mean(axis=1)
			energy = (np.abs(e) + np.abs(prev)).mean(axis=1)
			moved = (change > 0.25 * energy) & (energy > 0.05)
			if moved.mean() > 0.01:
				out.append((run.t + i / fps, e))
		prev = e
	return out


def _moving_rows(ea: np.ndarray, eb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
	"""Blank out rows that did not change between the two frames: sheet music, titles and
	anything else standing still says nothing about how fast the bars move."""
	change = np.abs(eb - ea).mean(axis=1)
	energy = (np.abs(ea) + np.abs(eb)).mean(axis=1) + 1e-6
	still = (change < 0.2 * energy)[:, None]
	return np.where(still, 0, ea), np.where(still, 0, eb)


def _best_shift(ea: np.ndarray, eb: np.ndarray, centre: float, radius: float) -> float | None:
	"""Sub-pixel shift near `centre` that best maps ea onto eb, if there is a clear one."""
	shifts = np.arange(max(0.0, centre - radius), centre + radius + 0.01, 0.1)
	if (shifts < ea.shape[0] - 8).sum() < 10:
		return None
	# every tenth of them first, then all of them around the best few
	c = np.full(len(shifts), np.inf)
	c[::10] = _cost(ea, eb, shifts[::10])
	near = np.zeros(len(shifts), bool)
	for i in np.argsort(c[::10])[:3] * 10:
		near[max(0, i - 12) : i + 13] = True
	c[near] = _cost(ea, eb, shifts[near])
	j = int(np.argmin(c))
	if j == 0 or j == len(c) - 1:
		return None
	ref = _cost(ea, eb, np.array([0.0, 0.5 * centre, 1.5 * centre]))
	ref = ref[np.isfinite(ref)]
	if len(ref) and c[j] > 0.8 * float(np.median(ref)):
		return None
	return float(shifts[j])


def _speed(runs: list[_Run], y0: int, y1: int, fps: float, tick: Callable[[], None] = lambda: None) -> tuple[float, float]:
	"""Pixels per second the content between rows y0 and y1 moves down, and how clearly
	(0 = no rigid downward motion at all, 1 = perfect). The runs need their edges (_add_edges).
	Calls tick after measuring each run."""
	if y1 - y0 < 24 or not runs:
		return 0.0, 0.0
	h = y1 - y0
	pixels = np.arange(0.0, min(h // 2, 160))
	grid = np.arange(4.0, 3000.0, 1.0)  # px/s
	total = np.zeros(len(grid))
	weight = 0.0
	spans = []

	def measure(run: _Run) -> tuple | None:
		try:
			return _measure(run)
		finally:
			tick()

	def _measure(run: _Run) -> tuple | None:
		ds = _distinct(run, y0, y1, fps)
		if len(ds) < 2:
			return None
		(ta, ea), (tb, eb) = ds[0], ds[1]
		ea, eb = _moving_rows(ea, eb)
		scale = float(np.abs(ea).mean() + np.abs(eb).mean())
		if scale < 0.02:
			return None
		c = _cost(ea, eb, pixels) / scale
		ok = np.isfinite(c)
		if ok.sum() < 10:
			return None
		c[~ok] = np.nanmax(c[ok])
		return np.interp(grid * (tb - ta), pixels, c, right=float(np.nanmax(c))), (ds[0], ds[-1])

	for m in _parallel(measure, runs):
		if m is None:
			continue
		total += m[0]
		weight += 1
		spans.append(m[1])
	if weight < 3:
		return 0.0, 0.0
	total /= weight
	k = int(np.argmin(total))
	clarity = float(np.clip(1 - total[k] / max(np.median(total), 1e-6), 0, 1))
	v = float(grid[k])
	# refine over the longest span of each run, where a fraction of a pixel per frame adds up

	def refine(span: tuple) -> float | None:
		(ta, fa), (tb, fb) = span
		dt = tb - ta
		if dt <= 0:
			return None
		ea, eb = _moving_rows(fa, fb)
		s = _best_shift(ea, eb, v * dt, max(4.0, 0.3 * v * dt))
		return None if s is None else s / dt

	ests = [e for e in _parallel(refine, spans) if e is not None]
	if DEBUG:
		order = np.argsort(total)
		print(
			f'  speed rows {y0}-{y1}: runs {weight:.0f}, best {v:.0f}px/s clarity {clarity:.2f}',
			[(int(grid[i]), round(float(total[i]), 3)) for i in order[:3]],
			f'refined: {len(ests)}',
			np.round(np.percentile(ests, [10, 50, 90]), 1) if ests else '',
		)
	if len(ests) >= 3:
		v = float(np.median(ests))
	return v, clarity


LONG_FALL = 0.6  # share of the band's height bars are followed over to measure their speed
LONG_RUNS = 16  # places in the video they are followed at
LONG_SPREAD = 0.012  # how far apart (share of the speed) half of those measurements may lie


def _long_speed(
	video: Video, times: list[float], v: float, band: tuple[int, int], edges: Callable, tick: Callable[[], None]
) -> float:
	"""The speed `v`, measured again over most of the fall. A run of frames only sees the bars
	move a little way, and being 1% off there puts the looks at one moment of the music several
	pixels apart by the top of the band, which blurs away the thin lines between repeated notes."""
	y0, y1 = band
	gap = int(LONG_FALL * (y1 - y0) / v * video.fps)
	if gap < 1.5 * RUN:
		return v
	dt = gap / video.fps
	picked = times[:: max(1, len(times) // LONG_RUNS)]

	def measure(t: float, frames: list[np.ndarray]) -> float | None:
		run = edges(t, frames)
		if run is None:
			return None
		ea, eb = _moving_rows(*(e[y0 : y1 - 1] for e in run.edges))
		s = _best_shift(ea, eb, v * dt, max(4.0, 0.02 * v * dt))
		return None if s is None else s / dt

	found = _sample(video, picked, 2, measure, tick, gap=gap)
	if len(found) < 4:
		return v
	low, mid, high = np.percentile(found, [25, 50, 75])
	if DEBUG:
		print(f'  long fall: {len(found)} measured over {gap} frames, {low:.2f} {mid:.2f} {high:.2f}, was {v:.2f}')
	return float(mid) if high - low <= LONG_SPREAD * mid else v


def _band(runs: list[_Run], top: int, v: float, fps: float) -> tuple[int, int]:
	"""Rows above the keyboard whose content falls rigidly at v pixels per second.

	Glow and sparks along the top of the keys, sheet music or titles above the roll, and the
	keyboard itself do not move with the bars: those rows are left out. Judged on the ends of
	bars (see _edges), so a slowly changing background does not count against a row."""
	if v <= 0 or top < 24:
		return 0, 0
	h = top - 1  # rows of the edge maps
	moved = np.zeros(h)
	still = np.zeros(h)
	energy = np.zeros(h)
	n = 0
	for run in runs:
		ds = _distinct(run, 0, top, fps)
		if len(ds) < 2:
			continue
		(ta, ea), (tb, eb) = ds[0], ds[-1]
		s = v * (tb - ta)
		k = int(np.floor(s))
		f = s - k
		if k < 1 or k + 2 >= h // 2:
			continue
		ea, eb = np.abs(ea), np.abs(eb)
		ea, eb = cv2.blur(ea, (3, 3)), cv2.blur(eb, (3, 3))
		pred = (1 - f) * ea[1 : h - k] + f * ea[: h - k - 1]
		moved[k + 1 :] += np.abs(eb[k + 1 :] - pred).mean(axis=1)
		moved[: k + 1] += eb[: k + 1].mean(axis=1)
		still += np.abs(eb - ea).mean(axis=1)
		energy += (ea + eb).mean(axis=1) / 2
		n += 1
	if n < 3:
		return 0, 0
	moved, still, energy = moved / n, still / n, energy / n
	quiet = np.percentile(energy, 20)
	# a row belongs to the roll when moving explains it (or nothing happens there)
	good = (moved < 0.6 * still) | (energy < max(0.02, 2 * quiet))
	# a few rows that happen to disagree do not cut the band; short stretches are not a band
	good = good.astype(np.uint8).reshape(-1, 1)
	good = cv2.morphologyEx(good, cv2.MORPH_CLOSE, np.ones((9, 1), np.uint8), borderType=cv2.BORDER_REPLICATE)
	good = cv2.morphologyEx(good, cv2.MORPH_OPEN, np.ones((7, 1), np.uint8)).ravel() > 0
	if DEBUG:
		print('  band: good rows', ''.join('#' if g else '.' for g in good[::8]), 'bad', np.flatnonzero(~good)[:40])
	# the longest stretch of good rows, preferring ones near the keyboard
	best, y = (0, 0, -1.0), 0
	while y < h:
		if good[y]:
			y1 = y
			while y1 + 1 < h and good[y1 + 1]:
				y1 += 1
			value = (y1 + 1 - y) * (1 + 0.5 * (y1 + 1) / h)
			if value > best[2]:
				best = (y, y1 + 1, value)
			y = y1 + 1
		else:
			y += 1
	y0, y1 = best[0], best[1]
	pad = max(2, int(0.02 * (y1 - y0)))
	return y0 + pad, y1 - pad


class _Progress:
	"""Adds up the shares of finished work and reports the total, from any thread."""

	def __init__(self, report: Callable[[float], None] | None) -> None:
		self.report = report
		self.done = 0.0
		self.lock = threading.Lock()

	def part(self, share: float, count: int = 1) -> Callable[[], None]:
		"""A tick to call `count` times over a step taking `share` of the whole."""

		def tick() -> None:
			with self.lock:
				self.done += share / max(1, count)
				if self.report:
					self.report(min(1.0, self.done))

		return tick


def analyse(
	video: Video,
	start: float = 0.0,
	end: float | None = None,
	rows: tuple[int, int] | None = None,
	progress: Callable[[float], None] | None = None,
) -> Scene:
	"""Find the keyboard, the speed the notes fall at and the rows they fall through.
	progress, if given, is called now and then with the fraction done (0-1)."""
	end = video.duration if end is None or end > video.duration else end
	if end <= start:
		start, end = 0.0, video.duration
	# shares of the time each step takes, about the same for most videos
	steps = _Progress(progress)
	times = [float(t) for t in np.linspace(start, end, SAMPLES + 2)[1:-1]]
	# the keyboard from one frame at each time, then runs of frames there, each frame kept only
	# as its edges above the keys (going to a time twice costs less than holding every frame)
	firsts = _sample(video, times, 1, lambda t, frames: (t, frames[0]), steps.part(0.2, SAMPLES))
	if not firsts:
		msg = 'could not read any frames'
		raise KeyboardNotFoundError(msg)
	kb, clean, signature = _locate([f for _, f in firsts], rows)
	times = [t for t, _ in firsts]
	del firsts
	steps.part(0.2)()
	fps = video.fps
	top = kb.top
	width = 0.8 * kb.white_width

	v, band = 0.0, (0, 0)
	for least in EDGES:

		def edges(t: float, frames: list[np.ndarray], least: float = least) -> _Run | None:
			if not (shows_keyboard(frames[0], kb, signature) and shows_keyboard(frames[-1], kb, signature)):
				return None
			return _Run(t, [_edges(f, clean, 0, top, width, least) for f in frames])

		runs = _sample(video, times, RUN, edges, steps.part(0.25, len(times)))
		v, band = _fall(video, runs, times, top, edges, steps)
		if v > 0:
			break
	return Scene(kb, clean, v, band, top, signature, fps)


def _fall(
	video: Video, runs: list[_Run], times: list[float], top: int, edges: Callable, steps: _Progress
) -> tuple[float, tuple[int, int]]:
	"""How fast the bars fall (0: none seen) and the rows above the keys (from `top`) that move with them."""
	fps = video.fps
	# first guess at the speed from everything above the keys, then the rows that move with it
	v, clarity = _speed(runs, int(top * 0.05), int(top * 0.97), fps, steps.part(0.2, len(runs)))
	if v <= 0 or clarity <= 0.1:
		return 0.0, (0, 0)
	y0, y1 = _band(runs, top, v, fps)
	steps.part(0.03)()
	if y1 - y0 < 24:
		return 0.0, (y0, y1)
	v2, clarity2 = _speed(runs, y0, y1, fps, steps.part(0.08, len(runs)))
	if v2 > 0 and clarity2 > 0.1:
		v = v2
	return _long_speed(video, times, v, (y0, y1), edges, steps.part(0.04, LONG_RUNS)), (y0, y1)
