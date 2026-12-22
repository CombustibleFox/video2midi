"""Fixing notes by hand: one edit at a time to the notes of a conversion, as the page asks for them.

Times are the file's (seconds from its start, as the result gives them). With a grid, edited times
snap to it like the rest of the notes did.
"""

from __future__ import annotations

from dataclasses import replace

from .notes import Note
from .tempo import GRIDS, TempoMap

SHORTEST = 0.02  # seconds: no edit leaves a note shorter than this
TOUCH = 1e-3  # seconds of overlap that is only rounding (the page has times to 4 decimals)
LONGEST_GAP = 2.0  # seconds: the most a join may bridge
CHORD_REACH = 0.15  # seconds: how far from a note the notes it is lined up with may start (or end)
CHORD_TOGETHER = 0.005  # seconds: notes starting this close together are struck together


class EditError(ValueError):
	"""An edit that cannot be made, in words for the person making it."""


Step = tuple[int, int, 'list[Note]']  # how to take an edit back: where, how many notes to replace, with what


def way_back(before: list[Note], after: list[Note]) -> Step:
	"""The step that turns `after` back into `before`: only the notes an edit touched, so a long
	history of a long piece stays small."""
	most = min(len(before), len(after))
	a = 0
	while a < most and before[a] is after[a]:
		a += 1
	z = 0
	while z < most - a and before[-1 - z] is after[-1 - z]:
		z += 1
	return a, len(after) - a - z, before[a : len(before) - z]


def take_back(notes: list[Note], step: Step) -> list[Note]:
	at, count, old = step
	return [*notes[:at], *old, *notes[at + count :]]


def _snap(t: float, tm: TempoMap, grid: str) -> float:
	if grid not in GRIDS:
		return t
	step = GRIDS[grid]
	return tm.time_at(round(tm.beat_at(t) / step) * step)


def _time(d: dict, name: str) -> float:
	try:
		t = float(d[name])
	except (KeyError, TypeError, ValueError) as e:
		raise EditError(f'The edit needs a time "{name}".') from e
	if not 0 <= t < 24 * 3600:
		raise EditError('That time is outside the file.')
	return t


def apply_edit(notes: list[Note], edit: dict, tm: TempoMap, grid: str = 'off') -> tuple[list[Note], Note | None]:
	"""The notes after `edit`, and the note it leaves selected (None after a delete).

	`edit` is {'op': ..., 'index': i, ...}, `i` indexing `notes`:
	- ok:     the note is right as it is: it is no longer in doubt
	- delete: remove it; or {'indices': [...]} (no index): remove all of those
	- split:  {'at': t}: two notes of its key, the second struck at t
	- join:   one note with the next note of its key (the two were one note struck once)
	- set:    {'start': t} and/or {'end': t}: move its start or end
	- align:  start (and end) it with the chord it is struck with: see chord_times
	- add:    {'pitch', 'start', 'end', 'track'} (no index): a note the conversion missed
	A note an edit touches is no longer in doubt.
	"""
	op = edit.get('op')
	out = list(notes)
	if op == 'add' or (op == 'delete' and 'indices' in edit):  # edits not of one existing note
		return _add(notes, edit, tm, grid) if op == 'add' else _delete_many(notes, edit)
	try:
		i = int(edit['index'])
	except (KeyError, TypeError, ValueError) as e:
		raise EditError('The edit needs a note.') from e
	if not 0 <= i < len(notes):
		raise EditError('There is no such note; reload the page.')
	n = notes[i]
	if op == 'ok':
		out[i] = replace(n, doubt='')
		return out, out[i]
	if op == 'delete':
		del out[i]
		return out, None
	if op == 'split':
		at = _snap(_time(edit, 'at'), tm, grid)
		if not n.start + SHORTEST <= at <= n.end - SHORTEST:
			raise EditError('Split a note somewhere along it: step the video until the break is at the keys.')
		first, second = replace(n, end=at, doubt=''), replace(n, start=at, doubt='')
		out[i : i + 1] = [first, second]
		return _sorted(out), second
	if op == 'join':
		later = [j for j, m in enumerate(notes) if m.pitch == n.pitch and m.start > n.start]
		if not later:
			raise EditError('This key has no later note to join.')
		j = min(later, key=lambda j: notes[j].start)
		if notes[j].start - n.end > LONGEST_GAP:
			raise EditError('The next note of this key is too far away to join.')
		joined = replace(n, end=max(n.end, notes[j].end), doubt='')
		out[i] = joined
		del out[j]
		return _sorted(out), joined
	if op in ('set', 'align'):
		if op == 'set':
			start = _snap(_time(edit, 'start'), tm, grid) if 'start' in edit else n.start
			end = _snap(_time(edit, 'end'), tm, grid) if 'end' in edit else n.end
		else:
			start, end = chord_times(notes, i)
			if abs(start - n.start) < TOUCH and abs(end - n.end) < TOUCH:
				raise EditError('It is already in line with the notes next to it.')
		if end - start < SHORTEST:
			raise EditError('A note must end after it starts.')
		if any(m is not n and m.pitch == n.pitch and m.start < end - TOUCH and m.end > start + TOUCH for m in notes):
			raise EditError('That would run into the next note of this key.')
		out[i] = replace(n, start=start, end=end, doubt='')
		return _sorted(out), out[i]
	raise EditError('Unknown edit.')


def _delete_many(notes: list[Note], edit: dict) -> tuple[list[Note], None]:
	try:
		gone = {int(j) for j in edit['indices']}
	except (TypeError, ValueError) as e:
		raise EditError('The edit needs the notes to delete.') from e
	if not gone or not all(0 <= j < len(notes) for j in gone):
		raise EditError('There is no such note; reload the page.')
	return [m for j, m in enumerate(notes) if j not in gone], None


def _add(notes: list[Note], edit: dict, tm: TempoMap, grid: str) -> tuple[list[Note], Note]:
	try:
		pitch, track = int(edit['pitch']), int(edit.get('track', 0))
	except (KeyError, TypeError, ValueError) as e:
		raise EditError('The new note needs a key.') from e
	if not 0 <= pitch <= 127 or track not in {n.track for n in notes} | {0}:
		raise EditError('There is no such key or track.')
	start, end = _snap(_time(edit, 'start'), tm, grid), _snap(_time(edit, 'end'), tm, grid)
	if end - start < SHORTEST:
		raise EditError('The new note is too short.')
	if any(n.pitch == pitch and n.start < end - TOUCH and n.end > start + TOUCH for n in notes):
		raise EditError('That key already has a note there.')
	like = [n for n in notes if n.track == track]
	color = like[0].color if like else (200, 200, 200)
	note = Note(pitch, start, end, color, track)
	out = [*notes, note]
	return _sorted(out), note


def chord_times(notes: list[Note], i: int) -> tuple[float, float]:
	"""Where note i would start and end lined up with the chord it is struck with: the start shared
	by the most notes of other keys starting within CHORD_REACH of it, and the end of a note of that
	chord ending within CHORD_REACH of its own end (else its own end)."""
	n = notes[i]
	near = [m for m in notes if m.pitch != n.pitch and abs(m.start - n.start) <= CHORD_REACH]
	if not near:
		raise EditError('No note of another key starts near this one.')

	# the chord: the start most of them share (within CHORD_TOGETHER), then the one with the most
	# notes of its own hand, then the nearest
	def together(t: float) -> list[Note]:
		return [m for m in near if abs(m.start - t) < CHORD_TOGETHER]

	def rank(m: Note) -> tuple[int, int, float]:
		chord = together(m.start)
		return len(chord), sum(c.track == n.track for c in chord), -abs(m.start - n.start)

	start = max(near, key=rank).start
	chord = together(start)
	ends = [m.end for m in chord if abs(m.end - n.end) <= CHORD_REACH]
	end = min(ends, key=lambda e: abs(e - n.end)) if ends else n.end
	return start, end


def _sorted(notes: list[Note]) -> list[Note]:
	return sorted(notes, key=lambda n: (n.start, n.pitch))
