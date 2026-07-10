"""
control.py
----------
Keyboard output for the bot: holding/releasing A and D, tapping spacebar to
launch the boot, and a global F10 hotkey listener that toggles the bot on/off.

This module is the ONLY place in the program that sends synthetic input,
and it is deliberately narrow: it can only ever hold 'a', 'd', or tap
Key.space. It never touches the mouse and never sends any other key.

The hotkey listener runs on pynput's own background thread, so F10 keeps
responding even while the main loop is busy sleeping or holding a key --
the toggle is never blocked by the control loop.
"""

import threading
import time
from typing import Callable, Optional

from pynput import keyboard
from pynput.keyboard import Key, Controller as _KeyboardController

ALLOWED_HOLD_KEYS = {"a", "d"}


class KeyController:
    """Presses/releases A, D and space, and guarantees keys don't get stuck."""

    def __init__(self):
        self._controller = _KeyboardController()
        self._held: set[str] = set()
        self._lock = threading.Lock()

    def hold(self, key: str) -> None:
        """Press `key` ('a' or 'd') and keep it down if not already held."""
        if key not in ALLOWED_HOLD_KEYS:
            raise ValueError(f"refusing to hold disallowed key: {key!r}")
        with self._lock:
            if key not in self._held:
                self._controller.press(key)
                self._held.add(key)

    def release(self, key: str) -> None:
        """Release `key` if currently held. Safe to call when not held."""
        with self._lock:
            if key in self._held:
                self._controller.release(key)
                self._held.discard(key)

    def release_all(self) -> None:
        """Release every key currently held. Safe to call repeatedly/anytime.

        This is the function that guarantees the player is never left with
        a stuck key: it is called on toggle-off, on program exit, and on
        every loop iteration where the bot is disabled.
        """
        with self._lock:
            for key in list(self._held):
                self._controller.release(key)
            self._held.clear()

    def tap_space(self, count: int = 2, gap_s: float = 0.12) -> None:
        """Tap the spacebar `count` times (press+release each time) to launch the boot.

        The release is wrapped in `finally` so that if an exception (e.g. a
        Ctrl+C / KeyboardInterrupt) lands during the post-press sleep, space
        still gets released. Without this, space is never added to
        `self._held`, so `release_all()` -- the function every exit path
        relies on -- would have no way to know it needs releasing.
        """
        for i in range(count):
            self._controller.press(Key.space)
            try:
                time.sleep(gap_s / 2)
            finally:
                self._controller.release(Key.space)
            if i < count - 1:
                time.sleep(gap_s / 2)


def _resolve_key(key):
    """Accept either a pynput Key/KeyCode or a string name like 'f10'."""
    if isinstance(key, str):
        name = key.lower()
        if hasattr(Key, name):
            return getattr(Key, name)
        if len(name) == 1:
            return keyboard.KeyCode.from_char(name)
        raise ValueError(f"unrecognized key name: {key!r}")
    return key


class HotkeyToggle:
    """Global hotkey (default F10) that flips an on/off flag.

    Runs on its own background thread via pynput.keyboard.Listener, so it
    keeps responding even while the main capture/decision loop is busy.
    """

    def __init__(self, key, on_toggle: Optional[Callable[[bool], None]] = None):
        self._key = _resolve_key(key)
        self._enabled = False
        self._on_toggle = on_toggle
        self._lock = threading.Lock()
        self._listener = keyboard.Listener(on_press=self._on_press)

    def start(self) -> None:
        self._listener.start()

    def stop(self) -> None:
        self._listener.stop()

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def _on_press(self, key) -> None:
        if key == self._key:
            with self._lock:
                self._enabled = not self._enabled
                state = self._enabled
            if self._on_toggle is not None:
                self._on_toggle(state)
