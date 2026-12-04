"""Tempo finding, grid snapping, trimming, and the re-strike fix-ups."""

from __future__ import annotations

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from video2midi.midi import read_midi, write_midi
from video2midi.notes import Note, restrikes
from video2midi.tempo import GRIDS, estimate_tempo, timing

FRAME = 1 / 30


def piece(segments: list[tuple[float, float]], seed: int = 1, start: float = 0.0) -> list[Note]:
	"""Eighth notes, most of them played; segments = [(bpm, beats)]."""
	rng = np.random.default_rng(seed)
	notes, t = [], start
	for bpm, beats in segments:
		for i in range(int(beats * 2)):
			if rng.random() < 0.85:
				notes.append(Note(int(rng.integers(40, 80)), t, t + 0.4 * 60 / bpm, track=i % 2))
			t += 0.5 * 60 / bpm
	return notes


def test_steady_tempo() -> None:
	beat = 60 / 132
	jitter = [0.01 * ((i * 7) % 3 - 1) for i in range(40)]
	notes = [Note(60 + i % 5, i * beat / 2 + jitter[i], i * beat / 2 + beat / 3) for i in range(40)]
	bpm, _ = estimate_tempo(notes)
	assert abs(bpm - 132) < 1.5


def test_constant_tempo_stays_one_tempo() -> None:
	_, tm, _ = timing(piece([(100, 150)], seed=3), grid='1/16')
	assert len(tm.bpms) == 1 and abs(tm.bpm - 100) < 1.5


def test_tempo_changes_are_followed_and_written(tmp_path) -> None:
	raw = piece([(90, 60), (108, 70), (84, 60)], start=3.0)
	notes, tm, offset = timing(raw)
	bpms = [round(b) for b in tm.bpms]
	assert len(bpms) >= 3 and abs(bpms[0] - 90) <= 2 and abs(bpms[-1] - 84) <= 2
	assert any(abs(b - 108) <= 2 for b in bpms)
	# Exact timing: notes keep their times, only moved to start the file near the first note.
	assert 2.9 < offset <= 3.0
	assert sorted(round(n.start + offset, 6) for n in notes) == sorted(round(n.start, 6) for n in raw)
	path = str(tmp_path / 't.mid')
	write_midi(path, notes, tm)
	back = read_midi(path)
	assert max(abs(a - b) for a, b in zip(sorted(s for _, s, _, _ in back), sorted(n.start for n in notes))) < 0.005

	_, steady, _ = timing(raw, tempo_changes=False)
	assert len(steady.bpms) == 1


def test_grid_snaps_to_beats(tmp_path) -> None:
	raw = piece([(96, 80)], seed=4, start=1.37)
	for n in raw:
		n.start += 0.012 * np.sin(n.start * 7)  # played a little unevenly
	notes, tm, _ = timing(raw, grid='1/16')
	steps = [tm.beat_at(n.start) / GRIDS['1/16'] for n in notes]
	assert all(abs(s - round(s)) < 1e-6 for s in steps)
	assert min(n.start for n in notes) == 0.0  # the file starts on the first note's grid point


def test_fixed_tempo_and_keeping_the_intro() -> None:
	raw = piece([(100, 40)], start=2.0)
	notes, tm, offset = timing(raw, bpm=75, trim=False, grid='1/16')
	sixteenth = 60 / 75 / 4
	assert tm.bpms == [75] and -sixteenth < offset <= 0  # starts on the grid point before the video
	assert abs(min(n.start for n in notes) + offset - 2.0) < sixteenth / 2
	assert all(abs(n.start / sixteenth - round(n.start / sixteenth)) < 1e-6 for n in notes)


def test_restrike_starts_with_the_dark_frame() -> None:
	notes = [Note(60, 0.0, 1.0), Note(60, 1.0 + 2 * FRAME, 2.0), Note(60, 2.0 + 5 * FRAME, 3.0)]
	out = restrikes(notes, FRAME)
	assert [round(n.start, 3) for n in out] == [0.0, 1.0, round(2.0 + 5 * FRAME, 3)]  # a real rest is left alone


def test_release_of_an_overlapped_note_is_joined_up() -> None:
	# A chord; its bass key struck again while held; when the chord is released the key goes dark
	# for two frames although the second bass note still sounds.
	chord = [Note(39, 0.0, 0.6), Note(27, 0.0, 0.73), Note(63, 0.0, 0.73)]
	again = [Note(39, 0.633, 0.73), Note(39, 0.8, 3.0)]
	info: dict = {}
	out = restrikes(chord + again, FRAME, info)
	bass = sorted((round(n.start, 3), round(n.end, 3)) for n in out if n.pitch == 39)
	assert bass == [(0.0, 0.6), (0.6, 3.0)]
	assert info['rejoined_notes'] == 1


def test_quick_repeats_are_not_joined() -> None:
	# The same pattern, but the key was struck again well after the chord: three real notes.
	chord = [Note(42, 0.0, 0.4), Note(66, 0.0, 0.73), Note(78, 0.0, 0.73)]
	again = [Note(42, 0.433, 0.73), Note(42, 0.8, 1.1)]
	out = restrikes(chord + again, FRAME)
	assert len([n for n in out if n.pitch == 42]) == 3
