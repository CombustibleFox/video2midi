"""Saved projects, and how the file sounds."""

from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import time

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from synth import Scene, random_notes, render
from test_server import call, wait

from video2midi import projects
from video2midi.edits import apply_edit, take_back, way_back
from video2midi.expression import ACCOMPANIMENT, FLAT, MELODY, dynamics, pedal
from video2midi.midi import read_midi, write_midi
from video2midi.notes import Note
from video2midi.server import Jobs, Server
from video2midi.tempo import TempoMap


class Session:
	"""A server on a folder of projects, that can be stopped and started again."""

	def __init__(self, base: str) -> None:
		self.base = base
		self.start()

	def start(self) -> None:
		self.srv = Server(0, Jobs(self.base))
		threading.Thread(target=self.srv.serve_forever, daemon=True).start()

	def stop(self) -> None:
		self.srv.shutdown()
		self.srv.server_close()
		self.srv.jobs.close()

	def __call__(self, method: str, path: str, body=None, headers=None):
		return call(self.srv, method, path, body, headers)


@pytest.fixture
def session(tmp_path):
	s = Session(str(tmp_path / 'projects'))
	yield s
	s.stop()


def converted(session: Session, tmp_path, by_path: bool = False, **options) -> str:
	scene = Scene(duration=5.0)
	scene.notes = random_notes(scene, 24)
	video = tmp_path / 'Ünï song.mp4'
	render(scene, str(video))
	if by_path:
		_, job = session('POST', '/api/jobs', {'path': str(video)})
	else:
		_, job = session('POST', '/api/jobs', video.read_bytes(), {'X-Filename': '%C3%9Cn%C3%AF%20song.mp4'})
	assert wait(session.srv, job['id'], {'ready'})['status'] == 'ready'
	assert session('GET', '/api/projects')[1]['projects'] == []  # not until it is converted
	session('POST', f'/api/jobs/{job["id"]}/convert', options)
	assert wait(session.srv, job['id'], {'done'})['status'] == 'done'
	return job['id']


def test_work_survives_a_restart(session, tmp_path) -> None:
	jid = converted(session, tmp_path, grid='1/16', octave_shift=1)
	path = f'/api/jobs/{jid}'
	first = session('GET', f'{path}/result')[1]
	assert first['saved'] and first['has_video']
	session('POST', f'{path}/notes', {'op': 'delete', 'index': 3})
	n = first['notes'][0]
	session('POST', f'{path}/notes', {'op': 'split', 'index': 0, 'at': (n['start'] + n['end']) / 2})
	session('POST', f'{path}/sound', {'pedal': True})
	before, midi = session('GET', f'{path}/result')[1], session('GET', f'{path}/midi')[1]
	assert before['edits'] == 2
	session('GET', f'{path}/midi?track=0')

	session.stop()
	assert not [f for f in os.listdir(os.path.join(session.base, jid)) if f.startswith('track')]
	session.start()
	_, listed = session('GET', '/api/projects')
	(p,) = listed['projects']
	assert (p['id'], p['title'], p['notes'], p['edits'], p['has_video']) == (jid, 'Ünï song', len(before['notes']), 2, True)
	assert p['size'] == listed['size'] > os.path.getsize(tmp_path / 'Ünï song.mp4')

	assert session('GET', path)[1]['options'] == {'grid': '1/16', 'octave_shift': 1, 'pedal': True}
	assert session('GET', f'{path}/result')[1] == before
	assert session('GET', f'{path}/midi')[1] == midi
	assert session('GET', f'{path}/view/60.jpg')[1][:2] == b'\xff\xd8'
	assert session('GET', f'{path}/keyboard')[1]['found']
	# the fixes can still be taken back, one at a time
	session('POST', f'{path}/notes', {'op': 'undo'})
	_, after = session('POST', f'{path}/notes', {'op': 'undo'})
	assert after['edits'] == 0
	assert after['notes'] == first['notes']
	# and the video converted again
	assert session('POST', f'{path}/convert', {})[0] == 200
	assert wait(session.srv, jid, {'done'})['status'] == 'done'


def test_leaving_and_deleting(session, tmp_path) -> None:
	jid = converted(session, tmp_path, by_path=True)
	folder = os.path.join(session.base, jid)
	assert session('POST', f'/api/jobs/{jid}/leave')[0] == 200
	assert os.path.isdir(folder) and jid not in session.srv.jobs.items
	assert session('GET', f'/api/jobs/{jid}')[1]['status'] == 'done'  # opened again

	# a video opened from where it is on this computer is not copied, and may go missing
	video = tmp_path / 'Ünï song.mp4'
	assert not [f for f in os.listdir(folder) if f.endswith('.mp4')]
	shutil.move(str(video), str(tmp_path / 'moved.mp4'))
	assert not session('GET', '/api/projects')[1]['projects'][0]['has_video']
	assert not session('GET', f'/api/jobs/{jid}/result')[1]['has_video']
	assert session('GET', f'/api/jobs/{jid}/view/3.jpg')[0] == 409
	assert session('POST', f'/api/jobs/{jid}/convert', {})[0] == 409
	assert session('POST', f'/api/jobs/{jid}/notes', {'op': 'delete', 'index': 0})[0] == 200
	shutil.move(str(tmp_path / 'moved.mp4'), str(video))

	assert session('DELETE', f'/api/jobs/{jid}')[0] == 200
	assert not os.path.exists(folder) and video.exists()  # never the person's own file
	assert session('GET', f'/api/jobs/{jid}')[0] == 404
	assert session('GET', '/api/projects')[1]['projects'] == []


def test_cancelling_keeps_the_result(session, tmp_path) -> None:
	jid = converted(session, tmp_path)
	path = f'/api/jobs/{jid}'
	_, before = session('POST', f'{path}/notes', {'op': 'delete', 'index': 0})
	session.srv.jobs.items[jid].cancel = type('Cancelled', (), {'clear': lambda _: None, 'is_set': lambda _: True})()
	session('POST', f'{path}/convert', {'pedal': True})
	assert wait(session.srv, jid, {'done', 'ready'})['status'] == 'done'
	_, after = session('GET', f'{path}/result')
	assert after['notes'] == before['notes'] and after['edits'] == 1 and after['pedal'] is None
	session.srv.jobs.items[jid].cancel = threading.Event()


def test_only_leftovers_are_swept(tmp_path) -> None:
	base = tmp_path / 'projects'
	names = {'a' * 32: 10 * 86400, 'b' * 32: 3600, 'my own folder': 10 * 86400, 'c' * 32: 10 * 86400}
	for name, age in names.items():
		(base / name).mkdir(parents=True)
		(base / name / 'source.mp4').write_bytes(b'x')
		if name[0] == 'c':
			(base / name / projects.LISTED).write_text('{"format": 99}')  # a newer version's: not ours to judge
		os.utime(base / name, (time.time() - age,) * 2)
	jobs = Jobs(str(base))
	assert sorted(os.listdir(base)) == sorted(['b' * 32, 'c' * 32, 'my own folder'])
	assert projects.listing(jobs.base) == []


def test_a_failed_save_keeps_the_old_one_and_says_so(session, tmp_path, monkeypatch) -> None:
	jid = converted(session, tmp_path)
	state = os.path.join(session.base, jid, projects.STATE)
	with open(state, 'rb') as f:
		old = f.read()

	def full(data, f, **_) -> None:
		f.write('{"half')
		raise OSError(28, 'No space left on device')

	monkeypatch.setattr(json, 'dump', full)
	_, res = session('POST', f'/api/jobs/{jid}/notes', {'op': 'delete', 'index': 0})
	assert res['edits'] == 1 and not res['saved'] and 'No space' in res['save_error']
	with open(state, 'rb') as f:
		assert f.read() == old
	monkeypatch.undo()
	_, res = session('POST', f'/api/jobs/{jid}/notes', {'op': 'delete', 'index': 0})
	assert res['saved'] and res['edits'] == 2


def test_taking_edits_back() -> None:
	rng = np.random.default_rng(0)
	tm = TempoMap.constant(100)
	notes = [Note(40 + i % 30, i * 0.1, i * 0.1 + 0.09) for i in range(200)]
	history, steps = [notes], []
	for _ in range(60):
		i = int(rng.integers(len(notes)))
		n = notes[i]
		edit = [
			{'op': 'delete', 'index': i},
			{'op': 'split', 'index': i, 'at': (n.start + n.end) / 2},
			{'op': 'set', 'index': i, 'end': n.end - 0.01},
			{'op': 'delete', 'indices': [i, len(notes) - 1, 0]},
			{'op': 'ok', 'index': i},
		][int(rng.integers(5))]
		try:
			after, _ = apply_edit(notes, edit, tm)
		except ValueError:
			continue
		steps.append(way_back(notes, after))
		history.append(after)
		notes = after
	assert len(steps) > 40
	for step, want in zip(reversed(steps), reversed(history[:-1])):
		notes = take_back(notes, step)
		assert notes == want


# ----------------------------------------------------------------- how it sounds


def song() -> tuple[list[Note], TempoMap]:
	"""Two bars each of C and G at 120 BPM: a tune over a broken chord."""
	notes = []
	for bar, (chord, tune) in enumerate([((48, 52, 55), 76), ((48, 52, 55), 79), ((43, 47, 50), 74), ((43, 47, 50), 71)]):
		for i in range(8):
			t = bar * 2 + i * 0.25
			notes.append(Note(chord[[0, 2, 1, 2][i % 4]], t, t + 0.24, track=0))
		notes += [Note(tune, bar * 2, bar * 2 + 0.95, track=1), Note(tune - 2, bar * 2 + 1, bar * 2 + 1.9, track=1)]
	return sorted(notes, key=lambda n: (n.start, n.pitch)), TempoMap.constant(120)


@pytest.mark.parametrize('one_track', [False, True])
def test_the_melody_stands_out(one_track) -> None:
	notes, tm = song()
	if one_track:
		notes = [Note(n.pitch, n.start, n.end) for n in notes]
	loud = dynamics(notes, tm)
	tune = [v for n, v in zip(notes, loud) if n.pitch > 60]
	rest = [v for n, v in zip(notes, loud) if n.pitch <= 60]
	assert min(tune) >= MELODY - 7 and max(rest) <= ACCOMPANIMENT + 5
	assert dynamics([], tm) == []


def test_a_left_hand_alone_leads() -> None:
	tm = TempoMap.constant(120)
	alone = [Note(45 + i, i * 0.5, i * 0.5 + 0.4, track=0) for i in range(8)]
	later = [Note(76, 10 + i, 10.8 + i, track=1) for i in range(4)]
	loud = dynamics(alone + later, tm)
	assert min(loud) >= MELODY - 7


def test_pedal_follows_the_harmony(tmp_path) -> None:
	notes, tm = song()
	held = pedal(notes, tm)
	assert all(a < b for a, b in held) and all(b < c for (_, b), (c, _) in zip(held, held[1:]))
	assert [round(up, 2) for _, up in held] == [2.0, 4.0, 6.0, 8.0 - 0.01]  # each bar, and the end
	# through a rest it is up
	gap = [Note(n.pitch, n.start + 3 * (n.start >= 4), n.end + 3 * (n.start >= 4)) for n in notes]
	assert not any(a < 5.5 < b for a, b in pedal(gap, tm))
	assert pedal([], tm) == []

	path = str(tmp_path / 't.mid')
	write_midi(path, notes, tm, dynamics(notes, tm), ['L', 'R'], pedal=held)
	back = read_midi(path)
	assert len(back) == len(notes) and all(
		abs(a[1] - b.start) < 0.01 for a, b in zip(sorted(back, key=lambda x: (x[1], x[0])), notes)
	)
	with open(path, 'rb') as f:
		data = f.read()
	for channel in (0, 1):  # both hands' channels get every press
		assert data.count(bytes([0xB0 | channel, 64, 127])) == len(held) == data.count(bytes([0xB0 | channel, 64, 0]))


def test_turning_the_sound_off_and_on(session, tmp_path) -> None:
	jid = converted(session, tmp_path)
	path = f'/api/jobs/{jid}'
	shaped = session('GET', f'{path}/result')[1]
	assert shaped['dynamics'] and shaped['pedal'] is None and len({n['velocity'] for n in shaped['notes']}) > 1
	_, flat = session('POST', f'{path}/sound', {'dynamics': False, 'pedal': True})
	assert {n['velocity'] for n in flat['notes']} == {FLAT} and flat['pedal']
	assert [n['start'] for n in flat['notes']] == [n['start'] for n in shaped['notes']]
	assert bytes([0xB0, 64, 127]) in session('GET', f'{path}/midi?track=0')[1]
	assert session('POST', f'{path}/sound', {'pedal': 'yes'})[0] == 422
