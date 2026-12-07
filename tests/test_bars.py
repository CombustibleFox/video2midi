"""Timing notes by the bars falling onto the keys."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
from synth import Scene, random_notes
from test_video2midi import assert_matches, in_video, run

from video2midi.bars import _chords_together, _rolled, fall_speed
from video2midi.convert import Options
from video2midi.notes import Note, Settings


def quick_repeats(scene: Scene) -> list[tuple[int, float, float, int]]:
	"""Runs of 1/32 and 1/64 notes at 120 BPM on single keys, against a held chord."""
	notes, t = [], 0.6
	for _ in range(8):  # 1/32: two frames each, give or take
		notes.append((60, t, t + 0.0625, 1))
		t += 0.0625
	t += 0.3
	for _ in range(8):  # 1/64: under one frame each
		notes.append((64, t, t + 0.03125, 1))
		t += 0.03125
	t += 0.3
	for _ in range(6):
		notes.append((48, t, t + 0.0625, 0))
		t += 0.0625
	t += 0.3
	for _ in range(6):  # a chord of neighbouring keys struck again and again
		notes += [(76, t, t + 0.0625, 1), (77, t, t + 0.0625, 1), (79, t, t + 0.0625, 1)]
		t += 0.0625
	notes += [(72, 0.6, 2.5, 1), (40, 0.6, 3.0, 0)]
	return sorted(notes, key=lambda n: (n[1], n[0]))


def test_quick_repeats_are_split_at_the_seams(tmp_path) -> None:
	scene = Scene(duration=4.0, bar_outline=True, restrike_dark=1, sparks=True, linger=3)
	scene.notes = quick_repeats(scene)
	result = run(scene, tmp_path, Options(trim=False))
	found = in_video(result)
	for pitch in (60, 64, 48, 76, 77, 79):
		want = [s for p, s, _, _ in scene.notes if p == pitch]
		got = sorted(n.start for n in found if n.pitch == pitch)
		assert len(got) == len(want), (pitch, got)
		assert max(abs(a - b) for a, b in zip(got, want)) < 0.25 / scene.fps
	# without the bars the key lights blur each run into one or two notes
	plain = in_video(run(scene, tmp_path, Options(trim=False, settings=Settings(follow_bars=False))))
	assert len([n for n in plain if n.pitch == 64]) < 4


def test_sparks_and_glow_do_not_stretch_notes(tmp_path) -> None:
	scene = Scene(duration=8.0, bar_outline=True, sparks=True, linger=4, glow=True)
	scene.notes = random_notes(scene, 40, seed=3)
	result = run(scene, tmp_path, Options(trim=False))
	assert 'px per frame' in result.info['bars']
	assert_matches(in_video(result), scene.notes, scene.fps)
	ends = [abs(n.end - e) for n in in_video(result) for p, s, e, _ in scene.notes if p == n.pitch and abs(n.start - s) < 0.02]
	assert max(ends) < 0.5 / scene.fps


def test_note_names_on_the_bars_do_not_split_them(tmp_path) -> None:
	scene = Scene(duration=8.0, labels=True)
	scene.notes = random_notes(scene, 40, seed=5)
	result = run(scene, tmp_path, Options(trim=False))
	assert 'px per frame' in result.info['bars']
	assert result.info['bar_splits'] == 0
	assert_matches(in_video(result), scene.notes, scene.fps)


def test_video_without_falling_bars_uses_the_key_lights(tmp_path) -> None:
	scene = Scene(duration=6.0, falling=False)
	scene.notes = random_notes(scene, 25, seed=2)
	result = run(scene, tmp_path, Options(trim=False))
	assert result.info['bars'].startswith('not used')
	assert_matches(in_video(result), scene.notes, scene.fps)


def _busy_band(falling: bool, speed: float = 4.0, seed: int = 1) -> np.ndarray:
	"""A band above the keys (frames, rows, keys) where most of what changes does not fall: a picture
	that comes and goes over many keys, and sparks that flicker in place. A few keys have bars."""
	rng = np.random.default_rng(seed)
	n, h, keys = 240, 48, 88
	band = np.zeros((n, h, keys), np.float32)
	for f in range(n):
		if (f // 30) % 2:
			band[f, :20, 20:60] = 70  # a picture behind the bars, shown now and then
		sparks = rng.random((h, keys)) < 0.005
		band[f][sparks] = rng.uniform(30, 65, sparks.sum())
	if falling:
		ahead = (h - 1 - np.arange(h)) / speed  # frames until a row's moment reaches the band's bottom
		for k in (5, 9, 66, 70, 75):
			edges = np.cumsum(rng.uniform(4, 14, 40))
			for f in range(n):
				t = f + ahead
				on = np.searchsorted(edges, t) % 2 == 1
				band[f, on, k] = 76
	return np.clip(band, 0, 255).astype(np.uint8)


def test_bar_speed_is_found_through_a_busy_background() -> None:
	band = _busy_band(falling=True)
	v, gain = fall_speed(band, band > 34)
	assert abs(v - 4.0) < 0.3 and gain >= 0.1


def test_a_busy_background_alone_does_not_fall() -> None:
	band = _busy_band(falling=False)
	v, gain = fall_speed(band, band > 34)
	assert v < 0.3 or gain < 0.1


def test_chord_spread_by_its_bars_starts_together() -> None:
	dt = 1 / 30
	chord = [Note(48, 1.0, 2.0), Note(52, 1.0 + 0.6 * dt, 2.0), Note(55, 1.0 + 0.3 * dt, 1.5)]
	run = [Note(60 + i, 3.0 + i * 0.8 * dt, 3.0 + (i + 1) * 0.8 * dt) for i in range(4)]  # quick, one after another
	_chords_together(chord + run, dt)
	assert len({n.start for n in chord}) == 1
	assert len({n.start for n in run}) == 4


def test_a_rolled_chord_is_told_from_one_lit_unevenly() -> None:
	dt = 1 / 30
	# keys light one after another and the bars agree: a roll, each note keeps its own start
	d, f, a = Note(74, 1.0, 2.0), Note(77, 1.0 + 1.6 * dt, 2.0), Note(81, 1.0 + 2.4 * dt, 2.0)
	assert _rolled({1.0: [d], 1.0 + 2 * dt: [f, a]}, [], dt) == {id(d), id(f), id(a)}
	# a key lights a frame late but its bar is not: one chord, lit unevenly
	c, e, g = Note(60, 3.0 + 1.1 * dt, 4.0), Note(64, 3.0, 4.0), Note(67, 3.0, 4.0)
	assert not _rolled({3.0: [c], 3.0 + dt: [e, g]}, [], dt)
	# keys lit on the same frame are not a roll, however their bars start
	assert not _rolled({5.0: [Note(60, 5.0, 6.0), Note(64, 5.0 + 2 * dt, 6.0)]}, [], dt)
