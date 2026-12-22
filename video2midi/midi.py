"""Minimal Standard MIDI File writer and reader (no MIDI library needed)."""

from __future__ import annotations

import struct
from typing import TYPE_CHECKING

from .expression import FLAT
from .tempo import TempoMap

if TYPE_CHECKING:
	from collections.abc import Iterable, Sequence

	from .notes import Note

PPQ = 480


def _varlen(value: int) -> bytes:
	out = [value & 0x7F]
	value >>= 7
	while value:
		out.append(0x80 | (value & 0x7F))
		value >>= 7
	return bytes(reversed(out))


def _chunk(kind: bytes, data: bytes) -> bytes:
	return kind + struct.pack('>I', len(data)) + data


def _track(events: Iterable[tuple[int, int, bytes]]) -> bytes:
	"""events: (tick, order, raw bytes); note-offs sort before note-ons at the same tick."""
	data = bytearray()
	last = 0
	for tick, _, raw in sorted(events, key=lambda e: (e[0], e[1])):
		data += _varlen(tick - last) + raw
		last = tick
	data += b'\x00\xff\x2f\x00'
	return _chunk(b'MTrk', bytes(data))


def _meta(kind: int, payload: bytes) -> bytes:
	return bytes([0xFF, kind]) + _varlen(len(payload)) + payload


def write_midi(
	path: str,
	notes: list[Note],
	tempo: float | TempoMap = 120.0,
	velocity: int | Sequence[int] = FLAT,
	track_names: list[str] | None = None,
	program: int = 0,
	pedal: Iterable[tuple[float, float]] = (),
) -> None:
	"""Write a type-1 MIDI file with one track (and channel) per `note.track`.

	`tempo` is a BPM or a TempoMap with beat 0 at time 0; either way the notes sound at their own times.
	`velocity` is how loud every note is, or one for each; `pedal` when the pedal is held (down, up).
	"""
	tm = tempo if isinstance(tempo, TempoMap) else TempoMap.constant(tempo)

	def ticks(seconds: float) -> int:
		return int(round(tm.beat_at(seconds) * PPQ))

	loud = [velocity] * len(notes) if isinstance(velocity, int) else list(velocity)
	tracks = sorted({n.track for n in notes}) or [0]
	# time signatures: n/4 bars, from the bar line at or before the start of the file
	conductor = []
	for i, (beat, n) in enumerate(tm.bars):
		nxt = tm.bars[i + 1][0] if i + 1 < len(tm.bars) else None
		if nxt is not None and nxt <= 0:
			continue
		conductor.append((max(int(round(beat * PPQ)), 0), 0, _meta(0x58, bytes([int(n), 2, 24, 8]))))
	for beat, bpm in zip(tm.B, tm.bpms):
		conductor.append((int(round(beat * PPQ)), 1, _meta(0x51, struct.pack('>I', int(round(60_000_000 / bpm)))[1:])))
	chunks = [_track(conductor)]
	for i, t in enumerate(tracks):
		channel = i if i < 9 else i + 1  # skip the drum channel
		channel %= 16
		name = track_names[i] if track_names and i < len(track_names) else f'Track {i + 1}'
		events = [
			(0, 0, _meta(0x03, name.encode('utf-8'))),
			(0, 1, bytes([0xC0 | channel, program])),
		]
		for down, up in pedal:  # on every track: each has its own channel, and may be opened alone
			a, b = ticks(down), ticks(up)
			if b > a:
				events.append((a, 4, bytes([0xB0 | channel, 64, 127])))
				events.append((b, 1, bytes([0xB0 | channel, 64, 0])))
		for n, v in zip(notes, loud):
			if n.track != t:
				continue
			start = ticks(n.start)
			end = max(ticks(n.end), start + 1)
			events.append((start, 3, bytes([0x90 | channel, n.pitch, v])))
			events.append((end, 2, bytes([0x80 | channel, n.pitch, 0])))
		chunks.append(_track(events))
	header = _chunk(b'MThd', struct.pack('>HHH', 1, len(chunks), PPQ))
	with open(path, 'wb') as f:
		f.write(header + b''.join(chunks))


def read_midi(path: str) -> list[tuple[int, float, float, int]]:
	"""Read notes as (pitch, start seconds, end seconds, track index)."""
	with open(path, 'rb') as f:
		data = f.read()
	if data[:4] != b'MThd':
		msg = 'not a MIDI file'
		raise ValueError(msg)
	_, ntracks, division = struct.unpack('>HHH', data[8:14])
	pos = 8 + struct.unpack('>I', data[4:8])[0]
	tempos = []  # (tick, microseconds per quarter)
	raw_notes = []  # (pitch, start tick, end tick, track)
	for ti in range(ntracks):
		size = struct.unpack('>I', data[pos + 4 : pos + 8])[0]
		body, pos = data[pos + 8 : pos + 8 + size], pos + 8 + size
		i = tick = status = 0
		open_notes: dict[tuple[int, int], list[int]] = {}
		while i < len(body):
			delta = 0
			while True:
				b = body[i]
				i += 1
				delta = (delta << 7) | (b & 0x7F)
				if b < 0x80:
					break
			tick += delta
			if body[i] >= 0x80:
				status = body[i]
				i += 1
			if status == 0xFF:
				kind = body[i]
				i += 1
				length = 0
				while True:
					b = body[i]
					i += 1
					length = (length << 7) | (b & 0x7F)
					if b < 0x80:
						break
				if kind == 0x51:
					tempos.append((tick, int.from_bytes(body[i : i + 3], 'big')))
				i += length
			elif status in (0xF0, 0xF7):
				length = 0
				while True:
					b = body[i]
					i += 1
					length = (length << 7) | (b & 0x7F)
					if b < 0x80:
						break
				i += length
			else:
				kind, ch = status & 0xF0, status & 0x0F
				nbytes = 1 if kind in (0xC0, 0xD0) else 2
				args = body[i : i + nbytes]
				i += nbytes
				if kind == 0x90 and args[1] > 0:
					open_notes.setdefault((ch, args[0]), []).append(tick)
				elif kind in (0x80, 0x90) and open_notes.get((ch, args[0])):
					start = open_notes[(ch, args[0])].pop(0)
					raw_notes.append((args[0], start, tick, ti))
	tempos = sorted(tempos) or [(0, 500_000)]
	if tempos[0][0] != 0:
		tempos.insert(0, (0, 500_000))

	def seconds(tick: int) -> float:
		total, last_tick, last_tempo = 0.0, 0, tempos[0][1]
		for t, tempo in tempos[1:]:
			if t >= tick:
				break
			total += (t - last_tick) * last_tempo / division / 1e6
			last_tick, last_tempo = t, tempo
		return total + (tick - last_tick) * last_tempo / division / 1e6

	return sorted((p, seconds(s), seconds(e), t) for p, s, e, t in raw_notes)
