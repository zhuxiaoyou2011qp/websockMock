"""Per-item periodic timers built on QTimer."""

from __future__ import annotations

from PySide6.QtCore import QObject, Qt, QTimer, Signal

from ..config import MAX_TIMER_MS, MIN_TIMER_MS


class TimerService(QObject):
    """One reusable QTimer per item name.

    Timers are created lazily and never deleted while the service lives: deleting
    a QTimer whose parent is still alive can race with Qt's deferred-delete
    events (observed as an access violation under PySide6 6.8 on Windows).
    """

    fired = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._timers: dict[str, QTimer] = {}
        self._running: dict[str, int] = {}
        self._paused = False

    @property
    def paused(self) -> bool:
        return self._paused

    def start(self, name: str, interval_ms: int) -> None:
        interval = max(MIN_TIMER_MS, min(MAX_TIMER_MS, int(interval_ms)))
        self._running[name] = interval
        if not self._paused:
            self._timer_for(name).start(interval)

    def stop(self, name: str) -> None:
        self._running.pop(name, None)
        timer = self._timers.get(name)
        if timer is not None:
            timer.stop()

    def stop_all(self) -> None:
        for timer in self._timers.values():
            timer.stop()
        self._running.clear()

    def is_running(self, name: str) -> bool:
        return name in self._running

    def interval(self, name: str) -> int:
        return self._running.get(name, 0)

    def running_names(self) -> list[str]:
        return list(self._running)

    def set_paused(self, paused: bool) -> None:
        if paused == self._paused:
            return
        self._paused = paused
        if paused:
            for timer in self._timers.values():
                timer.stop()
        else:
            for name, interval in list(self._running.items()):
                self._timer_for(name).start(interval)

    def _timer_for(self, name: str) -> QTimer:
        timer = self._timers.get(name)
        if timer is None:
            timer = QTimer(self)
            timer.setTimerType(Qt.TimerType.PreciseTimer)
            timer.timeout.connect(lambda item=name: self.fired.emit(item))
            self._timers[name] = timer
        return timer
