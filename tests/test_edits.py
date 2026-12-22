"""Fixing notes by hand."""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from video2midi.edits import EditError, apply_edit
from video2midi.notes import Note
from video2midi.tempo import TempoMap

TM = TempoMap.constant(120.0)  # a beat is 0.5 s


def notes() -> list[Note]:
	return [
		Note(60, 0.0, 1.0, doubt='joined'),
		Note(64, 0.0, 0.5, track=1),
		Note(60, 1.2, 1.5),
		Note(67, 2.0, 2.1, doubt='short'),
	]


def test_a_note_found_right_is_no_longer_in_doubt() -> None:
	out, picked = apply_edit(notes(), {'op': 'ok', 'index': 3}, TM)
	assert picked is not None and picked.doubt == '' and len(out) == 4


def test_split_join_delete_and_move() -> None:
	out, picked = apply_edit(notes(), {'op': 'split', 'index': 0, 'at': 0.5}, TM)
	sixty = [(n.start, n.end) for n in out if n.pitch == 60]
	assert sixty == [(0.0, 0.5), (0.5, 1.0), (1.2, 1.5)] and picked.start == 0.5
	assert all(not n.doubt for n in out if n.pitch == 60)

	out, picked = apply_edit(notes(), {'op': 'join', 'index': 0}, TM)
	assert [(n.start, n.end) for n in out if n.pitch == 60] == [(0.0, 1.5)]

	out, picked = apply_edit(notes(), {'op': 'delete', 'index': 3}, TM)
	assert picked is None and [n.pitch for n in out] == [60, 64, 60]

	out, picked = apply_edit(notes(), {'op': 'set', 'index': 3, 'start': 1.9, 'end': 2.4}, TM)
	assert (picked.start, picked.end) == (1.9, 2.4)


def test_adding_a_missed_note_takes_its_track_colour() -> None:
	out, picked = apply_edit(notes(), {'op': 'add', 'pitch': 72, 'start': 3.0, 'end': 3.5, 'track': 1}, TM)
	assert picked in out and picked.track == 1 and picked.color == notes()[1].color
	assert out[-1] is picked  # kept in time order


def test_a_note_may_touch_its_neighbours_to_the_rounding_of_the_page() -> None:
	# the page has times to 4 decimals: 0.99996 is the end of the note before
	out, picked = apply_edit(notes(), {'op': 'add', 'pitch': 60, 'start': 0.99996, 'end': 1.20004}, TM)
	assert picked is not None and len(out) == 5


def test_a_note_lines_up_with_the_chord_it_is_struck_with() -> None:
	chord = [Note(60, 1.0, 2.0), Note(64, 1.0, 2.0), Note(67, 1.06, 1.95), Note(48, 3.0, 4.0)]
	_, picked = apply_edit(chord, {'op': 'align', 'index': 2}, TM)
	assert picked is not None and (picked.start, picked.end) == (1.0, 2.0)
	# the chord wins over notes of the other hand that start a little nearer
	_, picked = apply_edit([*chord, Note(36, 1.01, 1.5, track=1)], {'op': 'align', 'index': 2}, TM)
	assert picked is not None and picked.start == 1.0
	# a note far from the rest stays: nothing to line up with
	with pytest.raises(EditError):
		apply_edit(chord, {'op': 'align', 'index': 3}, TM)
	# only the start lines up when no note of the chord ends near its end
	_, picked = apply_edit([Note(60, 1.0, 2.0), Note(67, 1.05, 1.5)], {'op': 'align', 'index': 1}, TM)
	assert picked is not None and (picked.start, picked.end) == (1.0, 1.5)
	with pytest.raises(EditError):  # already in line
		apply_edit(chord, {'op': 'align', 'index': 1}, TM)


def test_several_notes_go_at_once() -> None:
	out, picked = apply_edit(notes(), {'op': 'delete', 'indices': [0, 2, 3]}, TM)
	assert picked is None and [n.pitch for n in out] == [64]
	with pytest.raises(EditError):
		apply_edit(notes(), {'op': 'delete', 'indices': [1, 9]}, TM)


def test_edits_snap_to_the_grid_the_notes_were_snapped_to() -> None:
	_, picked = apply_edit(notes(), {'op': 'split', 'index': 0, 'at': 0.52}, TM, grid='1/8')
	assert picked.start == 0.5


@pytest.mark.parametrize(
	'edit',
	[
		{'op': 'split', 'index': 0, 'at': 1.0},  # not inside the note
		{'op': 'join', 'index': 2},  # no later note of the key
		{'op': 'set', 'index': 0, 'end': 1.3},  # runs into the next note of the key
		{'op': 'add', 'pitch': 60, 'start': 0.5, 'end': 0.8},  # the key has a note there
		{'op': 'delete', 'index': 9},
		{'op': 'paint', 'index': 0},
	],
)
def test_impossible_edits_are_refused(edit: dict) -> None:
	with pytest.raises(EditError):
		apply_edit(notes(), edit, TM)
