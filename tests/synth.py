"""Render synthetic falling-notes piano videos with known notes, for tests."""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

WHITE_STEPS = (0, 2, 4, 5, 7, 9, 11)
BLACK_OFFSETS = {1: -0.12, 3: 0.12, 6: -0.15, 8: 0.0, 10: 0.15}  # black key centre vs the edge it sits on, in white widths


@dataclass
class Scene:
	width: int = 960
	height: int = 540
	fps: float = 30.0
	duration: float = 8.0
	lowest_white: int = 21  # A0
	white_keys: int = 52
	x_offset: float = 0.0  # shift the keyboard sideways (crop it) in pixels
	key_top: float = 0.68  # fraction of the height
	key_bottom: float = 0.95
	white: tuple[int, int, int] = (235, 235, 235)
	black: tuple[int, int, int] = (20, 20, 20)
	background: tuple[int, int, int] = (25, 22, 20)
	hand_colors: tuple = ((90, 200, 80), (230, 150, 40))  # BGR per track
	black_shade: float = 0.7  # black keys light in a darker shade
	black_bar_shade: float = 0.85  # and their falling bars are a shade darker too
	glow: bool = False  # lit keys bleed colour onto neighbouring black keys
	particles: bool = False
	watermark: bool = False
	noise: float = 2.0
	separators: bool = True  # thin grey lines between white keys
	intro: float = 0.0  # seconds of title card before the keyboard appears
	outro: float = 0.0  # seconds of end screen after the keyboard
	# Synthesia-style: a key struck again right as its previous note ends stays dark for this many
	# frames at the start of the new note
	restrike_dark: int = 0
	bar_outline: bool = False  # falling bars drawn with a darker border, as Synthesia does
	sparks: bool = False  # bright sparks and a flare around the key line where keys are held
	linger: int = 0  # frames a released key keeps glowing (fading out)
	speed: float = 0.3  # how fast the bars fall, in screen heights per second
	falling: bool = True  # draw the falling bars at all
	labels: bool = False  # note names printed near the bottom of every bar
	key_letters: bool = False  # note names printed near the bottom of every white key
	notes: list[tuple[int, float, float, int]] = field(default_factory=list)  # pitch, start, end, track


def white_notes(scene: Scene) -> list[int]:
	notes, n = [], scene.lowest_white
	while len(notes) < scene.white_keys:
		if n % 12 in WHITE_STEPS:
			notes.append(n)
		n += 1
	return notes


def layout(scene: Scene) -> dict[int, tuple[float, float, bool]]:
	"""pitch -> (x0, x1, is_black)"""
	whites = white_notes(scene)
	ww = scene.width / scene.white_keys
	keys = {}
	for i, n in enumerate(whites):
		keys[n] = (i * ww + scene.x_offset, (i + 1) * ww + scene.x_offset, False)
	bw = ww * 0.6
	for i, n in enumerate(whites[:-1]):
		b = n + 1
		if b % 12 in BLACK_OFFSETS:
			c = (i + 1) * ww + BLACK_OFFSETS[b % 12] * ww + scene.x_offset
			keys[b] = (c - bw / 2, c + bw / 2, True)
	return keys


def render(scene: Scene, path: str) -> None:
	rng = np.random.default_rng(0)
	keys = layout(scene)
	h, w = scene.height, scene.width
	top, bottom = int(scene.key_top * h), int(scene.key_bottom * h)
	black_bottom = top + int((bottom - top) * 0.62)
	writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*'mp4v'), scene.fps, (w, h))
	frames = int(round(scene.duration * scene.fps))
	for f in range(frames):
		t = f / scene.fps
		img = np.full((h, w, 3), scene.background, np.uint8)
		if t < scene.intro:
			cv2.putText(img, 'MY PIANO COVER', (w // 6, h // 2), cv2.FONT_HERSHEY_SIMPLEX, 2, (240, 240, 240), 4)
			writer.write(img)
			continue
		if t >= scene.duration - scene.outro:
			img[:] = 0
			cv2.putText(img, 'THANKS FOR WATCHING', (w // 8, h // 5), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (250, 250, 250), 4)
			writer.write(img)
			continue
		active = {
			p: tr
			for p, s, e, tr in scene.notes
			if s - 1e-6 <= t < e - 1e-6
			and not (
				t < s + scene.restrike_dark / scene.fps - 1e-6
				and any(q == p and abs(qe - s) < 1e-6 for q, _, qe, _ in scene.notes)
			)
		}
		# Falling notes above the keyboard.
		speed = h * scene.speed
		for p, s, e, tr in scene.notes if scene.falling else []:
			x0, x1, black = keys[p]
			y1 = top - (s - t) * speed
			y0 = top - (e - t) * speed
			if y1 > 0 and y0 < top:
				# white keys' bars a little narrower than the key, black keys' as wide as theirs
				inset = 0 if black else 2
				a, b = (int(x0) + inset, int(round(y0))), (int(x1) - inset, int(round(y1)) - 1)
				# as in Synthesia, black keys' bars are a shade darker than the hand's colour
				color = (
					tuple(int(c * scene.black_bar_shade) for c in scene.hand_colors[tr]) if black else scene.hand_colors[tr]
				)
				cv2.rectangle(img, a, b, color, -1)
				if scene.bar_outline:
					cv2.rectangle(img, a, b, tuple(c // 3 for c in color), 1)
				if scene.labels and b[1] - a[1] > 16:
					dark = tuple(c // 2 for c in scene.hand_colors[tr])
					cv2.putText(img, 'F', (int(x0) + 3, b[1] - 3), cv2.FONT_HERSHEY_PLAIN, 0.8, dark, 1)
		img[top:] = scene.background
		fading = {}  # pitch -> (track, how much of the colour is left)
		if scene.linger:
			for p, _, e, tr in scene.notes:
				left = 1 - (t - e) * scene.fps / (scene.linger + 1)
				if p not in active and t >= e and left > 0:
					fading[p] = (tr, left)

		def lit(p: int, base: tuple, active: dict = active, fading: dict = fading) -> tuple:
			if p in active:
				return scene.hand_colors[active[p]]
			if p in fading:
				tr, left = fading[p]
				return tuple(int(c * left + b * (1 - left)) for c, b in zip(scene.hand_colors[tr], base))
			return base

		for p, (x0, x1, black) in keys.items():
			if black:
				continue
			color = lit(p, scene.white)
			cv2.rectangle(img, (int(x0), top), (int(x1), bottom), color, -1)
			if scene.separators:
				cv2.line(img, (int(x0), top), (int(x0), bottom), (150, 150, 150), 1)
			if scene.key_letters:
				size = (x1 - x0) / 22
				cv2.putText(
					img,
					'CDEFGAB'[(0, 2, 4, 5, 7, 9, 11).index(p % 12)],
					(int(x0 + 0.25 * (x1 - x0)), bottom - 4),
					cv2.FONT_HERSHEY_SIMPLEX,
					size,
					(60, 60, 60),
					max(1, int(round(2 * size))),
				)
		for p, (x0, x1, black) in keys.items():
			if not black:
				continue
			color = scene.black
			if p in active or p in fading:
				color = tuple(int(c * scene.black_shade) for c in lit(p, scene.black))
			cv2.rectangle(img, (int(x0), top), (int(x1), black_bottom), color, -1)
			if scene.glow:
				for n in (p - 1, p + 1):
					if n in active:
						side = int(x0) if n < p else int(x1) - 3
						glow = np.array(scene.hand_colors[active[n]], float)
						roi = img[top:black_bottom, side : side + 4]
						roi[:] = (roi * 0.6 + glow * 0.4).astype(np.uint8)
		if scene.glow:
			cv2.line(img, (0, top - 2), (w, top - 2), (150, 230, 120), 3)
		if scene.sparks:
			for p in active:
				x0, x1, _ = keys[p]
				cx = (x0 + x1) / 2
				flare = img[max(top - 14, 0) : top + 6, max(int(x0) - 6, 0) : int(x1) + 6].astype(float)
				img[max(top - 14, 0) : top + 6, max(int(x0) - 6, 0) : int(x1) + 6] = (flare * 0.4 + 255 * 0.6).astype(np.uint8)
				for _ in range(6):
					x = int(cx + rng.normal(0, 8))
					y = int(top - abs(rng.normal(0, 25)))
					cv2.circle(img, (x, y), int(rng.integers(1, 4)), (180, 240, 255), -1)
		if scene.particles:
			for _ in range(60):
				x, y = int(rng.integers(0, w)), int(rng.integers(int(top * 0.5), top))
				cv2.circle(img, (x, y), 1, (120, 255, 160), -1)
		if scene.watermark:
			overlay = img.copy()
			cv2.putText(overlay, 'PianoTube', (w // 3, bottom - 12), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (120, 120, 230), 3)
			img = cv2.addWeighted(overlay, 0.35, img, 0.65, 0)
		if scene.noise:
			img = np.clip(img + rng.normal(0, scene.noise, img.shape), 0, 255).astype(np.uint8)
		writer.write(img)
	writer.release()


def random_notes(
	scene: Scene,
	count: int,
	seed: int = 1,
	repeats: int = 4,
	pitches: list[int] | None = None,
) -> list[tuple[int, float, float, int]]:
	"""Non-overlapping (per key) notes; low half on track 0, high half on track 1.

	A few notes are immediately re-struck after a one-frame gap.
	"""
	rng = np.random.default_rng(seed)
	keys = layout(scene)
	visible = sorted(p for p, (x0, x1, _) in keys.items() if x0 >= 0 and x1 <= scene.width)
	pitches = pitches or visible
	mid = pitches[len(pitches) // 2]
	frame = 1 / scene.fps
	notes: list[tuple[int, float, float, int]] = []
	busy: dict[int, float] = {}
	start0 = scene.intro + 0.5
	for _ in range(count):
		for _ in range(50):
			p = int(rng.choice(pitches))
			s = round(float(rng.uniform(start0, scene.duration - 1.0)) * scene.fps) * frame
			d = round(float(rng.uniform(0.15, 0.6)) * scene.fps) * frame
			if all(s >= e + 3 * frame or s + d + 3 * frame <= b for b, e in [(a[1], a[2]) for a in notes if a[0] == p]):
				notes.append((p, s, s + d, 0 if p < mid else 1))
				busy[p] = s + d
				break
	for p, s, e, tr in list(notes[:repeats]):
		ns, ne = e + frame, e + frame + 0.25
		if ne < scene.duration - 0.2 and all(
			ns >= b_e + frame or ne + frame <= b_s for q, b_s, b_e, _ in notes if q == p and (q, b_s) != (p, s)
		):
			notes.append((p, ns, ne, tr))
	return sorted(notes, key=lambda n: (n[1], n[0]))
