"""The browser window's server: upload, keyboard check, convert, downloads."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from synth import Scene, random_notes, render

from video2midi import server as server_module
from video2midi.media import version_age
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

	status, frame = call(server, 'GET', f'/api/jobs/{jid}/frame?t=1')
	assert frame[:4] == b'\x89PNG'
	status, clip = call(server, 'GET', f'/api/jobs/{jid}/clip?start=1&duration=2')
	assert status == 200 and len(clip) > 1000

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
