"""Background batch job scheduler managing concurrency, polling, pause/resume."""

from __future__ import annotations

import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Callable

from dreamina_controller.core.events import EventBus
from dreamina_controller.core.logger import get_logger
from dreamina_controller.models import GenerationJob, JobStatus
from dreamina_controller.repositories import JobRepository
from dreamina_controller.scheduler.job_worker import JobWorker


logger = get_logger("scheduler.job_scheduler")


class JobScheduler:
    """Coordinates non-blocking submission and polling of generation jobs."""

    def __init__(
        self,
        *,
        job_repo: JobRepository,
        worker: JobWorker,
        download_worker: Callable[[int], object] | None = None,
        event_bus: EventBus | None = None,
        concurrency: int = 1,
        polling_interval_seconds: float = 6.0,
        tick_interval_seconds: float = 0.25,
    ) -> None:
        self._job_repo = job_repo
        self._worker = worker
        self._download_worker = download_worker
        self._event_bus = event_bus
        self._concurrency = max(1, int(concurrency))
        self._polling_interval = max(1.0, float(polling_interval_seconds))
        self._tick_interval = max(0.05, float(tick_interval_seconds))

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._paused = False
        self._project_filter: int | None = None
        self._thread: threading.Thread | None = None
        self._executor: ThreadPoolExecutor | None = None
        self._in_flight: dict[int, Future] = {}
        self._submitting_ids: set[int] = set()
        self._last_polled_at: dict[int, float] = {}
        self._stop_on_failure = False
        self._failure_detected = False
        self._failure_reason: str | None = None
        self._last_stop_reason: str | None = None
        self._dispatched_job_ids: set[int] = set()

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    @property
    def is_paused(self) -> bool:
        with self._lock:
            return self._paused

    @property
    def last_stop_reason(self) -> str | None:
        with self._lock:
            return self._last_stop_reason

    @property
    def failure_reason(self) -> str | None:
        with self._lock:
            return self._failure_reason

    @property
    def concurrency(self) -> int:
        with self._lock:
            return self._concurrency

    def set_concurrency(self, value: int) -> None:
        with self._lock:
            self._concurrency = max(1, int(value))

    def set_polling_interval(self, seconds: float) -> None:
        with self._lock:
            self._polling_interval = max(1.0, float(seconds))

    def start(self, project_id: int | None = None, *, stop_on_failure: bool = False) -> None:
        """Start background scheduling loop if not already running."""
        with self._lock:
            self._project_filter = project_id
            self._paused = False
            self._stop_on_failure = bool(stop_on_failure)
            self._failure_detected = False
            self._failure_reason = None
            self._last_stop_reason = None
            self._dispatched_job_ids.clear()
            if self.is_running:
                return
            self._stop_event.clear()
            pool_size = max(2, self._concurrency + 2)
            self._executor = ThreadPoolExecutor(max_workers=pool_size, thread_name_prefix="dreamina-job")
            self._thread = threading.Thread(
                target=self._run_loop,
                name="dreamina-scheduler",
                daemon=True,
            )
            self._thread.start()
        self._publish("scheduler.started", {"project_id": project_id})

    def pause(self) -> None:
        """Pause dispatching new PENDING jobs while allowing already-submitted polling."""
        with self._lock:
            self._paused = True
        self._publish("scheduler.paused", {})

    def resume(self) -> None:
        """Resume dispatching PENDING jobs."""
        with self._lock:
            self._paused = False
        self._publish("scheduler.resumed", {})

    def stop(self, wait: bool = True, *, reason: str = "user_stopped") -> None:
        """Stop scheduler loop and shut down worker executor."""
        self._stop_event.set()
        thread = None
        executor = None
        with self._lock:
            self._paused = False
            self._project_filter = None
            self._last_stop_reason = reason
            thread = self._thread
            executor = self._executor
        if wait and thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=10.0)
        if executor is not None:
            executor.shutdown(wait=wait)
        with self._lock:
            self._thread = None
            self._executor = None
            self._in_flight.clear()
            self._submitting_ids.clear()
            self._dispatched_job_ids.clear()
        self._publish("scheduler.stopped", {"reason": reason, "error_message": self._failure_reason})

    def _auto_stop_from_loop(self, *, reason: str, error_message: str | None = None) -> None:
        """Cleanly terminate the background loop from inside _run_loop when idle or failed."""
        self._stop_event.set()
        executor = None
        with self._lock:
            self._paused = False
            self._project_filter = None
            self._last_stop_reason = reason
            if error_message is not None:
                self._failure_reason = error_message
            executor = self._executor
            self._executor = None
            self._thread = None
            self._in_flight.clear()
            self._submitting_ids.clear()
            self._dispatched_job_ids.clear()
        if executor is not None:
            executor.shutdown(wait=False)
        self._publish("scheduler.stopped", {"reason": reason, "error_message": error_message})

    def run_once(self, project_id: int | None = None) -> None:
        """Run one scheduling pass synchronously (useful for deterministic unit tests)."""
        with self._lock:
            self._project_filter = project_id
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=max(2, self._concurrency + 2),
                    thread_name_prefix="dreamina-job",
                )
        self._cleanup_completed_futures()
        self._schedule_pass()

    def active_job_count(self) -> int:
        with self._lock:
            self._cleanup_completed_futures()
            return len(self._in_flight)

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._cleanup_completed_futures()
                self._schedule_pass()
            except Exception:
                logger.exception("Unhandled error inside scheduler loop")
            self._stop_event.wait(self._tick_interval)

    def _cleanup_completed_futures(self) -> None:
        finished_ids: list[int] = []
        with self._lock:
            done_ids = [jid for jid, fut in self._in_flight.items() if fut.done()]
            for jid in done_ids:
                fut = self._in_flight.pop(jid)
                self._submitting_ids.discard(jid)
                finished_ids.append(jid)
                exc = fut.exception()
                if exc is not None:
                    logger.error("Worker future for job %s raised: %s", jid, exc)
                    if self._stop_on_failure:
                        self._failure_detected = True
                        self._failure_reason = str(exc)

        if finished_ids and self._stop_on_failure:
            for jid in finished_ids:
                job = self._job_repo.get_by_id(jid)
                if job is not None and job.status == JobStatus.FAILED:
                    with self._lock:
                        self._failure_detected = True
                        self._failure_reason = job.error_message or f"Scene {job.scene_number:03d} failed"
                    break

    def _schedule_pass(self) -> None:
        with self._lock:
            project_id = self._project_filter
            paused = self._paused
            executor = self._executor
            failure_detected = self._failure_detected
            failure_reason = self._failure_reason
            if executor is None:
                return

        if failure_detected:
            with self._lock:
                still_in_flight = len(self._in_flight)
            if still_in_flight == 0 and self._thread is threading.current_thread():
                logger.warning("Stopping scheduler due to job failure: %s", failure_reason)
                self._auto_stop_from_loop(reason="job_failed", error_message=failure_reason)
            return

        incomplete = self._job_repo.list_incomplete(project_id=project_id)
        now = time.monotonic()

        # 1. Poll PROCESSING jobs whose polling interval has elapsed.
        for job in incomplete:
            if job.status != JobStatus.PROCESSING:
                continue
            with self._lock:
                if job.id in self._in_flight:
                    continue
                last = self._last_polled_at.get(job.id, 0.0)
                if now - last < self._polling_interval:
                    continue
                self._last_polled_at[job.id] = now
                self._dispatched_job_ids.add(job.id)
                fut = executor.submit(self._worker.poll_job, job.id)
                self._in_flight[job.id] = fut

        # 1b. Dispatch COMPLETED jobs to download/verification worker (if configured).
        if self._download_worker is not None:
            for job in incomplete:
                if job.status != JobStatus.COMPLETED:
                    continue
                with self._lock:
                    if job.id in self._in_flight:
                        continue
                    self._dispatched_job_ids.add(job.id)
                    fut = executor.submit(self._download_worker, job.id)
                    self._in_flight[job.id] = fut

        if paused:
            return

        # 2. Submit PENDING jobs up to concurrency limit (counting active remote + in-flight submits).
        remote_active_ids = {
            j.id
            for j in incomplete
            if j.status in (JobStatus.SUBMITTING, JobStatus.PROCESSING)
        }
        with self._lock:
            in_flight_submit_ids = self._submitting_ids & set(self._in_flight.keys())
            effective_active = len(remote_active_ids | in_flight_submit_ids)
            available_slots = self._concurrency - effective_active
            if available_slots > 0:
                pending_jobs = [
                    j
                    for j in incomplete
                    if j.status == JobStatus.PENDING and j.id not in self._in_flight
                ]
                for job in pending_jobs[:available_slots]:
                    self._submitting_ids.add(job.id)
                    self._dispatched_job_ids.add(job.id)
                    fut = executor.submit(self._worker.submit_job, job.id)
                    self._in_flight[job.id] = fut

            runnable_statuses = (
                (JobStatus.PENDING, JobStatus.SUBMITTING, JobStatus.PROCESSING, JobStatus.COMPLETED, JobStatus.DOWNLOADING)
                if self._download_worker is not None
                else (JobStatus.PENDING, JobStatus.SUBMITTING, JobStatus.PROCESSING)
            )
            has_runnable = any(j.status in runnable_statuses for j in incomplete)
            in_flight_count = len(self._in_flight)

        if not has_runnable and in_flight_count == 0 and self._thread is threading.current_thread():
            logger.info("Scheduler queue finished with no remaining runnable jobs; stopping automatically.")
            self._auto_stop_from_loop(reason="completed")

    def _publish(self, event_name: str, payload: dict) -> None:
        if self._event_bus is not None:
            self._event_bus.publish(event_name, payload)
