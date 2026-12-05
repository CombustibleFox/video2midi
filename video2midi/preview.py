"""A rough, running picture of a conversion while it reads the video, for the live view.

Every frame read is compared with the idle keyboard (the clean picture the keyboard was found
in). Every so often the keys lit so far are turned into notes with the same thresholds `detect`
uses, worked out from what has been read. The final notes come from `detect` and the falling
bars once the whole video is read; these are only a preview of them.
"""

from __future__ import annotations

import threading
import time
from typing import TYPE_CHECKING

import cv2
import numpy as np

from .notes import _hysteresis, _threshold, to_lab

if TYPE_CHECKING:
	from .keyboard import Keyboard
	from .notes import Settings

WARMUP = 1.0  # seconds of video before the first notes are shown
WORK_SHARE = 0.15  # spend at most this share of the time on refreshing the preview
MIN_INTERVAL = 0.4  # seconds between refreshes
FRAME_WIDTH = 640  # the picture of the current frame is scaled down to this


def _hex(bgr: np.ndarray) -> str:
	b, g, r = (int(round(float(c))) for c in bgr)
	return f'#{r:02x}{g:02x}{b:02x}'


class LivePreview:
	"""Filled by `extract` as it reads; `state` and `jpeg` can be called from other threads."""

	def __init__(self) -> None:
		self._lock = threading.Lock()
		self.kb: Keyboard | None = None
		self.version = 0
		self.time = 0.0  # video time of the last frame read
		self.start = 0.0
		self.end = 0.0
		self._notes: list[list] = []  # pitch, start, end, colour, open
		self._frame: np.ndarray | None = None
		self._frame_index = 0
		self._jpeg: tuple[int, bytes] | None = None
		self._lit = np.zeros(0, bool)  # keys lit in the last frame
		self._dist: list[np.ndarray] = []
		self._bgr: list[np.ndarray] = []
		self._times: list[float] = []
		self._on: np.ndarray | None = None
		self._off: np.ndarray | None = None
		self._wall0 = 0.0
		self._wall1: float | None = None  # when reading finished
		self._next = 0.0
		self._cost = 0.0

	def begin(self, kb: Keyboard, image: np.ndarray, start: float, end: float, settings: Settings) -> None:
		self.kb = kb
		self.start, self.end, self.time = start, end, start
		self._settings = settings
		self._black = np.array([k.black for k in kb.keys])
		self._idle = to_lab(kb.colors(image))
		self._lit = np.zeros(len(kb.keys), bool)
		self._wall0 = time.monotonic()
		self._next = self._wall0 + MIN_INTERVAL

	def add(self, t: float, colors: np.ndarray, frame: np.ndarray) -> None:
		"""One frame read: `colors` is `Keyboard.colors(frame)`."""
		lab = to_lab(colors)
		# whole-keyboard brightness changes (fades, pulsing glow), as in `detect`
		for cls in (False, True):
			idx = self._black == cls
			if idx.any():
				lab[idx, 0] -= np.median(lab[idx, 0] - self._idle[idx, 0])
		d = np.linalg.norm(lab - self._idle, axis=1).astype(np.float32)
		self._dist.append(d)
		self._bgr.append(colors.astype(np.float32))
		self._times.append(t)
		lit = d > self._on if self._on is not None else np.zeros(len(d), bool)
		if lit.mean() > 0.5:
			lit[:] = False
		with self._lock:
			self.time = t
			self._frame = frame
			self._frame_index += 1
			self._lit = lit
		now = time.monotonic()
		if now >= self._next and t - self.start >= WARMUP:
			self.refresh()
			self._cost = time.monotonic() - now
			self._next = time.monotonic() + max(MIN_INTERVAL, self._cost / WORK_SHARE)

	def finish(self) -> None:
		"""The whole video has been read."""
		self.refresh()
		self.jpeg()
		self.release()

	def release(self) -> None:
		"""Let go of what was read (the conversion finished or stopped); the notes and picture stay."""
		with self._lock:
			if self._wall1 is None:
				self._wall1 = time.monotonic()
			self._dist, self._bgr, self._times = [], [], []
			self._frame = None

	def refresh(self) -> None:
		"""Turn the keys lit so far into notes."""
		if len(self._times) < 2:
			return
		dist = np.stack(self._dist)
		times = np.array(self._times)
		on = np.zeros(dist.shape[1], np.float32)
		off = np.zeros(dist.shape[1], np.float32)
		for cls in (False, True):
			idx = self._black == cls
			if not idx.any():
				continue
			vals = dist[:, idx].ravel()
			med = float(np.median(vals))
			sigma = 1.4826 * float(np.median(np.abs(vals - med))) + 0.5
			floor = max(med + 6 * sigma, 8.0)
			t_on = max(_threshold(vals, floor), floor) / self._settings.sensitivity
			on[idx] = t_on
			off[idx] = max(0.75 * t_on, med + 3 * sigma)
		pressed = np.zeros(dist.shape, bool)
		for k in range(dist.shape[1]):
			pressed[:, k] = _hysteresis(dist[:, k], on[k], off[k])
		pressed[pressed.mean(1) > 0.5] = False

		frame_dt = float(np.median(np.diff(times)))
		min_frames = max(1, int(round(self._settings.min_duration / frame_dt)))
		bgr = np.stack(self._bgr)
		padded = np.zeros((len(times) + 2, dist.shape[1]), np.int8)
		padded[1:-1] = pressed
		notes = []
		for k, key in enumerate(self.kb.keys):
			edges = np.flatnonzero(np.diff(padded[:, k]))
			for a, b in zip(edges[::2], edges[1::2]):
				if b - a < min_frames and b < len(times):
					continue
				still = bool(b >= len(times))
				end = times[-1] + frame_dt if still else times[b]
				notes.append([key.note, round(float(times[a]), 3), round(float(end), 3), _hex(bgr[a:b, k].mean(0)), still])
		notes.sort(key=lambda n: (n[1], n[0]))
		with self._lock:
			self._on, self._off = on, off
			self._notes = notes
			self.version += 1

	def state(self) -> dict:
		with self._lock:
			wall = (self._wall1 or time.monotonic()) - self._wall0
			read = self.time - self.start
			return {
				'version': self.version,
				'time': round(self.time, 3),
				'start': round(self.start, 3),
				'end': round(self.end, 3),
				'rate': round(read / wall, 2) if wall > 0.5 and read > 0 else 0.0,  # video seconds read per second
				'frame': self._frame_index,
				'low': self.kb.keys[0].note if self.kb else 21,
				'high': self.kb.keys[-1].note if self.kb else 108,
				'count': len(self._notes),
				'reading': self._wall1 is None,
			}

	def notes(self) -> list[list]:
		with self._lock:
			return list(self._notes)

	def jpeg(self) -> bytes | None:
		"""The last frame read, scaled down, with the keys lit in it marked."""
		with self._lock:
			frame, index, lit = self._frame, self._frame_index, self._lit
			if self._jpeg and self._jpeg[0] == index:
				return self._jpeg[1]
		if frame is None or self.kb is None:
			return self._jpeg[1] if self._jpeg else None
		scale = min(1.0, FRAME_WIDTH / frame.shape[1])
		img = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else frame.copy()
		for k in np.flatnonzero(lit):
			key = self.kb.keys[k]
			y0, y1 = self.kb.black_rows if key.black else self.kb.white_rows
			a = (int(key.x0 * scale), int(y0 * scale))
			b = (max(int(key.x1 * scale) - 1, a[0] + 1), int(y1 * scale))
			cv2.rectangle(img, a, b, (20, 20, 20), 3)
			cv2.rectangle(img, a, b, (255, 255, 255), 1)
		ok, buf = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, 80])
		if not ok:
			return None
		data = buf.tobytes()
		with self._lock:
			self._jpeg = (index, data)
		return data
