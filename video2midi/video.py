"""Thin wrapper around OpenCV video decoding."""

from __future__ import annotations

import queue
import threading
from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
	from collections.abc import Iterator
	from typing import Any


NEAR = 40  # frames: a place no further on than this is read on to rather than sought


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
		self._next = -1  # number of the frame the next read gives; -1: not known

	@property
	def duration(self) -> float:
		return self.frame_count / self.fps

	def _go(self, n: int) -> None:
		"""Make frame n the next one read."""
		if self._next >= 0 and 0 <= n - self._next <= NEAR:
			while self._next < n and self._cap.grab():
				self._next += 1
		if self._next != n:
			self._cap.set(cv2.CAP_PROP_POS_FRAMES, n)
			self._next = n

	def _read(self) -> np.ndarray | None:
		ok, frame = self._cap.read()
		self._next = self._next + 1 if ok else -1
		return frame if ok else None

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
			frame = self.run(t, 1)
			if frame is not None:
				frames += frame
		return frames

	def run(self, t: float, count: int) -> list[np.ndarray] | None:
		"""`count` consecutive frames starting at `t` seconds, or None if the video ends first."""
		self._go(int(t * self.fps))
		out = []
		for _ in range(count):
			frame = self._read()
			if frame is None:
				return None
			out.append(frame)
		return out

	def apart(self, t: float, gap: int) -> list[np.ndarray] | None:
		"""The frame at `t` seconds and the one `gap` frames later, or None if the video ends first."""
		first = self.run(t, 1)
		if first is None:
			return None
		for _ in range(gap - 1):
			if not self._cap.grab():
				self._next = -1
				return None
			self._next += 1
		last = self._read()
		return None if last is None else [*first, last]

	def frames(self, start: float = 0.0, end: float | None = None) -> Iterator[tuple[float, np.ndarray]]:
		"""Yield `(seconds, frame)` sequentially from `start` to `end`."""
		first = int(round(start * self.fps))
		self._go(first)
		index = first
		while True:
			t = index / self.fps
			if end is not None and t > end:
				return
			frame = self._read()
			if frame is None:
				return
			yield t, frame
			index += 1


AHEAD = 4  # frames decoded ahead: enough to even out slow ones, and only some MB each


def ahead(items: Iterator[Any]) -> Iterator[Any]:
	"""The same items, each fetched on another thread while the one before it is worked on (a video
	is decoded outside Python's lock, so the two run at the same time). Stopping early stops the
	thread before this returns, so the video can be closed safely."""
	ready: queue.Queue = queue.Queue(AHEAD)
	stop = threading.Event()

	def put(item: tuple) -> bool:
		while not stop.is_set():
			try:
				ready.put(item, timeout=0.1)
			except queue.Full:
				continue
			return True
		return False

	def fetch() -> None:
		try:
			for item in items:
				if not put((item, None)):
					return
		except BaseException as e:  # raised again where the items are used
			put((None, e))
		else:
			put((None, StopIteration()))

	thread = threading.Thread(target=fetch, daemon=True)
	thread.start()
	try:
		while True:
			item, end = ready.get()
			if isinstance(end, StopIteration):
				return
			if end is not None:
				raise end
			yield item
	finally:
		stop.set()
		thread.join()
