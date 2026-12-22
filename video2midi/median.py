"""Medians of many pictures (or looks) at once, on bytes.

A sorting network puts whole arrays in order against each other: each step is one minimum and one
maximum over thousands of values, many times faster than numpy's median and exactly the same.
"""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
	from collections.abc import Sequence

ROWS = 32  # rows of pictures done at once: few enough to stay in the processor's cache


@lru_cache(maxsize=64)
def network(n: int) -> tuple[tuple[int, int], ...]:
	"""Pairs to put in order, one after another, so the lower half of n things and the one above it
	are in their places, which is all a median needs (Batcher's odd-even merge sort, less the steps
	those places do not depend on)."""
	pairs = []
	p = 1
	while p < n:
		k = p
		while k >= 1:
			for j in range(k % p, n - k, 2 * k):
				for i in range(min(k, n - j - k)):
					if (i + j) // (2 * p) == (i + j + k) // (2 * p):
						pairs.append((i + j, i + j + k))
			k //= 2
		p *= 2
	needed, kept = set(range(n // 2 + 1)), []
	for a, b in reversed(pairs):
		if a in needed or b in needed:
			needed |= {a, b}
			kept.append((a, b))
	return tuple(reversed(kept))


def _ranked(planes: list[np.ndarray]) -> list[np.ndarray]:
	"""The lower half of the planes and the one above it, sorted value by value. Overwrites them."""
	planes = list(planes)
	low = np.empty_like(planes[0])
	for a, b in network(len(planes)):
		np.minimum(planes[a], planes[b], out=low)
		np.maximum(planes[a], planes[b], out=planes[b])
		planes[a], low = low, planes[a]
	return planes[: len(planes) // 2 + 1]


def median_picture(frames: Sequence[np.ndarray]) -> np.ndarray:
	"""The median of pictures (uint8, all one size), halves rounded down."""
	n = len(frames)
	out = np.empty_like(frames[0])
	for y in range(0, len(out), ROWS):
		ranked = _ranked([f[y : y + ROWS].copy() for f in frames])
		out[y : y + ROWS] = (ranked[(n - 1) // 2].astype(np.uint16) + ranked[n // 2]) >> 1
	return out


def median_looks(looks: np.ndarray, filled: np.ndarray) -> np.ndarray:
	"""The median of the first filled[i] of each row's looks (rows, looks, ...), halves rounded to
	the even number; 0 where a row has none."""
	looks = looks.copy()
	looks[np.arange(looks.shape[1])[None, :] >= filled[:, None]] = 255  # sorts to the end
	ranked = np.stack(_ranked([np.ascontiguousarray(looks[:, i]) for i in range(looks.shape[1])]))
	rows = np.arange(len(filled))
	twice = ranked[np.maximum(filled - 1, 0) // 2, rows].astype(np.uint16) + ranked[filled // 2, rows]
	half = twice >> 1
	half += twice & half & 1
	half[filled == 0] = 0
	return half.astype(np.uint8)
