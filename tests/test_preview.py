"""The live view of a conversion: notes so far and the frame being read."""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from synth import Scene, random_notes, render
from test_server import call, server, wait  # noqa: F401  (server is a fixture)

from video2midi import preview
from video2midi.convert import Options, convert
from video2midi.preview import LivePreview


def test_preview_follows_the_conversion(tmp_path, monkeypatch) -> None:
	monkeypatch.setattr(preview, 'MIN_INTERVAL', 0.0)  # synthetic videos read too fast to see otherwise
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
	assert live.jpeg()[:2] == b'\xff\xd8'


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


def test_live_endpoints(server, tmp_path, monkeypatch) -> None:  # noqa: F811
	monkeypatch.setattr(preview, 'MIN_INTERVAL', 0.02)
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
		status, s = call(server, 'GET', f'/api/jobs/{jid}/live?v={states[-1]["version"] if states else ""}')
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
	assert any('notes' in s and s['notes'] for s in states)
	for a, b in zip(states, states[1:]):
		assert ('notes' in b) == (b['version'] != a['version'])  # notes are sent only when they changed
	assert all(s['low'] == 21 and s['high'] == 108 for s in states)
	assert max(s['time'] for s in states) > 0
