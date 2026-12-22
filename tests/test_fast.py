"""The fast ways of working things out give exactly what the plain ones do."""

from __future__ import annotations

import os
import sys
import threading
import warnings
from types import SimpleNamespace

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from video2midi.median import median_looks, median_picture
from video2midi.roll import RollBuilder
from video2midi.scene import _cost
from video2midi.video import ahead


@pytest.mark.parametrize('n', [1, 2, 3, 7, 12, 39, 40])
def test_median_of_pictures(n) -> None:
	frames = np.random.default_rng(n).integers(0, 256, (n, 45, 30, 3), np.uint8)
	assert np.array_equal(median_picture(list(frames)), np.median(frames, axis=0).astype(np.uint8))


def test_median_of_looks() -> None:
	rng = np.random.default_rng(1)
	filled = np.append(rng.integers(0, 33, 200), [0, 1, 31, 32])
	looks = rng.integers(0, 256, (len(filled), 32, 5, 3), np.uint8)
	plain = looks.astype(np.float32)
	plain[np.arange(32)[None, :] >= filled[:, None]] = np.nan
	with warnings.catch_warnings():
		warnings.simplefilter('ignore', RuntimeWarning)
		want = np.round(np.nan_to_num(np.nanmedian(plain, axis=1))).astype(np.uint8)
	assert np.array_equal(median_looks(looks, filled), want)


def test_mismatch_of_shifted_edges() -> None:
	rng = np.random.default_rng(2)
	h, w = 60, 25
	ea, eb = (np.where(rng.random((h, w)) < 0.1, rng.normal(0, 20, (h, w)), 0).astype(np.float32) for _ in range(2))
	shifts = np.array([0.0, 0.3, 1.0, 7.5, 20.9, 49.0, 50.5, 51.0, 70.0])
	want = []
	for s in shifts:
		k = int(s)
		if k + 9 >= h:
			want.append(np.inf)
			continue
		f = s - k
		want.append(np.abs(eb[k + 1 :] - ((1 - f) * ea[1 : h - k] + f * ea[: h - k - 1])).mean())
	assert np.allclose(_cost(ea, eb, shifts), want, rtol=1e-5)


def test_mean_colour_of_cells() -> None:
	frame = np.random.default_rng(3).integers(0, 256, (20, 4000, 3), np.uint8)
	frame[4] = 255  # the largest sums there can be
	col0 = np.array([0, 3, 7, 100, 0])
	col1 = np.array([3, 7, 8, 900, 4000])
	cells = SimpleNamespace(col0=col0, col1=col1, widths=(col1 - col0).astype(np.uint32))
	rows = np.array([4, 0, 19])
	want = [[frame[y, a:b].astype(int).sum(axis=0) // (b - a) for a, b in zip(col0, col1)] for y in rows]
	assert np.array_equal(RollBuilder._look(cells, frame, rows), want)


def test_reading_ahead() -> None:
	assert list(ahead(iter(range(50)))) == list(range(50))

	def broken():
		yield 1
		raise OSError('the file is damaged')

	it = ahead(broken())
	assert next(it) == 1
	with pytest.raises(OSError, match='damaged'):
		next(it)

	# stopping early (a cancelled conversion) stops the thread, so the video can be closed
	before = threading.active_count()
	it = ahead(iter(range(10**9)))
	next(it)
	it.close()
	assert threading.active_count() == before
