"""Conversions kept on this computer, so the notes can be worked on again another day.

Each has its own folder, named after its id, in `folder()`:
  project.json  what the start page lists (written last: a folder without it is not a project)
  state.json    everything else: notes, fixes that can be undone, tempo, keyboard, options
  image.png     the clean picture the keyboard was found in
  output.mid    the MIDI file
  the video, if it was uploaded or downloaded (one opened from this computer stays where it is)
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import time
from dataclasses import asdict
from typing import TYPE_CHECKING, Any

import cv2
import numpy as np

from .convert import Result
from .keyboard import Key, Keyboard
from .notes import Note
from .tempo import TempoMap

if TYPE_CHECKING:
	from .server import Job

FORMAT = 1
LISTED, STATE, IMAGE = 'project.json', 'state.json', 'image.png'


def folder() -> str:
	"""Where projects are kept: VIDEO2MIDI_HOME, or this system's place for programs' own files."""
	home = os.environ.get('VIDEO2MIDI_HOME')
	if not home:
		if os.name == 'nt':
			base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~\\AppData\\Local')
		elif sys.platform == 'darwin':
			base = os.path.expanduser('~/Library/Application Support')
		else:
			base = os.environ.get('XDG_DATA_HOME') or os.path.expanduser('~/.local/share')
		home = os.path.join(base, 'video2midi')
	return os.path.join(os.path.abspath(home), 'projects')


def size(path: str) -> int:
	"""Bytes in the files of a folder."""
	total = 0
	with contextlib.suppress(OSError), os.scandir(path) as entries:
		for e in entries:
			with contextlib.suppress(OSError):
				total += e.stat().st_size if e.is_file(follow_symlinks=False) else 0
	return total


def _plain(x: Any) -> Any:
	"""numpy's numbers and arrays, for JSON."""
	if isinstance(x, (np.integer, np.floating, np.bool_)):
		return x.item()
	if isinstance(x, np.ndarray):
		return x.tolist()
	raise TypeError(f'{type(x).__name__} cannot be saved')


def _write(path: str, data: dict) -> None:
	"""Write it whole or not at all: the old file stays until the new one is complete."""
	new = path + '.new'
	with open(new, 'w', encoding='utf-8') as f:
		json.dump(data, f, default=_plain, separators=(',', ':'))
	for wait in (0.05, 0.2, 0.5, None):  # on Windows a virus scanner may have the old one open
		try:
			os.replace(new, path)
			return
		except PermissionError:
			if wait is None:
				raise
			time.sleep(wait)


def _read(path: str) -> dict:
	with open(path, encoding='utf-8') as f:
		data = json.load(f)
	if not isinstance(data, dict) or data.get('format') != FORMAT:
		raise ValueError('not a project this version can read')
	return data


def _pack(notes: list[Note]) -> list[list]:
	return [[n.pitch, n.start, n.end, *(int(c) for c in n.color), n.track, n.doubt] for n in notes]


def _unpack(rows: list[list]) -> list[Note]:
	return [Note(p, s, e, (b, g, r), track, doubt) for p, s, e, b, g, r, track, doubt in rows]


def save(job: Job) -> None:
	"""Write the job's result and everything needed to go on with it. Raises OSError."""
	result = job.result
	assert result is not None
	tm = result.tempo
	inside = os.path.dirname(os.path.abspath(job.video)) == os.path.abspath(job.dir)
	state = {
		'format': FORMAT,
		'version': job.version,
		'info': job.info,
		'rows': job.rows,
		'keyboard_error': job.keyboard_error,
		'searched': asdict(job.keyboard) if job.keyboard is not None else None,
		'keyboard': asdict(result.keyboard),
		'notes': _pack(result.notes),
		'undo': [[at, count, _pack(notes)] for at, count, notes in job.undo],
		'result': {'info': result.info, 'duration': result.duration, 'offset': result.offset},
		'tempo': {'T': tm.T, 'B': tm.B, 'last_bpm': tm.last_bpm, 'bars': tm.bars, 'sections': tm.sections},
		'names': job.names,
		'tracks': job.tracks,
		'grid': job.grid,
		'options': job.options,
		'dynamics': job.dynamics,
		'pedal': job.pedal,
		'log': job.log,
	}
	_write(os.path.join(job.dir, STATE), state)
	listed = {
		'format': FORMAT,
		'title': job.title,
		'url': job.url,
		'video': os.path.basename(job.video) if inside else os.path.abspath(job.video),
		'created': job.created,
		'changed': time.time(),
		'notes': len(result.notes),
		'seconds': round(max((n.end for n in result.notes), default=0.0), 1),
		'edits': len(job.undo),
	}
	_write(os.path.join(job.dir, LISTED), listed)


def save_image(job: Job) -> None:
	assert job.image is not None
	data = cv2.imencode('.png', job.image)[1].tobytes()  # (cv2.imwrite cannot open every path on Windows)
	with open(os.path.join(job.dir, IMAGE), 'wb') as f:
		f.write(data)


def load(job: Job) -> None:
	"""Fill a new job from its folder. Raises OSError or ValueError when it cannot be read."""
	listed, state = _read(os.path.join(job.dir, LISTED)), _read(os.path.join(job.dir, STATE))
	try:
		job.title, job.url, job.created = listed['title'], listed['url'], listed['created']
		job.video = os.path.join(job.dir, listed['video'])  # (an absolute path stays as it is)
		with open(os.path.join(job.dir, IMAGE), 'rb') as f:
			job.image = cv2.imdecode(np.frombuffer(f.read(), np.uint8), cv2.IMREAD_COLOR)
		if job.image is None:
			raise ValueError('the picture is damaged')
		job.version = state['version'] + 2  # (saved just before the last change of status)
		job.info = state['info']
		job.rows = tuple(state['rows']) if state['rows'] else None
		job.keyboard_error = state['keyboard_error']
		job.keyboard = _keyboard(state['searched']) if state['searched'] else None
		tempo = state['tempo']
		tm = TempoMap(tempo['T'], tempo['B'], tempo['last_bpm'], [(b, n) for b, n in tempo['bars']])
		tm.sections = tempo['sections']
		result = state['result']
		job.result = Result(
			_unpack(state['notes']), _keyboard(state['keyboard']), result['info'], result['duration'], tm, result['offset']
		)
		job.undo = [(at, count, _unpack(notes)) for at, count, notes in state['undo']]
		for name in ('names', 'tracks', 'grid', 'options', 'dynamics', 'pedal', 'log'):
			setattr(job, name, state[name])
	except (KeyError, TypeError, AttributeError) as e:
		raise ValueError(f'the project is damaged ({e!r})') from e
	job.status, job.progress, job.message = 'done', 1.0, f'{len(job.result.notes)} notes'


def _keyboard(d: dict) -> Keyboard:
	return Keyboard(**{**d, 'keys': [Key(**k) for k in d['keys']]})


def listing(base: str) -> list[dict]:
	"""The projects in `base` as the start page shows them, last worked on first."""
	out = []
	for name in os.listdir(base):
		path = os.path.join(base, name)
		try:
			d = _read(os.path.join(path, LISTED))
			out.append(
				{
					'id': name,
					**{k: d[k] for k in ('title', 'created', 'changed', 'notes', 'seconds', 'edits')},
					'size': size(path),
					'has_video': os.path.isfile(os.path.join(path, d['video'])),
				}
			)
		except (OSError, ValueError, KeyError):
			continue
	return sorted(out, key=lambda p: -p['changed'])
