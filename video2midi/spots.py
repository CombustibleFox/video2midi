"""Spots in a conversion the video cannot settle, for a person to decide.

A chord whose keys light up a frame or two apart may have been struck together (and the video
only shows it unevenly) or rolled on purpose; nothing in the picture tells which. Such spots are
listed with both readings, the file keeps the one the video shows, and `choose` switches one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
	from .notes import Note

SPREAD = 2.5  # frames apart the notes of a chord may start and still be asked about
HELD = 1.0  # frames they must all sound together after the last one starts (a quick run is not held)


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
