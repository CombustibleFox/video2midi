"""Spots the video cannot settle, and settling them."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from synth import Scene, render
from test_server import call, server, wait  # noqa: F401 (server is a fixture)

from video2midi.midi import read_midi
from video2midi.notes import Note
from video2midi.spots import choose, find_spots

DT = 1 / 30


def test_a_chord_that_starts_unevenly_is_a_spot() -> None:
	chord = [Note(41, 1.0, 2.0), Note(45, 1.0 + 2 * DT, 2.0), Note(48, 1.0 + 2 * DT, 2.0)]
	together = [Note(60, 3.0, 3.5), Note(64, 3.0, 3.5)]
	run = [Note(60 + i, 4.0 + i * 1.5 * DT, 4.0 + (i + 1) * 1.5 * DT) for i in range(5)]  # one key after another
	spots = find_spots(chord + together + run, 30.0)
	assert len(spots) == 1
	spot = spots[0]
	assert sorted(n.pitch for n in spot.notes) == [41, 45, 48]
	assert spot.choice == 'apart' and abs(spot.together - (1.0 + 2 * DT)) < 1e-9
	choose(spot, 'together')
	assert len({n.start for n in chord}) == 1
	choose(spot, 'apart')
	assert [n.start for n in chord] == [1.0, 1.0 + 2 * DT, 1.0 + 2 * DT]


def test_settling_a_spot_in_the_browser_window(server, tmp_path) -> None:  # noqa: F811
	scene = Scene(duration=4.0)
	scene.notes = [(41, 1.0, 2.5, 0), (45, 1.0 + 2 / 30, 2.5, 0), (48, 1.0 + 2 / 30, 2.5, 0), (72, 3.0, 3.5, 1)]
	video = tmp_path / 'roll.mp4'
	render(scene, str(video))
	_, job = call(server, 'POST', '/api/jobs', video.read_bytes(), {'X-Filename': 'roll.mp4'})
	jid = job['id']
	assert wait(server, jid, {'ready'})['status'] == 'ready'
	call(server, 'POST', f'/api/jobs/{jid}/convert', {})
	assert wait(server, jid, {'done'})['status'] == 'done'
	_, res = call(server, 'GET', f'/api/jobs/{jid}/result')
	assert len(res['spots']) == 1
	spot = res['spots'][0]
	assert sorted(spot['pitches']) == [41, 45, 48] and spot['choice'] == 'apart'

	status, png = call(server, 'GET', f'/api/jobs/{jid}/spots/0.png')
	assert status == 200 and png[:8] == b'\x89PNG\r\n\x1a\n'
	assert call(server, 'GET', f'/api/jobs/{jid}/spots/5.png')[0] == 404
	assert call(server, 'POST', f'/api/jobs/{jid}/spots', {'id': 5, 'choice': 'together'})[0] == 422
	assert call(server, 'POST', f'/api/jobs/{jid}/spots', {'id': 0, 'choice': 'maybe'})[0] == 422
	status, res = call(server, 'POST', f'/api/jobs/{jid}/spots', {'id': 0, 'choice': 'together'})
	assert status == 200 and res['spots'][0]['choice'] == 'together'
	starts = {n['start'] for n in res['notes'] if n['pitch'] in (41, 45, 48)}
	assert len(starts) == 1
	_, midi = call(server, 'GET', f'/api/jobs/{jid}/midi')
	(tmp_path / 'out.mid').write_bytes(midi)
	assert len({round(start, 3) for pitch, start, *_ in read_midi(str(tmp_path / 'out.mid')) if pitch in (41, 45, 48)}) == 1
