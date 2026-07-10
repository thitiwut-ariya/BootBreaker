"""
detect.py
---------
Pure computer-vision detection for the Midnight Run minigame play-field.

Two different techniques are used because the two targets have very
different visual properties:

* Ball ("boot"): the boot sprite is roughly the same tan/brown palette as
  the bricks it flies past, so a color mask would false-positive against
  every brick on screen. Instead we frame-difference two consecutive gray
  captures: static bricks cancel out to (near) zero, leaving only the
  moving boot -- and any other moving debris such as falling brick
  fragments -- as bright blobs. We restrict the search to the area *above*
  the paddle lane and keep the single largest qualifying blob, per spec.

* Paddle (cart): TEMPLATE MATCHING. Earlier this used a brightness
  threshold, but testing against real gameplay showed that approach locks
  onto the bright side decorations (gold pillars, the carnival barker's
  metal claws) that intrude into the play-field, and loses the cart across
  the right half of its travel. Because the game runs in a fixed window,
  the cart is a fixed sprite that only slides horizontally -- ideal for
  normalized cross-correlation against a cart template captured once during
  calibration. This tracks the cart with high confidence (~0.75-0.96 on the
  sample gameplay) regardless of lighting, and never confuses it with the
  decorations, which don't resemble the template.

Both the ball and paddle are `None` when nothing qualifying was found so
callers (bot.py's state machine) can explicitly handle "not detected".
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

import cv2
import numpy as np

Box = Tuple[int, int, int, int]  # (x, y, w, h) in region-local pixel coordinates


class TemplateNotFoundError(Exception):
    """Raised when the cart template image is missing or unreadable."""


def load_template(path: str = "cart_template.png") -> np.ndarray:
    """Load the cart template saved by calibrate.py, as a grayscale array.

    The template is a crop of the cart taken from the same screen the play
    field is captured from, so it matches at 1:1 scale inside the region.
    """
    p = Path(path)
    if not p.exists():
        raise TemplateNotFoundError(
            f"'{path}' not found. Run `python calibrate.py` first "
            "(it captures the play-field AND a cart template)."
        )
    img = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
    if img is None or img.size == 0:
        raise TemplateNotFoundError(f"'{path}' could not be read as an image.")
    return img


@dataclass
class DetectionResult:
    ball_x: Optional[int]
    ball_y: Optional[int]
    ball_box: Optional[Box]
    paddle_x: Optional[int]
    paddle_box: Optional[Box]
    paddle_lane_y: int  # y (region-local) of the ball/paddle lane divider, for overlays
    paddle_conf: Optional[float] = None  # template-match confidence, for debug overlay


def _largest_contour(mask: np.ndarray, min_area: float):
    """Return (center_x, center_y, (x, y, w, h)) of the largest contour with
    area >= min_area, or None. Used for the ball's motion blob."""
    contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    best = None
    for c in contours:
        area = cv2.contourArea(c)
        if area < min_area:
            continue
        if best is None or area > best[0]:
            best = (area,) + cv2.boundingRect(c)
    if best is None:
        return None
    _, x, y, w, h = best
    return x + w // 2, y + h // 2, (x, y, w, h)


class Detector:
    """Stateful detector: frame-diff for the ball, template match for the paddle.

    Call `process(frame_bgr)` once per captured frame, in order. It keeps
    the previous grayscale frame internally so callers don't have to manage
    that state themselves.
    """

    def __init__(
        self,
        paddle_lane_frac: float,
        diff_thresh: int,
        ball_min_area: float,
        paddle_template: np.ndarray,
        paddle_match_thresh: float = 0.45,
        edge_margin_frac: float = 0.02,
        paddle_search_scale: float = 1.6,
    ):
        self.paddle_lane_frac = paddle_lane_frac
        self.diff_thresh = diff_thresh
        self.ball_min_area = ball_min_area
        self.paddle_match_thresh = paddle_match_thresh
        self.edge_margin_frac = edge_margin_frac
        self.paddle_search_scale = paddle_search_scale

        # Template is matched in grayscale; accept either a gray or BGR array.
        if paddle_template.ndim == 3:
            paddle_template = cv2.cvtColor(paddle_template, cv2.COLOR_BGR2GRAY)
        self._template = paddle_template
        self._th, self._tw = paddle_template.shape[:2]

        self._prev_gray: Optional[np.ndarray] = None

    def reset(self) -> None:
        """Drop cached state (e.g. after recalibrating mid-run)."""
        self._prev_gray = None

    def _find_paddle(self, gray: np.ndarray):
        """Template-match the cart in the lower band of the frame.

        Returns (center_x, (x, y, w, h), confidence) or None. Searches only
        the bottom band (tall enough for the template plus vertical slack)
        so a chance match up among the bricks can't win.
        """
        h, w = gray.shape[:2]
        if self._th > h or self._tw > w:
            return None  # template bigger than the region -- bad calibration

        band_h = min(h, int(self._th * self.paddle_search_scale))
        band_top = h - band_h
        band = gray[band_top:h, :]

        res = cv2.matchTemplate(band, self._template, cv2.TM_CCOEFF_NORMED)
        _, conf, _, loc = cv2.minMaxLoc(res)
        if conf < self.paddle_match_thresh:
            return None
        x, y = loc[0], loc[1] + band_top
        return x + self._tw // 2, (x, y, self._tw, self._th), float(conf)

    def process(self, frame_bgr: np.ndarray) -> DetectionResult:
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        h, w = gray.shape[:2]
        lane_y = int(h * self.paddle_lane_frac)
        margin = int(w * self.edge_margin_frac)
        lo, hi = margin, max(margin + 1, w - margin)

        # -- Ball: frame-difference, largest moving blob above the paddle lane. --
        ball_x = ball_y = None
        ball_box: Optional[Box] = None
        if self._prev_gray is not None and self._prev_gray.shape == gray.shape:
            diff = cv2.absdiff(self._prev_gray, gray)
            _, motion_mask = cv2.threshold(diff, self.diff_thresh, 255, cv2.THRESH_BINARY)
            motion_mask = cv2.dilate(motion_mask, np.ones((3, 3), np.uint8), iterations=1)

            ball_region = motion_mask[0:lane_y, lo:hi]
            found = _largest_contour(ball_region, self.ball_min_area)
            if found is not None:
                bx, by, (bx0, by0, bw, bh) = found
                ball_x = bx + lo
                ball_y = by
                ball_box = (bx0 + lo, by0, bw, bh)

        self._prev_gray = gray

        # -- Paddle: template match in the lower band (full width; the cart
        #    travels wall to wall). --
        paddle_x = None
        paddle_box: Optional[Box] = None
        paddle_conf: Optional[float] = None
        found = self._find_paddle(gray)
        if found is not None:
            paddle_x, paddle_box, paddle_conf = found

        return DetectionResult(
            ball_x=ball_x,
            ball_y=ball_y,
            ball_box=ball_box,
            paddle_x=paddle_x,
            paddle_box=paddle_box,
            paddle_lane_y=lane_y,
            paddle_conf=paddle_conf,
        )
