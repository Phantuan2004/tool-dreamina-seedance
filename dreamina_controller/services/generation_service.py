"""Application service coordinating batch generation, pause/resume, retry, and recovery."""

from __future__ import annotations

from dreamina_controller.core.logger import get_logger
from dreamina_controller.models import GenerationJob, JobStatus
from dreamina_controller.repositories import JobRepository
from dreamina_controller.scheduler.job_scheduler import JobScheduler
from dreamina_controller.scheduler.state_machine import JobStateMachine
from dreamina_controller.services.recovery_service import RecoveryReport, RecoveryService


logger = get_logger("services.generation_service")


class GenerationService:
    """High-level orchestration API consumed by UI and integration tests."""

    def __init__(
        self,
        *,
        job_repo: JobRepository,
        state_machine: JobStateMachine,
        scheduler: JobScheduler,
        recovery_service: RecoveryService,
    ) -> None:
        self._job_repo = job_repo
        self._state_machine = state_machine
        self._scheduler = scheduler
        self._recovery_service = recovery_service

    def recover_on_startup(self, *, reconcile_remote: bool = True) -> RecoveryReport:
        return self._recovery_service.recover_on_startup(reconcile_remote=reconcile_remote)

    def start_batch(self, project_id: int | None = None) -> None:
        self._scheduler.start(project_id=project_id)

    def pause_batch(self) -> None:
        self._scheduler.pause()

    def resume_batch(self) -> None:
        self._scheduler.resume()

    def stop_batch(self) -> None:
        """Immediately stop the queue from dispatching or polling further jobs."""
        self._scheduler.stop(wait=False, reason="user_stopped")

    def stop_scheduler(self, wait: bool = True) -> None:
        self._scheduler.stop(wait=wait)

    def retry_all_failed(
        self,
        project_id: int | None = None,
        *,
        include_unknown: bool = True,
        force_regenerate: bool = True,
    ) -> int:
        """Re-queue all errored (FAILED / UNKNOWN) jobs in a project without creating duplicates."""
        target_statuses = {JobStatus.FAILED}
        if include_unknown:
            target_statuses.add(JobStatus.UNKNOWN)
        jobs = self._job_repo.list_incomplete(project_id=project_id)
        retried = 0
        for job in jobs:
            if job.status in target_statuses:
                self.retry_job(job.id, force_regenerate=force_regenerate)
                retried += 1
        return retried

    def retry_job(self, job_id: int, *, force_regenerate: bool = False) -> GenerationJob:
        """Retry a FAILED/UNKNOWN/CANCELLED job safely without creating duplicates."""
        job = self._job_repo.get_by_id(job_id)
        if job is None:
            raise ValueError(f"Job {job_id} not found.")

        if job.status == JobStatus.UNKNOWN:
            if force_regenerate:
                return self._state_machine.transition(
                    job.id,
                    JobStatus.PENDING,
                    task_id=None,
                    dreamina_node_id=None,
                    resource_id=None,
                    error_message=None,
                    retry_count=job.retry_count + 1,
                    reason="manual_regenerate_unknown",
                )
            return self._recovery_service.reconcile_unknown_job(job.id)

        if job.status == JobStatus.CANCELLED:
            return self._state_machine.transition(
                job.id,
                JobStatus.PENDING,
                task_id=None,
                dreamina_node_id=None,
                resource_id=None,
                error_message=None,
                retry_count=job.retry_count + 1,
                reason="requeue_cancelled",
            )

        if job.status != JobStatus.FAILED:
            raise ValueError(
                f"Only FAILED, UNKNOWN, or CANCELLED jobs can be retried (current={job.status.value})."
            )

        # If a terminal resource_id already exists and regeneration was not forced,
        # only the download failed: return to COMPLETED so we never double-charge credits!
        if job.resource_id and not force_regenerate:
            return self._state_machine.transition(
                job.id,
                JobStatus.COMPLETED,
                error_message=None,
                retry_count=job.retry_count + 1,
                reason="retry_download_only",
            )

        return self._state_machine.transition(
            job.id,
            JobStatus.PENDING,
            task_id=None,
            dreamina_node_id=None,
            resource_id=None,
            error_message=None,
            retry_count=job.retry_count + 1,
            reason="manual_retry_failed",
        )

    def manual_requeue_unknown(self, job_id: int) -> GenerationJob:
        """Explicit user-confirmed reset of an UNKNOWN job to PENDING after manual check."""
        job = self._job_repo.get_by_id(job_id)
        if job is None:
            raise ValueError(f"Job {job_id} not found.")
        if job.status != JobStatus.UNKNOWN:
            raise ValueError(f"Job {job_id} is {job.status.value}, not UNKNOWN.")
        return self._state_machine.transition(
            job.id,
            JobStatus.PENDING,
            task_id=None,
            dreamina_node_id=None,
            resource_id=None,
            error_message=None,
            retry_count=job.retry_count + 1,
            reason="user_confirmed_unknown_requeue",
        )

    def cancel_job(self, job_id: int) -> GenerationJob:
        """Cancel a non-terminal job locally (stops queuing or local polling)."""
        job = self._job_repo.get_by_id(job_id)
        if job is None:
            raise ValueError(f"Job {job_id} not found.")
        return self._state_machine.transition(
            job.id,
            JobStatus.CANCELLED,
            reason="cancelled_by_user",
        )
