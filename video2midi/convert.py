"""The whole conversion: video file in, MIDI file out.

1. scene.analyse looks over the video: the keyboard, how fast the bars fall, and the rows
   above the keyboard where they can be seen clearly.
2. roll.build_roll reads every frame and rebuilds the piano roll from the falling bars.
3. notes.detect reads the notes off the roll; notes.assign_tracks splits them into hands.
4. tempo.timing finds beats and bars, and midi.write_midi writes the file.
"""

from __future__ import annotations

import copy
import os
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import cv2
import numpy as np

from .debug import draw_keyboard, draw_piano_roll
from .keyboard import Keyboard, KeyboardNotFoundError
from .midi import write_midi
from .notes import Note, Settings, assign_tracks, detect
from .pedal import pedal
from .roll import build_roll
from .scene import Scene, analyse
from .tempo import TempoMap, timing
from .video import Video

if TYPE_CHECKING:
	from collections.abc import Callable

	from .preview import LivePreview


@dataclass
class Options:
	start: float = 0.0
	end: float | None = None
	keyboard_rows: tuple[int, int] | None = None
	octave_shift: int = 0
	bpm: float | None = None  # fixed tempo; None finds it in the music
	tempo_changes: bool = True  # follow tempo changes (when finding the tempo)
	grid: str = 'off'  # snap notes to this grid ('1/16' etc.); 'off' keeps the times they were played at
	trim: bool = True  # start the file at the first note rather than at the start of the video
	pedal: bool = False  # add a pedal that changes with the harmony
	debug_dir: str | None = None
	settings: Settings = field(default_factory=Settings)


@dataclass
class Result:
	notes: list[Note]  # as written to the file
	keyboard: Keyboard
	info: dict
	duration: float = 0.0  # of the part of the video read
	tempo: TempoMap = field(default_factory=lambda: TempoMap.constant(120.0))
	offset: float = 0.0  # video time of the file's time 0


class Cancelled(Exception):
	"""Raise from a progress callback to stop a conversion."""


class NoBarsError(KeyboardNotFoundError):
	"""The keyboard is there but no falling bars were seen above it."""


_scenes: dict[tuple, Scene] = {}  # the last few analyses, so converting after a search does not redo it


def _analyse(
	video: Video,
	start: float,
	end: float | None,
	rows: tuple[int, int] | None,
	progress: Callable[[float], None] | None = None,
) -> Scene:
	try:
		key: tuple | None = (os.path.abspath(video.path), os.path.getmtime(video.path), start, end, rows)
	except OSError:
		key = None
	if key is not None and key in _scenes:
		return copy.copy(_scenes[key])
	scene = analyse(video, start, end, rows, progress)
	if key is not None:
		while len(_scenes) >= 4:
			_scenes.pop(next(iter(_scenes)))
		_scenes[key] = scene
	return copy.copy(scene)


def locate_keyboard(
	video: Video, options: Options, progress: Callable[[float], None] | None = None
) -> tuple[Keyboard, np.ndarray]:
	"""Find the keyboard, returning it and the clean picture it was found in. progress, if
	given, is called with the fraction done."""
	scene = _analyse(video, options.start, options.end, options.keyboard_rows, progress)
	return scene.keyboard, scene.image


def track_names(notes: list[Note]) -> list[str]:
	tracks = sorted({n.track for n in notes})
	if len(tracks) <= 1:
		return ['Piano']
	if len(tracks) == 2:
		return ['Left hand', 'Right hand']
	names = []
	for t in tracks:
		b, g, r = np.median([n.color for n in notes if n.track == t], axis=0).astype(int)
		names.append(f'Track {t + 1} (#{r:02x}{g:02x}{b:02x})')
	return names


def convert(
	path: str,
	output: str,
	options: Options | None = None,
	log: Callable[[str], None] = print,
	progress: Callable[[float], None] | None = None,
	keyboard: tuple[Keyboard, np.ndarray] | None = None,
	live: LivePreview | None = None,
	notes_found: Callable[[], None] | None = None,
) -> Result:
	"""Convert one video. `keyboard` is a keyboard the user checked (from `locate_keyboard`,
	maybe moved by hand); `live` is kept up to date while the video is read; `notes_found`
	is called when only the hands, the tempo and the file are left."""
	options = options or Options()
	with Video(path) as video:
		log(f'{os.path.basename(path)}: {video.width}x{video.height}, {video.fps:.2f} fps, {video.duration:.1f} s')
		scene = _analyse(video, options.start, options.end, options.keyboard_rows)
		if keyboard is not None:
			kb_given, _image = keyboard
			if kb_given.top != scene.keyboard.top or len(kb_given.keys) != len(scene.keyboard.keys):
				# the keyboard was found elsewhere: look for the bars above where it is
				scene = _analyse(video, options.start, options.end, (kb_given.top - 4, kb_given.bottom + 4))
		kb = scene.keyboard.shifted(options.octave_shift)
		scene.keyboard = kb
		blacks = sum(k.black for k in kb.keys)
		log(
			f'keyboard: rows {kb.top}-{kb.bottom}, {len(kb.keys) - blacks} white + {blacks} black keys, '
			f'{kb.keys[0].name}..{kb.keys[-1].name}'
			+ ('' if kb.confidence >= 0.9 else f' (low confidence {kb.confidence:.0%})'),
		)
		if options.debug_dir:
			os.makedirs(options.debug_dir, exist_ok=True)
			cv2.imwrite(os.path.join(options.debug_dir, 'keyboard.png'), draw_keyboard(scene.image, kb, scene.band))
		if scene.speed <= 0:
			msg = 'no falling bars found above the keyboard'
			raise NoBarsError(msg)
		log(f'falling bars: {scene.speed:.0f} pixels per second, seen in rows {scene.band[0]}-{scene.band[1]}')
		end = min(options.end, video.duration) if options.end is not None else video.duration
		if live is not None:
			live.begin(kb, scene, options.start, end)
		roll = build_roll(video, scene, kb, options.start, options.end, progress, live.add if live is not None else None)
		if live is not None:
			live.finish()

	info: dict = {'speed': round(scene.speed, 1), 'band': scene.band, 'hit': scene.hit, 'fps': scene.fps}
	notes = detect(roll, kb, options.settings, info)
	if notes_found is not None:
		notes_found()
	# notes start when their bar reaches the keys; keep only what lies in the part asked for
	notes = [n for n in notes if n.end > options.start and n.start < end]
	notes = assign_tracks(notes, options.settings, info)
	notes, tempo, offset = timing(notes, options.bpm, options.tempo_changes, options.grid, options.trim)
	names = track_names(notes)
	write_midi(
		output,
		notes,
		tempo,
		track_names=names,
		pedal=pedal(notes, tempo) if options.pedal else (),
	)

	tracks = sorted({n.track for n in notes})
	summary = ', '.join(f'{names[i]}: {sum(n.track == t for n in notes)}' for i, t in enumerate(tracks))
	log(f'{len(notes)} notes ({summary}) -> {output}')
	changes = f', {len(tempo.bpms) - 1} tempo changes' if len(tempo.bpms) > 1 else ''
	log(
		f'tempo {tempo.bpm:g} BPM{changes}'
		+ (f'; notes snapped to {options.grid} notes' if options.grid != 'off' else '')
		+ (f'; the file starts at {offset:.2f} s of the video' if offset >= 0.005 else '')
		+ (f'; the file starts {-offset:.2f} s before the video, on a beat' if offset <= -0.005 else ''),
	)
	duration = end - options.start
	if options.debug_dir and notes:
		roll_img = draw_piano_roll(notes, max(n.end for n in notes), kb.keys[0].note, kb.keys[-1].note)
		cv2.imwrite(os.path.join(options.debug_dir, 'notes.png'), roll_img)
		with open(os.path.join(options.debug_dir, 'info.txt'), 'w', encoding='utf-8') as f:
			for k, v in info.items():
				f.write(f'{k}: {v}\n')
	return Result(notes, kb, info, duration, tempo, offset)


__all__ = ['Cancelled', 'NoBarsError', 'Options', 'Result', 'Scene', 'convert', 'locate_keyboard', 'track_names']
