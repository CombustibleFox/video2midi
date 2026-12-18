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


class EditError(ValueError):
	"""An edit that cannot be made, in words for the person making it."""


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
	- delete: remove it
	- split:  {'at': t}: two notes of its key, the second struck at t
	- join:   one note with the next note of its key (the two were one note struck once)
	- set:    {'start': t} and/or {'end': t}: move its start or end
	- add:    {'pitch', 'start', 'end', 'track'} (no index): a note the conversion missed
	A note an edit touches is no longer in doubt.
	"""
	op = edit.get('op')
	out = list(notes)
	if op == 'add':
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
		out.append(note)
		return _sorted(out), note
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
	if op == 'set':
		start = _snap(_time(edit, 'start'), tm, grid) if 'start' in edit else n.start
		end = _snap(_time(edit, 'end'), tm, grid) if 'end' in edit else n.end
		if end - start < SHORTEST:
			raise EditError('A note must end after it starts.')
		if any(m is not n and m.pitch == n.pitch and m.start < end - TOUCH and m.end > start + TOUCH for m in notes):
			raise EditError('That would run into the next note of this key.')
		out[i] = replace(n, start=start, end=end, doubt='')
		return _sorted(out), out[i]
	raise EditError('Unknown edit.')


def _sorted(notes: list[Note]) -> list[Note]:
	return sorted(notes, key=lambda n: (n.start, n.pitch))
