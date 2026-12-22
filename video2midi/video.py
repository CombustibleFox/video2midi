"""Thin wrapper around OpenCV video decoding."""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
	from collections.abc import Iterator


class Video:
	"""A video file opened for reading."""

	def __init__(self, path: str) -> None:
		self.path = path
		self._cap = cv2.VideoCapture(path)
		if not self._cap.isOpened():
			msg = f'cannot open video: {path}'
			raise OSError(msg)
		self.width = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH))
		self.height = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
		fps = self._cap.get(cv2.CAP_PROP_FPS)
		self.fps = fps if 1 < fps < 1000 else 30.0
		self.frame_count = max(int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT)), 0)

	@property
	def duration(self) -> float:
		return self.frame_count / self.fps

	def close(self) -> None:
		self._cap.release()

	def __enter__(self) -> Video:
		return self

	def __exit__(self, *_: object) -> None:
		self.close()

	def sample(self, count: int, start: float = 0.0, end: float | None = None) -> list[np.ndarray]:
		"""Return up to `count` frames spread evenly between `start` and `end` seconds."""
		end = self.duration if end is None else min(end, self.duration)
		if end <= start:
			end = self.duration
		frames = []
		for t in np.linspace(start, end, count + 2)[1:-1]:
			self._cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * self.fps))
			ok, frame = self._cap.read()
			if ok and frame is not None:
				frames.append(frame)
		return frames

	def run(self, t: float, count: int) -> list[np.ndarray] | None:
		"""`count` consecutive frames starting at `t` seconds, or None if the video ends first."""
		self._cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * self.fps))
		out = []
		for _ in range(count):
			ok, frame = self._cap.read()
			if not ok or frame is None:
				return None
			out.append(frame)
		return out

	def pair(self, t: float) -> tuple[np.ndarray, np.ndarray] | None:
		"""The frame at `t` seconds and the one after it."""
		frames = self.run(t, 2)
		return (frames[0], frames[1]) if frames else None

	def apart(self, t: float, gap: int) -> list[np.ndarray] | None:
		"""The frame at `t` seconds and the one `gap` frames later, or None if the video ends first."""
		self._cap.set(cv2.CAP_PROP_POS_FRAMES, int(t * self.fps))
		ok, first = self._cap.read()
		if not ok or first is None:
			return None
		for _ in range(gap - 1):
			if not self._cap.grab():
				return None
		ok, last = self._cap.read()
		return [first, last] if ok and last is not None else None

	def frames(self, start: float = 0.0, end: float | None = None) -> Iterator[tuple[float, np.ndarray]]:
		"""Yield `(seconds, frame)` sequentially from `start` to `end`."""
		first = int(round(start * self.fps))
		self._cap.set(cv2.CAP_PROP_POS_FRAMES, first)
		index = first
		while True:
			t = index / self.fps
			if end is not None and t > end:
				return
			ok, frame = self._cap.read()
			if not ok or frame is None:
				return
			yield t, frame
			index += 1
