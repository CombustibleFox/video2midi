from __future__ import annotations

import os
import sys
from dataclasses import replace

import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from synth import Scene, layout, random_notes, render

from video2midi import Options, Settings, convert
from video2midi.cli import main, parse_time
from video2midi.keyboard import find_keyboard, note_name, parse_note
from video2midi.midi import read_midi, write_midi
from video2midi.notes import Note


def run(scene: Scene, tmp_path, options: Options | None = None):
	video = str(tmp_path / 'video.mp4')
	render(scene, video)
	return convert(video, str(tmp_path / 'out.mid'), options, log=lambda _: None)


def in_video(result) -> list[Note]:
	"""The notes at their video times (the file starts at the first note)."""
	return [replace(n, start=n.start + result.offset, end=n.end + result.offset) for n in result.notes]


def hidden(scene: Scene) -> set[tuple[int, float]]:
	"""Black keys' notes struck while a white key beside them is held by the same hand: their
	bar starts on top of that key's bar, in only a slightly darker shade, and may not be seen.
	(The bars are all the converter reads; a key lighting up is not used.)"""
	keys = layout(scene)
	out = set()
	for p, s, _e, tr in scene.notes:
		if keys[p][2] and any(
			abs(q - p) == 1 and not keys[q][2] and qt == tr and qs < s < qe for q, qs, qe, qt in scene.notes
		):
			out.add((p, s))
	return out


def assert_matches(
	found: list[Note], expected: list[tuple[int, float, float, int]], fps: float, may_miss: set | None = None
) -> None:
	tol = 1.5 / fps
	unmatched = list(found)
	for pitch, start, end, _ in expected:
		hit = next(
			(n for n in unmatched if n.pitch == pitch and abs(n.start - start) <= tol and abs(n.end - end) <= tol), None
		)
		if hit is None and may_miss and (pitch, start) in may_miss:
			continue
		assert hit is not None, f'missed {note_name(pitch)} {start:.3f}-{end:.3f}'
		unmatched.remove(hit)
	assert not unmatched, f'extra notes: {[(n.pitch, round(n.start, 3), round(n.end, 3)) for n in unmatched]}'


def tracks_follow_hands(found: list[Note], expected: list[tuple[int, float, float, int]]) -> bool:
	lookup = {(p, round(s, 2)): tr for p, s, _, tr in expected}
	pairs = {(lookup.get((n.pitch, round(n.start, 2))), n.track) for n in found}
	pairs.discard((None, 0))
	pairs.discard((None, 1))
	return len(pairs) == len({a for a, _ in pairs}) == len({b for _, b in pairs})


def test_full_keyboard_two_hands(tmp_path) -> None:
	scene = Scene()
	scene.notes = random_notes(scene, 60)
	result = run(scene, tmp_path)
	keys = result.keyboard.keys
	assert (keys[0].name, keys[-1].name, len(keys)) == ('A0', 'C8', 88)
	may_miss = hidden(scene)
	assert len(may_miss) <= 1
	assert_matches(in_video(result), scene.notes, scene.fps, may_miss)
	assert len({n.track for n in result.notes}) == 2
	assert tracks_follow_hands(in_video(result), scene.notes)
	midi = read_midi(str(tmp_path / 'out.mid'))
	assert len(scene.notes) - len(may_miss) <= len(midi) <= len(scene.notes)


def test_cropped_keyboard_with_glow_watermark_and_particles(tmp_path) -> None:
	# Zoomed in: ~30 white keys across the frame, cut off mid-key at both edges.
	scene = Scene(lowest_white=36, white_keys=32, x_offset=-17, glow=True, particles=True, watermark=True, noise=4)
	scene.width = 960
	scene.notes = random_notes(scene, 50, seed=3)
	result = run(scene, tmp_path)
	assert_matches(in_video(result), scene.notes, scene.fps, hidden(scene))
	c4 = next(k for k in result.keyboard.keys if k.note == 60)
	assert 960 / 32 * 14 - 17 < (c4.x0 + c4.x1) / 2 < 960 / 32 * 15 - 17


def test_one_colour_with_split_and_intro(tmp_path) -> None:
	scene = Scene(hand_colors=((200, 230, 100), (200, 230, 100)), intro=2.0, duration=7.0, fps=25)
	scene.notes = random_notes(scene, 40, seed=5)
	options = Options(settings=Settings(split_at=60))
	result = run(scene, tmp_path, options)
	assert_matches(in_video(result), scene.notes, scene.fps)
	assert all(n.track == (n.pitch >= 60) for n in result.notes)


def test_long_intro_falls_back_to_single_frames(tmp_path) -> None:
	scene = Scene(intro=5.0, duration=8.0, white_keys=36, lowest_white=36)
	scene.notes = random_notes(scene, 15, seed=7, repeats=0)
	result = run(scene, tmp_path)
	assert (result.keyboard.keys[0].name, result.keyboard.keys[-1].name) == ('C2', 'C7')
	assert_matches(in_video(result), scene.notes, scene.fps)


def test_chord_with_keys_struck_again_starts_together(tmp_path) -> None:
	# Chords where some keys were already held: their bars follow on with no gap, told apart by
	# the bars' outlines (the keys themselves only go dark for two frames). Every note of the
	# chord must still start with the chord.
	scene = Scene(duration=6.0, restrike_dark=2, bar_outline=True)
	f = 1 / scene.fps
	scene.notes = [
		(46, 0.5, 1.5, 0),
		(70, 0.5, 1.5, 1),
		(46, 1.5, 2.5, 0),  # struck again with the chord
		(70, 1.5, 3.0, 1),  # struck again with the chord
		(65, 1.5, 3.0, 1),
		(73, 1.5, 3.0, 1),
		(77, 1.5, 3.0, 1),
		(34, 1.5, 2.5, 0),
		(46, 2.5, 3.0, 0),  # and again
		(53, 3.5, 4.0 + 10 * f, 0),
		(53, 4.0 + 15 * f, 4.8, 0),  # a real rest before this one
	]
	result = run(scene, tmp_path)
	assert_matches(in_video(result), scene.notes, scene.fps)
	chord = [n for n in in_video(result) if abs(n.start - 1.5) < 0.1]
	assert len(chord) == 6
	assert max(n.start for n in chord) - min(n.start for n in chord) < 0.5 * f
	rest = next(n for n in in_video(result) if n.pitch == 53 and n.start > 4.0)
	assert abs(rest.start - (4.0 + 15 * f)) < 0.5 * f


def test_low_contrast_lit_colour(tmp_path) -> None:
	# Pale lit colour on grey keys, like many "glow" style renderers.
	scene = Scene(white=(200, 200, 200), hand_colors=((190, 230, 170), (190, 230, 170)), glow=True, noise=3)
	scene.notes = random_notes(scene, 40, seed=11)
	result = run(scene, tmp_path)
	assert_matches(in_video(result), scene.notes, scene.fps)


def test_midi_roundtrip(tmp_path) -> None:
	notes = [Note(60, 0.0, 0.5, track=0), Note(64, 0.25, 1.0, track=1), Note(60, 0.5, 0.75, track=0)]
	path = str(tmp_path / 'x.mid')
	write_midi(path, notes, 90)
	back = read_midi(path)
	assert [(p, round(s, 3), round(e, 3), t) for p, s, e, t in back] == [
		(60, 0.0, 0.5, 1),
		(60, 0.5, 0.75, 1),
		(64, 0.25, 1.0, 2),
	]


def test_parsers() -> None:
	assert parse_note('C4') == 60
	assert parse_note('A0') == 21
	assert parse_note('c#3') == 49
	assert parse_note('Bb2') == 46
	assert parse_note('72') == 72
	assert parse_time('1:15') == 75
	assert parse_time('12.5') == 12.5


def test_cli(tmp_path, capsys) -> None:
	scene = Scene(duration=4.0)
	scene.notes = random_notes(scene, 10, seed=2, repeats=0)
	video = str(tmp_path / 'clip.mp4')
	render(scene, video)
	assert main([video, '--debug', str(tmp_path / 'dbg')]) == 0
	assert os.path.exists(tmp_path / 'clip.mid')
	assert os.path.exists(tmp_path / 'dbg' / 'keyboard.png')
	assert '10 notes' in capsys.readouterr().out


def test_note_names_printed_on_the_white_keys_are_not_a_keyboard(tmp_path) -> None:
	# Some tutorials print each white key's name near its bottom: dark marks in a row along the
	# white keys, which look like a long keyboard of tiny keys, unless no keyboard may have more
	# keys than MIDI has notes.
	video = str(tmp_path / 'letters.mp4')
	render(Scene(width=1280, height=720, duration=0.2, key_letters=True, falling=False), video)
	ok, frame = cv2.VideoCapture(video).read()
	assert ok
	kb = find_keyboard(frame)
	assert len(kb.keys) == 88
	assert kb.keys[0].note == 21


def test_no_keyboard(tmp_path) -> None:
	video = str(tmp_path / 'blank.mp4')
	render(Scene(intro=99, duration=2.0), video)
	assert main([video]) == 1


@pytest.mark.parametrize('sensitivity', [0.7, 1.5])
def test_sensitivity_still_clean_on_clear_video(tmp_path, sensitivity: float) -> None:
	scene = Scene(duration=5.0)
	scene.notes = random_notes(scene, 20, seed=13)
	result = run(scene, tmp_path, Options(settings=Settings(sensitivity=sensitivity)))
	assert_matches(in_video(result), scene.notes, scene.fps)
	assert np.isfinite([n.start for n in result.notes]).all()


def test_gui_finds_keyboard_and_converts(tmp_path) -> None:
	tk = pytest.importorskip('tkinter')
	try:
		root = tk.Tk()
	except tk.TclError:
		pytest.skip('no display')
	import time  # noqa: PLC0415

	from video2midi.gui import App  # noqa: PLC0415

	scene = Scene(duration=4.0)
	scene.notes = random_notes(scene, 10, seed=4, repeats=0)
	video = str(tmp_path / 'clip.mp4')
	render(scene, video)
	try:
		root.withdraw()
		app = App(root, [video])
		item = next(iter(app.items.values()))

		def pump(done, timeout: float = 60) -> None:
			end = time.time() + timeout
			while not done() and time.time() < end:
				root.update()
				time.sleep(0.02)
			root.update()

		pump(lambda: not item.searching)
		assert item.keyboard is not None
		assert len(item.keyboard.keys) == 88
		app.start_convert()
		pump(lambda: not app._busy() and item.result is not None)
		assert item.result is not None
		assert len(item.result.notes) == 10
		assert os.path.exists(tmp_path / 'clip.mid')
	finally:
		root.destroy()


def test_memory_is_handed_back_after_a_step() -> None:
	from video2midi.memory import release

	release()  # whatever the platform, it must not fail
