"""Hard cases of telling bars apart, drawn straight onto a piano roll (no video, so they are quick)."""

from __future__ import annotations

import os
import sys

import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from synth import Scene, layout, render

from video2midi.keyboard import find_keyboard
from video2midi.notes import Note, Settings, _dimmest_bars, assign_tracks, detect
from video2midi.roll import Roll, build_roll
from video2midi.scene import analyse
from video2midi.video import Video

SPEED = 250.0  # pixels per second: a row of the roll is a pixel, 4 ms
BACKGROUND = (28, 26, 24)
BLUE, GREEN = (235, 170, 60), (90, 210, 110)
ZOOM = 4  # the roll is drawn larger and shrunk, as real bars fall between its rows and cells


@pytest.fixture(scope='module')
def keyboard(tmp_path_factory):
	path = str(tmp_path_factory.mktemp('keys') / 'keys.mp4')
	render(Scene(duration=0.2, noise=0), path)
	with Video(path) as video:
		return find_keyboard(video.sample(1)[0])


class Drawing:
	"""Bars drawn on a roll: seconds along the rows, pixels of the video across."""

	def __init__(self, kb, seconds: float = 8.0) -> None:
		self.kb = kb
		self.scene = Scene()
		self.keys = layout(self.scene)
		self.seconds = seconds
		self.img = np.full((int(seconds * SPEED) * ZOOM, self.scene.width * ZOOM, 3), BACKGROUND, np.uint8)
		self.ww = self.scene.width / self.scene.white_keys

	def bar(
		self, pitch: int, start: float, end: float, color: tuple, radius: float = 0.0, line: float = 0.0, hollow: bool = False
	):
		"""`radius` of the corners in white keys' widths, `line`: brightness of the outline"""
		x0, x1, black = self.keys[pitch]
		inset = 0 if black else 1
		if black:
			color = tuple(int(0.75 * c) for c in color)
		a = np.array([(x0 + inset) * ZOOM, start * SPEED * ZOOM])
		b = np.array([(x1 - inset) * ZOOM, end * SPEED * ZOOM])
		r = radius * self.ww * ZOOM
		t = np.linspace(0, np.pi / 2, 6)
		corners = ((b[0] - r, b[1] - r, 0), (a[0] + r, b[1] - r, 1), (a[0] + r, a[1] + r, 2), (b[0] - r, a[1] + r, 3))
		shape = [
			np.stack([x + r * np.cos(t + q * np.pi / 2), y + r * np.sin(t + q * np.pi / 2)], axis=1) for x, y, q in corners
		]
		shape = [np.round(np.concatenate(shape)).astype(np.int32)]
		if not hollow:
			cv2.fillPoly(self.img, shape, color)
		if line:
			cv2.polylines(self.img, shape, True, tuple(int(line * c) for c in color), 2 * ZOOM)

	def detect(self, **info):
		edges = [x for k in self.kb.keys if not k.black for x in np.linspace(k.x0, k.x1, 9)[:-1]]
		edges = np.array([*edges, next(k.x1 for k in reversed(self.kb.keys) if not k.black)])
		n = int(self.seconds * SPEED)
		rows = cv2.resize(self.img, (self.img.shape[1], n), interpolation=cv2.INTER_AREA).astype(np.float32)
		cols = np.round(edges * ZOOM).astype(int)
		cells = np.stack([rows[:, a:b].mean(axis=1) for a, b in zip(cols[:-1], cols[1:])], axis=1)
		noise = np.random.default_rng(0).normal(0, 0.4, cells.shape)
		roll = Roll(1 / SPEED, 0.0, np.clip(np.round(cells + noise), 0, 255).astype(np.uint8), np.full(n, 30), edges)
		return detect(roll, self.kb, Settings(), {'speed': SPEED, **info})


def starts(notes: list[Note], pitch: int) -> list[float]:
	return [round(n.start, 1) for n in notes if n.pitch == pitch]


REPEATS = [round(1 + 0.4 * i, 1) for i in range(12)]


def test_repeats_told_apart_by_their_rounded_corners_alone(keyboard) -> None:
	# no outline and no gap: only the corners of the bars show where one ends and the next starts
	drawing = Drawing(keyboard)
	for s in REPEATS:
		drawing.bar(60, s, s + 0.4, BLUE, radius=0.2)
	drawing.bar(67, 1.0, 5.0, GREEN, radius=0.2)  # a held note stays whole
	notes = drawing.detect()
	assert starts(notes, 60) == REPEATS
	assert starts(notes, 67) == [1.0]


def test_repeats_told_apart_by_a_faint_line(keyboard) -> None:
	drawing = Drawing(keyboard)
	for s in REPEATS:
		drawing.bar(60, s, s + 0.4, (110, 80, 45), line=0.75)
	assert starts(drawing.detect(), 60) == REPEATS


def test_repeats_of_hollow_bars(keyboard) -> None:
	# drawn as outlines only: the line between two bars is brighter than their insides, not darker
	drawing = Drawing(keyboard)
	for s in REPEATS:
		drawing.bar(60, s, s + 0.4, BLUE, radius=0.15, line=1.0, hollow=True)
		drawing.bar(78, s, s + 0.3, GREEN, radius=0.15, line=1.0, hollow=True)  # narrow, a black key's
	notes = drawing.detect()
	assert starts(notes, 60) == REPEATS
	assert starts(notes, 78) == REPEATS
	# and their colour is the outline's, not the background inside it
	assert len({n.track for n in assign_tracks(notes, Settings())}) == 2


def test_a_dark_hand_beside_a_bright_one(keyboard) -> None:
	# the widest valley in brightness lies between the two hands, not between background and bars
	drawing = Drawing(keyboard)
	for s in REPEATS:
		for p in (72, 76, 79, 84):
			drawing.bar(p, s, s + 0.3, (120, 255, 150))
	drawing.bar(46, 1.0, 1.6, (130, 85, 30))
	drawing.bar(49, 3.0, 3.6, (130, 85, 30))
	notes = drawing.detect()
	assert starts(notes, 46) == [1.0]
	assert starts(notes, 49) == [3.0]


def test_a_hand_that_seldom_plays_keeps_its_track() -> None:
	notes = [Note(60 + i % 12, 0.2 * i, 0.2 * i + 0.1, GREEN) for i in range(90)]
	notes += [Note(40, 2.0 * i, 2.0 * i + 0.5, BLUE) for i in range(9)]
	assign_tracks(notes, Settings())
	assert {n.track for n in notes if n.pitch == 40} == {0}
	assert {n.track for n in notes if n.pitch >= 60} == {1}


def test_speed_and_times_are_exact(tmp_path) -> None:
	# 1% off in speed is several pixels by the top of the picture, which blurs the lines between bars
	scene = Scene(duration=8.0, speed=0.35, bar_outline=True)
	rng = np.random.default_rng(2)
	scene.notes = [(int(p), 0.5 + 0.1 * i, 0.9 + 0.1 * i, 1) for i, p in enumerate(rng.permutation(np.arange(36, 96)))]
	path = str(tmp_path / 'v.mp4')
	render(scene, path)
	with Video(path) as video:
		found = analyse(video)
		notes = detect(build_roll(video, found, found.keyboard), found.keyboard, Settings(), {'speed': found.speed})
	assert found.speed == pytest.approx(scene.speed * scene.height, rel=0.003)
	late = [n.start - s for n in notes for p, s, _, _ in scene.notes if n.pitch == p]
	assert len(late) >= 58
	assert abs(float(np.median(late))) < 0.006


def test_a_soft_picture_behind_the_bars_is_no_bar(keyboard) -> None:
	drawing = Drawing(keyboard)
	soft = np.random.default_rng(4).uniform(0, 25, (10, 8, 3)).astype(np.float32)
	h, w = drawing.img.shape[:2]
	soft = np.clip(cv2.resize(soft, (w, h), interpolation=cv2.INTER_CUBIC), 0, 25)
	drawing.img = np.clip(drawing.img + soft, 0, 255).astype(np.uint8)
	for s in REPEATS:
		for p in (48, 60, 67, 78):
			drawing.bar(p, s, s + 0.3, BLUE)
	notes = drawing.detect()
	assert {p: starts(notes, p) for p in (48, 60, 67, 78)} == dict.fromkeys((48, 60, 67, 78), REPEATS)
	assert len(notes) == 4 * len(REPEATS)


def test_bright_letters_do_not_cut_a_bar(keyboard) -> None:
	# letters brighter than the bar, wider than it: the bar between their strokes is no notch
	drawing = Drawing(keyboard)
	x0, x1, _ = drawing.keys[63]
	for s in REPEATS[::2]:
		drawing.bar(63, s, s + 0.6, (90, 120, 70), radius=0.1)
		for i in (6, 15):  # two strokes of a letter, in pixels above the start of the bar
			y = int(s * SPEED + i) * ZOOM
			cv2.rectangle(drawing.img, (int((x0 - 2) * ZOOM), y), (int((x1 + 2) * ZOOM), y + 2 * ZOOM), (250, 250, 250), -1)
	assert starts(drawing.detect(), 63) == REPEATS[::2]


def test_only_bars_count_as_the_dimmest_kind_of_bar() -> None:
	def roll() -> np.ndarray:
		d = np.abs(np.random.default_rng(0).normal(0, 1, (4000, 200))).astype(np.float32)
		d[:, 100:108] = d[:, 140:148] = 80  # bright bars
		return d

	dim = roll()
	dim[1000:2500, 40:48] = 30  # a darker hand's bar
	assert _dimmest_bars(dim, 45.0) == pytest.approx(30, abs=2)
	soft = roll()
	soft[:, :90] += 20 * np.exp(-(((np.arange(90) - 45) / 18.0) ** 2))  # a patch of light behind the bars
	assert _dimmest_bars(soft, 45.0) is None
	outlined = roll()
	for r in range(0, 4000, 40):
		outlined[r : r + 3, 100:108] = outlined[r : r + 3, 140:148] = 25  # the lines between bright bars
	assert _dimmest_bars(outlined, 45.0) is None


def test_very_dim_bars_are_seen_falling(tmp_path) -> None:
	scene = Scene(duration=8.0, hand_colors=((75, 47, 20), (25, 72, 36)), noise=1)
	scene.notes = [(48 + 2 * (i % 12), 0.6 + 0.3 * i, 0.8 + 0.3 * i, int(i % 12 > 5)) for i in range(22)]
	path = str(tmp_path / 'v.mp4')
	render(scene, path)
	with Video(path) as video:
		assert analyse(video).speed == pytest.approx(scene.speed * scene.height, rel=0.01)
