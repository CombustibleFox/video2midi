"""Images that show what the converter saw, for checking difficult videos."""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
	from .keyboard import Keyboard
	from .notes import Note


def draw_keyboard(image: np.ndarray, kb: Keyboard, band: tuple[int, int] | None = None) -> np.ndarray:
	"""The image with every key outlined, every C labelled, the lane each key's bars are read
	in marked above the keys, and the rows the bars are read from (`band`) boxed."""
	out = image.copy()
	if band is not None and band[1] > band[0]:
		cv2.rectangle(out, (kb.left, band[0]), (kb.right - 1, band[1] - 1), (0, 200, 255), 1)
	cv2.rectangle(out, (kb.left, kb.top), (kb.right - 1, kb.bottom - 1), (0, 0, 255), 1)
	cv2.line(out, (kb.left, kb.black_bottom), (kb.right - 1, kb.black_bottom), (0, 0, 255), 1)
	for key in kb.keys:
		y0, y1 = kb.black_rows if key.black else kb.white_rows
		color = (255, 0, 255) if key.black else (0, 160, 0)
		cv2.rectangle(out, (key.x0, y0), (key.x1 - 1, y1 - 1), color, 1)
		y = max(0, kb.top - (6 if key.black else 3))
		cv2.line(out, (int(key.lane0), y), (int(np.ceil(key.lane1)) - 1, y), color, 2)
		if key.note % 12 == 0:
			cv2.putText(
				out,
				key.name,
				(key.x0 - 4, min(out.shape[0] - 3, kb.bottom + 14)),
				cv2.FONT_HERSHEY_SIMPLEX,
				0.4,
				(0, 0, 255),
				1,
				cv2.LINE_AA,
			)
	return out


def draw_piano_roll(notes: list[Note], duration: float, low: int, high: int, px_per_sec: int = 40) -> np.ndarray:
	"""A piano-roll picture of the notes, coloured as they appeared in the video."""
	row = 6
	height = (high - low + 1) * row
	width = int(duration * px_per_sec) + 1
	out = np.full((height, max(width, 1), 3), 24, np.uint8)
	for n in range(low, high + 1):
		if n % 12 == 0:
			y = (high - n) * row + row - 1
			cv2.line(out, (0, y), (width, y), (60, 60, 60), 1)
	for note in notes:
		y = (high - note.pitch) * row
		x0, x1 = int(note.start * px_per_sec), int(note.end * px_per_sec)
		cv2.rectangle(out, (x0, y), (max(x1 - 1, x0), y + row - 2), tuple(int(c) for c in note.color), -1)
	return out
