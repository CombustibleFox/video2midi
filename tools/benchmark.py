"""Measure note detection on real music: python tools/benchmark.py [STYLE ...] [--misses]

Renders passages of the MIDI files in midis/ as falling-notes videos in many styles, squeezes
them through lossy H.264 (needs ffmpeg) as a video site does, converts them, and compares the
notes with the ones drawn. Unlike the unit tests, which must all pass, this is a score to watch:
run it before and after a change to notes.py, roll.py or scene.py.

Rendered videos are kept in --cache (default: a folder in the system's temporary folder), so
later runs only convert. `--rolls` also keeps the rebuilt piano rolls: much faster for work on
notes.py alone, but it does not see changes to roll.py, scene.py or keyboard.py.
"""

from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import pickle
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, replace

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, 'tests'))

from synth import Scene as Layout
from synth import layout

from video2midi.keyboard import note_name
from video2midi.midi import read_midi
from video2midi.notes import Settings, assign_tracks, detect
from video2midi.roll import build_roll
from video2midi.scene import analyse
from video2midi.video import Video

Truth = list[tuple[int, float, float, int]]  # pitch, start, end, hand


@dataclass
class Style:
	song: str  # start of a file name in midis/
	at: float = 20.0  # where in the song the passage starts
	width: int = 1280
	height: int = 720
	fps: float = 30.0
	crf: int = 26  # H.264 quality: higher is worse
	speed: float = 0.35  # screen heights per second
	lowest_white: int = 21
	white_keys: int = 52
	background: tuple = (32, 28, 26)
	colors: tuple = ((235, 170, 60), (90, 210, 110))  # BGR: left, right hand
	black_shade: float = 0.72  # black keys' bars against white keys'
	inset: float = 0.06  # share of a white key its bar leaves free on either side
	black_width: float = 1.0  # black keys' bars against the key
	radius: float = 0.18  # of the bars' corners, in white key widths
	outline: float = 0.0  # brightness of the bars' outline against the bar (0: none)
	hollow: bool = False
	alpha: float = 1.0  # how opaque the bars are
	gradient: bool = False  # bars brighter at their left side
	glow: float = 0.0  # light around the bars
	sparks: bool = False
	labels: bool = False
	guides: bool = False  # lines behind the bars at every C and F
	picture: bool = False  # a slowly moving picture behind the bars
	lit: bool = True  # keys light up with their notes
	hands: bool = False  # a filmed piano: hands over the keys
	gap: float = 0.0  # seconds a bar is drawn short of its note's end


STYLES = {
	'plain': Style('Pirates of the Caribbean Medley'),
	'rounded': Style('Victory', 40, radius=0.35, outline=0.6),
	'onecolour': Style('BAD APPLE', 30, colors=((230, 160, 60),) * 2, outline=0.5),
	'oneshade': Style('First Step', 60, colors=((230, 160, 60),) * 2, black_shade=1.0, radius=0.25),
	'unlit': Style('Crazy Piano Mix', 30, lit=False, outline=0.55),
	'glow': Style('ABBA', 30, glow=0.55, sparks=True),
	'labels': Style('ALAN WALKER - DARKSIDE', 30, labels=True, outline=0.5, white_keys=36, lowest_white=36),
	'guides': Style('GHOSTBUSTERS', 20, guides=True, colors=((200, 90, 160), (60, 160, 230))),
	'picture': Style('RED ALERT', 20, picture=True, alpha=0.85),
	'dim': Style('Main Theme - Fairy', 20, colors=((95, 70, 40), (50, 90, 45)), crf=30),
	'hollow': Style('All Star', 20, hollow=True, outline=1.0),
	'lowres': Style('AXEL F', 20, width=640, height=360, crf=30, outline=0.5),
	'fast': Style('Crazy Piano! MILO', 20, fps=60, speed=0.8),
	'slowfps': Style('Not Evil', 20, fps=24, speed=0.6, gradient=True),
	'filmed': Style('IMPOSSIBLE REMIX', 20, hands=True, glow=0.3, width=1920, height=1080),
	'white': Style('Game of Thrones', 20, colors=((240, 240, 240), (250, 215, 180)), glow=0.35),
}
LENGTH = 14.0  # seconds of music in each video
LEAD = 1.5  # seconds before the first note reaches the keys


def passage(style: Style, scene: Layout) -> Truth:
	"""The notes of the song from `style.at` on, each key played by one note at a time."""
	path = sorted(glob.glob(os.path.join(ROOT, 'midis', glob.escape(style.song) + '*.mid')))[0]
	keys = layout(scene)
	song = read_midi(path)
	tracks = sorted({n[3] for n in song}, key=lambda t: np.mean([n[0] for n in song if n[3] == t]))
	notes = sorted(
		(s - style.at, e - style.at, p, int(tracks.index(t) >= len(tracks) / 2) if len(tracks) > 1 else int(p >= 60))
		for p, s, e, t in song
		if p in keys and style.at <= s < style.at + LENGTH - 0.5
	)
	# some of the files have a glitch where dozens of notes start at once: nobody plays that, and
	# the converter drops it as a flash on purpose
	starts = np.array([n[0] for n in notes])
	notes = [n for n in notes if (np.abs(starts - n[0]) <= 0.05).sum() <= 12]
	out: list[list] = []
	last: dict[int, list] = {}
	for s, e, p, h in notes:
		before = last.get(p)
		if before is not None:
			if s - before[1] < 0.07:
				continue  # struck twice at once
			if before[2] > s - 0.02:  # still held: it ends where this one starts, with no gap
				before[2] = s
		note = [p, s, min(max(e, s + 0.06), LENGTH), h]
		out.append(note)
		last[p] = note
	return [(p, s + LEAD, e + LEAD, h) for p, s, e, h in out]


def _bar(img: np.ndarray, box: tuple, r: float, color: tuple, thickness: int = -1) -> None:
	"""A rounded rectangle at sub-pixel places."""
	x0, y0, x1, y1 = box
	r = max(0.0, min(r, (x1 - x0) / 2, (y1 - y0) / 2))
	a = np.linspace(0, np.pi / 2, 5)
	pts = []
	for cx, cy, turn in ((x1 - r, y1 - r, 0), (x0 + r, y1 - r, 1), (x0 + r, y0 + r, 2), (x1 - r, y0 + r, 3)):
		pts += [(cx + r * np.cos(t + turn * np.pi / 2), cy + r * np.sin(t + turn * np.pi / 2)) for t in a]
	poly = np.round((np.array(pts) - 0.5) * 16).astype(np.int32)
	if thickness < 0:
		cv2.fillPoly(img, [poly], color, cv2.LINE_AA, 4)
	else:
		cv2.polylines(img, [poly], True, color, thickness, cv2.LINE_AA, 4)


def render(style: Style, path: str) -> Truth:
	h, w = style.height, style.width
	scene = Layout(width=w, height=h, lowest_white=style.lowest_white, white_keys=style.white_keys)
	keys = layout(scene)
	truth = passage(style, scene)
	rng = np.random.default_rng(0)
	top, bottom = int(0.72 * h), int(0.96 * h)
	black_bottom = top + int(0.62 * (bottom - top))
	ww = w / style.white_keys
	line = max(1, round(h / 540))
	speed = style.speed * h

	still = np.full((h, w, 3), style.background, np.uint8)
	if style.guides:
		for p, (x0, _, black) in keys.items():
			if not black and p % 12 in (0, 5):
				cv2.line(still, (int(x0), 0), (int(x0), top), (75, 70, 68), line)
	board = still.copy()
	for x0, x1, black in sorted(keys.values(), key=lambda key: key[2]):
		cv2.rectangle(
			board, (int(x0), top), (int(x1), black_bottom if black else bottom), (22, 22, 22) if black else (232, 232, 232), -1
		)
		if not black:
			cv2.line(board, (int(x0), top), (int(x0), bottom), (140, 140, 140), line)
	noise = cv2.resize(rng.uniform(0, 1, (12, 24, 3)).astype(np.float32), (2 * w, h), interpolation=cv2.INTER_CUBIC)

	def shade(p: int, hand: int) -> tuple:
		return tuple(int(c * (style.black_shade if keys[p][2] else 1)) for c in style.colors[hand])

	command = [
		'ffmpeg',
		'-y',
		'-loglevel',
		'error',
		'-f',
		'rawvideo',
		'-pix_fmt',
		'bgr24',
		'-s',
		f'{w}x{h}',
		'-r',
		str(style.fps),
	]
	command += [
		'-i',
		'-',
		'-c:v',
		'libx264',
		'-threads',
		'1',
		'-preset',
		'veryfast',
		'-crf',
		str(style.crf),
		'-pix_fmt',
		'yuv420p',
		path,
	]
	with subprocess.Popen(command, stdin=subprocess.PIPE) as out:
		for f in range(int((LEAD + LENGTH + 1.0) * style.fps)):
			t = f / style.fps
			if style.picture:
				x = int(f * 0.7)
				img = (30 + 60 * np.clip(noise[:, x : x + w], 0, 1)).astype(np.uint8)
			else:
				img = still.copy()
			bars = img.copy()
			for p, s, e, hand in sorted(truth, key=lambda n: keys[n[0]][2]):  # black keys' bars on top
				x0, x1, black = keys[p]
				y1, y0 = top - (s - t) * speed, top - (e - style.gap - t) * speed
				if y1 <= 0 or y0 >= top:
					continue
				if black:
					half = style.black_width * (x1 - x0) / 2
					box = ((x0 + x1) / 2 - half, y0, (x0 + x1) / 2 + half, y1)
				else:
					box = (x0 + style.inset * ww, y0, x1 - style.inset * ww, y1)
				color = shade(p, hand)
				if not style.hollow:
					_bar(bars, box, style.radius * ww, color)
				if style.gradient:
					third = (box[0], y0, box[0] + (box[2] - box[0]) / 3, y1)
					_bar(bars, third, style.radius * ww, tuple(min(255, int(c * 1.25)) for c in color))
				if style.outline:
					_bar(bars, box, style.radius * ww, tuple(int(c * style.outline) for c in color), line)
				if style.labels:
					size = ww / 45
					name = note_name(p)[:-1]
					(tw, _), _ = cv2.getTextSize(name, cv2.FONT_HERSHEY_SIMPLEX, size, line)
					at = (int((box[0] + box[2] - tw) / 2), int(y1 - 0.15 * ww))
					cv2.putText(bars, name, at, cv2.FONT_HERSHEY_SIMPLEX, size, (20, 20, 20), line + 2, cv2.LINE_AA)
					cv2.putText(bars, name, at, cv2.FONT_HERSHEY_SIMPLEX, size, (250, 250, 250), line, cv2.LINE_AA)
			if style.glow:
				small = cv2.resize(cv2.subtract(bars, img), (w // 4, h // 4), interpolation=cv2.INTER_AREA)
				light = cv2.resize(cv2.GaussianBlur(small, (0, 0), ww / 8), (w, h))
				bars = cv2.max(bars, cv2.addWeighted(light, style.glow, img, 1.0, 0))
			img = bars if style.alpha >= 1 else cv2.addWeighted(bars, style.alpha, img, 1 - style.alpha, 0)
			img[top:] = board[top:]
			active = [(p, hand) for p, s, e, hand in truth if s <= t < e]
			if style.lit:
				held = dict(active)
				for p, (x0, x1, black) in sorted(keys.items(), key=lambda kv: kv[1][2]):
					if p in held:
						cv2.rectangle(
							img,
							(int(x0) + line, top),
							(int(x1) - line, black_bottom if black else bottom),
							shade(p, held[p]),
							-1,
						)
					elif black and (p - 1 in held or p + 1 in held):  # drawn over the lit white key
						cv2.rectangle(img, (int(x0), top), (int(x1), black_bottom), (22, 22, 22), -1)
			if style.sparks:
				for p, _ in active:
					cx = (keys[p][0] + keys[p][1]) / 2
					cv2.ellipse(
						img, (int(cx), top), (int(0.8 * ww), int(0.3 * ww)), 0, 180, 360, (240, 250, 255), -1, cv2.LINE_AA
					)
					for _ in range(8):
						at = (int(cx + rng.normal(0, 0.5 * ww)), int(top - abs(rng.normal(0, 2 * ww))))
						cv2.circle(img, at, int(rng.integers(1, 2 + line)), (200, 240, 255), -1, cv2.LINE_AA)
			if style.hands:
				for hand in (0, 1):
					played = [(keys[p][0] + keys[p][1]) / 2 for p, x in active if x == hand]
					cx = np.mean(played) if played else w * (0.3 + 0.4 * hand)
					cv2.ellipse(
						img,
						(int(cx), bottom + 5),
						(int(4 * ww), int(0.75 * (bottom - top))),
						0,
						0,
						360,
						(130, 160, 205),
						-1,
						cv2.LINE_AA,
					)
			out.stdin.write(img.tobytes())
		out.stdin.close()
	return truth


def wrong_hands(pairs: list[tuple[int, int]]) -> int:
	"""Notes on the wrong track, given (hand, track) of each: tracks may be numbered either way
	round (one hand alone is always track 0), but the lower hand comes first when there are two."""
	if len({hand for hand, _ in pairs}) == 2 and len({track for _, track in pairs}) == 2:
		return sum(hand != track for hand, track in pairs)
	return len(pairs) - max((sum(x == p for x in pairs) for p in set(pairs)), default=0)


def score(truth: Truth, found: list, fps: float) -> dict:
	"""Notes matched one to one: same key, starting within 50 ms (closest first)."""
	pairs = sorted(
		(abs(n.start - s), i, j)
		for i, (p, s, _, _) in enumerate(truth)
		for j, n in enumerate(found)
		if n.pitch == p and abs(n.start - s) <= 0.05
	)
	match: dict[int, int] = {}
	used = set()
	for _, i, j in pairs:
		if i not in match and j not in used:
			match[i] = j
			used.add(j)
	missed = [truth[i] for i in range(len(truth)) if i not in match]
	extra = [found[j] for j in range(len(found)) if j not in used]
	late = [abs(found[j].start - truth[i][1]) for i, j in match.items()]
	ends = [abs(found[j].end - truth[i][2]) <= max(0.05, 0.2 * (truth[i][2] - truth[i][1])) for i, j in match.items()]
	return {
		'notes': len(truth),
		'missed': missed,
		'extra': [(n.pitch, round(n.start, 3), round(n.end, 3), n.doubt) for n in extra],
		'ends': sum(not x for x in ends),
		'onset_ms': 1000 * float(np.mean(late)) if late else 0.0,
		'hands': wrong_hands([(truth[i][3], found[j].track) for i, j in match.items()]),
	}


def run(name: str, cache: str, keep_rolls: bool, shift: int = 0) -> tuple[str, dict]:
	style = STYLES[name]
	if shift:  # the song of another style, from another place in it
		names = list(STYLES)
		style = replace(style, song=STYLES[names[(names.index(name) + shift) % len(names)]].song, at=style.at + 7 * shift)
	cv2.setNumThreads(1)
	mark = hashlib.sha1(json.dumps([asdict(style), LENGTH, LEAD]).encode()).hexdigest()[:10]
	base = os.path.join(cache, f'{name}-{mark}')
	began = time.time()
	if not os.path.exists(base + '.json'):
		truth = render(style, base + '.mp4')
		with open(base + '.json', 'w', encoding='utf-8') as f:
			json.dump(truth, f)
	with open(base + '.json', encoding='utf-8') as f:
		truth = [tuple(x) for x in json.load(f)]
	rendered = time.time() - began
	began = time.time()
	info: dict = {}
	try:
		if keep_rolls and os.path.exists(base + '.pickle'):
			with open(base + '.pickle', 'rb') as f:  # written below, by this script
				roll, kb, speed = pickle.load(f)
		else:
			with Video(base + '.mp4') as video:
				scene = analyse(video)
				kb, speed = scene.keyboard, scene.speed
				roll = build_roll(video, scene, kb)
			if keep_rolls:
				with open(base + '.pickle', 'wb') as f:
					pickle.dump((roll, kb, speed), f)
		info['speed'] = speed
		found = assign_tracks(detect(roll, kb, Settings(), info), Settings(), info)
	except Exception as e:  # the rest of the styles still count
		return name, {'error': f'{type(e).__name__}: {e}', 'notes': len(truth)}
	out = score(truth, found, style.fps)
	out['one_colour'] = style.colors[0] == style.colors[1]
	out['info'] = {k: v for k, v in info.items() if isinstance(v, (int, float, str))}
	out['seconds'] = (rendered, time.time() - began)
	return name, out


def main() -> None:
	parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	parser.add_argument('styles', nargs='*', metavar='STYLE', help=f'default: all of {", ".join(STYLES)}')
	parser.add_argument('--cache', default=os.path.join(tempfile.gettempdir(), 'video2midi-benchmark'))
	parser.add_argument('--rolls', action='store_true', help='reuse rebuilt piano rolls')
	parser.add_argument(
		'--shift', type=int, default=0, help='pair the styles with other songs: 1, 2, ... (to check on unseen music)'
	)
	parser.add_argument('--misses', action='store_true', help='list every missed and extra note')
	parser.add_argument('--jobs', type=int, default=max(1, min(4, os.cpu_count() or 1)))
	args = parser.parse_args()
	names = args.styles or list(STYLES)
	if unknown := [n for n in names if n not in STYLES]:
		parser.error(f'unknown style: {", ".join(unknown)}')
	os.makedirs(args.cache, exist_ok=True)
	total = np.zeros(3, int)
	print(f'{"style":10} {"notes":>5} {"missed":>6} {"extra":>5} {"F1":>6} {"ends":>5} {"hands":>5} {"onset":>7}')
	with ProcessPoolExecutor(args.jobs) as pool:
		for name, r in pool.map(run, names, [args.cache] * len(names), [args.rolls] * len(names), [args.shift] * len(names)):
			if 'error' in r:
				total += (r['notes'], r['notes'], 0)
				print(f'{name:10} {r["notes"]:5}  {r["error"]}')
				continue
			missed, extra = len(r['missed']), len(r['extra'])
			total += (r['notes'], missed, extra)
			hit = r['notes'] - missed
			hands = '-' if r['one_colour'] else r['hands']
			print(
				f'{name:10} {r["notes"]:5} {missed:6} {extra:5} {2 * hit / max(1, 2 * hit + missed + extra):6.1%} {r["ends"]:5} {hands:>5} {r["onset_ms"]:4.1f} ms',
				flush=True,
			)
			if args.misses:
				for p, s, e, _ in r['missed']:
					print(f'    missed {note_name(p):4} {s:7.3f}-{e:.3f}')
				for p, s, e, why in r['extra']:
					print(f'    extra  {note_name(p):4} {s:7.3f}-{e:.3f} {why}')
				print('   ', r['info'], 'render/convert s: {:.0f}/{:.0f}'.format(*r['seconds']))
	notes, missed, extra = total
	hit = notes - missed
	print(f'{"all":10} {notes:5} {missed:6} {extra:5} {2 * hit / max(1, 2 * hit + missed + extra):6.1%}')


if __name__ == '__main__':
	main()
