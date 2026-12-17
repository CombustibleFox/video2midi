"""Reading the notes off the falling bars: speed, roll and the bars themselves."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
import pytest
from synth import Scene, random_notes, render
from test_video2midi import assert_matches, in_video, run

from video2midi.convert import NoBarsError, Options
from video2midi.notes import Note, _drop_bursts, _fill_outlines, _segments
from video2midi.scene import analyse
from video2midi.video import Video


def quick_repeats() -> list[tuple[int, float, float, int]]:
	"""Runs of 1/32 and 1/64 notes at 120 BPM on single keys, against a held chord."""
	notes, t = [], 0.6
	for _ in range(8):  # 1/32
		notes.append((60, t, t + 0.0625, 1))
		t += 0.0625
	t += 0.3
	for _ in range(8):  # 1/64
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


def test_speed_and_band_are_found(tmp_path) -> None:
	scene = Scene(duration=5.0, particles=True)
	scene.notes = random_notes(scene, 30, seed=8)
	path = str(tmp_path / 'v.mp4')
	render(scene, path)
	with Video(path) as video:
		found = analyse(video)
	assert abs(found.speed - scene.height * scene.speed) < 1.0
	y0, y1 = found.band
	assert y1 <= int(scene.key_top * scene.height) and y1 - y0 > 60


def test_quick_repeats_are_split_at_the_outlines(tmp_path) -> None:
	# Synthesia draws every bar with a darker border, so bars of one key struck again and again
	# are told apart by it, even at 1/64 notes, through sparks over the keys
	scene = Scene(duration=4.0, bar_outline=True, sparks=True, linger=3)
	scene.notes = quick_repeats()
	found = in_video(run(scene, tmp_path, Options(trim=False)))
	for pitch in (60, 64, 48, 76, 77, 79):
		want = [s for p, s, _, _ in scene.notes if p == pitch]
		got = sorted(n.start for n in found if n.pitch == pitch)
		assert len(got) == len(want), (pitch, got)
		# the renderer fills a bar from 2 px above its edge (its border and rounding): ~12 ms here
		assert max(abs(a - b) for a, b in zip(got, want)) < 0.5 / scene.fps


def test_sparks_and_glow_do_not_stretch_notes(tmp_path) -> None:
	scene = Scene(duration=8.0, bar_outline=True, sparks=True, linger=4, glow=True)
	scene.notes = random_notes(scene, 40, seed=3)
	result = run(scene, tmp_path, Options(trim=False))
	assert_matches(in_video(result), scene.notes, scene.fps)
	ends = [abs(n.end - e) for n in in_video(result) for p, s, e, _ in scene.notes if p == n.pitch and abs(n.start - s) < 0.02]
	assert max(ends) < 0.5 / scene.fps


def test_note_names_on_the_bars_do_not_split_them(tmp_path) -> None:
	scene = Scene(duration=8.0, labels=True)
	scene.notes = random_notes(scene, 40, seed=5)
	result = run(scene, tmp_path, Options(trim=False))
	assert_matches(in_video(result), scene.notes, scene.fps)


def test_video_without_falling_bars_is_refused(tmp_path) -> None:
	scene = Scene(duration=6.0, falling=False)
	scene.notes = random_notes(scene, 25, seed=2)
	with pytest.raises(NoBarsError):
		run(scene, tmp_path, Options(trim=False))


def test_outlined_bars_are_filled() -> None:
	p = np.zeros((60, 40), np.float32)
	for x0 in (4, 20):  # two hollow bars a key wide (8 cells), as some videos draw them
		p[10:50, x0] = p[10:50, x0 + 7] = 1
		p[10, x0 : x0 + 8] = p[49, x0 : x0 + 8] = 1
	info: dict = {}
	filled = _fill_outlines(p, 8, info)
	assert info['outlined'] and filled[10:50, 5:11].min() == 1 and filled[10:50, 21:27].min() == 1
	assert filled[:, 13:19].max() == 0  # between the bars stays empty
	solid = np.zeros_like(p)
	solid[10:50, 4:12] = 1
	solid[20:22, 7:9] = 0  # a small hole in a solid bar (a letter): left alone
	assert np.array_equal(_fill_outlines(solid, 8, {}), solid)


def test_gaps_inside_a_bar_are_bridged_but_not_between_bars() -> None:
	on = np.array([1] * 10 + [0] * 3 + [1] * 10 + [0] + [1] * 5 + [0] * 3 + [1] * 5, bool)
	level = np.where(on, 1.0, 0.0)
	level[10:13] = 0.7  # a letter on the bar: the key's cells still look like bar
	none = np.zeros(len(on), bool)
	assert _segments(on, level, none, 2) == [(0, 23, False), (24, 29, False), (32, 37, False)]
	seam = none.copy()
	seam[5] = True  # an outline between two bars struck one after the other
	assert _segments(on, level, seam, 2) == [(0, 5, False), (6, 23, True), (24, 29, False), (32, 37, False)]


def test_a_flash_is_not_notes() -> None:
	chord = [Note(p, 1.0, 2.0) for p in (48, 52, 55, 60, 64, 67, 72)]
	flash = [Note(p, 3.0 + 0.002 * i, 3.1) for i, p in enumerate(range(30, 90, 3))]
	run_ = [Note(60 + i, 5.0 + 0.03 * i, 5.03 + 0.03 * i) for i in range(16)]  # a quick scale
	kept = _drop_bursts(chord + flash + run_, {})
	assert kept == chord + run_
