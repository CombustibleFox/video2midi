"""Render a synthetic Synthesia-style video from known notes (independent of app code)."""
import cv2
import numpy as np

WHITE = [0, 2, 4, 5, 7, 9, 11]
RIGHT_BGR = (80, 200, 60)   # green
LEFT_BGR = (220, 120, 40)   # blue


def layout(first_midi, n_white, width, edges=None, lean_on=False):
    """pitch -> (center x, width, is_black). `edges` (n_white + 1 key lines) gives keys of different widths."""
    if edges is None:
        edges = np.arange(n_white + 1) * (width / n_white)
    keys, pitch = {}, first_midi
    for i in range(n_white):
        ww = edges[i + 1] - edges[i]
        keys[pitch] = ((edges[i] + edges[i + 1]) / 2, ww - 3, False)
        if i == n_white - 1:
            break
        if (pitch + 2) % 12 in WHITE and (pitch % 12) in WHITE and (pitch % 12) not in (4, 11):
            lean = {1: -0.08, 3: 0.08, 6: -0.08, 8: 0.0, 10: 0.08}.get((pitch + 1) % 12, 0.0) if lean_on else 0.0
            keys[pitch + 1] = (edges[i + 1] + lean * ww, ww * 0.55, True)
            pitch += 2
        else:
            pitch += 1
    return keys


def render_video(path, notes, first_midi=21, n_white=52, w=1280, h=720, fps=30, kb_h=120,
                 speed=300.0, intro_s=0.0, tail_s=1.0, glow=False, seam_px=0, labels=False, dim_black=False, dark_seam=False, outline_rows=0, key_gap_s=0.0, key_dark_s=0.0, white_level=240, left_white=False, right_key=None, effects=False, key_hold_s=0.0, uneven_keys=False, black_key_dark_s=None, black_seams=True):
    """notes: list of (pitch, on, off, 'R'|'L'). Notes start after intro_s."""
    edges = None
    if uneven_keys:  # keys of different widths on a keyboard inset from the frame edges, with shaded outer keys
        rng0 = np.random.default_rng(7)
        wd = rng0.uniform(0.85, 1.15, n_white)
        edges = 36 + np.concatenate([[0], np.cumsum(wd / wd.sum() * (w - 72))])
    keys = layout(first_midi, n_white, w, edges, lean_on=uneven_keys)
    L_BAR = (255, 255, 255) if left_white else LEFT_BGR  # white left hand like some real videos
    R_BAR = RIGHT_BGR
    R_KEY = right_key or RIGHT_BGR  # bars and lit keys may differ in color
    lit_window = {}
    kb_y = h - kb_h
    notes = [(p, a + intro_s, b + intro_s, hand) for p, a, b, hand in notes]
    end = max(b for _, _, b, _ in notes) + tail_s
    for i, (p, a, b, hand) in enumerate(notes):  # key light drops out where the same key is struck again at once
        touch_prev = any(q == p and abs(b2 - a) < 1e-6 for q, a2, b2, _ in notes)
        touch_next = any(q == p and abs(a2 - b) < 1e-6 for q, a2, b2, _ in notes)
        dark = key_dark_s if black_key_dark_s is None or not keys[p][2] else black_key_dark_s
        lit_window[i] = (a + (dark if touch_prev else 0.0), b - (dark if touch_next else 0.0) + key_hold_s)
    vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, (w, h))
    assert vw.isOpened()
    ww = w / n_white
    for f in range(int(end * fps)):
        t = f / fps
        img = np.full((h, w, 3), 25, np.uint8)
        if t < intro_s:
            cv2.putText(img, "INTRO", (w // 3, h // 2), cv2.FONT_HERSHEY_SIMPLEX, 3, (200, 200, 200), 6)
            vw.write(img)
            continue
        if edges is None:
            img[kb_y:] = white_level
            for i in range(1, n_white):
                img[kb_y:, int(i * ww)] = 70
        else:
            img[kb_y:] = 20
            img[kb_y:, int(edges[0]) : int(edges[-1])] = white_level
            for e in edges[1:-1]:
                img[kb_y:, int(e)] = 70
            for a, b in ((edges[0], edges[2]), (edges[-3], edges[-1])):  # shaded outer keys
                img[kb_y:, int(a) : int(b)] = (img[kb_y:, int(a) : int(b)] * 0.62).astype(np.uint8)
        for i, (p, a, b, hand) in enumerate(notes):  # lit white keys go under the black keys
            xc, kw, black = keys[p]
            la, lb = lit_window[i]
            if not black and la <= t < lb - key_gap_s:
                col = R_KEY if hand == "R" else L_BAR
                img[kb_y + 2 : h - 2, int(xc - kw / 2) : int(xc + kw / 2)] = col
        for p, (xc, kw, black) in keys.items():
            if black:  # idle black keys have a faint blue sheen like real videos
                img[kb_y : kb_y + int(0.6 * kb_h), int(xc - kw / 2) : int(xc + kw / 2)] = (60, 30, 25)
        for i, (p, a, b, hand) in enumerate(notes):
            xc, kw, black = keys[p]
            la, lb = lit_window[i]
            col = R_BAR if hand == "R" else L_BAR
            keycol = R_KEY if hand == "R" else L_BAR
            if black and dim_black:  # lit black keys can be dim in real videos (V ~ 130-150)
                col = tuple(int(c * 0.62) for c in col)
            x0, x1 = int(xc - kw / 2), int(xc + kw / 2)
            gap = seam_px if (black_seams or not black) else 0  # some videos show no gap between touching black bars
            bottom = min(kb_y, kb_y - (a - t) * speed) - gap / 2
            top = kb_y - (b - t) * speed + gap / 2
            if bottom > 0 and top < kb_y and bottom > top:
                img[max(0, int(top)) : int(bottom), x0:x1] = col
                if dark_seam and bottom - top > 8:  # low-res style: a thin dark line, still bar-colored
                    img[max(0, int(bottom) - 2) : int(bottom), x0:x1] = tuple(int(c * 0.5) for c in col)
            if labels and bottom - top > 40:  # a white note-name blob mid-bar; wide on black keys
                cy = int((top + bottom) / 2)
                lx0, lx1 = (x0, x1) if black else (int(xc - kw * 0.3), int(xc + kw * 0.3))
                if 0 <= cy - 5 and cy + 5 < kb_y:
                    if outline_rows and black:  # dark, saturated outline line across the whole narrow lane, above the label
                        img[cy - 10 : cy - 10 + outline_rows, x0:x1] = tuple(int(c * 0.3) for c in col)
                    img[cy - 5 : cy + 5, lx0:lx1] = (165, 165, 165)  # light gray like the real labels
            if black and la <= t < lb - key_gap_s:
                img[kb_y : kb_y + int(0.6 * kb_h), x0:x1] = keycol
        if glow:  # sparks and glow where the notes land, like real videos
            rng = np.random.default_rng(f)
            for _ in range(60):
                x, y = rng.integers(0, w), rng.integers(kb_y - 40, kb_y)
                cv2.circle(img, (int(x), int(y)), int(rng.integers(1, 4)),
                           RIGHT_BGR if rng.random() < 0.5 else LEFT_BGR, -1)
        if effects:  # particle fountains and bloom at every landing note, marbled bars (like the glossy 3D videos)
            rng = np.random.default_rng(1000 + f)
            glow_layer = np.zeros_like(img)
            for p, a, b, hand in notes:
                if not (a <= t < b):
                    continue
                xc, kw, black = keys[p]
                col = R_BAR if hand == "R" else L_BAR
                for _ in range(30):
                    x = int(xc + rng.normal(0, 18))
                    y = int(kb_y - abs(rng.normal(0, 70)))
                    sparkle = (255, 255, 255) if rng.random() < 0.5 else col
                    cv2.circle(img, (x, y), int(rng.integers(1, 3)), sparkle, -1)
                cv2.ellipse(glow_layer, (int(xc), kb_y), (int(kw * 1.5), 40), 0, 180, 360, col, -1)
                cv2.ellipse(glow_layer, (int(xc), kb_y), (int(kw * 1.2), 14), 0, 0, 180, col, -1)
            img = cv2.add(img, cv2.GaussianBlur(glow_layer, (0, 0), 14))
            bars = img[:kb_y]
            noise = rng.integers(-18, 19, bars.shape[:2]).astype(np.int16)[..., None]
            lit = bars.max(axis=2, keepdims=True) > 120
            img[:kb_y] = np.clip(bars.astype(np.int16) + noise * lit, 0, 255).astype(np.uint8)
        vw.write(img)
    vw.release()
