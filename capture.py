"""
capture.py
----------
Screen capture for the calibrated play-field region only.

This module is intentionally tiny: it knows how to load `region.json` and
how to grab that rectangle of the screen as a BGR numpy array via `mss`.
It never touches the Dota 2 process, its memory, or its files -- it only
reads pixels off the screen inside the rectangle the player calibrated.
"""

import json
from pathlib import Path
from typing import TypedDict

import mss
import numpy as np


class Region(TypedDict):
    x: int
    y: int
    width: int
    height: int


class RegionNotFoundError(Exception):
    """Raised when region.json is missing, unreadable, or invalid."""


def load_region(path: str = "region.json") -> Region:
    """Load the calibrated capture rectangle saved by calibrate.py.

    Never hardcode screen coordinates in bot.py -- this is the only way
    coordinates enter the program.
    """
    p = Path(path)
    if not p.exists():
        raise RegionNotFoundError(
            f"'{path}' not found. Run `python calibrate.py` first to select the play-field."
        )

    try:
        data = json.loads(p.read_text())
    except json.JSONDecodeError as e:
        raise RegionNotFoundError(f"'{path}' is not valid JSON: {e}") from e

    required = ("x", "y", "width", "height")
    missing = [k for k in required if k not in data]
    if missing:
        raise RegionNotFoundError(f"'{path}' is missing keys: {missing}")

    try:
        region: Region = {k: int(data[k]) for k in required}  # type: ignore[assignment]
    except (TypeError, ValueError) as e:
        raise RegionNotFoundError(f"'{path}' has non-integer values: {e}") from e

    if region["width"] <= 0 or region["height"] <= 0:
        raise RegionNotFoundError(f"'{path}' has a non-positive width/height: {region}")

    return region


class ScreenCapture:
    """Grabs the calibrated region each cycle as a BGR numpy array."""

    def __init__(self, region: Region):
        self.region = region
        self._sct = mss.MSS()
        self._monitor = {
            "left": region["x"],
            "top": region["y"],
            "width": region["width"],
            "height": region["height"],
        }

    def grab(self) -> np.ndarray:
        """Capture the region and return it as an (H, W, 3) BGR array."""
        shot = self._sct.grab(self._monitor)
        # mss gives a BGRA buffer; drop the alpha channel and copy so the
        # result is a plain contiguous array that OpenCV can operate on.
        frame = np.array(shot)[:, :, :3].copy()
        return frame

    def close(self) -> None:
        self._sct.close()

    def __enter__(self) -> "ScreenCapture":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
