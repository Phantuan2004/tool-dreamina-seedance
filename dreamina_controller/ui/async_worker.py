"""Qt thread helpers and EventBus-to-Qt signal bridge."""

from __future__ import annotations

from typing import Any, Callable

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from dreamina_controller.core.events import Event, EventBus


class _CallableWorker(QThread):
    """Runs a blocking service/adapter callable off the Qt UI thread."""

    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn: Callable[[], Any], parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._fn = fn

    def run(self) -> None:
        try:
            result = self._fn()
        except Exception as exc:
            self.failed.emit(str(exc))
        else:
            self.succeeded.emit(result)


def run_in_background(
    parent: QObject,
    fn: Callable[[], Any],
    *,
    on_success: Callable[[Any], None] | None = None,
    on_error: Callable[[str], None] | None = None,
    active_workers: list[QThread] | None = None,
) -> QThread:
    """Launch fn on a QThread and dispatch callbacks safely on the Qt main thread."""
    worker = _CallableWorker(fn, parent=parent)
    if active_workers is not None:
        active_workers.append(worker)

    def _cleanup() -> None:
        if active_workers is not None and worker in active_workers:
            active_workers.remove(worker)
        worker.deleteLater()

    if on_success is not None:
        worker.succeeded.connect(on_success)
    if on_error is not None:
        worker.failed.connect(on_error)
    worker.finished.connect(_cleanup)
    worker.start()
    return worker


class UiEventBridge(QObject):
    """Marshals EventBus events from worker threads to Qt signals on the UI thread."""

    event_received = pyqtSignal(str, dict)

    def __init__(self, event_bus: EventBus, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._unsubscribe = event_bus.subscribe("*", self._on_bus_event)

    def _on_bus_event(self, event: Event) -> None:
        self.event_received.emit(event.name, dict(event.payload))

    def close(self) -> None:
        self._unsubscribe()
