"""Getting videos in and pieces of them out: YouTube downloads, frames and clips."""

from __future__ import annotations

import datetime
import os
import re
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING

import cv2

if TYPE_CHECKING:
	from collections.abc import Callable

MAX_CLIP = 60.0  # seconds
STALE_DAYS = 30  # YouTube changes often; older yt-dlp versions stop working
# Video only; prefer H.264 so OpenCV can decode it without a transcode. 720p is plenty.
FORMAT = 'bestvideo[height<=1080][vcodec^=avc1]/bestvideo[height<=1080]/best[height<=1080]/best'
_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)  # Windows: no console flashing up


class DownloadError(RuntimeError):
	"""A failed download. `kind`: missing (no yt-dlp), refused (sign-in wall), unavailable, or failed."""

	def __init__(self, message: str, kind: str) -> None:
		super().__init__(message)
		self.kind = kind


def python_exe() -> str:
	"""The Python video2midi runs on, as a console program (pythonw.exe cannot report back)."""
	exe = sys.executable
	head, tail = os.path.split(exe)
	if tail.lower() == 'pythonw.exe' and os.path.exists(os.path.join(head, 'python.exe')):
		return os.path.join(head, 'python.exe')
	return exe


def _run(args: list[str], timeout: float) -> subprocess.CompletedProcess:
	env = {**os.environ, 'PYTHONIOENCODING': 'utf-8', 'NO_COLOR': '1'}
	return subprocess.run(
		[python_exe(), *args], capture_output=True, timeout=timeout, env=env, creationflags=_NO_WINDOW, check=False
	)


def ytdlp_version() -> str | None:
	"""Version of the yt-dlp installed right now for this Python (it is run as its own process,
	so an update made while video2midi runs counts at once)."""
	try:
		r = _run(['-m', 'yt_dlp', '--version'], 60)
	except (OSError, subprocess.SubprocessError):
		return None
	text = r.stdout.decode(errors='replace').strip()
	return text.splitlines()[-1] if r.returncode == 0 and text else None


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


def update_ytdlp() -> str:
	"""Install or update yt-dlp for this Python; returns the new version."""
	output = ''
	for extra in ([], ['--user']):  # --user when the Python folder is not writable
		try:
			r = _run(['-m', 'pip', 'install', '--disable-pip-version-check', '-U', 'yt-dlp', *extra], 600)
		except (OSError, subprocess.SubprocessError) as e:
			output = str(e)
			continue
		output = (r.stdout + r.stderr).decode(errors='replace')
		if r.returncode == 0:
			break
	version = ytdlp_version()
	if not version:
		lines = [line for line in output.strip().splitlines() if line.strip()]
		msg = 'updating yt-dlp failed: ' + (lines[-1] if lines else 'no output from pip')
		raise OSError(msg)
	return version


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
	"""Download a video (YouTube or anything else yt-dlp knows) into `folder`.

	yt-dlp runs as its own process with this Python, so updating it takes effect without a restart.
	"""
	args = [
		*('-m', 'yt_dlp', '--no-playlist', '--no-warnings', '--quiet', '--progress', '--newline', '--no-simulate'),
		*('-f', FORMAT, '-o', os.path.join(folder, 'source.%(ext)s')),
		*('--print', 'before_dl:V2M-TITLE %(title)s'),
		*(
			'--progress-template',
			'download:V2M-PROGRESS %(progress.downloaded_bytes)s %(progress.total_bytes)s %(progress.total_bytes_estimate)s',
		),
		'--',
		url,
	]
	env = {**os.environ, 'PYTHONIOENCODING': 'utf-8', 'NO_COLOR': '1'}
	try:
		proc = subprocess.Popen(
			[python_exe(), *args],
			stdout=subprocess.PIPE,
			stderr=subprocess.STDOUT,
			env=env,
			creationflags=_NO_WINDOW,
		)
	except OSError as e:
		msg = f'could not start yt-dlp: {e}'
		raise DownloadError(msg, 'failed') from e
	errors, other = [], []
	assert proc.stdout is not None
	for raw in proc.stdout:
		line = re.sub(r'\x1b\[[0-9;]*m', '', raw.decode('utf-8', errors='replace')).strip()
		if line.startswith('V2M-TITLE '):
			if on_title:
				on_title(line[len('V2M-TITLE ') :])
		elif line.startswith('V2M-PROGRESS '):
			done, total, estimate = (_number(x) for x in line.split()[1:4])
			total = total or estimate
			if progress and total:
				progress(min(done / total, 1.0))
		elif line.startswith('ERROR:'):
			errors.append(line.removeprefix('ERROR:').strip())
		elif line:
			other.append(line)
	proc.wait()
	files = sorted(
		os.path.join(folder, f) for f in os.listdir(folder) if f.startswith('source.') and not f.endswith(('.part', '.ytdl'))
	)
	if proc.returncode == 0 and files:
		return files[0]
	raise _explain(errors[-1] if errors else (other[-1] if other else 'yt-dlp gave no reason'))


def _number(text: str) -> float:
	try:
		return float(text)
	except ValueError:
		return 0.0


def _explain(text: str) -> DownloadError:
	"""A failed download as a message that says what to do about it."""
	if 'No module named yt_dlp' in text:
		return DownloadError(
			'downloading from links needs yt-dlp, which is not installed for the Python video2midi runs on', 'missing'
		)
	if 'unavailable' in text or 'Private video' in text or 'Unsupported URL' in text:
		return DownloadError(f'that video cannot be downloaded: {text}', 'unavailable')
	if 'not a bot' in text or 'Sign in' in text:
		return DownloadError(
			'YouTube refused the download (it wants a signed-in browser for this video). A newer yt-dlp may get '
			'through; otherwise save the video with a downloader of your own and drop the file in',
			'refused',
		)
	version = ytdlp_version()
	age = version_age(version)
	if age is not None and age >= 14:
		about = f'Your yt-dlp ({version}) is {age} days old'
	else:
		about = f'Used yt-dlp {version or "(unknown version)"} with {python_exe()}'
	return DownloadError(f'the download failed: {text.rstrip(".")}. {about}', 'failed')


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
