"""
calibrate.py
------------
One-time (re-runnable) setup, in TWO steps.

IMPORTANT -- how this works: it takes a *screenshot* of your whole screen,
then you draw the boxes on that frozen screenshot inside the window this
opens. You do NOT draw on the live Dota screen. So the Dota minigame must
be visible on screen at the moment the screenshot is taken -- that's what
the countdown is for: start this from your terminal, then Alt-Tab to Dota
(with the Midnight Run minigame open) before the countdown reaches zero.

Use Dota in **Borderless / Windowed** display mode. Exclusive fullscreen
often can't be screen-captured (you'd get a black image).

Two steps, done on the frozen screenshot:
  1. Drag a rectangle around the play-field. Saved to region.json.
  2. Drag a tight rectangle around the CART (the paddle). Saved as
     cart_template.png; bot.py template-matches this sprite to find the cart.

Tips:
  * Play-field: below the score bar (BOOTS / LEVEL / SCORE), above the
    floor, covering the FULL width the cart can travel (nearly wall to wall).
  * Cart: a calm moment with the cart in the open and the ball NOT resting
    on it; drag tightly around just the cart.

Controls:
    Drag left mouse button  - draw the rectangle
    ENTER or SPACE          - confirm this step
    R                       - clear and redraw this step
    C                       - (step 1 only) re-take the screenshot
    ESC                     - cancel the whole calibration (saves nothing)
"""

import json
import sys
import time
from pathlib import Path

import cv2
import mss
import numpy as np

REGION_FILE = "region.json"
TEMPLATE_FILE = "cart_template.png"
MAX_DISPLAY_W = 1600
MAX_DISPLAY_H = 950
COUNTDOWN_S = 5
WINDOW_NAME = "Calibrate (draw on this screenshot) | ENTER=confirm R=redo C=recapture ESC=cancel"


def grab_full_screen():
    """Capture the entire virtual desktop (all monitors) as a BGR array.

    Returns (frame, origin_x, origin_y) where origin_x/origin_y is the
    top-left of the captured area in absolute screen coordinates (needed
    so multi-monitor setups, where the virtual desktop origin can be
    negative, still save correct absolute coordinates).
    """
    with mss.MSS() as sct:
        mon = sct.monitors[0]  # bounding box of all monitors combined
        shot = sct.grab(mon)
        frame = np.array(shot)[:, :, :3].copy()
        return frame, mon["left"], mon["top"]


def capture_with_countdown(seconds=COUNTDOWN_S):
    """Give the user time to bring Dota to the front, then screenshot."""
    print()
    print("Bring the Dota MIDNIGHT RUN minigame to the front NOW.")
    print(f"Taking a full-screen screenshot in {seconds} seconds...")
    for i in range(seconds, 0, -1):
        print(f"  capturing in {i}...", flush=True)
        time.sleep(1)
    frame, ox, oy = grab_full_screen()
    print(f"Captured {frame.shape[1]}x{frame.shape[0]} px "
          f"(origin {ox},{oy}). Now draw your boxes in the 'Calibrate' window.")
    return frame, ox, oy


def make_display(frame):
    h, w = frame.shape[:2]
    scale = min(1.0, MAX_DISPLAY_W / w, MAX_DISPLAY_H / h)
    disp_w, disp_h = max(1, int(w * scale)), max(1, int(h * scale))
    base = cv2.resize(frame, (disp_w, disp_h), interpolation=cv2.INTER_AREA)
    return base, scale


def bring_window_to_front():
    """Best-effort: put the OpenCV window on top and at the top-left so it
    isn't hidden behind the editor or off on another monitor."""
    try:
        cv2.moveWindow(WINDOW_NAME, 0, 0)
    except cv2.error:
        pass
    try:
        cv2.setWindowProperty(WINDOW_NAME, cv2.WND_PROP_TOPMOST, 1)
    except (cv2.error, AttributeError):
        pass


def normalize_rect(p0, p1):
    x0, y0 = p0
    x1, y1 = p1
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


class DragState:
    def __init__(self):
        self.dragging = False
        self.start = None
        self.end = None
        self.confirmed_rect = None  # (x0, y0, x1, y1) in full-resolution coords


def make_mouse_callback(state: DragState, scale: float):
    def on_mouse(event, x, y, flags, param):
        fx, fy = int(x / scale), int(y / scale)
        if event == cv2.EVENT_LBUTTONDOWN:
            state.dragging = True
            state.start = (fx, fy)
            state.end = (fx, fy)
            state.confirmed_rect = None
        elif event == cv2.EVENT_MOUSEMOVE and state.dragging:
            state.end = (fx, fy)
        elif event == cv2.EVENT_LBUTTONUP and state.dragging:
            state.dragging = False
            state.end = (fx, fy)
            state.confirmed_rect = normalize_rect(state.start, state.end)

    return on_mouse


def pick_rectangle(base_display, scale, prompt, color, allow_recapture=False):
    """Run the drag loop for one step. Returns the confirmed rect
    (x0, y0, x1, y1) in full-resolution coords, the string "recapture"
    (step 1 only, when C is pressed), or None if cancelled (ESC)."""
    state = DragState()
    cv2.setMouseCallback(WINDOW_NAME, make_mouse_callback(state, scale))

    hint = prompt
    if allow_recapture:
        hint += "   (C = re-take screenshot)"

    while True:
        display = base_display.copy()
        rect = state.confirmed_rect
        if state.dragging and state.start and state.end:
            rect = normalize_rect(state.start, state.end)

        if rect:
            x0, y0, x1, y1 = rect
            dx0, dy0 = int(x0 * scale), int(y0 * scale)
            dx1, dy1 = int(x1 * scale), int(y1 * scale)
            cv2.rectangle(display, (dx0, dy0), (dx1, dy1), color, 2)
            label = f"{x1 - x0} x {y1 - y0} px"
            cv2.putText(display, label, (dx0, max(16, dy0 - 8)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2, cv2.LINE_AA)

        cv2.putText(display, hint, (12, 28),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, color, 2, cv2.LINE_AA)

        cv2.imshow(WINDOW_NAME, display)
        key = cv2.waitKey(20) & 0xFF

        if key in (13, 32):  # ENTER or SPACE
            if state.confirmed_rect:
                x0, y0, x1, y1 = state.confirmed_rect
                if (x1 - x0) < 20 or (y1 - y0) < 20:
                    print("Rectangle too small -- please drag a bigger box.")
                    continue
                return state.confirmed_rect
            print("No rectangle drawn yet -- drag one first.")
        elif key in (ord('r'), ord('R')):
            state.confirmed_rect = None
            state.start = None
            state.end = None
        elif allow_recapture and key in (ord('c'), ord('C')):
            return "recapture"
        elif key == 27:  # ESC
            return None


def main() -> int:
    frame, origin_x, origin_y = capture_with_countdown()

    cv2.namedWindow(WINDOW_NAME, cv2.WINDOW_AUTOSIZE)

    try:
        # -- Step 1: the play-field rectangle (with re-capture option) --
        while True:
            base_display, scale = make_display(frame)
            bring_window_to_front()
            print("STEP 1/2: drag a box around the PLAY-FIELD (full cart-travel width),")
            print("          below the score bar and above the floor. ENTER to confirm.")
            print("          If the screenshot shows the wrong thing, press C to re-take it.")
            field = pick_rectangle(
                base_display, scale,
                "STEP 1/2: box the PLAY-FIELD, then ENTER", (0, 255, 0),
                allow_recapture=True,
            )
            if field == "recapture":
                frame, origin_x, origin_y = capture_with_countdown()
                continue
            break

        if field is None:
            print("Cancelled -- nothing saved.")
            return 1

        # -- Step 2: the cart template --
        base_display, scale = make_display(frame)
        bring_window_to_front()
        print("STEP 2/2: drag a TIGHT box around the CART (paddle), ball not on it.")
        print("          ENTER to confirm and save.")
        cart = pick_rectangle(
            base_display, scale,
            "STEP 2/2: box the CART tightly, then ENTER", (255, 128, 0),
        )
        if cart is None:
            print("Cancelled -- nothing saved.")
            return 1
    finally:
        cv2.destroyAllWindows()

    # Save region.json (absolute screen coords).
    fx0, fy0, fx1, fy1 = field
    region = {
        "x": origin_x + fx0,
        "y": origin_y + fy0,
        "width": fx1 - fx0,
        "height": fy1 - fy0,
    }
    Path(REGION_FILE).write_text(json.dumps(region, indent=2))
    print(f"Saved {REGION_FILE}: {region}")

    # Save the cart template (crop of the full screenshot).
    cx0, cy0, cx1, cy1 = cart
    template = frame[cy0:cy1, cx0:cx1].copy()
    cv2.imwrite(TEMPLATE_FILE, template)
    print(f"Saved {TEMPLATE_FILE}: {cx1 - cx0}x{cy1 - cy0}px")

    if not (fx0 <= cx0 and fy0 <= cy0 and cx1 <= fx1 and cy1 <= fy1):
        print("NOTE: the cart box wasn't fully inside the play-field box. That's OK,"
              " but for best matching keep the cart box within the field you captured.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
