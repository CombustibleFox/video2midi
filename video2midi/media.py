"""Getting videos in and pieces of them out: YouTube downloads, frames and clips."""

from __future__ import annotations

import datetime
import os
import re
import shutil
import subprocess
from typing import TYPE_CHECKING

import cv2

if TYPE_CHECKING:
	from collections.abc import Callable

MAX_CLIP = 60.0  # seconds
STALE_DAYS = 30  # YouTube changes often; older yt-dlp versions stop working
UPDATE_HINT = 'python -m pip install -U yt-dlp'


def ytdlp_version() -> str | None:
	try:
		from yt_dlp.version import __version__  # noqa: PLC0415 - optional
	except ImportError:
		return None
	return str(__version__)


def version_age(version: str | None, today: datetime.date | None = None) -> int | None:
	"""Days since a yt-dlp release, from its version (`2026.11.23`, nightlies add `.123456`)."""
	try:
		year, month, day = (int(p) for p in (version or '').split('.')[:3])
		released = datetime.date(year, month, day)
	except ValueError:
		return None
	return ((today or datetime.date.today()) - released).days


def ytdlp_stale() -> bool:
	"""Is the installed yt-dlp missing or a month or more old? The launchers update it then."""
	age = version_age(ytdlp_version())
	return age is None or age >= STALE_DAYS


def safe_filename(name: str | None, default: str = 'output') -> str:
	"""A video title as a file name: no path or reserved characters, no trailing dots, not absurdly long."""
	name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', ' ', name or '')
	name = re.sub(r'\s+', ' ', name).strip(' .')
	return name[:120].rstrip(' .') or default


def download(
	url: str,
	folder: str,
	progress: Callable[[float], None] | None = None,
	on_title: Callable[[str], None] | None = None,
) -> str:
	"""Download a video (YouTube or anything else yt-dlp knows) into `folder`."""
	try:
		import yt_dlp  # noqa: PLC0415 - optional, only needed for links
	except ImportError as e:
		msg = (
			'downloading needs the yt-dlp package. Install it with  python -m pip install yt-dlp  and start '
			'video2midi again, or save the video and drop the file in instead'
		)
		raise RuntimeError(msg) from e

	def hook(d: dict) -> None:
		if progress and d.get('status') == 'downloading':
			total = d.get('total_bytes') or d.get('total_bytes_estimate') or 0
			progress(min(d.get('downloaded_bytes', 0) / total, 1.0) if total else 0.0)

	opts = {
		# Video only; prefer H.264 so OpenCV can decode it without a transcode. 720p is plenty.
		'format': 'bestvideo[height<=1080][vcodec^=avc1]/bestvideo[height<=1080]/best[height<=1080]/best',
		'outtmpl': os.path.join(folder, 'source.%(ext)s'),
		'noplaylist': True,
		'quiet': True,
		'no_warnings': True,
		'progress_hooks': [hook],
		'logger': _Silent(),  # errors come back as exceptions; pythonw has no console to print to
	}
	try:
		with yt_dlp.YoutubeDL(opts) as ydl:
			info = ydl.extract_info(url, download=True)
	except yt_dlp.utils.DownloadError as e:
		text = re.sub(r'\x1b\[[0-9;]*m', '', str(e)).removeprefix('ERROR: ')
		if 'unavailable' in text or 'Private video' in text or 'Unsupported URL' in text:
			msg = f'that video cannot be downloaded: {text}'
		elif 'not a bot' in text or 'Sign in' in text:
			msg = (
				'YouTube refused the download (it wants a signed-in browser for this video). '
				'Save the video with a downloader of your own and drop the file in instead'
			)
		else:
			version = ytdlp_version()
			age = version_age(version)
			old = f', and your yt-dlp ({version}) is {age} days old' if age is not None and age >= 14 else ''
			msg = (
				f'the download failed: {text}. YouTube changes often{old}. Update yt-dlp with  {UPDATE_HINT}  '
				'and start video2midi again. If that does not help, save the video with a downloader of your own '
				'and drop the file in instead'
			)
		raise RuntimeError(msg) from e
	if on_title and isinstance(info, dict) and info.get('title'):
		on_title(str(info['title']))
	files = sorted(
		os.path.join(folder, f) for f in os.listdir(folder) if f.startswith('source.') and not f.endswith(('.part', '.ytdl'))
	)
	if not files:
		msg = 'the download produced no file'
		raise RuntimeError(msg)
	return files[0]


class _Silent:
	def debug(self, _: str) -> None:
		pass

	info = warning = error = debug


def ensure_readable(path: str) -> str:
	"""A path OpenCV can decode: the video itself, or an H.264 copy made with ffmpeg."""
	cap = cv2.VideoCapture(path)
	ok, _ = cap.read()
	cap.release()
	if ok:
		return path
	if not shutil.which('ffmpeg'):
		msg = 'this video cannot be decoded (installing ffmpeg may help)'
		raise OSError(msg)
	out = os.path.splitext(path)[0] + '_h264.mp4'
	r = subprocess.run(
		[
			'ffmpeg',
			'-y',
			'-v',
			'error',
			'-i',
			path,
			'-an',
			'-c:v',
			'libx264',
			'-preset',
			'veryfast',
			'-crf',
			'18',
			'-pix_fmt',
			'yuv420p',
			out,
		],
		capture_output=True,
		check=False,
	)
	if r.returncode != 0 or not os.path.exists(out):
		msg = 'this video cannot be decoded, and converting it with ffmpeg failed: '
		raise OSError(msg + r.stderr.decode(errors='ignore')[-300:])
	return out


def grab_frame(path: str, t: float) -> bytes:
	"""The full-resolution frame at `t` seconds, as PNG bytes."""
	cap = cv2.VideoCapture(path)
	fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
	cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(t * fps)))
	ok, frame = cap.read()
	cap.release()
	if not ok or frame is None:
		msg = 'there is no frame at that time'
		raise ValueError(msg)
	return cv2.imencode('.png', frame)[1].tobytes()


def cut_clip(path: str, start: float, duration: float, out: str) -> str:
	"""Write `duration` seconds of the video from `start`, without sound, to `out` (mp4)."""
	duration = min(duration, MAX_CLIP)
	if shutil.which('ffmpeg'):
		r = subprocess.run(
			[
				*('ffmpeg', '-y', '-v', 'error', '-ss', f'{start:.3f}', '-i', path, '-t', f'{duration:.3f}', '-an'),
				*(
					'-c:v',
					'libx264',
					'-crf',
					'20',
					'-preset',
					'veryfast',
					'-pix_fmt',
					'yuv420p',
					'-movflags',
					'+faststart',
					out,
				),
			],
			capture_output=True,
			check=False,
		)
		if r.returncode == 0 and os.path.exists(out) and os.path.getsize(out) > 0:
			return out
	# Without ffmpeg: re-encode with OpenCV (bigger files, but they play everywhere).
	cap = cv2.VideoCapture(path)
	fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
	size = (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
	cap.set(cv2.CAP_PROP_POS_FRAMES, int(round(start * fps)))
	writer = cv2.VideoWriter(out, cv2.VideoWriter_fourcc(*'mp4v'), fps, size)
	if not writer.isOpened():
		cap.release()
		msg = 'could not write the clip (no ffmpeg, and OpenCV cannot write mp4 here)'
		raise OSError(msg)
	written = 0
	for _ in range(int(round(duration * fps))):
		ok, frame = cap.read()
		if not ok:
			break
		writer.write(frame)
		written += 1
	writer.release()
	cap.release()
	if not written:
		msg = 'there are no frames in that part of the video'
		raise ValueError(msg)
	return out
