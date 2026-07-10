# DotaBot -- Midnight Run Survival Bot

A small screen-watching bot for Dota 2's **Dark Carnival -- Midnight Run**
minigame (the Breakout/Arkanoid clone where a cart-paddle bounces a
boot-shaped "ball" to break bricks). It watches the screen, tracks the
boot and the cart with OpenCV, and holds **A**/**D** to keep the cart
under the boot so it never falls.

**This is screen-in, keyboard-out only.** It never reads, injects into, or
attaches to the Dota 2 process, its memory, or its files. It never sends
mouse input, and the only keys it ever sends are **A**, **D**, and
**spacebar**.

The goal is survival only -- keeping the boot bouncing indefinitely. It
does not aim bounces at bricks or optimize score.

## Quick start (no coding needed)

Do these once, top to bottom. Details for each step are further down.

- [ ] **1. Install Python.** Get Python 3.13 from python.org. On the first
      install screen, tick **"Add python.exe to PATH"**.
- [ ] **2. Open a terminal in this folder.** In File Explorer, open the
      DotaBot folder, click the address bar, type `cmd`, and press Enter.
- [ ] **3. Install the bot's parts.** In that terminal, type:
      `pip install -r requirements.txt` and press Enter. Wait for it to finish.
- [ ] **4. Open Dota** and start the **Midnight Run** minigame. Use
      **Borderless** or **Windowed** display mode (not fullscreen).
- [ ] **5. Calibrate.** Type `python calibrate.py`. Quickly click back into
      Dota so the minigame shows during the 5-second countdown. When the
      "Calibrate" window pops up: drag a box around the **play-field** (the width that the cart can go and the height of the level, level specifier and score not needed) and press
      **Enter**, then drag a tight box around the **cart** (no boot) and press **Enter**.
- [ ] **6. Test it. (Optional)** Type `python bot.py --debug`. A window shows colored
      boxes -- the green box should follow the boot, the blue box the cart.
      It also saves a video (`debug_recording.mp4`) you can rewatch. Press
      **q** to close. If the boxes are wrong, redo step 5.
- [ ] **7. Play.** Type `python bot.py`, switch to Dota, and press **F10** to
      turn the bot on. Press **F10** again to turn it off; **Ctrl+C** in the
      terminal quits. That's it.

## How it works (brief)

- `capture.py` grabs the calibrated screen rectangle each cycle via `mss`.
- `detect.py` finds the boot by frame-differencing consecutive captures
  (the boot and bricks share a tan palette, so a color mask would
  false-positive on every brick -- differencing cancels out anything
  static and leaves only the moving boot). The cart is found by **template
  matching**: a cart sprite captured once during calibration is matched
  against the bottom of the frame each cycle. This is robust to the bright
  side decorations (gold pillars, the barker's metal claws) that a
  brightness threshold mistakes for the cart, and it tracks the cart across
  its full wall-to-wall travel. Because the game runs in a fixed window the
  cart is a fixed sprite that only slides horizontally, which is exactly
  what template matching handles best.
- `control.py` holds `A`/`D`, taps `space`, and listens for the global
  **F10** toggle on its own thread so it's never blocked by the main loop.
- `bot.py` ties it together with a small state machine and the config
  block at the top of the file.
- `calibrate.py` is the one-time setup step that tells the other modules
  where on screen to look.

## Requirements

- Windows, Python 3.13.
- The Dota 2 client running the Midnight Run minigame in a **fixed window
  position and size** -- there is no auto-window-detection; if you move or
  resize the window you must recalibrate.

## 1. Install

```
pip install -r requirements.txt
```

Installs `opencv-python`, `numpy`, `mss`, and `pynput`.

## 2. Calibrate

Run Dota in **Borderless / Windowed** mode (exclusive fullscreen usually
screen-captures as a black image), with the Midnight Run minigame open.

```
python calibrate.py
```

**How it works:** this takes a *screenshot* of your whole screen, then you
draw the boxes on that frozen screenshot inside the window it opens -- you
do **not** draw on the live Dota screen. So Dota must be visible when the
screenshot is taken. There's a **5-second countdown** for exactly this:

1. Run the command in your terminal.
2. **Immediately Alt-Tab to Dota** so the minigame is showing, before the
   countdown (`capturing in 5... 4...`) hits zero.
3. A window titled **"Calibrate..."** pops to the front with the frozen
   screenshot. If it grabbed the wrong thing (e.g. your editor), press
   **C** to re-take it, and Alt-Tab to Dota again.

Then two drags on that screenshot:

1. **Play-field** -- drag a rectangle around the play-field: below the
   "BOOTS / LEVEL / SCORE" bar, above the floor, and covering the **full
   width the cart can travel** (it slides nearly wall to wall). Keep the
   joker and the side panels *out*; it's fine if the decorative claws clip
   the box edges. Saved to `region.json`.
2. **Cart** -- drag a **tight** box around just the cart (the paddle) while
   the ball is **not** resting on it and the cart sits unobstructed in the
   open. Saved to `cart_template.png` and used for template matching.

Controls:

- Drag with the left mouse button to draw the box.
- Press **Enter** or **Space** to confirm the step.
- Press **R** to clear and redraw the current step.
- Press **C** (step 1 only) to re-take the screenshot.
- Press **Esc** to cancel the whole calibration (nothing is saved).

Run the bot in the **same display mode and resolution** you calibrated in.
Re-run `calibrate.py` any time the window moves, resizes, changes mode, or
detection looks off in `--debug`.

## 3. Validate detection with `--debug`

Before letting the bot touch the keyboard, check that it actually sees the
boot and cart correctly:

```
python bot.py --debug
```

This opens an overlay window drawing a green box around the detected boot
and a blue box around the detected cart (with its template-match
confidence), plus the current state, detected x-coordinates, and measured
loop Hz. **No keys are ever sent in this mode**, regardless of F10. Watch it
track a few bounces and a level transition before trusting it to play.
Press `q` or `Esc` in the overlay window to quit.

**The debug run is also recorded to a video** (`debug_recording.mp4` by
default) so you can rewatch the boxes frame by frame. Pass `--no-record`
to skip it, or `--record-file path.mp4` to change where it's saved.

If the boxes look wrong:
- Boot box jittery/missing -- try lowering `DIFF_THRESH` or `BALL_MIN_AREA`
  in `bot.py`.
- Cart box missing or low confidence (`cart 0.xx` below ~0.5) -- the
  captured template doesn't match well; re-run `calibrate.py` and capture a
  cleaner, tighter cart (ball not on it). You can also lower
  `PADDLE_MATCH_THRESH` slightly if matches are consistently just under the
  threshold.
- Cart box present but the boot flight line looks mis-split -- adjust
  `PADDLE_LANE_FRAC` (this only affects where the boot search stops; the
  cart is searched by template match near the bottom).

## 4. Run it live

```
python bot.py
```

The bot starts **disabled**. Press **F10** to enable/disable it at any
time -- this is a global hotkey, so it works even if the Dota window has
focus. While disabled, A/D are entirely yours; the bot touches nothing.
While enabled, it holds A/D to keep the cart under the boot and (if
`AUTO_LAUNCH` is on) taps spacebar twice to launch a new level once the
boot has been motionless for about a second.

Toggling off (F10 again), quitting with **Ctrl+C**, or the program exiting
for any other reason all release every held key immediately -- you should
never be left with a key stuck down.

Console output prints the current state, detected positions, and measured
loop rate every couple of seconds so you can confirm it's keeping up
(target is 60 Hz; the acceptance bar is >=30 Hz -- watch the printed `hz=`
value on your machine).

## Configuration

All tunables live in the config block at the top of `bot.py`:

| Name | Meaning |
|---|---|
| `DEADZONE_PX` | +/- pixels around the paddle center considered "close enough" to the boot -- keeps the paddle from jittering left/right when roughly centered. |
| `LOOP_HZ` | Target capture/decision cycles per second. |
| `AUTO_LAUNCH` | If `True`, tap space twice when the boot has been stationary for `NO_BALL_TO_LAUNCH_S`. Set `False` to launch levels yourself. |
| `TOGGLE_KEY` | Global hotkey that starts/stops the bot (default `"f10"`). |
| `NO_BALL_TO_LAUNCH_S` | Seconds of no detected boot motion before the bot treats it as "waiting to launch" rather than a brief detection gap. |
| `LAUNCH_TAP_GAP_S` / `LAUNCH_COOLDOWN_S` | Timing between the two launch taps, and the minimum time between automatic launch attempts. |
| `PADDLE_LANE_FRAC` | Fraction down the region where the boot search stops (the boot is only searched above this line). |
| `BALL_MIN_AREA` | Minimum contour area (in pixels²) to count as the boot, filtering out small noise. |
| `DIFF_THRESH` | Frame-difference binarization threshold for boot motion detection. |
| `TEMPLATE_FILE` | Path to the cart template image captured by `calibrate.py` (default `cart_template.png`). |
| `PADDLE_MATCH_THRESH` | Minimum template-match confidence (0-1) to accept a cart detection; below this the cart is treated as "not found". |
| `PADDLE_SEARCH_SCALE` | The cart is searched in the bottom `this x template-height` rows of the frame -- larger gives more vertical slack, smaller is faster and less prone to stray matches. |
| `EDGE_MARGIN_FRAC` | Trims this fraction off both left/right edges before the **boot** search, as a safety margin against a slightly imprecise calibration. |
| `RECORD_FILE` | Default path for the `--debug` recording (`debug_recording.mp4`). |

## State machine

- **TRACKING** -- the boot is moving; hold A or D to bring the paddle
  center toward the boot's x position, release both once within the
  dead-zone.
- **WAITING_TO_LAUNCH** -- no boot motion for about a second (new level or
  after a drop); if `AUTO_LAUNCH` is on, tap spacebar twice, then return to
  TRACKING once motion resumes.
- **LOST** -- the boot briefly wasn't detected (shorter than the
  wait-to-launch threshold); release keys and wait for it to reappear
  rather than guess.

## Known limitations / notes

- **Anti-cheat / input filtering is untested.** Dota 2's main engine can
  ignore synthetic input under some anti-cheat configurations; this has
  not been verified against the live client. If `pynput` key presses
  don't register in-game, the documented fallback is a driver-level
  sender (e.g. `pydirectinput`, or an Interception-based approach) -- this
  is a bigger dependency/architecture change and should be discussed
  before switching.
- **Fixed window only.** The capture region is calibrated once against a
  fixed window position/size. There is no auto-window-detection; moving
  or resizing the Dota window requires recalibrating.
- **Survival only.** This bot does not aim at bricks or chase score --
  only `paddle_x -> boot_x` tracking, by design.
