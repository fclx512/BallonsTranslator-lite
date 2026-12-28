"""Coalesced persistence for continuous QML edits.

Slider drags, drag-adjust numeric controls and held stepper keys mutate
``pcfg`` many times per gesture.  Writing ``config/config.json`` on every step
is wasteful, so continuous controller paths call :func:`schedule_config_save`;
a single-shot timer coalesces them into one disk write after the interaction
settles.  Discrete edits keep saving immediately through
:func:`save_config_now`.

:func:`flush_config_save` writes pending state immediately and is called at
commit/release points, window close (QML ``onClosing``) and application quit
(``aboutToQuit``), so a final value cannot be lost when the app closes.
"""

from __future__ import annotations

import utils.config as config_module
from utils.logger import logger as LOGGER

# Long enough to swallow a fast drag/key repeat, short enough that edits feel
# saved; close/save points flush immediately without waiting for this timer.
DEFAULT_DELAY_MS = 300

_pending = False
_delay_ms = DEFAULT_DELAY_MS
_timer = None


def _ensure_timer():
    global _timer
    try:
        from PySide6.QtCore import QCoreApplication, QTimer
    except Exception:
        return None
    app = QCoreApplication.instance()
    if app is None:
        return None
    if _timer is not None:
        try:
            if _timer.parent() is app:
                return _timer
        except RuntimeError:
            pass
        _timer = None
    timer = QTimer(app)
    timer.setSingleShot(True)
    timer.setInterval(_delay_ms)
    timer.timeout.connect(flush_config_save)
    try:
        app.aboutToQuit.connect(flush_config_save)
    except Exception:
        pass
    _timer = timer
    return timer


def schedule_config_save(delay_ms: int | None = None) -> None:
    """Mark ``pcfg`` dirty and restart the coalescing timer."""
    global _pending, _delay_ms
    if delay_ms is not None:
        _delay_ms = max(0, int(delay_ms))
        if _timer is not None:
            try:
                _timer.setInterval(_delay_ms)
            except RuntimeError:
                pass
    _pending = True
    timer = _ensure_timer()
    if timer is None:
        # No event loop (scripts/headless tests): do not drop the write.
        flush_config_save()
        return
    timer.start()


def save_config_now() -> bool:
    """Cancel any pending deferred save and write ``pcfg`` immediately."""
    global _pending
    timer = _timer
    if timer is not None:
        try:
            timer.stop()
        except Exception:
            pass
    _pending = False
    try:
        return bool(config_module.save_config())
    except Exception as exc:
        LOGGER.error(f"Config save failed: {exc}")
        return False


def flush_config_save() -> bool:
    """Write pending ``pcfg`` changes immediately, if any."""
    if not _pending:
        return True
    return save_config_now()


def config_save_pending() -> bool:
    return bool(_pending)


def _reset_for_tests() -> None:
    """Drop the cached timer (tests may tear down and recreate Qt apps)."""
    global _pending, _timer, _delay_ms
    if _timer is not None:
        try:
            _timer.stop()
        except Exception:
            pass
    _timer = None
    _pending = False
    _delay_ms = DEFAULT_DELAY_MS


__all__ = [
    "DEFAULT_DELAY_MS",
    "config_save_pending",
    "flush_config_save",
    "save_config_now",
    "schedule_config_save",
]
