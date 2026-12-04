"""Timing notes by the bars falling onto the keys."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from synth import Scene, random_notes
from test_video2midi import assert_matches, in_video, run

from video2midi.convert import Options
from video2midi.notes import Settings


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
