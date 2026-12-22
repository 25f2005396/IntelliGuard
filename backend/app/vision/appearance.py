"""Describes the colours of someone's clothing, to suggest where they may have gone.

Many people wear similar clothes. A high similarity is a hint for a person to check, never proof
that two observations show the same individual.
"""

import cv2
import numpy as np

# Head, upper body and legs, as fractions of the height of a standing person.
_PARTS = ((0.15, 0.5), (0.5, 0.85))
_HUES, _SATURATIONS, _GREYS = 12, 3, 6
LENGTH = len(_PARTS) * (_HUES * _SATURATIONS + _GREYS)


def describe(picture: np.ndarray) -> np.ndarray:
    """Colour histograms of upper body and legs. Each half sums to 0.5."""
    height, width = picture.shape[:2]
    # The outer edges mostly show the background.
    middle = picture[:, round(width * 0.2) : max(round(width * 0.8), 1)]
    parts = []
    for top, bottom in _PARTS:
        area = middle[round(height * top) : max(round(height * bottom), 1)]
        hue, saturation, value = (c.ravel().astype(int) for c in cv2.split(_to_hsv(area)))
        # Dark or pale pixels have no reliable hue, so they count by brightness.
        coloured = (saturation >= 50) & (value >= 40)
        hues = (hue[coloured] * _HUES // 180) * _SATURATIONS
        levels = np.minimum((saturation[coloured] - 50) * _SATURATIONS // 206, _SATURATIONS - 1)
        colours = np.bincount(hues + levels, minlength=_HUES * _SATURATIONS)
        greys = np.bincount(value[~coloured] * _GREYS // 256, minlength=_GREYS)
        parts.append(np.concatenate([colours, greys]) / max(hue.size, 1) / len(_PARTS))
    return np.concatenate(parts).astype(np.float32)


def similarity(a: np.ndarray, b: np.ndarray) -> float:
    """From 0, nothing in common, to 1, the same colours in the same places."""
    return float(np.sqrt(a * b).sum())


def _to_hsv(area: np.ndarray) -> np.ndarray:
    # Evens out the colour of the light a little, which differs between cameras.
    small = cv2.resize(area, (32, 32), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
