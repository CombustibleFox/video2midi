"""Rebuild the piano roll from the falling bars.

The bars fall at a steady speed v, so a pixel d rows above the keys in the frame shown at
time t shows what reaches the keys at time t + d / v. Every row of the clear band above the
keyboard, in every frame, is therefore a look at some moment of the roll, and each moment is
seen in many frames as its bars fall through the band. The median of all those looks is kept:
sparks, smoke, glow, hands, labels and the background do not fall with the bars, so they are
outvoted, and what remains is a clean roll with one row per pixel the bars fall.

The roll is sampled in narrow cells across the keyboard (CELLS per white key), fine enough to
see where each bar begins and ends; notes.py works out from them which keys' bars are there.

The keys themselves are sampled too, in every frame (Lights): most videos light a key while its
note plays and let it go dark, if only for a frame, before it is struck again.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np

from .median import median_looks
from .scene import shows_keyboard
from .video import ahead

if TYPE_CHECKING:
	from collections.abc import Callable

	from .keyboard import Keyboard
	from .scene import Scene

CELLS = 8  # cells across each white key
SLOTS = 32  # looks kept per moment of the roll
FLUSH_ROWS = 64  # roll rows finished at once
SHIFT, MASK = np.uint64(21), np.uint64((1 << 21) - 1)  # for the colours added up together in _look


@dataclass
class Lights:
	"""How each key looks in each frame."""

	times: np.ndarray  # (frames,) video time of each frame
	colors: np.ndarray  # (frames, keys, 3) BGR uint8: mean look of the middle of each key


@dataclass
class Roll:
	step: float  # seconds per row of the roll
	t0: float  # time of row 0
	colors: np.ndarray  # (rows, cells, 3) BGR uint8: median look
	counts: np.ndarray  # (rows,) how many looks each row had
	edges: np.ndarray  # (cells + 1,) x of the cell boundaries
	lights: Lights | None = None  # the keys, frame by frame

	@property
	def times(self) -> np.ndarray:
		return self.t0 + self.step * np.arange(len(self.colors))

	def __len__(self) -> int:
		return len(self.colors)


class LightSampler:
	"""Samples the middle half of every key (a white key below the black keys) in each frame."""

	def __init__(self, kb: Keyboard) -> None:
		self.bands = []  # (rows, x0, x1 per key, which keys)
		for black, (y0, y1) in ((False, kb.white_rows), (True, kb.black_rows)):
			which = np.array([i for i, k in enumerate(kb.keys) if k.black == black], int)
			if not len(which):
				continue
			x0 = np.array([kb.keys[i].x0 + 0.25 * (kb.keys[i].x1 - kb.keys[i].x0) for i in which])
			x1 = np.array([kb.keys[i].x1 - 0.25 * (kb.keys[i].x1 - kb.keys[i].x0) for i in which])
			c0 = np.clip(np.floor(x0).astype(int), 0, None)
			c1 = np.maximum(c0 + 1, np.ceil(x1).astype(int))
			self.bands.append((slice(y0, y1), c0, c1, which))
		self.nkeys = len(kb.keys)
		self.times: list[float] = []
		self.colors: list[np.ndarray] = []

	def add(self, t: float, frame: np.ndarray) -> None:
		out = np.zeros((self.nkeys, 3), np.uint8)
		for rows, c0, c1, which in self.bands:
			line = cv2.reduce(frame[rows], 0, cv2.REDUCE_AVG, dtype=cv2.CV_32F)[0]  # (width, 3)
			if line.shape[0] < c1.max():
				return
			cs = np.zeros((line.shape[0] + 1, 3), np.float32)
			np.cumsum(line, axis=0, out=cs[1:])
			out[which] = np.round((cs[c1] - cs[c0]) / (c1 - c0)[:, None]).astype(np.uint8)
		self.times.append(t)
		self.colors.append(out)

	def finish(self) -> Lights | None:
		if not self.times:
			return None
		return Lights(np.array(self.times), np.stack(self.colors))


class RollBuilder:
	"""Fed every frame in order (`add`), then `finish` returns the Roll."""

	def __init__(self, kb: Keyboard, scene: Scene) -> None:
		self.kb = kb
		self.lights = LightSampler(kb)
		self.v = scene.speed
		y0, y1 = scene.band
		self.hit = scene.hit
		v_frame = self.v / scene.fps
		# one roll row per pixel of fall (coarser for very fast videos: ~4 ms is plenty)
		self.px = max(1.0, self.v / 250.0)
		self.step = self.px / self.v
		# enough band rows for about SLOTS looks per roll row, spread over the band
		want = int(np.clip(1.5 * SLOTS * v_frame / self.px, 24, y1 - y0))
		self.rows = np.unique(np.round(np.linspace(y0, y1 - 1, want)).astype(int))
		looks = len(self.rows) * self.px / max(v_frame, 1e-6)
		self.keep_every = max(1, int(np.ceil(looks / SLOTS)))
		# cells: CELLS per white key, between the white key boundaries
		xs = []
		for k in kb.keys:
			if not k.black:
				xs.extend(np.linspace(k.x0, k.x1, CELLS + 1)[:-1])
		xs.append(float([k for k in kb.keys if not k.black][-1].x1))
		self.edges = np.array(xs)
		self.col0 = np.clip(np.floor(self.edges[:-1]).astype(int), 0, None)
		self.col1 = np.maximum(self.col0 + 1, np.round(self.edges[1:]).astype(int))
		self.ncells = len(self.col0)
		self.widths = (self.col1 - self.col0).astype(np.uint32)
		span = (y1 - y0) / self.px
		self.size = int(span + 4 * v_frame / self.px + 16)
		self.buf = np.zeros((self.size, SLOTS, self.ncells, 3), np.uint8)
		self.seen = np.zeros(self.size, np.int64)  # looks offered to each live row
		self.filled = np.zeros(self.size, np.int64)  # looks kept
		self.first: int | None = None  # roll row index of the oldest live row
		self.done_upto: int | None = None
		self.out_colors: list[np.ndarray] = []
		self.out_counts: list[np.ndarray] = []
		self.out_first: int | None = None

	def _index(self, t: float) -> np.ndarray:
		"""Roll row each band row of a frame shown at time t belongs to."""
		p = t * self.v + (self.hit - self.rows)
		return np.round(p / self.px).astype(np.int64)

	def add(self, t: float, frame: np.ndarray) -> None:
		self.lights.add(t, frame)
		if frame.shape[1] < self.col1.max():
			return
		idx = self._index(t)
		if self.first is None:
			self.first = int(idx.min())
			self.done_upto = self.first
			self.out_first = self.first
		# finish rows that have fallen past the bottom of the band
		self._flush(int(idx.min()) - 1)
		order = np.argsort(idx, kind='stable')
		order = order[idx[order] >= self.done_upto]
		if not len(order):
			return
		idx = idx[order]
		slot = idx % self.size
		# several band rows can land on one roll row when px > 1
		_, start, counts = np.unique(idx, return_index=True, return_counts=True)
		rank = np.arange(len(idx)) - np.repeat(start, counts)
		n = self.seen[slot] + rank
		take = (n % self.keep_every) == 0
		pos = (
			self.filled[slot] + np.cumsum(take) - 1 - np.repeat(np.concatenate(([0], np.cumsum(take)[start[1:] - 1])), counts)
		)
		take &= pos < SLOTS
		self.buf[slot[take], pos[take]] = self._look(frame, self.rows[order[take]])
		np.add.at(self.seen, slot, 1)
		np.add.at(self.filled, slot, take.astype(np.int64))

	def _look(self, frame: np.ndarray, rows: np.ndarray) -> np.ndarray:
		"""The mean colour of each cell in these rows of a frame: (rows, cells, 3)."""
		band = frame[rows]
		# the three colours side by side in one 64-bit number, added up along each row all at once:
		# 21 bits each hold the sum of a row 8,000 pixels wide
		sums = np.zeros((len(rows), band.shape[1] + 1), np.uint64)
		packed = band[..., 2].astype(np.uint64)
		for channel in (1, 0):
			packed <<= SHIFT
			packed |= band[..., channel]
		np.cumsum(packed, axis=1, out=sums[:, 1:])
		cells = sums[:, self.col1] - sums[:, self.col0]
		out = np.empty((*cells.shape, 3), np.uint8)
		for channel in range(3):
			out[..., channel] = (cells & MASK).astype(np.uint32) // self.widths
			cells >>= SHIFT
		return out

	def _flush(self, upto: int) -> None:
		"""Finish every roll row before `upto` (exclusive), a few at a time: the looks of many
		rows at once take much memory."""
		if self.done_upto is None or upto <= self.done_upto:
			return
		gap = upto - self.done_upto - self.size
		if gap > 0:  # a long gap (frames skipped): rows nobody saw
			self.out_colors.append(np.zeros((gap, self.ncells, 3), np.uint8))
			self.out_counts.append(np.zeros(gap, np.int64))
			self.done_upto += gap
		while upto > self.done_upto:
			self._flush_some(min(upto, self.done_upto + FLUSH_ROWS))

	def _flush_some(self, upto: int) -> None:
		rows = np.arange(self.done_upto, upto)
		slots = rows % self.size
		filled = np.minimum(self.filled[slots], SLOTS)
		self.out_colors.append(median_looks(self.buf[slots], filled))
		self.out_counts.append(filled.copy())
		self.seen[slots] = 0
		self.filled[slots] = 0
		self.done_upto = upto

	def skip(self) -> None:
		"""The frame just read does not show the scene (a cut, a title): nothing to add."""

	def finish(self) -> Roll:
		if self.done_upto is not None:
			live = np.flatnonzero(self.filled > 0)
			if len(live):
				last = self.done_upto + self.size
				self._flush(last)
		if not self.out_colors:
			return Roll(self.step, 0.0, np.zeros((0, self.ncells, 3), np.uint8), np.zeros(0, np.int64), self.edges)
		colors = np.concatenate(self.out_colors)
		counts = np.concatenate(self.out_counts)
		# a row's time is when its near edge reaches the keys: half a pixel before the middle of the
		# pixels it was read from, and half a row before the row's own middle
		t0 = ((self.out_first or 0) * self.px - 0.5 - 0.5 * self.px) / self.v
		# drop the rows never seen at the ends
		seen = np.flatnonzero(counts > 0)
		if len(seen):
			a, b = seen[0], seen[-1] + 1
			colors, counts = colors[a:b], counts[a:b]
			t0 += a * self.step
		return Roll(self.step, t0, colors, counts, self.edges, self.lights.finish())


def build_roll(
	video,
	scene: Scene,
	kb: Keyboard,
	start: float = 0.0,
	end: float | None = None,
	progress: Callable[[float], None] | None = None,
	on_frame: Callable[[float, np.ndarray], None] | None = None,
) -> Roll:
	builder = RollBuilder(kb, scene)
	total = max((end if end is not None else video.duration) - start, 1e-6)
	showing = True
	for i, (t, frame) in enumerate(ahead(video.frames(start, end))):
		if i % 4 == 0:  # a cheap check, so not every frame
			showing = shows_keyboard(frame, kb, scene.signature)
		if not showing:
			continue
		builder.add(t, frame)
		if on_frame is not None:
			on_frame(t, frame)
		if progress and i % 30 == 0:
			progress(min((t - start) / total, 1.0))
	if progress:
		progress(1.0)
	return builder.finish()
