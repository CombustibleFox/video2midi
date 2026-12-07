"""Spots in a conversion the video cannot settle, for a person to decide.

A chord whose keys light up a frame or two apart may have been struck together (and the video
only shows it unevenly) or rolled on purpose; nothing in the picture tells which. Such spots are
listed with both readings, the file keeps the one the video shows, and `choose` switches one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import cv2
import numpy as np

if TYPE_CHECKING:
	from .keyboard import Keyboard
	from .notes import Note

SPREAD = 2.5  # frames apart the notes of a chord may start and still be asked about
HELD = 1.0  # frames they must all sound together after the last one starts (a quick run is not held)
# The picture of a spot: the frames around it, cut to the chord's keys and the bars above them
PANELS = 7  # frames shown at most
AROUND = 2.5  # white keys shown either side of the chord
PANEL_H = 200  # pixels a frame is drawn at (enlarged from small videos, never shrunk below)
MAX_W = 1600  # pixels the whole picture may be wide
MARK = (0, 190, 255)  # BGR: the marks under the chord's keys


@dataclass
class Spot:
	"""Notes that may be one chord. `apart` are their starts as the video shows them, `together`
	the start they share if they are one chord; `choice` is which the notes have now."""

	kind: str
	notes: list[Note]
	apart: list[float]
	together: float
	choice: str = 'apart'
	extra: dict = field(default_factory=dict)

	@property
	def time(self) -> float:
		return min(self.apart)

	def to_json(self, index: int, offset: float) -> dict:
		return {
			'id': index,
			'kind': self.kind,
			'time': round(self.time, 4),
			'video_time': round(self.time + offset, 4),
			'pitches': [n.pitch for n in self.notes],
			'apart': [round(t, 4) for t in self.apart],
			'together': round(self.together, 4),
			'choice': self.choice,
		}


def find_spots(notes: list[Note], fps: float) -> list[Spot]:
	"""Chords whose notes start a little apart. Notes that start on the very same moment, and
	quick runs that go on from one key to the next, are left out."""
	dt = 1.0 / fps
	order = sorted(notes, key=lambda n: n.start)
	spots = []
	i = 0
	while i < len(order):
		chord = [order[i]]
		for m in order[i + 1 :]:
			if m.start - chord[0].start > SPREAD * dt:
				break
			if m.pitch not in {c.pitch for c in chord}:
				chord.append(m)
		last = max(c.start for c in chord)
		if len(chord) > 1 and last - chord[0].start > 1e-3 and min(c.end for c in chord) >= last + HELD * dt:
			starts = [c.start for c in chord]
			# together where most of them start (the odd one out is the doubtful one)
			together = float(np.median(starts))
			spots.append(Spot('chord', chord, starts, together))
			i += len(chord)
		else:
			i += 1
	return spots


def choose(spot: Spot, choice: str) -> None:
	"""Give the spot's notes the starts of `choice` ('apart' or 'together'), in place."""
	if choice not in ('apart', 'together'):
		msg = 'choice must be apart or together'
		raise ValueError(msg)
	for n, apart in zip(spot.notes, spot.apart):
		start = spot.together if choice == 'together' else apart
		n.end = max(n.end, start + 0.01)
		n.start = start
	spot.choice = choice


def picture(video_path: str, spot: Spot, kb: Keyboard, offset: float) -> bytes:
	"""PNG of the video frames around a spot, side by side: from a frame before its first note
	to a couple after its last, each cut to the chord's keys and the falling bars just above them,
	with a mark under each key of the chord. It shows what the video shows, so a person can see
	whether the keys light up together; `offset` is the video time of the file's time 0."""
	cap = cv2.VideoCapture(video_path)
	try:
		fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
		starts = [(t + offset) * fps for t in spot.apart]
		first = max(int(np.floor(min(starts))) - 1, 0)
		last = min(int(np.ceil(max(starts))) + 2, first + PANELS - 1)
		cap.set(cv2.CAP_PROP_POS_FRAMES, first)
		frames = []
		for _ in range(first, last + 1):
			ok, frame = cap.read()
			if not ok or frame is None:
				break
			frames.append(frame)
	finally:
		cap.release()
	if not frames:
		msg = 'there are no frames at that time'
		raise ValueError(msg)
	height, width = frames[0].shape[:2]

	by_note = {k.note: k for k in kb.keys}
	keys = [k for k in (by_note.get(n.pitch) for n in spot.notes) if k is not None]
	ww = max(kb.white_width, 2.0)
	if keys:
		x0 = min(k.x0 for k in keys) - AROUND * ww
		x1 = max(k.x1 for k in keys) + AROUND * ww
	else:
		x0, x1 = kb.left, kb.right
	if x1 - x0 < 8 * ww:  # not too narrow to make out
		mid = (x0 + x1) / 2
		x0, x1 = mid - 4 * ww, mid + 4 * ww
	x0, x1 = max(0, int(x0)), min(width, int(np.ceil(x1)))
	y0 = max(0, kb.top - max(40, int(1.2 * (kb.bottom - kb.top))))
	y1 = min(height, kb.bottom)

	gap = 6
	scale = max(1.0, PANEL_H / max(y1 - y0, 1))
	if len(frames) * ((x1 - x0) * scale + gap) > MAX_W:
		scale *= MAX_W / (len(frames) * ((x1 - x0) * scale + gap))
	pw, ph = max(1, int(round((x1 - x0) * scale))), max(1, int(round((y1 - y0) * scale)))
	head, foot = 24, 18
	canvas = np.full((head + ph + foot, len(frames) * (pw + gap) - gap, 3), 30, np.uint8)
	for i, frame in enumerate(frames):
		left = i * (pw + gap)
		canvas[head : head + ph, left : left + pw] = cv2.resize(frame[y0:y1, x0:x1], (pw, ph), interpolation=cv2.INTER_LINEAR)
		label = f'+{round(i * 1000 / fps)} ms' if i else 'frame by frame'
		cv2.putText(canvas, label, (left + 4, head - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (230, 230, 230), 1, cv2.LINE_AA)
		for k in keys:
			cx = left + int(round(((k.x0 + k.x1) / 2 - x0) * scale))
			ty = head + ph + 3
			tri = np.array([[cx, ty], [cx - 6, ty + 11], [cx + 6, ty + 11]], np.int32)
			cv2.fillPoly(canvas, [tri], MARK, cv2.LINE_AA)
	return cv2.imencode('.png', canvas)[1].tobytes()
