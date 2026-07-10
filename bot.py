"""
bot.py
------
Survival bot for Dota 2's "Dark Carnival -- Midnight Run" minigame.

Screen-in, keyboard-out only: this program reads pixels from a calibrated
screen rectangle (see calibrate.py / region.json) and, when enabled, holds
A/D to keep the cart-paddle under the falling boot, and optionally taps
spacebar twice to launch a new level. It never reads, injects into, or
attaches to the Dota 2 process in any way.

Run `python calibrate.py` once first to create region.json.

Usage:
    python bot.py            # live run: F10 toggles key output on/off
    python bot.py --debug    # detection overlay only, NEVER sends keys

See README.md for full setup/run instructions.
"""

import argparse
import sys
import time
from enum import Enum, auto
from typing import Optional

import cv2

from capture import RegionNotFoundError, ScreenCapture, load_region
from control import HotkeyToggle, KeyController
from detect import Detector, DetectionResult, TemplateNotFoundError, load_template

# ---------------------------------------------------------------------------
# Configuration -- tune these; nothing below this block should ever contain
# a hardcoded screen coordinate. Coordinates only ever come from region.json.
# ---------------------------------------------------------------------------

REGION_FILE = "region.json"

DEADZONE_PX = 12          # +/- pixels around paddle center considered "centered"
LOOP_HZ = 60              # target capture/decision cycles per second
AUTO_LAUNCH = True        # tap space x2 when the ball is stationary (new level / respawn)
TOGGLE_KEY = "f10"         # global hotkey that starts/stops key output

NO_BALL_TO_LAUNCH_S = 1.0   # seconds of no ball motion before we call it "needs launch"
LAUNCH_TAP_GAP_S = 0.12     # gap between/within the two launch space taps
LAUNCH_COOLDOWN_S = 2.0     # minimum time between automatic launch attempts

PADDLE_LANE_FRAC = 0.82     # bottom fraction of the region: ball is searched ABOVE this line
BALL_MIN_AREA = 25          # min contour area (px^2) in the motion mask to count as the ball
DIFF_THRESH = 22            # frame-diff binarization threshold (0-255)
EDGE_MARGIN_FRAC = 0.02     # trims this fraction off both left/right edges before the BALL
                            # search, as a safety margin against slightly imprecise calibration

TEMPLATE_FILE = "cart_template.png"  # cart sprite captured by calibrate.py
PADDLE_MATCH_THRESH = 0.45  # min template-match confidence (0-1) to accept a cart detection
PADDLE_SEARCH_SCALE = 1.6   # search the bottom (this x template-height) rows for the cart

STATUS_PRINT_PERIOD_S = 2.0  # how often to print state/Hz to the console

DEBUG_WINDOW_NAME = "DotaBot Debug (no keys are sent in this mode)"
RECORD_FILE = "debug_recording.mp4"  # in --debug mode, the annotated run is saved here


class State(Enum):
    TRACKING = auto()
    WAITING_TO_LAUNCH = auto()
    LOST = auto()


def draw_overlay(
    frame,
    result: DetectionResult,
    state: "State",
    measured_hz: float,
    enabled: bool,
):
    vis = frame.copy()
    h, w = vis.shape[:2]

    cv2.line(vis, (0, result.paddle_lane_y), (w, result.paddle_lane_y), (0, 255, 255), 1)

    if result.ball_box is not None:
        x, y, bw, bh = result.ball_box
        cv2.rectangle(vis, (x, y), (x + bw, y + bh), (0, 255, 0), 2)
        cv2.putText(vis, "ball", (x, max(12, y - 6)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.5, (0, 255, 0), 1, cv2.LINE_AA)

    if result.paddle_box is not None:
        x, y, bw, bh = result.paddle_box
        label = "cart" if result.paddle_conf is None else f"cart {result.paddle_conf:.2f}"
        cv2.rectangle(vis, (x, y), (x + bw, y + bh), (255, 128, 0), 2)
        cv2.putText(vis, label, (x, max(12, y - 6)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.5, (255, 128, 0), 1, cv2.LINE_AA)

    # Draw the intended-move arrow so the recording shows what the bot would do.
    if result.ball_x is not None and result.paddle_x is not None:
        ay = min(h - 4, result.paddle_lane_y + 30)
        cv2.arrowedLine(vis, (result.paddle_x, ay), (result.ball_x, ay),
                        (0, 255, 255), 2, tipLength=0.05)

    lines = [
        f"state: {state.name}   enabled: {enabled}   (no keys sent in --debug)",
        f"ball_x: {result.ball_x}   paddle_x: {result.paddle_x}",
        f"hz: {measured_hz:.1f}   deadzone: +/-{DEADZONE_PX}px",
    ]
    for i, line in enumerate(lines):
        cv2.putText(vis, line, (8, 20 + i * 20), cv2.FONT_HERSHEY_SIMPLEX,
                    0.55, (255, 255, 255), 1, cv2.LINE_AA)

    return vis


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Survival bot for Dota 2's Midnight Run minigame (screen-in, keyboard-out only)."
    )
    parser.add_argument(
        "--debug",
        action="store_true",
        help="Show a detection overlay window (ball/paddle boxes). Never sends any keys.",
    )
    parser.add_argument(
        "--region-file",
        default=REGION_FILE,
        help="Path to the calibrated region file (default: %(default)s).",
    )
    parser.add_argument(
        "--template-file",
        default=TEMPLATE_FILE,
        help="Path to the cart template image (default: %(default)s).",
    )
    parser.add_argument(
        "--record-file",
        default=RECORD_FILE,
        help="Where to save the annotated recording in --debug mode (default: %(default)s).",
    )
    parser.add_argument(
        "--no-record",
        action="store_true",
        help="In --debug mode, do NOT save a video recording (still shows the live overlay).",
    )
    return parser.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)

    try:
        region = load_region(args.region_file)
    except RegionNotFoundError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    try:
        template = load_template(args.template_file)
    except TemplateNotFoundError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1

    print(f"Loaded region from '{args.region_file}': {region}")
    print(f"Loaded cart template '{args.template_file}': {template.shape[1]}x{template.shape[0]}px")

    capture = ScreenCapture(region)
    detector = Detector(
        paddle_lane_frac=PADDLE_LANE_FRAC,
        diff_thresh=DIFF_THRESH,
        ball_min_area=BALL_MIN_AREA,
        paddle_template=template,
        paddle_match_thresh=PADDLE_MATCH_THRESH,
        edge_margin_frac=EDGE_MARGIN_FRAC,
        paddle_search_scale=PADDLE_SEARCH_SCALE,
    )
    keys = KeyController()

    # In debug mode, optionally record the annotated run to a video file.
    recorder: Optional[cv2.VideoWriter] = None
    if args.debug and not args.no_record:
        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        recorder = cv2.VideoWriter(
            args.record_file, fourcc, float(LOOP_HZ),
            (region["width"], region["height"]),
        )
        if not recorder.isOpened():
            print(f"warning: could not open '{args.record_file}' for recording; continuing without it.",
                  file=sys.stderr)
            recorder = None
        else:
            print(f"Recording annotated overlay to '{args.record_file}' (press 'q'/ESC to stop).")

    hotkey: Optional[HotkeyToggle] = None

    def on_toggle(is_on: bool) -> None:
        print(f"[bot] {'ENABLED' if is_on else 'DISABLED'}")
        if not is_on:
            keys.release_all()

    if args.debug:
        print("Debug mode: showing detection overlay only. No keys will ever be sent.")
        print("Press 'q' or ESC in the overlay window to quit.")
    else:
        hotkey = HotkeyToggle(TOGGLE_KEY, on_toggle=on_toggle)
        hotkey.start()
        print(f"Press {TOGGLE_KEY.upper()} to start/stop the bot. Ctrl+C to exit.")
        print("Bot starts DISABLED -- press the toggle key once to begin.")

    state = State.TRACKING
    last_motion_time = time.time()
    last_launch_time = 0.0

    period = 1.0 / LOOP_HZ
    hz_window_start = time.time()
    hz_window_frames = 0
    measured_hz = 0.0
    last_status_print = time.time()

    try:
        while True:
            loop_start = time.time()

            frame = capture.grab()
            result = detector.process(frame)

            running = args.debug or (hotkey.enabled if hotkey else False)

            now = time.time()
            if result.ball_x is not None:
                last_motion_time = now
                state = State.TRACKING
            else:
                idle = now - last_motion_time
                state = State.LOST if idle < NO_BALL_TO_LAUNCH_S else State.WAITING_TO_LAUNCH

            # -- Control: only in live (non-debug) mode, and only while enabled. --
            if running and not args.debug:
                if state == State.TRACKING and result.ball_x is not None:
                    if result.paddle_x is not None:
                        error = result.ball_x - result.paddle_x
                        if error > DEADZONE_PX:
                            keys.release("a")
                            keys.hold("d")
                        elif error < -DEADZONE_PX:
                            keys.release("d")
                            keys.hold("a")
                        else:
                            keys.release("a")
                            keys.release("d")
                    else:
                        # Ball seen but paddle not found this frame: hold steady
                        # rather than guess -- releasing avoids drifting blind.
                        keys.release("a")
                        keys.release("d")
                elif state == State.LOST:
                    keys.release_all()
                elif state == State.WAITING_TO_LAUNCH:
                    keys.release_all()
                    if AUTO_LAUNCH and (now - last_launch_time) >= LAUNCH_COOLDOWN_S:
                        keys.tap_space(count=2, gap_s=LAUNCH_TAP_GAP_S)
                        last_launch_time = now
            elif not running:
                # Toggled off (or between debug frames): never leave a key stuck.
                keys.release_all()

            # -- Debug overlay (shown live and, unless --no-record, saved to video) --
            if args.debug:
                vis = draw_overlay(frame, result, state, measured_hz, enabled=running)
                if recorder is not None:
                    recorder.write(vis)
                cv2.imshow(DEBUG_WINDOW_NAME, vis)
                key = cv2.waitKey(1) & 0xFF
                if key in (27, ord('q')):
                    break

            # -- Measured Hz + periodic status --
            hz_window_frames += 1
            if now - hz_window_start >= 1.0:
                measured_hz = hz_window_frames / (now - hz_window_start)
                hz_window_frames = 0
                hz_window_start = now

            if not args.debug and (now - last_status_print) >= STATUS_PRINT_PERIOD_S:
                print(
                    f"[bot] state={state.name} enabled={running} "
                    f"ball_x={result.ball_x} paddle_x={result.paddle_x} hz={measured_hz:.1f}"
                )
                last_status_print = now

            elapsed = time.time() - loop_start
            remaining = period - elapsed
            if remaining > 0:
                time.sleep(remaining)

    except KeyboardInterrupt:
        print("\nInterrupted, shutting down...")
    finally:
        # Always release every held key on exit -- never leave the player stuck.
        keys.release_all()
        if hotkey is not None:
            hotkey.stop()
        if recorder is not None:
            recorder.release()
            print(f"Saved recording to '{args.record_file}'.")
        if args.debug:
            cv2.destroyAllWindows()
        capture.close()

    return 0


if __name__ == "__main__":
    sys.exit(main())
