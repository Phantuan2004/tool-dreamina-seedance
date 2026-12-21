"""Startup crash recovery and UNKNOWN job reconciliation service."""

from __future__ import annotations

from dataclasses import dataclass

from dreamina_controller.adapters.dreamina import (
    CliAuthRequiredError,
    CliExecutionError,
    CliTimeoutError,
    DreaminaAdapter,
    DreaminaCliError,
)
from dreamina_controller.core.database import utc_now_iso
from dreamina_controller.core.logger import get_logger
from dreamina_controller.models import GenerationJob, JobStatus
from dreamina_controller.repositories import AssetRepository, JobRepository, ProjectRepository
from dreamina_controller.scheduler.job_worker import (
    TERMINAL_RESOURCE_FAILURES,
    TERMINAL_RESOURCE_SUCCESSES,
)
from dreamina_controller.scheduler.state_machine import JobStateMachine


logger = get_logger("services.recovery_service")


@dataclass(slots=True)
class RecoveryReport:
    """Summary of startup recovery actions taken on incomplete jobs."""

    interrupted_submitting: int = 0
    reconciled_processing: int = 0
    reconciled_completed: int = 0
    reconciled_failed: int = 0
    unresolved_unknown: int = 0
    resumed_downloading: int = 0
    pending_count: int = 0
    processing_count: int = 0


class RecoveryService:
    """Recovers incomplete jobs safely on application startup without duplicating submits."""

    def __init__(
        self,
        *,
        adapter: DreaminaAdapter,
        project_repo: ProjectRepository,
        job_repo: JobRepository,
        asset_repo: AssetRepository,
        state_machine: JobStateMachine,
    ) -> None:
        self._adapter = adapter
        self._project_repo = project_repo
        self._job_repo = job_repo
        self._asset_repo = asset_repo
        self._state_machine = state_machine

    def recover_on_startup(self, *, reconcile_remote: bool = True) -> RecoveryReport:
        """Inspect incomplete DB jobs, safely isolate interrupted submits, and reconcile."""
        report = RecoveryReport()
        incomplete = self._job_repo.list_incomplete()

        for job in incomplete:
            if job.status == JobStatus.SUBMITTING:
                report.interrupted_submitting += 1
                job = self._state_machine.transition(
                    job.id,
                    JobStatus.UNKNOWN,
                    error_message=(
                        "Application closed during SUBMITTING; reconciliation required before resubmitting."
                    ),
                    reason="startup_interrupted_submitting",
                )

            if job.status == JobStatus.DOWNLOADING:
                # Never mark VERIFIED merely because a file exists; re-queue download/verify.
                report.resumed_downloading += 1
                self._state_machine.transition(
                    job.id,
                    JobStatus.COMPLETED,
                    error_message=None,
                    reason="startup_resume_download",
                )
                continue

            if job.status == JobStatus.PROCESSING:
                report.processing_count += 1
                continue

            if job.status == JobStatus.PENDING:
                report.pending_count += 1
                continue

            if job.status == JobStatus.UNKNOWN:
                if reconcile_remote:
                    reconciled = self.reconcile_unknown_job(job.id)
                    if reconciled.status == JobStatus.PROCESSING:
                        report.reconciled_processing += 1
                        report.processing_count += 1
                    elif reconciled.status == JobStatus.COMPLETED:
                        report.reconciled_completed += 1
                    elif reconciled.status == JobStatus.FAILED:
                        report.reconciled_failed += 1
                    else:
                        report.unresolved_unknown += 1
                else:
                    report.unresolved_unknown += 1

        logger.info("Startup recovery summary: %s", report)
        return report

    def reconcile_unknown_job(self, job_id: int) -> GenerationJob:
        """Query Dreamina read-only for an UNKNOWN job using its persisted task_id."""
        job = self._job_repo.get_by_id(job_id)
        if job is None:
            raise ValueError(f"Job {job_id} not found.")
        if job.status != JobStatus.UNKNOWN:
            return job

        project = self._project_repo.get_by_id(job.project_id)
        if project is None or not project.dreamina_project_id or not job.task_id:
            return self._job_repo.update_state(
                job.id,
                JobStatus.UNKNOWN,
                error_message=(
                    "Cannot reconcile automatically (missing Dreamina canvas or task_id). "
                    "Please inspect Dreamina Canvas manually."
                ),
            ) or job

        try:
            op = self._adapter.query_operation(
                project_id=project.dreamina_project_id,
                submit_id=job.task_id,
            )
        except (CliAuthRequiredError, CliTimeoutError, CliExecutionError, DreaminaCliError) as exc:
            return self._job_repo.update_state(
                job.id,
                JobStatus.UNKNOWN,
                error_message=f"Reconciliation deferred: {exc.message}",
            ) or job

        if op.submission_state == "absent":
            return self._job_repo.update_state(
                job.id,
                JobStatus.UNKNOWN,
                error_message=(
                    "Remote submission record is absent. Inspect Dreamina Canvas and credit ledger "
                    "before manual reset."
                ),
            ) or job

        if op.state.lower() == "awaiting_confirmation":
            return self._job_repo.update_state(
                job.id,
                JobStatus.UNKNOWN,
                error_message="Submission is awaiting credit confirmation on Dreamina.",
            ) or job

        failed_res = [
            r for r in op.resources if r.state.lower() in TERMINAL_RESOURCE_FAILURES
        ]
        if failed_res or op.state.lower() in TERMINAL_RESOURCE_FAILURES:
            detail = (
                failed_res[0].message
                if failed_res and failed_res[0].message
                else (op.submission_error_message or f"Remote operation failed ({op.state})")
            )
            return self._state_machine.transition(
                job.id,
                JobStatus.FAILED,
                resource_id=(failed_res[0].resource_id if failed_res else job.resource_id),
                error_message=detail,
                reason="reconciled_failed",
            )

        if op.state.lower() in TERMINAL_RESOURCE_SUCCESSES:
            succeeded = [
                r
                for r in op.resources
                if r.state.lower() in TERMINAL_RESOURCE_SUCCESSES and r.resource_id
            ]
            if not succeeded:
                return self._job_repo.update_state(
                    job.id,
                    JobStatus.UNKNOWN,
                    error_message="Operation reported succeeded without resourceId; manual check needed.",
                ) or job
            return self._state_machine.transition(
                job.id,
                JobStatus.COMPLETED,
                resource_id=succeeded[0].resource_id,
                completed_at=utc_now_iso(),
                error_message=None,
                reason="reconciled_completed",
            )

        if op.state.lower() in {"pending", "running"}:
            return self._state_machine.transition(
                job.id,
                JobStatus.PROCESSING,
                error_message=None,
                reason="reconciled_processing",
            )

        return job
