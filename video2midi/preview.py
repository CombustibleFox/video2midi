"""A rough, running picture of a conversion while it reads the video, for the live view.

Every frame read is looked at just above the keyboard, at the bottom of the band where the
falling bars are seen clearly: a key whose lane there differs plainly from the empty picture
(the median of frames spread over the video) and from the rest of the row has a bar about to
reach it, if its lane was lit higher up too when that bar was there. Glow and sparks around
the keys being played light other lanes, but they do not fall with the bars. Runs of such frames
are counted as notes. The final notes come from the whole rebuilt roll (roll.py, notes.py) once
the video is read.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from typing import TYPE_CHECKING

import cv2
import numpy as np

from .notes import to_lab

if TYPE_CHECKING:
	from .keyboard import Keyboard
	from .scene import Scene

FRAME_WIDTH = 640  # the picture of the current frame is scaled down to this
LIT = 25.0  # colour distance from the empty picture that starts a bar
HOLD = 12.0  # and that keeps one going: a note's name drawn on its bar dims it
MIN_DURATION = 0.04
RISE = 2.5  # white keys' widths between the rows looked at and those higher up


def _hex(bgr: np.ndarray) -> str:
	b, g, r = (int(round(float(c))) for c in bgr)
	return f'#{r:02x}{g:02x}{b:02x}'


class LivePreview:
	"""Filled by `convert` as it reads; `state`, `notes` and `picture` can be called from other threads."""

	def __init__(self) -> None:
		self._lock = threading.Lock()
		self.kb: Keyboard | None = None
		self.time = 0.0  # video time of the last frame read
		self.start = 0.0
		self.end = 0.0
		self._notes: list[list] = []  # pitch, start, end, colour, open
		self._open: dict[int, list] = {}  # key index -> note being drawn
		self._frame: np.ndarray | None = None
		self._frame_index = 0
		self._picture: tuple[int, bytes, dict] | None = None  # frame index, JPEG, marks
		self._lit = np.zeros(0, bool)
		self._wall0 = 0.0
		self._wall1: float | None = None  # when reading finished
		self._rows = np.zeros(0, int)
		self._lead = 0.0
		self._x0 = np.zeros(0, int)
		self._x1 = np.zeros(0, int)
		self._black = np.zeros(0, bool)
		self._white_beside: list[list[int]] = []
		self._high = np.zeros(0, int)  # rows higher up that the same bars passed through earlier
		self._delay = 0.0  # seconds a bar takes from there to self._rows
		self._passed: deque[tuple[float, np.ndarray]] = deque()  # (time, keys lit higher up)
		self._empty = np.zeros((2, 0, 3), np.float32)  # each lane's colour with no bar in it, low and high

	def begin(self, kb: Keyboard, scene: Scene, start: float, end: float) -> None:
		self.kb = kb
		self.start, self.end, self.time = start, end, start
		y0, y1 = scene.band
		y = max(y0, y1 - 4)
		self._rows = np.arange(max(y0, y - 2), y + 1)
		# glow and sparks where bars reach the keys spill into other lanes, and rise: what is lit
		# here only counts if it was lit higher up too, when a bar falling there would have been
		high = max(y0 + 2, y - int(max(4, RISE * kb.white_width)))
		self._high = np.arange(max(y0, high - 2), high + 1)
		speed = max(scene.speed, 1e-6)
		self._delay = float(self._rows.mean() - self._high.mean()) / speed
		self._passed = deque()
		# a bar seen there reaches the keys this much later
		self._lead = (scene.hit - float(self._rows.mean())) / speed
		# a black key's middle; a white key's part between the black keys beside it
		x0, x1 = [], []
		keys = kb.keys
		for i, k in enumerate(keys):
			if k.black:
				h = 0.25 * (k.x1 - k.x0)
				a, b = k.center - h, k.center + h
			else:
				a, b = k.x0, k.x1
				if i > 0 and keys[i - 1].black:
					a = max(a, keys[i - 1].x1)
				if i + 1 < len(keys) and keys[i + 1].black:
					b = min(b, keys[i + 1].x0)
				m, h = (a + b) / 2, 0.3 * max(b - a, 1.0)
				a, b = m - h, m + h
			x0.append(a)
			x1.append(b)
		self._x0 = np.floor(np.array(x0)).astype(int)
		self._x1 = np.maximum(self._x0 + 1, np.ceil(np.array(x1)).astype(int))
		self._black = np.array([k.black for k in keys])
		self._white_beside = [
			[j for j in (i - 1, i + 1) if 0 <= j < len(keys) and not keys[j].black] if k.black else []
			for i, k in enumerate(keys)
		]
		self._empty = np.stack([self._lanes(scene.image, rows) for rows in (self._rows, self._high)])
		self._lit = np.zeros(len(kb.keys), bool)
		self._open = {}
		self._wall0 = time.monotonic()

	def add(self, t: float, frame: np.ndarray) -> None:
		"""One frame read (shown at video time t)."""
		if self.kb is None:
			return
		with self._lock:
			held = np.zeros(len(self.kb.keys), bool)
			held[list(self._open)] = True
		bgr, lit = self._bars(frame, self._rows, self._empty[0], held)
		_, high = self._bars(frame, self._high, self._empty[1], self._passed[-1][1] if self._passed else held)
		self._passed.append((t, high))
		while len(self._passed) > 1 and self._passed[1][0] <= t - self._delay:
			self._passed.popleft()
		# (frames on either side of when the bar was there)
		lit &= self._passed[0][1] | self._passed[min(1, len(self._passed) - 1)][1]
		tau = t + self._lead
		with self._lock:
			self.time = t
			self._frame = frame
			self._frame_index += 1
			self._lit = lit
			for k in np.flatnonzero(lit):
				if k in self._open:
					self._open[k][2] = tau
				else:
					self._open[k] = [self.kb.keys[k].note, tau, tau, _hex(bgr[k]), True]
			for k in [k for k in self._open if not lit[k]]:
				n = self._open.pop(k)
				if n[2] - n[1] >= MIN_DURATION:
					n[4] = False
					self._notes.append(n)

	def _bars(self, frame: np.ndarray, rows: np.ndarray, empty: np.ndarray, held: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
		"""Each key's lane colour (BGR) in these rows, and whether a bar is in it."""
		bgr = self._colours(frame, rows)
		lab = to_lab(bgr.astype(np.uint8)[None])[0]
		# unlike both the empty picture (guide lines and shading behind the bars are not bars) and
		# most of the row (nor is a background that changes during the video)
		d = np.minimum(np.linalg.norm(lab - empty, axis=1), np.linalg.norm(lab - np.median(lab, axis=0), axis=1))
		lit = (d > LIT) | (held & (d > HOLD))
		# a black key's lane lies over the white keys' bars: lit only in a colour of its own
		# (once its note has begun, the glow of its own bar lights the white lanes beside it)
		for k in np.flatnonzero(lit & self._black & ~held):
			# (the same colour, or a mix of that bar and the background: the edge of it)
			if any(lit[j] and (np.linalg.norm(lab[k] - lab[j]) < LIT or d[k] < 0.75 * d[j]) for j in self._white_beside[k]):
				lit[k] = False
		if lit.mean() > 0.5:  # a flash or a cut, not bars
			lit[:] = False
		return bgr, lit

	def _colours(self, frame: np.ndarray, rows: np.ndarray) -> np.ndarray:
		"""Mean BGR colour of each key's lane in these rows."""
		strip = frame[rows].astype(np.float32).mean(axis=0)  # (width, 3)
		cs = np.concatenate((np.zeros((1, 3), np.float32), np.cumsum(strip, axis=0)))
		x1 = np.minimum(self._x1, len(strip))
		x0 = np.minimum(self._x0, x1 - 1)
		return (cs[x1] - cs[x0]) / (x1 - x0)[:, None]

	def _lanes(self, image: np.ndarray, rows: np.ndarray) -> np.ndarray:
		return to_lab(self._colours(image, rows).astype(np.uint8)[None])[0]

	def finish(self) -> None:
		"""The whole video has been read."""
		with self._lock:
			for n in self._open.values():
				if n[2] - n[1] >= MIN_DURATION:
					n[4] = False
					self._notes.append(n)
			self._open = {}
		self.picture()
		self.release()

	def release(self) -> None:
		"""Let go of what was read (the conversion finished or stopped); the notes and picture stay."""
		with self._lock:
			if self._wall1 is None:
				self._wall1 = time.monotonic()
			self._frame = None

	def state(self) -> dict:
		with self._lock:
			wall = (self._wall1 or time.monotonic()) - self._wall0
			read = self.time - self.start
			return {
				'time': round(self.time, 3),
				'start': round(self.start, 3),
				'end': round(self.end, 3),
				'rate': round(read / wall, 2) if wall > 0.5 and read > 0 else 0.0,  # video seconds read per second
				'frame': self._frame_index,
				'count': len(self._notes) + len(self._open),
				'reading': self._wall1 is None,
			}

	def notes(self) -> list[list]:
		"""[pitch, start, end, colour, still held] of each note counted."""
		with self._lock:
			out = [[n[0], round(n[1], 3), round(n[2], 3), n[3], n[4]] for n in self._notes]
			out += [[n[0], round(n[1], 3), round(max(n[2], self.time), 3), n[3], True] for n in self._open.values()]
		out.sort(key=lambda n: (n[1], n[0]))
		return out

	def picture(self) -> tuple[bytes, dict] | None:
		"""The last frame read, scaled down (JPEG), and what to draw over it."""
		with self._lock:
			frame, index, lit = self._frame, self._frame_index, self._lit
			if frame is None or self.kb is None or (self._picture and self._picture[0] == index):
				return self._picture[1:] if self._picture else None
		scale = min(1.0, FRAME_WIDTH / frame.shape[1])
		img = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else frame
		ok, buf = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 80])
		if not ok:
			return None
		data, marks = buf.tobytes(), self._marks(img, lit, scale)
		with self._lock:
			self._picture = (index, data, marks)
		return data, marks

	def _marks(self, img: np.ndarray, lit: np.ndarray, scale: float) -> dict:
		"""The `keys` being reached, [x0, x1, y0, y1, name] in pixels of the picture."""
		kb = self.kb
		assert kb is not None
		keys = []
		for key in sorted((kb.keys[k] for k in np.flatnonzero(lit)), key=lambda key: key.black):  # black ones on top
			box = (key.x0, key.x1, kb.top, kb.black_bottom if key.black else kb.bottom)
			keys.append([*(round(v * scale, 1) for v in box), key.name])
		return {'width': img.shape[1], 'height': img.shape[0], 'keys': keys}
