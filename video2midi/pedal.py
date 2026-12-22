"""The sustain pedal. A falling-notes video does not show it, so it is a guess from the music,
made the way a pianist would by default: changed with the harmony. It never changes the notes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
	from .notes import Note
	from .tempo import TempoMap

TOGETHER = 0.03  # seconds: notes starting this close are struck together
ON_BEAT = 0.1  # beats
PEDAL_DOWN = 0.06  # seconds after a chord is struck that the pedal goes down: the old one has faded
PEDAL_LEAST = 0.2  # seconds: harmony changing faster than this is one chord being rolled
REST = 0.4  # seconds with no note held: a rest, not a gap between bars
LOW = 60  # below middle C, notes a semitone apart blur each other badly


def pedal(notes: list[Note], tm: TempoMap) -> list[tuple[float, float]]:
	"""When the pedal is held, as (down, up) times. It is let go just as a new bass note or a new
	bar comes in, or a low note that would clash with one still ringing, and pressed again right
	after; it stays up through rests."""
	spans: list[tuple[float, float]] = []
	began: float | None = None  # when the chord now ringing was struck
	bass = bar = 0
	low: set[int] = set()  # its low notes
	quiet = 0.0  # when the last note so far is let go

	def close(t: float) -> None:
		if began is not None and t - began >= PEDAL_LEAST:
			spans.append((began + PEDAL_DOWN, t))

	todo = sorted(notes, key=lambda n: (n.start, n.pitch))
	i = 0
	while i < len(todo):
		t = todo[i].start
		chord = []
		while i < len(todo) and todo[i].start - t <= TOGETHER:
			chord.append(todo[i])
			i += 1
		lowest = chord[0].pitch if len(chord) == 1 else min(n.pitch for n in chord)
		deep = {n.pitch for n in chord if n.pitch < LOW}
		line = tm.bar_line(tm.beat_at(t) + ON_BEAT)
		if began is not None and t - quiet > REST:
			close(quiet)
			began = None
		if began is not None and t - began < PEDAL_LEAST:  # a rolled chord: all one
			bass, low = min(bass, lowest), low | deep
		else:
			clash = any(abs(a - b) == 1 for a in deep for b in low)
			if began is None or line > bar or clash or (lowest <= bass + 2 and lowest % 12 != bass % 12):
				close(t)
				began, bass, bar, low = t, lowest, line, deep
			else:
				bass, low = min(bass, lowest), low | deep
		quiet = max(quiet, *(n.end for n in chord))
	close(quiet)
	return spans
