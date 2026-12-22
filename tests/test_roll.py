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
from video2midi.notes import (
	Note,
	Settings,
	_by_shade,
	_cut_where_dark,
	_doubts,
	_drop_bursts,
	_fill_outlines,
	_halo,
	_key_lights,
	_Lit,
	_lit_short,
	_name_starts,
	_named_short,
	_nameless,
	_names,
	_names_most,
	_rejoin_lit,
	_seams,
	_segments,
	_uneven,
	assign_tracks,
	to_lab,
)
from video2midi.roll import Lights, Roll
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


def test_bars_still_above_the_keys_when_the_video_ends_are_not_notes(tmp_path) -> None:
	# the video goes on with an end screen: the bars above the keys in the last frame never reach them
	scene = Scene(duration=7.5, outro=1.5)
	played = [n for n in random_notes(scene, 30, seed=3) if n[2] < 5.5]
	scene.notes = sorted([*played, (60, 6.3, 6.6, 1), (43, 6.4, 6.9, 0), (72, 6.8, 7.0, 1)], key=lambda n: (n[1], n[0]))
	found = in_video(run(scene, tmp_path, Options(trim=False)))
	assert_matches(found, played, scene.fps)
	assert all(n.start < scene.duration - scene.outro for n in found)


NAMED = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'named_bars.npz')
NAMED_DIM = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'named_bars_dim.npz')
NAMED_720 = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'named_bars_720.npz')
REPEATS = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'repeats_full.npz')


def _bars_of(data, name: str) -> list[tuple[int, int]]:
	"""Bars found in one key's rows of a roll (as detect cuts them). With the rows where the
	bars of the keys sharing its cells are on (`<name>_others`), it also looks for the short
	bars hidden under their names."""
	lab = data[name + '_lab'].astype(np.float32)
	cells = data[name + '_p'].astype(np.float32)
	level = cells.mean(axis=1)
	width = max(2, round(0.025 / float(data['step'])))
	longest = int(float(data['white_width']) / (float(data['speed']) * float(data['step'])))
	letters = _uneven(lab[..., 0], level)
	on, named = data[name + '_on'].copy(), None
	if name + '_others' in data:
		states = np.stack([on, data[name + '_others']], axis=1)
		named = _named_short(
			0, states, level, letters, np.ones((2, cells.shape[1])), np.arange(cells.shape[1]), 4, 2 * longest
		)
		on = states[:, 0]
	seam = _seams(lab, width, letters, level, cells=cells)
	pieces = _segments(on, level, seam, 4, letters, cells, width, longest, named)
	return [(int(a), int(b)) for a, b, _ in pieces]


def test_note_names_across_the_bars_do_not_cut_them() -> None:
	# Rows of a 1080p Synthesia video whose bars carry their note's name, light letters with a
	# dark outline as wide as a black key's bar: the outline crosses the whole bar like the
	# border between two bars, and on the darker bars the name dims the whole bar.
	data = np.load(NAMED)
	for name in ('fs5', 'fs4', 'cs3'):
		assert len(_bars_of(data, name)) == 1, name
	# E5 struck again: the gap between its bars is background, though the named bar of the
	# black key beside it reaches into half of its cells
	assert len(_bars_of(data, 'e5')) == 2
	# The same video at 720p: the name's outline is as dark as a border between bars, and the
	# letters under it too faint to count on every row
	assert len(_bars_of(np.load(NAMED_720), 'fs5')) == 1
	# Later in the same video, where brighter bars elsewhere make this one look dimmer: the name
	# leaves little of a short bar
	assert len(_bars_of(np.load(NAMED_DIM), 'fs4')) == 1


def test_repeats_and_short_notes_under_their_names() -> None:
	# Rows of the same video, 3 minutes in. A4 and E4 struck again at once: the dark line between
	# the bars is no darker than a name's outline, but the bars' rounded corners show the cut
	data = np.load(REPEATS)
	assert len(_bars_of(data, 'a4')) == 2
	assert len(_bars_of(data, 'e4')) == 2
	# D#5 held, then a 0.09 s note: its bar hides under its name ("Eb"), too dim to count as a bar,
	# and the light of the wide bars beside it joins it to the held one before
	bars = _bars_of(data, 'ds5')
	assert len(bars) == 2
	assert 15 <= bars[1][1] - bars[1][0] <= 30  # 0.06 to 0.12 s


def test_names_at_the_bottom_of_every_bar_mark_where_notes_start() -> None:
	# Keys' rows as detect() sees them, in a video that prints each note's name at the bottom of
	# its bar (as tall as `rows`): letters there, and on a dark bar the name dims it.
	n, rows = 4000, 20
	black = [False, True, False, False, True, False, False]
	level = np.zeros((len(black), n), np.float32)
	letters = np.zeros((len(black), n), bool)
	pieces: list[list[tuple[int, int, bool]]] = [[] for _ in black]

	def bar(k: int, a: int, b: int, piece: bool = True) -> None:
		level[k, a:b] = 1.0
		letters[k, a : a + rows // 2] = True
		if piece:
			pieces[k].append((a, b, False))

	for i in range(40):  # plain named bars, so the video is seen to name its notes
		bar(0, 60 + 90 * i, 120 + 90 * i)
	# key 2: a note struck again with no gap to see, its name over where the bars meet
	bar(2, 100, 160, piece=False)
	bar(2, 160, 230, piece=False)
	pieces[2].append((100, 230, False))
	# key 3: a dark bar whose name dims its bottom: only the rows above the name count as bar
	bar(3, 400, 470, piece=False)
	level[3, 400:412] = 0.5
	pieces[3].append((412, 470, False))
	# key 5: the next note's name dims a dark bar where it starts, so the two were joined
	bar(5, 600, 660, piece=False)
	bar(5, 660, 720, piece=False)
	level[5, 660:668] = 0.4
	pieces[5].append((600, 720, False))
	# key 4 (black) starts a note; its name, wider than its bar, shows faintly on key 3 beside it
	bar(4, 900, 960)
	level[3, 900:910] = 0.35
	pieces[3].append((900, 910, False))

	# key 6: the same, the dip sloping over a few rows and the name's letters seen only near its
	# top, where the bar was also cut at the name's outline: one note from the dip on
	level[6, 1150:1350] = 0.88
	level[6, 1253:1257] = (0.65, 0.51, 0.39, 0.4)
	level[6, 1257:1268] = 0.55
	letters[6, 1260:1262] = True
	pieces[6] += [(1150, 1262, False), (1266, 1350, False)]
	# key 1: a name dimming a dark bar's bottom, seen as letters only in the bar's first row
	level[1, 1488:1500] = 0.5
	level[1, 1500:1560] = 1.0
	letters[1, 1500] = True
	pieces[1].append((1500, 1560, False))

	# key 5: the bar's rounded bottom shows a few rows below its name: one note, not cut there
	bar(5, 1800, 1860, piece=False)
	level[5, 1795:1800] = 0.6
	pieces[5].append((1795, 1860, False))
	# key 2: a bar as short as its name, whose letters (a "C": its top and bottom) reach its top
	bar(2, 2200, 2240, piece=False)
	letters[2, 2222:2240] = True
	pieces[2].append((2200, 2240, False))
	# key 4 (black) beside key 3's bar: the white key's name spills onto it for a few rows
	bar(3, 2000, 2060)
	level[4, 2000:2004] = 0.3
	pieces[4].append((2000, 2004, False))

	keyed = [(level[k], None, pieces[k], letters[k]) for k in range(len(black))]
	states = np.zeros((n, len(black)), bool)
	keep: set[tuple[int, int]] = set()
	info: dict = {}
	assert _name_starts(keyed, states, rows, 4, info, keep, black)
	assert pieces[2] == [(100, 160, False), (160, 230, True), (2200, 2240, False)], info
	assert pieces[3] == [(400, 470, False), (2000, 2060, False)], info  # moved down; the sliver gone
	assert [a for a, _, _ in pieces[5]] == [600, 660, 1795], info
	assert pieces[4] == [(900, 960, False)], info
	assert pieces[6] == [(1150, 1253, False), (1253, 1350, True)], info
	assert pieces[1] == [(1488, 1560, False)], info
	assert (2, 160) in keep and (5, 660) in keep  # the key lights may not join them again
	assert len(pieces[0]) == 40
	# where bars do not start with names, nothing changes
	other = [[(60 + 90 * i, 120 + 90 * i, False)] for i in range(3)]
	quiet = [(level[0], None, other[i], np.zeros(n, bool)) for i in range(3)]
	assert not _name_starts(quiet, states, rows, 4, {}, set(), [False] * 3)
	assert [p for _, _, p, _ in quiet] == other


def test_a_letter_open_in_the_middle_is_one_name() -> None:
	rows = 36
	level = np.zeros(400, np.float32)
	level[90:300] = 0.9
	letters = np.zeros(400, bool)
	letters[100:108] = letters[121:128] = True  # a "C": uneven at its top and bottom only
	letters[200:215] = letters[230:245] = True  # two names, one above the other
	assert _names(letters, level, rows) == [(100, 128), (200, 215), (230, 245)]


def test_only_keys_whose_bars_carry_names_count_as_named() -> None:
	# names printed on the white keys' bars only: the black keys' bars have none
	rows, n = 20, 1000
	named = np.zeros(n, bool)
	named[100:110] = named[300:310] = True
	white = (np.ones(n), None, [(100, 140, False), (300, 340, False)], named)
	black = (np.ones(n), None, [(500, 520, False), (700, 720, False)], np.zeros(n, bool))
	keyed = [white, black]
	assert _names_most(keyed, [True, False], rows)
	assert not _names_most(keyed, [False, True], rows)


def test_a_short_bar_without_a_name_is_not_a_note_where_bars_have_names() -> None:
	rows = 30  # a name's height
	letters = np.zeros(400, bool)
	letters[100:120] = True  # a short note under its name, which runs past the bar's top
	letters[205:230] = True  # a bar as short as its name
	assert not _nameless(110, 118, letters, rows)
	assert not _nameless(200, 210, letters, rows)
	# a marker falling past the keys: short, and no name on it
	assert _nameless(300, 310, letters, rows)
	# a long bar is kept even when its name was not seen
	assert not _nameless(300, 360, letters, rows)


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


def test_glow_between_the_bars_of_a_chord_is_found() -> None:
	# three bright bars, a key apart, with a darker, more saturated green glow between them
	bar, glow, back = (235, 245, 225), (30, 110, 40), (40, 30, 20)
	row = [back] * 4 + ([bar] * 8 + [glow] * 8) * 2 + [bar] * 8 + [back] * 4
	# a dark outline two cells wide inside the last bar is not a glow
	row[-8:-6] = [(90, 90, 80)] * 2
	bgr = np.array([row] * 3, np.uint8)
	lab = to_lab(bgr)
	d = np.linalg.norm(lab - to_lab(np.array([[back]], np.uint8)), axis=2)
	halo = _halo(lab, d, 8)[1]
	assert halo[12:20].all() and halo[28:36].all()  # the gaps
	assert not halo[4:12].any() and not halo[20:28].any()  # the bars
	assert not halo[-8:-6].any()  # the outline


def _notes(colors_pitches: list[tuple[tuple[int, int, int], int]]) -> list[Note]:
	return [Note(p, i * 0.25, i * 0.25 + 0.2, c) for i, (c, p) in enumerate(colors_pitches)]


def test_two_pale_shades_are_two_hands() -> None:
	rng = np.random.default_rng(3)
	white, green = (247, 244, 241), (219, 243, 236)  # BGR: white and a pale green (Suzume)
	notes = _notes([(white, int(p)) for p in rng.integers(64, 90, 60)] + [(green, int(p)) for p in rng.integers(40, 66, 40)])
	info: dict = {}
	assign_tracks(notes, Settings(), info)
	assert info['tracks'] == 'two shades'
	assert all(n.track == (1 if n.color == white else 0) for n in notes)


def test_black_keys_in_a_darker_shade_are_one_hand() -> None:
	rng = np.random.default_rng(4)
	blue, dark = (230, 160, 60), (196, 136, 51)  # a hand's colour, and 0.85 of it on black keys
	pitches = [int(p) for p in rng.integers(40, 90, 100)]
	notes = _notes([(dark if p % 12 in (1, 3, 6, 8, 10) else blue, p) for p in pitches])
	assert _by_shade(notes, {}) is None


def test_hands_follow_a_change_of_colours() -> None:
	# pink left and yellow right hand for 20 s, then mint left and white right; in between, the
	# left hand plays alone for a while (a pause is not a change of colours)
	rng = np.random.default_rng(5)
	pink, yellow, mint, white = (150, 110, 235), (60, 190, 240), (170, 225, 140), (240, 245, 240)
	notes = []
	for i in range(240):
		t = i * 0.15
		left = i % 2 == 0 or 8 <= t < 11
		color = (pink if left else yellow) if t < 20 else (mint if left else white)
		pitch = int(rng.integers(40, 58) if left else rng.integers(64, 84))
		notes.append(Note(pitch, t, t + 0.12, color))
	info: dict = {}
	assign_tracks(notes, Settings(), info)
	assert info['tracks'] == 'colours change 1 times'
	assert all(n.track == (0 if n.pitch < 60 else 1) for n in notes)


def _lit(dark_rows: list[tuple[int, int]], n: int = 200) -> _Lit:
	"""One key's lights, a frame every 8 rows, dark in the given rows and lit elsewhere."""
	rows = np.arange(0, n, 8.0)
	dark = np.zeros((len(rows), 1), bool)
	for a, b in dark_rows:
		dark[(rows >= a) & (rows < b), 0] = True
	return _Lit(rows, dark, ~dark, np.array([True]), 8.0)


def test_a_key_going_dark_cuts_its_bar() -> None:
	# two bars of a key run into each other: the line between them is too faint to cut them
	# (a note name's outline looks the same), but the key goes dark there
	level = np.ones(200)
	level[98:102] = 0.6
	pieces = _cut_where_dark(0, 200, False, 0, _lit([(95, 105)]), level, 4)
	assert [(a, b) for a, b, _ in pieces] == [(0, 98), (102, 200)]
	assert [joined for *_, joined in pieces] == [False, True]
	# no dimmer rows where the key is dark: a hand over the key, not a gap between two bars
	assert len(_cut_where_dark(0, 200, False, 0, _lit([(95, 105)]), np.ones(200), 4)) == 1
	# dark at the bar's ends: the key lights a little after its bar starts and before it ends
	assert len(_cut_where_dark(0, 200, False, 0, _lit([(0, 10), (190, 200)]), level, 4)) == 1


def test_key_lights_are_used_only_where_they_follow_the_bars() -> None:
	rng = np.random.default_rng(6)
	step, keys, rows = 0.004, 12, 15000
	states = np.zeros((rows, keys), bool)
	for k in range(keys):
		for start in rng.integers(0, rows - 300, 25):
			states[start : start + rng.integers(40, 300), k] = True
	times = np.arange(0, rows * step, 1 / 30)
	at = np.clip(np.round(times / step).astype(int), 0, rows - 1)
	unlit, lit = np.array([235, 235, 235], np.uint8), np.array([80, 200, 90], np.uint8)

	def roll(colors: np.ndarray) -> Roll:
		blank = np.zeros((rows, 1, 3), np.uint8)
		return Roll(step, 0.0, blank, np.full(rows, 9), np.arange(2.0), Lights(times, colors))

	# the keys light 3 frames before the bars reach them: found and allowed for
	early = np.clip(np.round((times + 0.1) / step).astype(int), 0, rows - 1)
	follows = np.where(states[early][..., None], lit, unlit)
	info: dict = {}
	found = _key_lights(roll(follows), states, info)
	assert found is not None and info['lights'] > 0.95
	assert abs(np.median(found.rows - at) - 0.1 / step) <= 2
	# hands over the keys: lights that come and go regardless of the bars are not used
	random = np.where(rng.random((len(times), keys, 1)) < 0.3, lit, unlit)
	assert _key_lights(roll(random), states, {}) is None


def _lights(lit: np.ndarray) -> _Lit:
	"""Lights of one key, a frame every 8 rows: lit, dark or neither (`lit`: 1, 0 or 0.5)."""
	return _Lit(np.arange(len(lit)) * 8.0, (lit == 0)[:, None], (lit == 1)[:, None], np.array([True]), 8.0)


def test_bars_a_lit_key_runs_across_are_one_note() -> None:
	# 30 repeats, each with the key going dark between its bars: the keys are let go between
	# repeats in this video. Then a bar cut in two where the key stays lit all along.
	lit = np.ones(400)
	bars = []
	for i in range(30):
		bars.append((i * 80, i * 80 + 76, i > 0))
		lit[(i * 80 + 76) // 8 + 1] = 0
	bars += [(2400, 2500, False), (2501, 2700, True)]
	pieces = [list(bars)]
	info: dict = {}
	_rejoin_lit(pieces, _lights(lit), 125, info)
	assert info['released'] > 0.9 and len(pieces[0]) == 31 and pieces[0][-1][:2] == (2400, 2700)
	# but not where the bar after the cut starts with a name: a note struck again just as the
	# last one ends, when the key may not go dark
	letters = np.zeros(2800, bool)
	letters[2501:2520] = True
	pieces = [list(bars)]
	_rejoin_lit(pieces, _lights(lit), 125, {}, [letters], 30)
	assert len(pieces[0]) == 32
	# nor in a video whose keys stay lit when struck again
	pieces = [list(bars)]
	_rejoin_lit(pieces, _lights(np.ones(400)), 125, info := {})
	assert len(pieces[0]) == 32 and info['released'] == 0.0


def test_a_lit_key_finds_a_short_note_its_bars_hide() -> None:
	# a very short bar mostly hidden under its name: too dim to count as a bar, but its key
	# lights up for three frames, away from the key's other bars
	n = 300
	level = np.zeros(n)
	level[150:172] = 0.5
	states = np.zeros((n, 2), bool)
	states[:100, 0] = True  # the key's last bar ends well before
	lit = np.full(n // 8, 0.0)
	lit[: 100 // 8] = 1
	lit[150 // 8 : 172 // 8 + 1] = 1
	cover, own = np.ones((2, 4)), np.arange(4)
	found = _lit_short(0, states, level, _lights(lit), cover, own, 4)
	assert found[152:170].all() and found.sum() <= 24 and states[152:170, 0].all()
	# not where another key's bar is on over its cells (its light is that bar's glow)
	states = np.zeros((n, 2), bool)
	states[:100, 0] = True
	states[140:180, 1] = True
	assert not _lit_short(0, states, level, _lights(lit), cover, own, 4).any()
	# nor in a gap between two of its own bars, where its name hides part of one
	states = np.zeros((n, 2), bool)
	states[100:148, 0] = states[174:260, 0] = True
	lit[100 // 8 : 260 // 8] = 1
	assert not _lit_short(0, states, level, _lights(lit), cover, own, 4).any()


def test_notes_say_why_they_may_be_wrong() -> None:
	level = np.full(200, 0.9)
	level[150:190] = 0.3  # a faint bar
	lights = _lit([(60, 64)])  # the key dark between two bars
	none = (None, None)
	assert _doubts(0, 10, 60, level, none, {10}, set(), lights, 0.004) == ''
	assert _doubts(0, 64, 120, level, none, {64}, {(0, 64)}, lights, 0.004) == 'split'
	assert _doubts(0, 10, 120, level, none, {10, 64}, set(), lights, 0.004) == 'joined'
	assert _doubts(0, 150, 190, level, none, {150}, set(), lights, 0.004) == 'faint'
	unlit = _lit([(0, 200)])
	# short, or found by its printed name only: in doubt unless the key lit up with it
	by_name = np.zeros(200, bool)
	by_name[10:20] = True
	assert _doubts(0, 10, 20, level, none, {10}, set(), unlit, 0.004) == 'short'
	assert _doubts(0, 10, 20, level, (by_name, None), {10}, set(), unlit, 0.004) == 'label,short'
	assert _doubts(0, 10, 20, level, none, {10}, set(), lights, 0.004) == ''
	assert _doubts(0, 10, 20, level, (by_name, None), {10}, set(), lights, 0.004) == ''
	by_light = np.zeros(200, bool)
	by_light[30:50] = True
	assert _doubts(0, 30, 50, level, (None, by_light), {30}, set(), lights, 0.004) == 'light'
	assert _doubts(0, 10, 60, level, none, {10}, set(), unlit, 0.004) == 'unlit'
