"""The browser window's server: upload, keyboard check, convert, downloads."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date

import cv2
import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from synth import Scene, random_notes, render

from video2midi import server as server_module
from video2midi.media import cut_clip, version_age
from video2midi.midi import read_midi
from video2midi.server import Jobs, Server


@pytest.fixture
def server(tmp_path):
	srv = Server(0, Jobs(str(tmp_path / 'jobs')))
	threading.Thread(target=srv.serve_forever, daemon=True).start()
	yield srv
	srv.shutdown()
	srv.server_close()


def call(srv: Server, method: str, path: str, body=None, headers=None):
	data, h = None, dict(headers or {})
	if isinstance(body, (dict, list)):
		data, h['Content-Type'] = json.dumps(body).encode(), 'application/json'
	elif isinstance(body, bytes):
		data = body
	req = urllib.request.Request(srv.url + path.lstrip('/'), data=data, method=method, headers=h)
	try:
		with urllib.request.urlopen(req, timeout=30) as r:
			raw, ctype, status = r.read(), r.headers.get('Content-Type', ''), r.status
	except urllib.error.HTTPError as e:
		raw, ctype, status = e.read(), e.headers.get('Content-Type', ''), e.code
	return status, (json.loads(raw) if ctype.startswith('application/json') else raw)


def wait(srv: Server, jid: str, want: set[str], timeout: float = 60) -> dict:
	end = time.time() + timeout
	while time.time() < end:
		_, s = call(srv, 'GET', f'/api/jobs/{jid}')
		if s['status'] in want or s['status'] == 'error':
			return s
		time.sleep(0.1)
	raise TimeoutError


def test_upload_check_convert_download(server, tmp_path) -> None:
	scene = Scene(duration=6.0)
	scene.notes = random_notes(scene, 30)
	video = tmp_path / 'My Song.mp4'
	render(scene, str(video))

	status, job = call(server, 'POST', '/api/jobs', video.read_bytes(), {'X-Filename': 'My%20Song.mp4'})
	assert status == 200, job
	jid = job['id']
	assert job['title'] == 'My Song'
	assert wait(server, jid, {'ready'})['status'] == 'ready'

	status, kb = call(server, 'GET', f'/api/jobs/{jid}/keyboard')
	assert status == 200 and kb['found']
	assert len(kb['keyboard']['keys']) == 88
	assert kb['image']['width'] == scene.width
	status, png = call(server, 'GET', f'/api/jobs/{jid}/image.png')
	assert png[:4] == b'\x89PNG'

	assert call(server, 'GET', f'/api/jobs/{jid}/result')[0] == 409
	assert call(server, 'POST', f'/api/jobs/{jid}/convert', {'start': 'soon'})[0] == 422
	assert call(server, 'POST', f'/api/jobs/{jid}/convert', {'grid': '1/5'})[0] == 422
	assert call(server, 'POST', f'/api/jobs/{jid}/convert', {'tempo': 1000})[0] == 422
	status, _ = call(server, 'POST', f'/api/jobs/{jid}/convert', {'hands': 'colour', 'sensitivity': 1, 'tempo': None})
	assert status == 200
	assert wait(server, jid, {'done'})['status'] == 'done'

	status, res = call(server, 'GET', f'/api/jobs/{jid}/result')
	assert status == 200
	assert len(res['notes']) == len(scene.notes)
	assert [t['name'] for t in res['tracks']] == ['Left hand', 'Right hand']
	assert sum(t['count'] for t in res['tracks']) == len(res['notes'])
	assert res['file_stem'] == 'My Song'
	# The intro is trimmed off: times start at the first note, and video_offset maps them back.
	first = min(n['start'] for n in res['notes'])
	assert first < 0.05
	assert abs(first + res['video_offset'] - min(n[1] for n in scene.notes)) < 0.05
	# notes the detector was unsure of say why, in words the page can show
	assert all(set(n.get('doubt', [])) <= set(res['doubts']) for n in res['notes'])
	assert sum('doubt' in n for n in res['notes']) <= len(res['notes']) // 10  # a clean video: few if any
	assert res['video_offset'] == res['tempo']['offset'] and res['tempo']['map'][0] == {
		**res['tempo']['map'][0],
		'time': 0.0,
		'beat': 0.0,
	}

	status, midi = call(server, 'GET', f'/api/jobs/{jid}/midi')
	assert midi[:4] == b'MThd'
	(tmp_path / 'all.mid').write_bytes(midi)
	assert len(read_midi(str(tmp_path / 'all.mid'))) == len(scene.notes)
	status, left = call(server, 'GET', f'/api/jobs/{jid}/midi?track=0')
	(tmp_path / 'left.mid').write_bytes(left)
	assert len(read_midi(str(tmp_path / 'left.mid'))) == res['tracks'][0]['count']
	assert call(server, 'GET', f'/api/jobs/{jid}/midi?track=5')[0] == 422

	# Fixing notes by hand: each fix rewrites the file, and can be taken back.
	count = len(res['notes'])
	status, fixed = call(server, 'POST', f'/api/jobs/{jid}/notes', {'op': 'delete', 'index': 0})
	assert status == 200 and len(fixed['notes']) == count - 1 and fixed['edits'] == 1 and fixed['selected'] is None
	(tmp_path / 'fixed.mid').write_bytes(call(server, 'GET', f'/api/jobs/{jid}/midi')[1])
	assert len(read_midi(str(tmp_path / 'fixed.mid'))) == count - 1
	n = res['notes'][1]
	mid = (n['start'] + n['end']) / 2
	status, fixed = call(server, 'POST', f'/api/jobs/{jid}/notes', {'op': 'split', 'index': 0, 'at': mid})
	assert status == 200 and len(fixed['notes']) == count and abs(fixed['notes'][fixed['selected']]['start'] - mid) < 1e-3
	status, err = call(server, 'POST', f'/api/jobs/{jid}/notes', {'op': 'split', 'index': 0, 'at': 999})
	assert status == 422 and err['detail']
	for _ in range(2):
		status, fixed = call(server, 'POST', f'/api/jobs/{jid}/notes', {'op': 'undo'})
	assert fixed['notes'] == res['notes'] and fixed['edits'] == 0
	assert call(server, 'POST', f'/api/jobs/{jid}/notes', {'op': 'undo'})[0] == 409
	(tmp_path / 'back.mid').write_bytes(call(server, 'GET', f'/api/jobs/{jid}/midi')[1])
	assert len(read_midi(str(tmp_path / 'back.mid'))) == count

	status, frame = call(server, 'GET', f'/api/jobs/{jid}/frame?t=1')
	assert frame[:4] == b'\x89PNG'
	status, clip = call(server, 'GET', f'/api/jobs/{jid}/clip?start=1&duration=2')
	assert status == 200 and len(clip) > 1000
	status, whole = call(server, 'GET', f'/api/jobs/{jid}/video')
	assert status == 200 and whole == video.read_bytes()

	# One track, octave shift: convert again without searching again.
	status, _ = call(
		server,
		'POST',
		f'/api/jobs/{jid}/convert',
		{'hands': 'one', 'octave_shift': 1, 'tempo': 100, 'grid': '1/16', 'trim': False},
	)
	assert wait(server, jid, {'done'})['status'] == 'done'
	_, res2 = call(server, 'GET', f'/api/jobs/{jid}/result')
	assert len(res2['tracks']) == 1
	assert min(n['pitch'] for n in res2['notes']) == min(n['pitch'] for n in res['notes']) + 12
	assert len(res2['tempo']['map']) == 1 and res2['tempo']['map'][0]['bpm'] == 100
	assert -4 * 60 / 100 < res2['tempo']['offset'] <= 0  # the bar line before the video starts
	sixteenth = 60 / 100 / 4
	in_file = [n['start'] for n in res2['notes']]
	assert all(abs(t / sixteenth - round(t / sixteenth)) < 1e-3 for t in in_file)

	assert call(server, 'DELETE', f'/api/jobs/{jid}')[0] == 200
	assert call(server, 'GET', f'/api/jobs/{jid}')[0] == 404


def test_comparison_view_lines_up_with_the_video(server, tmp_path) -> None:
	"""The page draws the notes over frames of the video from `view`: a note's outline must
	cover its bar in the frame."""
	scene = Scene(duration=4.0)
	scene.notes = [(60, 1.0, 1.6, 0), (67, 2.0, 3.5, 1)]
	video = tmp_path / 'roll.mp4'
	render(scene, str(video))
	_, job = call(server, 'POST', '/api/jobs', video.read_bytes(), {'X-Filename': 'roll.mp4'})
	jid = job['id']
	assert wait(server, jid, {'ready'})['status'] == 'ready'
	assert call(server, 'GET', f'/api/jobs/{jid}/view/3.jpg')[0] == 409  # nothing converted yet
	call(server, 'POST', f'/api/jobs/{jid}/convert', {'trim': False})
	assert wait(server, jid, {'done'})['status'] == 'done'
	_, res = call(server, 'GET', f'/api/jobs/{jid}/result')
	view = res['view']
	y0, y1 = view['rows']
	assert y0 < view['hit'] < y1 and view['speed'] > 0 and len(view['keys']) == 88
	assert 'hit' not in res['info']

	note = next(n for n in res['notes'] if n['pitch'] == 67)
	t = note['start'] + res['video_offset'] + 0.3  # video time: the bar is 0.3 s into the keys
	n = round(t * view['fps'])
	status, jpeg = call(server, 'GET', f'/api/jobs/{jid}/view/{n}.jpg')
	assert status == 200 and jpeg[:2] == b'\xff\xd8'
	frame = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_GRAYSCALE)
	assert frame.shape == (y1 - y0, view['width'])
	key = next(k for k in view['keys'] if k['pitch'] == 67)
	x = round((key['x0'] + key['x1']) / 2)
	tf = n / view['fps'] - res['video_offset']
	top = view['hit'] - (note['end'] - tf) * view['speed']  # where the outline's top is drawn
	column = frame[:, x].astype(float)
	inside = column[round(top) - y0 + 4 : view['hit'] - y0 - 4]
	above = column[max(0, round(top) - y0 - 40) : round(top) - y0 - 4]
	assert inside.mean() - above.mean() > 40
	# stepping back and forth gives the same frame again
	assert call(server, 'GET', f'/api/jobs/{jid}/view/{n + 1}.jpg')[0] == 200
	assert call(server, 'GET', f'/api/jobs/{jid}/view/{n}.jpg')[1] == jpeg
	assert call(server, 'GET', f'/api/jobs/{jid}/view/99999.jpg')[0] == 404


def test_marking_the_keyboard(server, tmp_path) -> None:
	scene = Scene(duration=3.0)
	scene.notes = random_notes(scene, 8)
	video = tmp_path / 'v.mp4'
	render(scene, str(video))
	status, job = call(server, 'POST', '/api/jobs', {'path': str(video)})
	assert status == 200
	jid = job['id']
	wait(server, jid, {'ready'})
	top = int(scene.key_top * scene.height)
	bottom = int(scene.key_bottom * scene.height)

	# A band with no keyboard in it: nothing found, but the picture stays.
	assert call(server, 'POST', f'/api/jobs/{jid}/keyboard', {'rows': [10, 60]})[0] == 200
	wait(server, jid, {'ready'})
	_, kb = call(server, 'GET', f'/api/jobs/{jid}/keyboard')
	assert not kb['found'] and kb['error'] and kb['rows'] == [10, 60]
	assert call(server, 'POST', f'/api/jobs/{jid}/convert', {})[0] == 409

	call(server, 'POST', f'/api/jobs/{jid}/keyboard', {'rows': [top - 20, bottom + 10]})
	wait(server, jid, {'ready'})
	_, kb = call(server, 'GET', f'/api/jobs/{jid}/keyboard')
	assert kb['found'] and abs(kb['keyboard']['top'] - top) <= 3
	assert os.path.exists(video)  # a video opened by path is never deleted
	call(server, 'DELETE', f'/api/jobs/{jid}')
	assert os.path.exists(video)


def test_rejects_bad_requests(server) -> None:
	assert call(server, 'POST', '/api/jobs', {'url': 'file:///etc/passwd'})[0] == 422
	assert call(server, 'POST', '/api/jobs', {'path': '/etc/passwd'})[0] == 422
	assert call(server, 'GET', '/api/jobs/' + '0' * 32)[0] == 404
	assert call(server, 'GET', '/api/nothing')[0] == 404
	# Other websites may not drive the server.
	assert call(server, 'GET', '/api/ping', headers={'Origin': 'https://evil.example'})[0] == 403
	assert call(server, 'GET', '/api/ping', headers={'Host': 'evil.example'})[0] == 403
	status, ping = call(server, 'GET', '/api/ping')
	assert status == 200 and ping['app'] == 'video2midi'
	# Page routes fall back to the page (or say how to build it).
	assert call(server, 'GET', '/../../etc/passwd')[0] in (200, 500)


def test_stops_when_the_page_is_gone(server, monkeypatch) -> None:
	monkeypatch.setattr(server_module, 'IDLE_EXIT', 0.2)
	job = server.jobs.create(title='busy')
	job.status = 'reading'
	server.last_seen = time.time() - 5
	watcher = threading.Thread(target=server.watch_idle, daemon=True)
	watcher.start()
	watcher.join(0.5)
	assert watcher.is_alive()  # a conversion is running: keep going
	job.status = 'done'
	watcher.join(1)
	assert not watcher.is_alive()
	call(server, 'GET', '/api/ping')
	assert time.time() - server.last_seen < 1  # every request counts as the page being there


def test_ytdlp_version_age() -> None:
	assert version_age('2026.11.23', date(2026, 12, 4)) == 11
	assert version_age('2026.11.23.233417', date(2026, 12, 23)) == 30  # nightly
	assert version_age(None) is None
	assert version_age('unknown') is None


FAKE_YTDLP = """
import os, shutil, sys
args = sys.argv[1:]
if '--version' in args:
	print('2020.01.01')
	sys.exit(0)
url = args[-1]
if 'broken' in url:
	print('ERROR: [youtube] abc: The page needs to be reloaded.')
	sys.exit(1)
out = args[args.index('-o') + 1].replace('%(ext)s', 'mp4')
print('V2M-TITLE Fake Song: a test')
print('V2M-PROGRESS 50 100 NA')
shutil.copy(os.environ['FAKE_VIDEO'], out)
print('V2M-PROGRESS 100 100 NA')
"""


@pytest.fixture
def fake_ytdlp(tmp_path, monkeypatch):
	"""A stand-in yt-dlp, found before the real one, that downloads a synthetic video."""
	package = tmp_path / 'fake' / 'yt_dlp'
	package.mkdir(parents=True)
	(package / '__init__.py').write_text('')
	(package / '__main__.py').write_text(FAKE_YTDLP)
	scene = Scene(duration=3.0)
	scene.notes = random_notes(scene, 8)
	render(scene, str(tmp_path / 'fake.mp4'))
	monkeypatch.setenv('PYTHONPATH', str(tmp_path / 'fake'))
	monkeypatch.setenv('FAKE_VIDEO', str(tmp_path / 'fake.mp4'))


def test_download_from_a_link(server, fake_ytdlp) -> None:
	status, job = call(server, 'POST', '/api/jobs', {'url': 'https://youtu.be/fine'})
	assert status == 200 and job['url'] == 'https://youtu.be/fine'
	job = wait(server, job['id'], {'ready'})
	assert job['status'] == 'ready' and job['has_keyboard']
	assert job['title'] == 'Fake Song: a test'

	_, job = call(server, 'POST', '/api/jobs', {'url': 'https://youtu.be/broken'})
	job = wait(server, job['id'], {'ready'})
	assert job['status'] == 'error' and job['error_kind'] == 'failed'
	assert 'The page needs to be reloaded. Your yt-dlp (2020.01.01) is' in job['error']
	_, info = call(server, 'GET', '/api/ytdlp')
	assert info['version'] == '2020.01.01'


@pytest.mark.skipif(not shutil.which('ffmpeg'), reason='needs ffmpeg')
def test_clips_keep_the_sound(tmp_path) -> None:
	# a video with a sound track, as yt-dlp merges it in: the clip of it has one too
	src = str(tmp_path / 'with_sound.mp4')
	subprocess.run(
		[
			*('ffmpeg', '-y', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=30:duration=4'),
			*('-f', 'lavfi', '-i', 'sine=frequency=440:duration=4', '-c:v', 'libx264', '-c:a', 'aac', '-shortest', src),
		],
		check=True,
	)
	out = cut_clip(src, 1.0, 2.0, str(tmp_path / 'clip.mp4'))
	streams = subprocess.run(
		['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type', '-of', 'csv=p=0', out],
		capture_output=True,
		text=True,
		check=True,
	).stdout.split()
	assert streams.count('video') == 1 and streams.count('audio') == 1


def test_steps_of_a_conversion(server, tmp_path, monkeypatch) -> None:
	video = tmp_path / 'v.mp4'
	scene = Scene(duration=4.0)
	scene.notes = random_notes(scene, 15)
	render(scene, str(video))
	_, job = call(server, 'POST', '/api/jobs', video.read_bytes(), {'X-Filename': 'v.mp4'})
	wait(server, job['id'], {'ready'})
	seen = []
	update = server_module.Job.update

	def note(self, **changes) -> None:
		if 'status' in changes:
			seen.append(changes['status'])
		update(self, **changes)

	monkeypatch.setattr(server_module.Job, 'update', note)
	call(server, 'POST', f'/api/jobs/{job["id"]}/convert', {})
	wait(server, job['id'], {'done'})
	assert seen == ['reading', 'detecting', 'finishing', 'done']
