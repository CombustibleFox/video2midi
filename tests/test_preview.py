"""The live view of a conversion: notes so far and the frame being read."""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from synth import Scene, random_notes, render
from test_server import call, server, wait  # noqa: F401  (server is a fixture)

from video2midi.convert import Options, convert
from video2midi.preview import LivePreview
from video2midi.scene import analyse
from video2midi.video import Video


def test_preview_follows_the_conversion(tmp_path) -> None:
	scene = Scene(duration=6.0)
	scene.notes = random_notes(scene, 30)
	video = str(tmp_path / 'v.mp4')
	render(scene, video)
	live = LivePreview()
	seen = []

	def progress(f: float) -> None:
		seen.append((live.state()['time'], len(live.notes())))

	result = convert(video, str(tmp_path / 'o.mid'), Options(trim=False), log=lambda _: None, progress=progress, live=live)
	assert any(0 < n < len(scene.notes) for _, n in seen)  # notes appear while reading
	notes = live.notes()
	assert abs(len(notes) - len(scene.notes)) <= 2
	assert not any(n[4] for n in notes if n[2] < scene.duration - 0.2)  # only notes at the very end are still held
	truth = sorted((p, s) for p, s, _, _ in scene.notes)
	got = sorted((n[0], n[1]) for n in notes)
	assert sum(any(p == q and abs(s - t) < 0.04 for q, t in got) for p, s in truth) >= len(truth) - 1
	assert len(result.notes) == len(scene.notes)
	assert notes[0][3].startswith('#')
	assert live.picture()[0][:2] == b'\xff\xd8'


def test_bars_are_marked_on_the_picture(tmp_path) -> None:
	scene = Scene(duration=3.0)
	# at 1.5 s: C4 is being played, F#4 is on its way down, and C6 comes after what is in view
	scene.notes = [(60, 1.0, 2.0, 0), (66, 2.0, 2.4, 1), (84, 8.0, 9.0, 1)]
	video = str(tmp_path / 'v.mp4')
	render(scene, video)
	with Video(video) as v:
		found = analyse(v)
		kb = found.keyboard
		live = LivePreview()
		assert live.picture() is None
		live.begin(kb, found, 0.0, v.duration)
		for t, frame in v.frames(0.0, 1.5):
			live.add(t, frame)
		_, marks = live.picture()
	scale = marks['width'] / scene.width
	assert [k[4] for k in marks['keys']] == ['C4']
	(x0, x1, _, y1, reached), (x2, x3, y2, y3, waiting) = marks['bars']
	assert reached and not waiting and abs(y1 - marks['line']) <= 2
	for (a, b), note in (((x0, x1), 60), ((x2, x3), 66)):
		key = kb.key_at(note)
		assert abs(a - key.x0 * scale) < 1 and abs(b - key.x1 * scale) < 1
	fall = scene.speed * marks['height']  # pixels per second
	assert abs((marks['line'] - y3) - 0.5 * fall) < 0.05 * fall and abs((y3 - y2) - 0.4 * fall) < 0.05 * fall


def test_preview_ignores_sparks(tmp_path) -> None:
	# sparks and a flare around the keys being played light the lanes beside them, but they do
	# not fall with the bars
	scene = Scene(duration=8.0, sparks=True)
	scene.notes = random_notes(scene, 40, seed=3)
	video = str(tmp_path / 'v.mp4')
	render(scene, video)
	live = LivePreview()
	convert(video, str(tmp_path / 'o.mid'), Options(trim=False), log=lambda _: None, live=live)
	notes = live.notes()
	found = sum(any(p == n[0] and abs(s - n[1]) < 0.05 for n in notes) for p, s, _, _ in scene.notes)
	assert found >= len(scene.notes) - 5 and len(notes) <= found + 2


def test_live_endpoints(server, tmp_path) -> None:  # noqa: F811
	scene = Scene(duration=12.0)
	scene.notes = random_notes(scene, 50)
	video = tmp_path / 'v.mp4'
	render(scene, str(video))
	_, job = call(server, 'POST', '/api/jobs', video.read_bytes(), {'X-Filename': 'v.mp4'})
	jid = job['id']
	wait(server, jid, {'ready'})
	assert call(server, 'GET', f'/api/jobs/{jid}/live')[0] == 409

	status, _ = call(server, 'POST', f'/api/jobs/{jid}/convert', {})
	assert status == 200
	states, frames = [], 0
	end = time.time() + 60
	while time.time() < end:
		status, s = call(server, 'GET', f'/api/jobs/{jid}/live')
		assert status == 200
		if not s['reading']:
			break
		states.append(s)
		status, jpg = call(server, 'GET', f'/api/jobs/{jid}/live.jpg')
		frames += status == 200 and jpg[:2] == b'\xff\xd8'
		time.sleep(0.05)
	assert wait(server, jid, {'done'})['status'] == 'done'
	status, last = call(server, 'GET', f'/api/jobs/{jid}/live')
	assert status == 200 and not last['reading'] and last['time'] > 11  # the finished preview stays
	assert call(server, 'GET', f'/api/jobs/{jid}/live.jpg')[0] == 200
	assert states and frames
	counts = [s['count'] for s in [*states, last]]
	assert counts == sorted(counts) and counts[-1] >= 45
	assert max(s['time'] for s in states) > 0
