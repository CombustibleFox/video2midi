"""Command line interface: `python -m video2midi video.mp4`."""

from __future__ import annotations

import argparse
import os
import sys
import time

from . import __version__
from .convert import Options, convert
from .keyboard import KeyboardNotFoundError, parse_note
from .notes import Settings
from .tempo import GRIDS

VIDEO_EXTS = ('.mp4', '.mkv', '.webm', '.avi', '.mov', '.m4v', '.mpg', '.mpeg', '.flv', '.wmv')


def parse_time(text: str) -> float:
	"""Seconds from `75`, `75.5`, `1:15` or `0:01:15`."""
	seconds = 0.0
	for part in text.split(':'):
		seconds = seconds * 60 + float(part)
	return seconds


def build_parser() -> argparse.ArgumentParser:
	p = argparse.ArgumentParser(
		prog='video2midi',
		description=(
			'Convert falling-notes piano videos (Synthesia and similar) to MIDI. '
			'Run without arguments to open it in your web browser.'
		),
	)
	p.add_argument('inputs', nargs='*', help='video files or folders of videos (none: open the browser window)')
	p.add_argument('-o', '--output', help='output .mid file (one input) or folder (default: next to each video)')
	p.add_argument('--start', type=parse_time, default=0.0, help='start time, seconds or m:ss')
	p.add_argument('--end', type=parse_time, help='end time, seconds or m:ss')
	p.add_argument(
		'--sensitivity', type=float, default=1.0, help='above 1 catches fainter bars, below 1 is stricter (default 1)'
	)
	p.add_argument('--min-duration', type=float, default=0.03, help='drop notes shorter than this many seconds (default 0.03)')
	p.add_argument('--single-track', action='store_true', help='put every note on one track, ignoring colours')
	p.add_argument('--no-bars', action='store_true', help=argparse.SUPPRESS)  # no longer used: notes always come from the bars
	p.add_argument(
		'--split-at',
		type=parse_note,
		metavar='NOTE',
		help='for one-colour videos: notes below NOTE (e.g. C4) go on a left-hand track',
	)
	p.add_argument(
		'--hue-tolerance',
		type=float,
		default=30.0,
		help='degrees of hue that still count as the same hand colour (default 30)',
	)
	p.add_argument(
		'--octave-shift', type=int, default=0, help='move every note by this many octaves (if the keyboard was cropped)'
	)
	p.add_argument(
		'--keyboard-rows',
		type=int,
		nargs=2,
		metavar=('TOP', 'BOTTOM'),
		help='only look for the keyboard between these pixel rows',
	)
	p.add_argument(
		'--bpm',
		type=float,
		default=None,
		help='tempo written to the file (default: found in the music, with any tempo changes); '
		'note timing is unchanged unless --grid is given',
	)
	p.add_argument('--steady-tempo', action='store_true', help='find one tempo for the whole piece, no tempo changes')
	p.add_argument(
		'--grid',
		choices=['off', *GRIDS],
		default='off',
		help='snap notes to this note value, following the tempo (default off: keep the times they were played at)',
	)
	p.add_argument('--keep-intro', action='store_true', help='start the file at the start of the video, not at the first note')
	p.add_argument('--flat', action='store_true', help='make every note equally loud, instead of bringing out the melody')
	p.add_argument('--pedal', action='store_true', help='add a sustain pedal that changes with the harmony')
	p.add_argument('--debug', metavar='DIR', help='write keyboard.png, notes.png and info.txt for each video into DIR')
	p.add_argument('--gui', action='store_true', help='open the browser window, with any given videos already opened')
	p.add_argument('--tk', action='store_true', help='open the classic desktop window instead of the browser one')
	p.add_argument('--port', type=int, default=None, help='port for the browser window (default 8732)')
	p.add_argument('--no-browser', action='store_true', help='start the browser window server without opening a browser')
	p.add_argument('--version', action='version', version=f'%(prog)s {__version__}')
	return p


def _collect(inputs: list[str]) -> list[str]:
	paths = []
	for item in inputs:
		if os.path.isdir(item):
			paths += sorted(os.path.join(item, f) for f in os.listdir(item) if f.lower().endswith(VIDEO_EXTS))
		else:
			paths.append(item)
	return paths


def _progress(fraction: float) -> None:
	width = 30
	done = int(fraction * width)
	sys.stderr.write(f'\r  [{"#" * done}{"." * (width - done)}] {fraction:4.0%}')
	if fraction >= 1:
		sys.stderr.write('\n')
	sys.stderr.flush()


def main(argv: list[str] | None = None) -> int:
	args = build_parser().parse_args(argv)
	if args.tk:
		from .gui import main as gui_main  # noqa: PLC0415 - tkinter only when needed

		return gui_main(args.inputs)
	if args.gui or not args.inputs:
		from .server import DEFAULT_PORT  # noqa: PLC0415
		from .server import main as server_main  # noqa: PLC0415

		return server_main(args.inputs, port=args.port or DEFAULT_PORT, browser=not args.no_browser)
	paths = _collect(args.inputs)
	if not paths:
		print('no videos found', file=sys.stderr)
		return 2
	out_is_dir = args.output and (len(paths) > 1 or os.path.isdir(args.output) or not args.output.lower().endswith('.mid'))
	failures = 0
	for path in paths:
		if not os.path.isfile(path):
			print(f'{path}: no such file', file=sys.stderr)
			failures += 1
			continue
		stem = os.path.splitext(os.path.basename(path))[0]
		if out_is_dir:
			os.makedirs(args.output, exist_ok=True)
			output = os.path.join(args.output, stem + '.mid')
		else:
			output = args.output or os.path.splitext(path)[0] + '.mid'
		debug = os.path.join(args.debug, stem) if args.debug and len(paths) > 1 else args.debug
		options = Options(
			start=args.start,
			end=args.end,
			keyboard_rows=tuple(args.keyboard_rows) if args.keyboard_rows else None,
			octave_shift=args.octave_shift,
			bpm=args.bpm,
			tempo_changes=not args.steady_tempo,
			grid=args.grid,
			trim=not args.keep_intro,
			dynamics=not args.flat,
			pedal=args.pedal,
			debug_dir=debug,
			settings=Settings(
				sensitivity=args.sensitivity,
				min_duration=args.min_duration,
				hue_tolerance=args.hue_tolerance,
				split_at=args.split_at,
				single_track=args.single_track,
			),
		)
		began = time.time()
		try:
			convert(path, output, options, progress=_progress if sys.stderr.isatty() else None)
		except KeyboardNotFoundError as e:
			print(f'{path}: {e} (if it is there, point at it with --keyboard-rows TOP BOTTOM)', file=sys.stderr)
			failures += 1
			continue
		except OSError as e:
			print(f'{path}: {e}', file=sys.stderr)
			failures += 1
			continue
		print(f'  done in {time.time() - began:.1f} s')
	return 1 if failures else 0
