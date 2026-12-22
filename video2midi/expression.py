"""How the notes are played: how loud each is, and the pedal.

A falling-notes video shows neither, so both are guesses from the music itself, made the way a
pianist would by default. They only change how the file sounds, never its notes: loudness brings
the melody out over what goes with it, and the pedal is changed with the harmony.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
	from .notes import Note
	from .tempo import TempoMap

FLAT = 80  # how loud every note is when loudness is not shaped (MIDI velocity, 1-127)
MELODY, ACCOMPANIMENT = 90, 68
SOFTEST, LOUDEST = 45, 110
TOGETHER = 0.03  # seconds: notes starting this close are struck together
AROUND = 0.7  # seconds either side of a note that show how high the music is there
MELODY_DEPTH = 12  # semitones below the top of the music around it where a melody note may lie
SILENT = 1.5  # seconds the upper hand must have been, and stay, silent for the lower one to lead
PHRASE = 4.0  # seconds either side of a melody note it is measured against: it swells as it rises
ON_BEAT = 0.1  # beats


def dynamics(notes: list[Note], tm: TempoMap) -> list[int]:
	"""How loud to play each note (MIDI velocity): the melody above the rest, bars and beats leaned
	on a little, a rising melody growing and thick chords held back."""
	if not notes:
		return []
	order = sorted(range(len(notes)), key=lambda i: notes[i].start)
	starts = np.array([notes[i].start for i in order])
	ends = np.array([notes[i].end for i in order])
	pitch = np.array([notes[i].pitch for i in order])
	track = np.array([notes[i].track for i in order])
	longest = float((ends - starts).max())
	# the hand that plays higher is the one with the melody
	hands = {t: float(np.median(pitch[track == t])) for t in np.unique(track)}
	upper = max(hands, key=hands.get)

	melody = np.zeros(len(order), bool)
	for j in range(len(order)):
		t = starts[j]
		a = bisect_left(starts, t - max(longest, SILENT))
		b = bisect_right(starts, t + SILENT)
		s, e, p, h = starts[a:b], ends[a:b], pitch[a:b], track[a:b]
		sounding = (s <= t + TOGETHER) & (e > t + TOGETHER)
		if track[j] != upper:
			near = (h == upper) & (s <= t + SILENT) & (e >= t - SILENT)
			if near.any():
				continue
		around = np.abs(s - t) <= AROUND
		melody[j] = not (p[sounding] > pitch[j]).any() and pitch[j] >= p[around].max() - MELODY_DEPTH

	tune, tune_at = pitch[melody], starts[melody]
	before = np.concatenate(([0.0], np.cumsum(tune)))
	out = [FLAT] * len(notes)
	for j, i in enumerate(order):
		t = starts[j]
		if melody[j]:
			v = float(MELODY)
			a, b = bisect_left(tune_at, t - PHRASE), bisect_right(tune_at, t + PHRASE)
			v += float(np.clip(0.6 * (pitch[j] - (before[b] - before[a]) / (b - a)), -6, 6))
		else:
			struck = bisect_right(starts, t + TOGETHER) - bisect_left(starts, t - TOGETHER)
			v = ACCOMPANIMENT - min(8.0, 2.0 * max(0, struck - 2))
		beat = tm.beat_at(t)
		if beat - tm.bar_line(beat + ON_BEAT) <= ON_BEAT:
			v += 5
		elif abs(beat - round(beat)) <= ON_BEAT:
			v += 2
		out[i] = int(np.clip(round(v), SOFTEST, LOUDEST))
	return out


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
