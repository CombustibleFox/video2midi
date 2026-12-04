"""The whole conversion: video file in, MIDI file out."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import cv2
import numpy as np

from .debug import draw_keyboard, draw_piano_roll
from .keyboard import Keyboard, KeyboardNotFoundError, find_keyboard
from .midi import write_midi
from .notes import Note, Settings, detect, extract
from .video import Video

if TYPE_CHECKING:
	from collections.abc import Callable


@dataclass
class Options:
	start: float = 0.0
	end: float | None = None
	keyboard_rows: tuple[int, int] | None = None
	octave_shift: int = 0
	bpm: float = 120.0
	debug_dir: str | None = None
	settings: Settings = field(default_factory=Settings)


@dataclass
class Result:
	notes: list[Note]
	keyboard: Keyboard
	info: dict
	duration: float = 0.0


class Cancelled(Exception):
	"""Raise from a progress callback to stop a conversion."""


def locate_keyboard(video: Video, options: Options) -> tuple[Keyboard, np.ndarray]:
	"""Find the keyboard, returning it and the clean image it was found in.

	The per-pixel median of frames spread through the video wipes out falling
	notes and effects. If that fails (long intro, keyboard that is hidden part
	of the time) fall back to individual frames and use the layout most of them
	agree on.
	"""
	frames = video.sample(48, options.start, options.end)
	if not frames:
		msg = 'could not read any frames'
		raise KeyboardNotFoundError(msg)
	median = np.median(np.stack(frames), axis=0).astype(np.uint8)
	try:
		kb = find_keyboard(median, options.keyboard_rows)
		if kb.confidence >= 0.9:
			return kb, median
	except KeyboardNotFoundError:
		pass

	found: list[tuple[Keyboard, np.ndarray]] = []
	for frame in frames:
		try:
			found.append((find_keyboard(frame, options.keyboard_rows), frame))
		except KeyboardNotFoundError:
			continue
	if not found:
		msg = 'no keyboard found'
		raise KeyboardNotFoundError(msg)

	def layout(k: Keyboard) -> tuple[int, int]:
		return k.top // 4, k.bottom // 4

	layouts = [layout(k) for k, _ in found]
	common = max(set(layouts), key=layouts.count)
	agree = [f for k, f in found if layout(k) == common]
	median = np.median(np.stack(agree), axis=0).astype(np.uint8)
	try:
		kb = find_keyboard(median, options.keyboard_rows)
	except KeyboardNotFoundError:
		kb, median = next((k, f) for k, f in found if layout(k) == common)
	return kb, median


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
) -> Result:
	"""Convert one video. `keyboard` reuses an earlier `locate_keyboard` result."""
	options = options or Options()
	with Video(path) as video:
		log(f'{os.path.basename(path)}: {video.width}x{video.height}, {video.fps:.2f} fps, {video.duration:.1f} s')
		kb, image = keyboard or locate_keyboard(video, options)
		kb = kb.shifted(options.octave_shift)
		blacks = sum(k.black for k in kb.keys)
		log(
			f'keyboard: rows {kb.top}-{kb.bottom}, {len(kb.keys) - blacks} white + {blacks} black keys, '
			f'{kb.keys[0].name}..{kb.keys[-1].name}'
			+ ('' if kb.confidence >= 0.9 else f' (low confidence {kb.confidence:.0%})'),
		)
		if options.debug_dir:
			os.makedirs(options.debug_dir, exist_ok=True)
			cv2.imwrite(os.path.join(options.debug_dir, 'keyboard.png'), draw_keyboard(image, kb))
		times, colors = extract(video, kb, options.start, options.end, progress)

	info: dict = {}
	notes = detect(times, colors, kb, options.settings, info)
	names = track_names(notes)
	write_midi(output, notes, bpm=options.bpm, track_names=names)

	tracks = sorted({n.track for n in notes})
	summary = ', '.join(f'{names[i]}: {sum(n.track == t for n in notes)}' for i, t in enumerate(tracks))
	log(f'{len(notes)} notes ({summary}) -> {output}')
	if info.get('skipped_frames'):
		log(f'skipped {info["skipped_frames"]} frames where the whole keyboard changed (cuts, fades)')
	if options.debug_dir and notes:
		duration = float(times[-1] - times[0]) if len(times) else 0.0
		roll = draw_piano_roll(notes, times[-1] if len(times) else duration, kb.keys[0].note, kb.keys[-1].note)
		cv2.imwrite(os.path.join(options.debug_dir, 'notes.png'), roll)
		with open(os.path.join(options.debug_dir, 'info.txt'), 'w', encoding='utf-8') as f:
			for k, v in info.items():
				f.write(f'{k}: {v}\n')
	return Result(notes, kb, info, float(times[-1]) if len(times) else 0.0)
