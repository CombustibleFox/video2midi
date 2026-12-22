"""Local web server behind the browser window: `python -m video2midi` opens it.

Only the Python standard library is used, so nothing beyond numpy and OpenCV is
needed (plus yt-dlp for links). The server listens on 127.0.0.1 only. Each video
has a folder of its own (see projects.py): converted ones are kept, with the fixes
made by hand, until they are deleted on the page; the rest go when the server stops.

A video goes through these states: downloading (links only), finding (the
keyboard), ready, reading (every frame), detecting (notes), done. From ready or
done the keyboard can be searched again and the video converted again.
`ready` means the keyboard search finished, whether or not a keyboard was found.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.request
import uuid
import webbrowser
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, quote, unquote, urlsplit

import cv2
import numpy as np

from . import __version__, projects
from .cli import VIDEO_EXTS, parse_time
from .convert import Cancelled, Options, Result, convert, locate_keyboard, track_names
from .edits import EditError, Step, apply_edit, take_back, way_back
from .expression import FLAT, dynamics, pedal
from .keyboard import KeyboardNotFoundError, parse_note
from .media import (
	MAX_CLIP,
	DownloadError,
	FrameReader,
	cut_clip,
	download,
	ensure_readable,
	grab_frame,
	python_exe,
	safe_filename,
	update_ytdlp,
	ytdlp_version,
)
from .memory import release
from .midi import write_midi
from .notes import DOUBTS, Settings
from .preview import LivePreview
from .tempo import GRIDS
from .video import Video

if TYPE_CHECKING:
	from collections.abc import Callable

	from .keyboard import Keyboard

UI_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ui')
DEFAULT_PORT = 8732
WORKING = ('queued', 'downloading', 'finding', 'reading', 'detecting')
LEFTOVER = 2 * 86400.0  # seconds after which the folder of a video that was never converted is a leftover
MAX_UPLOAD = 16 * 1024**3
VIEW_WIDTH = 1280  # pixels: frames for the comparison view are shrunk to this width at most
IDLE_EXIT = 180.0  # seconds without the page checking in, with nothing running
CONTENT_TYPES = {
	'.html': 'text/html; charset=utf-8',
	'.js': 'text/javascript; charset=utf-8',  # not from mimetypes: Windows can map .js to text/plain
	'.css': 'text/css; charset=utf-8',
	'.svg': 'image/svg+xml',
	'.png': 'image/png',
	'.ico': 'image/x-icon',
	'.json': 'application/json',
	'.woff2': 'font/woff2',
}


class ApiError(Exception):
	def __init__(self, status: int, detail: str) -> None:
		super().__init__(detail)
		self.status = status
		self.detail = detail


def _hex(bgr: Any) -> str:
	b, g, r = (int(round(float(c))) for c in bgr)
	return f'#{r:02x}{g:02x}{b:02x}'


# ---------------------------------------------------------------------- jobs


@dataclass
class Job:
	id: str
	dir: str
	title: str = ''
	url: str = ''
	video: str = ''
	status: str = 'queued'
	progress: float = 0.0
	message: str = ''
	error: str = ''
	error_kind: str = ''  # download failures: missing, refused, unavailable, failed
	version: int = 0
	info: dict = field(default_factory=dict)  # width, height, fps, duration
	image: np.ndarray | None = None  # clean frame the keyboard was searched in
	keyboard: Keyboard | None = None
	keyboard_error: str = ''
	rows: tuple[int, int] | None = None  # band the user marked
	result: Result | None = None
	live: LivePreview | None = None  # the last conversion's preview: what it had read so far
	frames: FrameReader | None = None  # frames for the comparison view, kept open between requests
	names: list[str] = field(default_factory=list)
	tracks: list[int] = field(default_factory=list)  # the result's tracks, kept when fixes empty one
	grid: str = 'off'  # the grid the result was snapped to; fixes snap to it too
	undo: list[Step] = field(default_factory=list)  # how to take back each fix, latest last
	options: dict = field(default_factory=dict)  # what the page asked for in the last conversion
	dynamics: bool = True  # shape how loud the notes are
	pedal: bool = False  # add a pedal
	created: float = field(default_factory=time.time)
	saved: bool = False  # it is in the list of projects
	save_error: str = ''  # why the latest changes could not be saved
	log: list[str] = field(default_factory=list)
	cancel: threading.Event = field(default_factory=threading.Event)
	lock: threading.Lock = field(default_factory=threading.Lock)

	def update(self, **changes: Any) -> None:
		with self.lock:
			for k, v in changes.items():
				setattr(self, k, v)
			self.version += 1

	@property
	def file_stem(self) -> str:
		return safe_filename(self.title)

	@property
	def working(self) -> bool:
		return self.status in WORKING

	def snapshot(self) -> dict:
		with self.lock:
			return {
				'id': self.id,
				'title': self.title,
				'status': self.status,
				'progress': round(self.progress, 4),
				'message': self.message,
				'error': self.error or None,
				'error_kind': self.error_kind or None,
				'url': self.url or None,
				'version': self.version,
				'has_keyboard': self.keyboard is not None,
				'has_image': self.image is not None,
				'has_result': self.result is not None,
				'saved': self.saved,
				'options': self.options,
			}


class Jobs:
	def __init__(self, base: str | None = None) -> None:
		self.temporary = False  # nowhere to keep projects: they last until the server stops
		self.base = base or projects.folder()
		try:
			os.makedirs(self.base, exist_ok=True)
		except OSError:
			self.base = tempfile.mkdtemp(prefix='video2midi-')
			self.temporary = True
		self.items: dict[str, Job] = {}
		self.lock = threading.Lock()
		self._sweep()

	def _sweep(self) -> None:
		"""Remove what a server that was killed left behind: videos that were never converted. Only
		old ones, as another server may be working on one now."""
		for name in os.listdir(self.base):
			path = os.path.join(self.base, name)
			if not JOB_ID.fullmatch(name) or os.path.exists(os.path.join(path, projects.LISTED)):
				continue
			with contextlib.suppress(OSError):
				if time.time() - os.path.getmtime(path) > LEFTOVER:
					shutil.rmtree(path, ignore_errors=True)

	def create(self, title: str = '', url: str = '', video: str = '') -> Job:
		jid = uuid.uuid4().hex
		folder = os.path.join(self.base, jid)
		os.makedirs(folder)
		job = Job(jid, folder, title=title, url=url, video=video)
		self.items[jid] = job
		return job

	def get(self, jid: str) -> Job:
		with self.lock:
			job = self.items.get(jid)
			if job is None:
				job = self._load(jid)
				self.items[jid] = job
			return job

	def _load(self, jid: str) -> Job:
		"""A saved project, opened again."""
		folder = os.path.join(self.base, jid)
		if not os.path.isfile(os.path.join(folder, projects.LISTED)):
			raise ApiError(404, 'This video is no longer open. Start again.')
		job = Job(jid, folder)
		try:
			projects.load(job)
		except (OSError, ValueError) as e:
			raise ApiError(410, f'This song cannot be opened: {e}.') from e
		job.saved = True
		return job

	def delete(self, jid: str) -> None:
		"""Close it and remove its folder (a video opened from this computer lives elsewhere, and stays)."""
		self._forget(jid)
		folder = os.path.join(self.base, jid)
		with contextlib.suppress(OSError):  # first, so it is not listed even if the rest is in use
			os.remove(os.path.join(folder, projects.LISTED))
		shutil.rmtree(folder, ignore_errors=True)

	def leave(self, jid: str) -> None:
		"""The page is done with it for now: a saved project stays on disk, anything else goes."""
		job = self.items.get(jid)
		if job is None:
			return
		if job.saved:
			self._forget(jid)
			self._tidy(job)
		else:
			self.delete(jid)

	def _forget(self, jid: str) -> None:
		job = self.items.pop(jid, None)
		if job is not None:
			job.cancel.set()
			if job.frames is not None:
				job.frames.close()
			if not job.working:  # (a step still under way lets go when it stops)
				release()

	def _tidy(self, job: Job) -> None:
		"""Drop files that are made again when they are asked for."""
		for name in os.listdir(job.dir) if os.path.isdir(job.dir) else []:
			if re.fullmatch(r'clip_.*\.mp4|track\d+\.mid', name):
				with contextlib.suppress(OSError):
					os.remove(os.path.join(job.dir, name))

	def busy(self) -> bool:
		return any(j.working for j in self.items.values())

	def close(self) -> None:
		for jid in list(self.items):
			self.leave(jid)
		if self.temporary:
			shutil.rmtree(self.base, ignore_errors=True)


JOB_ID = re.compile(r'[0-9a-f]{32}')


def _background(target: Callable[..., None], *args: Any) -> None:
	threading.Thread(target=target, args=args, daemon=True).start()


def prepare(job: Job) -> None:
	"""Download the video if it is a link, then look for the keyboard."""
	try:
		if job.url:
			job.update(status='downloading', progress=0.0, message='Downloading the video')

			def named(title: str) -> None:
				if not job.title:
					job.update(title=title)

			job.video = download(job.url, job.dir, lambda f: job.update(progress=f), named)
		job.update(status='finding', progress=0.0, message='Looking for the keyboard')
		job.video = ensure_readable(job.video)
		search_keyboard(job)
	except DownloadError as e:
		job.update(status='error', error=_sentence(e), error_kind=e.kind, message='Download failed')
	except Exception as e:  # shown in the page
		job.update(status='error', error=_sentence(e), message='Failed')


def search_keyboard(job: Job) -> None:
	try:
		_search_keyboard(job)
	finally:
		release()


def _search_keyboard(job: Job) -> None:
	job.update(status='finding', progress=0.0, message='Looking for the keyboard', error='')
	try:
		with Video(job.video) as video:
			job.info = {
				'width': video.width,
				'height': video.height,
				'fps': round(video.fps, 3),
				'duration': round(video.duration, 3),
				'frames': video.frame_count,
			}
			kb, image, error = None, None, ''
			try:
				kb, image = locate_keyboard(video, Options(keyboard_rows=job.rows), lambda f: job.update(progress=0.98 * f))
			except KeyboardNotFoundError as e:
				error = str(e)
				frames = video.sample(9)
				if job.image is not None:
					image = job.image  # keep the cleaner picture from the first search
				elif frames:
					image = np.median(np.stack(frames), axis=0).astype(np.uint8)
		if image is None:
			msg = 'could not read any frames from this video'
			raise OSError(msg)
		message = f'Found {len(kb.keys)} keys' if kb else 'No keyboard found'
		job.update(image=image, keyboard=kb, keyboard_error=error, status='ready', progress=1.0, message=message)
	except Exception as e:
		job.update(status='error', error=_sentence(e), message='Failed')


def convert_job(job: Job, options: Options, wanted: dict) -> None:
	try:
		_convert_job(job, options, wanted)
	finally:
		release()


def _convert_job(job: Job, options: Options, wanted: dict) -> None:
	"""`wanted`: the options as the page gave them, to be kept with the project."""
	job.cancel.clear()
	job.log = []
	output = os.path.join(job.dir, 'output.mid')

	def progress(fraction: float) -> None:
		if job.cancel.is_set():
			raise Cancelled
		if fraction >= 1:
			job.update(status='detecting', progress=1.0, message='Finding the notes and writing the MIDI file')
		else:
			job.update(progress=fraction)

	try:
		assert job.keyboard is not None and job.image is not None
		result = convert(
			job.video,
			output,
			options,
			log=job.log.append,
			progress=progress,
			keyboard=(job.keyboard, job.image),
			live=job.live,
		)
	except Cancelled:
		if job.live is not None:
			job.live.release()
		# back to the result there was before, if any: it is as it was
		job.update(status='ready' if job.result is None else 'done', progress=0.0, message='Cancelled')
		return
	except Exception as e:
		if job.live is not None:
			job.live.release()
		job.update(status='error', error=_sentence(e), message='Failed')
		return
	with job.lock:
		job.result = result
		job.names = track_names(result.notes)
		job.tracks = sorted({n.track for n in result.notes})
		job.grid, job.dynamics, job.pedal = options.grid, options.dynamics, options.pedal
		job.options, job.undo = wanted, []
		save(job, image=True)
	job.update(status='done', progress=1.0, message=f'{len(result.notes)} notes')


def save(job: Job, image: bool = False) -> None:
	"""Keep the job as a project. Not being able to is no reason to lose the result: the page says so."""
	try:
		if image:
			projects.save_image(job)
		projects.save(job)
	except OSError as e:
		job.save_error = e.strerror or str(e)
	else:
		job.saved, job.save_error = True, ''


def _sentence(e: BaseException) -> str:
	text = str(e) or e.__class__.__name__
	return text[:1].upper() + text[1:] + ('' if text.endswith('.') else '.')


# ------------------------------------------------------------------- reading


def parse_options(d: dict, job: Job) -> Options:
	"""Conversion options from the page's form values."""
	try:
		hands = d.get('hands', 'colour')
		if hands not in ('colour', 'one', 'split'):
			raise ValueError('hands must be colour, one or split')
		split = parse_note(str(d.get('split_at') or 'C4')) if hands == 'split' else None
		start_text, end_text = str(d.get('start') or '').strip(), str(d.get('end') or '').strip()
		start = parse_time(start_text) if start_text else 0.0
		end = parse_time(end_text) if end_text else None
		if start < 0 or (end is not None and end <= start):
			raise ValueError('the end time must come after the start time')
		sensitivity = float(d.get('sensitivity', 1.0))
		min_duration = float(d.get('min_duration', 0.03))
		hue_tolerance = float(d.get('hue_tolerance', 30.0))
		tempo = d.get('tempo')
		bpm = float(tempo) if tempo not in (None, '', 0) else None
		grid = str(d.get('grid') or 'off')
		if grid != 'off' and grid not in GRIDS:
			raise ValueError(f'the grid must be off or one of {", ".join(GRIDS)}')
		octave = int(d.get('octave_shift', 0))
	except (ValueError, TypeError, IndexError) as e:
		detail = (
			str(e) if isinstance(e, ValueError) and ' ' in str(e) else 'check the options: times look like 1:15, notes like C4'
		)
		raise ApiError(422, _sentence(ValueError(detail))) from e
	if not 0.2 <= sensitivity <= 5 or not 0 <= min_duration <= 5 or not 1 <= hue_tolerance <= 180:
		raise ApiError(422, 'An option is out of range.')
	if bpm is not None and not 20 <= bpm <= 400:
		raise ApiError(422, 'The tempo must be between 20 and 400 BPM.')
	if not -4 <= octave <= 4:
		raise ApiError(422, 'The octave shift must be between -4 and 4.')
	return Options(
		start=start,
		end=end,
		keyboard_rows=job.rows,
		octave_shift=octave,
		bpm=bpm,
		tempo_changes=bool(d.get('tempo_changes', True)),
		grid=grid,
		trim=bool(d.get('trim', True)),
		dynamics=bool(d.get('dynamics', True)),
		pedal=bool(d.get('pedal', False)),
		settings=Settings(
			sensitivity=sensitivity,
			min_duration=min_duration,
			hue_tolerance=hue_tolerance,
			split_at=split,
			single_track=hands == 'one',
		),
	)


def keyboard_json(job: Job) -> dict:
	kb = job.keyboard
	h, w = job.image.shape[:2] if job.image is not None else (0, 0)
	out: dict[str, Any] = {
		'found': kb is not None,
		'error': job.keyboard_error,
		'rows': list(job.rows) if job.rows else None,
		'image': {'width': w, 'height': h, 'version': job.version},
		'video': job.info,
		'keyboard': None,
	}
	if kb is not None:
		out['keyboard'] = {
			'top': kb.top,
			'black_bottom': kb.black_bottom,
			'bottom': kb.bottom,
			'left': kb.left,
			'right': kb.right,
			'white_rows': list(kb.white_rows),
			'black_rows': list(kb.black_rows),
			'confidence': round(kb.confidence, 3),
			'keys': [{'note': k.note, 'black': k.black, 'x0': k.x0, 'x1': k.x1} for k in kb.keys],
		}
	return out


def _view_rows(job: Job) -> tuple[int, int]:
	"""Rows of the video the comparison view shows: the falling bars and the keyboard."""
	result = job.result
	assert result is not None
	kb = result.keyboard
	height = int(job.info.get('height') or kb.bottom + 1)
	band = result.info.get('band') or (0, kb.top)
	return max(0, int(band[0]) - 4), min(height, kb.bottom + 2)


def view_json(job: Job) -> dict:
	"""What the page needs to draw the notes of the result over frames of the video: the
	keys' places, the row the bars meet the keys at and how fast they fall. A note sounding
	from s to e (video time) shows in the frame at video time t from row hit - (s - t) * speed
	up to row hit - (e - t) * speed."""
	result = job.result
	assert result is not None
	kb = result.keyboard
	info = result.info
	y0, y1 = _view_rows(job)
	return {
		'fps': float(info.get('fps') or job.info.get('fps') or 30.0),
		'frames': int(job.info.get('frames') or 0),
		'width': int(job.info.get('width') or kb.right),
		'rows': [y0, y1],
		'hit': int(info.get('hit', kb.top)),
		'speed': float(info.get('speed', 0.0)),
		'white_rows': list(kb.white_rows),
		'black_rows': list(kb.black_rows),
		'keys': [{'pitch': k.note, 'black': k.black, 'x0': k.x0, 'x1': k.x1} for k in kb.keys],
	}


def result_json(job: Job) -> dict:
	result = job.result
	assert result is not None
	tracks = sorted(set(job.tracks) | {n.track for n in result.notes})
	index = {t: i for i, t in enumerate(tracks)}
	info = []
	for i, t in enumerate(tracks):
		colors = [n.color for n in result.notes if n.track == t]
		info.append(
			{
				'name': job.names[i] if i < len(job.names) else f'Track {i + 1}',
				'color': _hex(np.median(colors, axis=0)),
				'count': len(colors),
			}
		)
	loud = dynamics(result.notes, result.tempo) if job.dynamics else [FLAT] * len(result.notes)
	keys = result.keyboard.keys
	tm, off = result.tempo, result.offset
	return {
		'title': job.title,
		'file_stem': job.file_stem,
		'duration': result.duration,  # of the video
		'video_offset': round(off, 4),  # times here are the file's (it starts at the first note): video time = time + this
		'tracks': info,
		'notes': [
			{
				'pitch': n.pitch,
				'start': round(n.start, 4),
				'end': round(n.end, 4),
				'track': index[n.track],
				'color': _hex(n.color),
				'velocity': v,
				**({'doubt': n.doubt.split(',')} if n.doubt else {}),
			}
			for n, v in zip(result.notes, loud)
		],
		'dynamics': job.dynamics,
		'pedal': [[round(a, 4), round(b, 4)] for a, b in pedal(result.notes, result.tempo)] if job.pedal else None,
		'saved': job.saved and not job.save_error,
		'save_error': job.save_error,
		'has_video': os.path.isfile(job.video),
		# what each reason in a note's 'doubt' means, and what to check in the video
		'doubts': {k: {'why': why, 'check': check} for k, (why, check) in DOUBTS.items()},
		'edits': len(job.undo),  # fixes made by hand since the conversion (each can be undone)
		'keyboard': {'low': keys[0].note, 'high': keys[-1].note, 'low_name': keys[0].name, 'high_name': keys[-1].name},
		'tempo': {
			'bpm': tm.bpm,
			'offset': round(off, 4),
			'map': tm.to_list(),
			'bars': tm.bars_list(),
		},
		'view': view_json(job),
		'info': {k: v for k, v in result.info.items() if k not in ('hit', 'fps')},
		'log': [line.replace(job.dir + os.sep, '') for line in job.log],
	}


def edit_notes(job: Job, edit: dict) -> int | None:
	"""Make one fix (see edits.apply_edit; {'op': 'undo'} takes the last one back) and rewrite the
	MIDI file. Returns the index of the note left selected, if any."""
	result = job.result
	assert result is not None
	with job.lock:
		if edit.get('op') == 'undo':
			if not job.undo:
				raise ApiError(409, 'There is nothing to undo.')
			result.notes = take_back(result.notes, job.undo.pop())
			picked = None
		else:
			tracks = sorted(set(job.tracks) | {n.track for n in result.notes})
			edit = dict(edit)
			if 'track' in edit:  # the page counts tracks from 0 in its own order
				try:
					edit['track'] = tracks[int(edit['track'])]
				except (TypeError, ValueError, IndexError) as e:
					raise ApiError(422, 'There is no such track.') from e
			try:
				notes, picked = apply_edit(result.notes, edit, result.tempo, job.grid)
			except EditError as e:
				raise ApiError(422, str(e)) from e
			job.undo.append(way_back(result.notes, notes))
			del job.undo[:-UNDO_STEPS]
			result.notes = notes
		# not job.version: that tells the page a conversion finished, and would reload the result
		write_file(job)
		save(job)
	return next((k for k, n in enumerate(result.notes) if n is picked), None)


UNDO_STEPS = 500


def write_file(job: Job, track: int | None = None, path: str | None = None) -> None:
	"""Write the MIDI file as the notes and the sound options are now: every track, or the one
	numbered `track`."""
	result = job.result
	assert result is not None
	loud = dynamics(result.notes, result.tempo) if job.dynamics else [FLAT] * len(result.notes)
	held = pedal(result.notes, result.tempo) if job.pedal else ()
	names = job.names or track_names(result.notes)
	tracks = sorted(set(job.tracks) | {n.track for n in result.notes})
	picked = [(n, v) for n, v in zip(result.notes, loud) if track is None or n.track == tracks[track]]
	# (track names go to the tracks that have notes left)
	used = sorted({n.track for n, _ in picked})
	named = [names[tracks.index(t)] if tracks.index(t) < len(names) else f'Track {t + 1}' for t in used]
	write_midi(
		path or os.path.join(job.dir, 'output.mid'),
		[n for n, _ in picked],
		result.tempo,
		[v for _, v in picked],
		named,
		pedal=held,
	)


def set_sound(job: Job, wanted: dict) -> None:
	"""Turn the shaping of loudness or the pedal on or off: the notes stay as they are."""
	with job.lock:
		for name in ('dynamics', 'pedal'):
			if name in wanted:
				if not isinstance(wanted[name], bool):
					raise ApiError(422, f'{name} must be true or false.')
				setattr(job, name, wanted[name])
				job.options = {**job.options, name: wanted[name]}
		write_file(job)
		save(job)


def track_midi(job: Job, track: int) -> tuple[str, str]:
	"""(path, name) of a MIDI file with only one track's notes."""
	result = job.result
	assert result is not None
	tracks = sorted(set(job.tracks) | {n.track for n in result.notes})
	if not 0 <= track < len(tracks):
		raise ApiError(422, 'There is no such track.')
	name = job.names[track] if track < len(job.names) else f'Track {track + 1}'
	path = os.path.join(job.dir, f'track{track}.mid')
	with job.lock:
		write_file(job, track, path)
	return path, name


# ------------------------------------------------------------------- serving


class Server(ThreadingHTTPServer):
	daemon_threads = True
	allow_reuse_address = os.name != 'nt'  # on Windows it would let two servers share the port

	def __init__(self, port: int, jobs: Jobs | None = None, exit_when_idle: bool = False) -> None:
		super().__init__(('127.0.0.1', port), Handler)
		self.jobs = jobs or Jobs()
		self.exit_when_idle = exit_when_idle
		self.last_seen = time.time()
		self.update_lock = threading.Lock()

	@property
	def url(self) -> str:
		return f'http://127.0.0.1:{self.server_address[1]}/'

	def watch_idle(self) -> None:
		while True:
			time.sleep(min(10.0, IDLE_EXIT / 4))
			if time.time() - self.last_seen > IDLE_EXIT and not self.jobs.busy():
				return


ROUTES: list[tuple[str, re.Pattern, str]] = [
	(m, re.compile(p), f)
	for m, p, f in [
		('GET', r'/api/ping', 'ping'),
		('GET', r'/api/ytdlp', 'ytdlp'),
		('POST', r'/api/ytdlp/update', 'ytdlp_update'),
		('POST', r'/api/jobs', 'create'),
		('GET', r'/api/projects', 'projects'),
		('POST', r'/api/jobs/(\w{32})/leave', 'leave'),
		('POST', r'/api/jobs/(\w{32})/sound', 'sound'),
		('GET', r'/api/jobs/(\w{32})', 'status'),
		('DELETE', r'/api/jobs/(\w{32})', 'delete'),
		('GET', r'/api/jobs/(\w{32})/keyboard', 'keyboard'),
		('POST', r'/api/jobs/(\w{32})/keyboard', 'search'),
		('GET', r'/api/jobs/(\w{32})/image\.png', 'image'),
		('POST', r'/api/jobs/(\w{32})/convert', 'convert'),
		('POST', r'/api/jobs/(\w{32})/cancel', 'cancel'),
		('GET', r'/api/jobs/(\w{32})/live', 'live'),
		('GET', r'/api/jobs/(\w{32})/live\.jpg', 'live_frame'),
		('GET', r'/api/jobs/(\w{32})/result', 'result'),
		('GET', r'/api/jobs/(\w{32})/midi', 'midi'),
		('POST', r'/api/jobs/(\w{32})/notes', 'notes'),
		('GET', r'/api/jobs/(\w{32})/view/(\d+)\.jpg', 'view_frame'),
		('GET', r'/api/jobs/(\w{32})/frame', 'frame'),
		('GET', r'/api/jobs/(\w{32})/clip', 'clip'),
		('GET', r'/api/jobs/(\w{32})/video', 'video'),
	]
]


class Handler(BaseHTTPRequestHandler):
	server: Server
	server_version = f'video2midi/{__version__}'

	def log_message(self, *_: Any) -> None:
		pass

	def do_GET(self) -> None:
		self._dispatch('GET')

	def do_POST(self) -> None:
		self._dispatch('POST')

	def do_DELETE(self) -> None:
		self._dispatch('DELETE')

	# -- plumbing

	def _dispatch(self, method: str) -> None:
		parts = urlsplit(self.path)
		self.query = {k: v[-1] for k, v in parse_qs(parts.query).items()}
		try:
			self._check_origin()
			if parts.path.startswith('/api/'):
				self.server.last_seen = time.time()
				for m, pattern, name in ROUTES:
					match = pattern.fullmatch(parts.path)
					if match and m == method:
						getattr(self, 'api_' + name)(*match.groups())
						return
				raise ApiError(404, 'Not found.')
			if method != 'GET':
				raise ApiError(405, 'Method not allowed.')
			self._static(unquote(parts.path))
		except ApiError as e:
			self._json({'detail': e.detail}, e.status)
		except (BrokenPipeError, ConnectionResetError):
			pass
		except Exception as e:  # keep serving; tell the page
			self._json({'detail': f'Unexpected error: {e!r}'}, 500)

	def _check_origin(self) -> None:
		"""Only answer this computer's browser pages that came from this server.

		Blocks other websites from driving the server (cross-site requests and DNS rebinding).
		"""
		port = self.server.server_address[1]
		allowed = {f'127.0.0.1:{port}', f'localhost:{port}'}
		if self.headers.get('Host', '') not in allowed:
			raise ApiError(403, 'Forbidden.')
		origin = self.headers.get('Origin')
		if origin and urlsplit(origin).netloc not in allowed:
			raise ApiError(403, 'Forbidden.')

	def _send(
		self, body: bytes, content_type: str, status: int = 200, headers: dict | None = None, cache: str = 'no-store'
	) -> None:
		self.send_response(status)
		self.send_header('Content-Type', content_type)
		self.send_header('Content-Length', str(len(body)))
		self.send_header('Cache-Control', cache)
		for k, v in (headers or {}).items():
			self.send_header(k, v)
		self.end_headers()
		if self.command != 'HEAD':
			self.wfile.write(body)

	def _json(self, data: Any, status: int = 200) -> None:
		self._send(json.dumps(data).encode(), 'application/json', status)

	def _file(self, path: str, content_type: str, filename: str) -> None:
		"""Send a file as a download, a piece at a time (a whole video can be large)."""
		ascii_name = filename.encode('ascii', 'replace').decode().replace('?', '_').replace('"', "'")
		disposition = f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(filename)}'
		with open(path, 'rb') as f:
			self.send_response(200)
			self.send_header('Content-Type', content_type)
			self.send_header('Content-Length', str(os.fstat(f.fileno()).st_size))
			self.send_header('Cache-Control', 'no-store')
			self.send_header('Content-Disposition', disposition)
			self.end_headers()
			if self.command != 'HEAD':
				shutil.copyfileobj(f, self.wfile, 1 << 20)

	def _body(self) -> dict:
		length = int(self.headers.get('Content-Length') or 0)
		if not length:
			return {}
		if not self.headers.get('Content-Type', '').startswith('application/json'):
			raise ApiError(415, 'Expected JSON.')
		try:
			data = json.loads(self.rfile.read(length))
		except ValueError as e:
			raise ApiError(400, 'Bad JSON.') from e
		if not isinstance(data, dict):
			raise ApiError(400, 'Bad JSON.')
		return data

	def _float(self, name: str, default: float) -> float:
		try:
			value = float(self.query.get(name, default))
		except ValueError as e:
			raise ApiError(422, f'{name} must be a number.') from e
		if not np.isfinite(value) or value < 0:
			raise ApiError(422, f'{name} must be 0 or more.')
		return value

	def _static(self, path: str) -> None:
		root = os.path.realpath(UI_DIR)
		target = os.path.realpath(os.path.join(root, path.lstrip('/')))
		if not target.startswith(root + os.sep) or not os.path.isfile(target):
			target = os.path.join(root, 'index.html')  # the page handles its own routes
		if not os.path.isfile(target):
			body = b'The video2midi page has not been built. Run  npm install && npm run build  in frontend/.'
			self._send(body, 'text/plain; charset=utf-8', 500)
			return
		with open(target, 'rb') as f:
			body = f.read()
		ext = os.path.splitext(target)[1].lower()
		self._send(body, CONTENT_TYPES.get(ext, 'application/octet-stream'))

	def _job(self, jid: str) -> Job:
		return self.server.jobs.get(jid)

	# -- API

	def api_ping(self) -> None:
		self._json({'app': 'video2midi', 'version': __version__})

	def api_ytdlp(self) -> None:
		self._json({'version': ytdlp_version(), 'python': python_exe()})

	def api_ytdlp_update(self) -> None:
		"""Install or update yt-dlp for the Python video2midi runs on (takes effect at once)."""
		if self.headers.get('Content-Type', '').split(';')[0] != 'application/json':
			raise ApiError(415, 'Expected JSON.')  # a plain form from another site cannot trigger this
		with self.server.update_lock:
			try:
				version = update_ytdlp()
			except OSError as e:
				raise ApiError(500, _sentence(e)) from e
		self._json({'version': version, 'python': python_exe()})

	def api_create(self) -> None:
		"""JSON {url} or {path} (a video on this computer), or the video itself as the body."""
		jobs = self.server.jobs
		if self.headers.get('Content-Type', '').startswith('application/json'):
			data = self._body()
			url, path = str(data.get('url') or '').strip(), str(data.get('path') or '')
			if url:
				if not url.startswith(('http://', 'https://')):
					raise ApiError(422, 'Paste a link that starts with http:// or https://.')
				job = jobs.create(url=url)
			elif path:
				if not os.path.isfile(path) or not path.lower().endswith(VIDEO_EXTS):
					raise ApiError(422, 'That is not a video file.')
				job = jobs.create(title=os.path.splitext(os.path.basename(path))[0], video=os.path.abspath(path))
			else:
				raise ApiError(422, 'Give a link or a video.')
		else:
			length = int(self.headers.get('Content-Length') or 0)
			if not length:
				raise ApiError(411, 'The video is empty.')
			if length > MAX_UPLOAD:
				raise ApiError(413, 'The video is too large.')
			name = os.path.basename(unquote(self.headers.get('X-Filename') or 'video.mp4'))
			ext = os.path.splitext(name)[1].lower()[:8] or '.mp4'
			job = jobs.create(title=os.path.splitext(name)[0])
			job.video = os.path.join(job.dir, 'source' + ext)
			remaining = length
			with open(job.video, 'wb') as f:
				while remaining:
					chunk = self.rfile.read(min(remaining, 1 << 20))
					if not chunk:
						jobs.delete(job.id)
						raise ApiError(400, 'The upload was cut off.')
					f.write(chunk)
					remaining -= len(chunk)
		_background(prepare, job)
		self._json(job.snapshot())

	def api_status(self, jid: str) -> None:
		self._json(self._job(jid).snapshot())

	def api_delete(self, jid: str) -> None:
		self.server.jobs.delete(jid)
		self._json({'ok': True})

	def api_leave(self, jid: str) -> None:
		self.server.jobs.leave(jid)
		self._json({'ok': True})

	def api_projects(self) -> None:
		jobs = self.server.jobs
		listed = projects.listing(jobs.base)
		self._json(
			{'projects': listed, 'folder': jobs.base, 'size': sum(p['size'] for p in listed), 'temporary': jobs.temporary}
		)

	def api_sound(self, jid: str) -> None:
		"""{dynamics, pedal}: how the file sounds, without converting again. The result after it."""
		job = self._job(jid)
		if job.result is None or job.status != 'done':
			raise ApiError(409, 'There is no result yet.')
		set_sound(job, self._body())
		self._json(result_json(job))

	def api_keyboard(self, jid: str) -> None:
		job = self._job(jid)
		if job.image is None:
			raise ApiError(409, 'The keyboard search has not finished.')
		self._json(keyboard_json(job))

	def api_search(self, jid: str) -> None:
		"""Look for the keyboard again, between the rows the user marked (or anywhere: rows null)."""
		job = self._job(jid)
		if job.working or job.image is None:
			raise ApiError(409, 'Wait for the current step to finish.')
		rows = self._body().get('rows')
		if rows is not None:
			try:
				top, bottom = sorted(int(r) for r in rows)
			except (TypeError, ValueError) as e:
				raise ApiError(422, 'rows must be [top, bottom].') from e
			top, bottom = max(top, 0), min(bottom, job.image.shape[0])
			if bottom - top < 8:
				raise ApiError(422, 'Mark a taller area.')
			rows = (top, bottom)
		job.update(rows=rows, status='finding')
		_background(search_keyboard, job)
		self._json(job.snapshot())

	def api_image(self, jid: str) -> None:
		job = self._job(jid)
		if job.image is None:
			raise ApiError(409, 'Not ready.')
		self._send(cv2.imencode('.png', job.image)[1].tobytes(), 'image/png')

	def api_convert(self, jid: str) -> None:
		job = self._job(jid)
		if job.working:
			raise ApiError(409, 'Wait for the current step to finish.')
		if job.keyboard is None or job.image is None:
			raise ApiError(409, 'Find the keyboard first.')
		wanted = self._body()
		options = parse_options(wanted, job)
		if not os.path.isfile(job.video):
			raise ApiError(409, 'The video is not where it was, so it cannot be converted again.')
		job.update(
			status='reading',
			progress=0.0,
			message='Reading the falling bars in every frame',
			error='',
			live=LivePreview(),
		)
		_background(convert_job, job, options, wanted)
		self._json(job.snapshot())

	def api_cancel(self, jid: str) -> None:
		job = self._job(jid)
		job.cancel.set()
		self._json(job.snapshot())

	def api_live(self, jid: str) -> None:
		"""The conversion so far. Notes come only when they changed since version ?v=.

		Notes are [pitch, start, end, colour as seen, still held] with times in seconds of the video.
		"""
		live = self._job(jid).live
		if live is None:
			raise ApiError(409, 'Nothing is being converted.')
		state = live.state()
		if self.query.get('v') != str(state['version']):
			state['notes'] = live.notes()
		self._json(state)

	def api_live_frame(self, jid: str) -> None:
		live = self._job(jid).live
		data = live.jpeg() if live is not None else None
		if data is None:
			raise ApiError(409, 'No frame has been read yet.')
		self._send(data, 'image/jpeg')

	def api_result(self, jid: str) -> None:
		job = self._job(jid)
		if job.result is None or job.status != 'done':
			raise ApiError(409, 'There is no result yet.')
		self._json(result_json(job))

	def api_view_frame(self, jid: str, number: str) -> None:
		"""Frame N of the video, cut to the rows the comparison view shows (see view_json)."""
		job = self._job(jid)
		if job.result is None or not job.video or not os.path.exists(job.video):
			raise ApiError(409, 'There is no result yet.')
		if job.frames is None:
			job.frames = FrameReader(job.video)
		try:
			frame = job.frames.read(int(number))
		except ValueError as e:
			raise ApiError(404, _sentence(e)) from e
		y0, y1 = _view_rows(job)
		frame = frame[y0:y1]
		if frame.shape[1] > VIEW_WIDTH:
			h = max(1, round(frame.shape[0] * VIEW_WIDTH / frame.shape[1]))
			frame = cv2.resize(frame, (VIEW_WIDTH, h), interpolation=cv2.INTER_AREA)
		jpeg = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 88])[1].tobytes()
		self._send(jpeg, 'image/jpeg', cache='private, max-age=3600')

	def api_notes(self, jid: str) -> None:
		"""Fix a note by hand (JSON as edits.apply_edit takes, or {op: undo}); the result after it,
		with 'selected': the index of the note the fix leaves selected (or null)."""
		job = self._job(jid)
		if job.result is None or job.status != 'done':
			raise ApiError(409, 'There is no result to fix.')
		selected = edit_notes(job, self._body())
		self._json({**result_json(job), 'selected': selected})

	def api_midi(self, jid: str) -> None:
		"""The MIDI file: every track, or ?track=N for one track on its own."""
		job = self._job(jid)
		if job.result is None:
			raise ApiError(409, 'There is no result yet.')
		track = self.query.get('track', 'all')
		if track == 'all':
			self._file(os.path.join(job.dir, 'output.mid'), 'audio/midi', f'{job.file_stem}.mid')
			return
		try:
			index = int(track)
		except ValueError as e:
			raise ApiError(422, 'track must be all or a number.') from e
		path, name = track_midi(job, index)
		self._file(path, 'audio/midi', f'{job.file_stem} ({name.lower()}).mid')

	def api_frame(self, jid: str) -> None:
		job = self._job(jid)
		if not job.video or not os.path.exists(job.video):
			raise ApiError(409, 'The video is not ready.')
		t = self._float('t', 0.0)
		try:
			png = grab_frame(job.video, t)
		except ValueError as e:
			raise ApiError(422, _sentence(e)) from e
		self._send(png, 'image/png', headers={'Content-Disposition': f'attachment; filename="frame_{t:.1f}s.png"'})

	def api_clip(self, jid: str) -> None:
		job = self._job(jid)
		if not job.video or not os.path.exists(job.video):
			raise ApiError(409, 'The video is not ready.')
		start, length = self._float('start', 0.0), self._float('duration', 20.0)
		if not 1 <= length <= MAX_CLIP:
			raise ApiError(422, f'A clip can be 1 to {int(MAX_CLIP)} seconds long.')
		if job.info.get('duration') and start >= job.info['duration']:
			raise ApiError(422, 'That is past the end of the video.')
		out = os.path.join(job.dir, f'clip_{start:.2f}_{length:.2f}.mp4')
		if not os.path.exists(out):
			try:
				cut_clip(job.video, start, length, out)
			except (OSError, ValueError) as e:
				raise ApiError(422, _sentence(e)) from e
		self._file(out, 'video/mp4', f'clip_{int(start)}s.mp4')

	def api_video(self, jid: str) -> None:
		job = self._job(jid)
		if not job.video or not os.path.exists(job.video):
			raise ApiError(409, 'The video is not ready.')
		ext = os.path.splitext(job.video)[1].lower() or '.mp4'
		kind = {
			'.mp4': 'video/mp4',
			'.m4v': 'video/mp4',
			'.webm': 'video/webm',
			'.mkv': 'video/x-matroska',
			'.mov': 'video/quicktime',
		}
		self._file(job.video, kind.get(ext, 'application/octet-stream'), job.file_stem + ext)


# -------------------------------------------------------------------- start


def running_instance(port: int) -> bool:
	"""Is a video2midi window server already answering on this port?"""
	try:
		with urllib.request.urlopen(f'http://127.0.0.1:{port}/api/ping', timeout=1) as r:
			return json.load(r).get('app') == 'video2midi'
	except (OSError, ValueError):
		return False


def _open_videos(base_url: str, paths: list[str]) -> list[str]:
	"""Open videos on this computer in a (possibly other) running server; page URLs for them."""
	pages = []
	for path in paths:
		request = urllib.request.Request(
			base_url + 'api/jobs',
			data=json.dumps({'path': os.path.abspath(path)}).encode(),
			headers={'Content-Type': 'application/json'},
		)
		try:
			with urllib.request.urlopen(request, timeout=10) as r:
				pages.append(f'{base_url}#job={json.load(r)["id"]}')
		except (OSError, ValueError) as e:
			_say(f'{path}: could not open it ({e})')
	return pages


def _say(text: str) -> None:
	if sys.stdout is not None:  # pythonw has no console
		print(text, flush=True)


def main(paths: list[str] | None = None, port: int = DEFAULT_PORT, browser: bool = True, exit_when_idle: bool = False) -> int:
	"""Start the server (or reuse one that is running) and open the page."""
	videos = []
	for p in paths or []:
		if os.path.isdir(p):
			videos += sorted(os.path.join(p, f) for f in os.listdir(p) if f.lower().endswith(VIDEO_EXTS))
		else:
			videos.append(p)

	if running_instance(port):
		base = f'http://127.0.0.1:{port}/'
		for page in _open_videos(base, videos) or [base]:
			_say(f'video2midi is already running: {page}')
			if browser:
				webbrowser.open(page)
		return 0

	try:
		server = Server(port, exit_when_idle=exit_when_idle)
	except OSError:  # taken by something else: any free port will do
		server = Server(0, exit_when_idle=exit_when_idle)
	threading.Thread(target=server.serve_forever, daemon=True).start()
	pages = _open_videos(server.url, videos) or [server.url]
	_say(f'video2midi is running at {server.url}  (press Ctrl+C or close this window to stop)')
	for page in pages[1:] if pages[0] == server.url else pages:
		_say(f'  {page}')
	if browser:
		for page in pages[:8]:
			webbrowser.open(page)
	if exit_when_idle:
		server.watch_idle()
	else:
		with contextlib.suppress(KeyboardInterrupt):
			while True:
				time.sleep(3600)
	server.shutdown()
	server.server_close()
	server.jobs.close()
	return 0


def gui_main() -> int:
	"""For launchers without a console: stops by itself once the page has been closed for a while."""
	return main(sys.argv[1:], exit_when_idle=True)
