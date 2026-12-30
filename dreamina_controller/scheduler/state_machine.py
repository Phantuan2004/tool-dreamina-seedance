"""Strict finite state machine for generation jobs."""

from __future__ import annotations

from typing import Any

from dreamina_controller.core.database import utc_now_iso
from dreamina_controller.core.events import EventBus
from dreamina_controller.core.logger import get_logger
from dreamina_controller.models.generation_job import GenerationJob, JobStatus
from dreamina_controller.repositories.job_repository import _UNSET, JobRepository


logger = get_logger("scheduler.state_machine")


ALLOWED_TRANSITIONS: dict[JobStatus, frozenset[JobStatus]] = {
    JobStatus.PENDING: frozenset({JobStatus.SUBMITTING, JobStatus.FAILED, JobStatus.CANCELLED}),
    JobStatus.SUBMITTING: frozenset(
        {
            JobStatus.PROCESSING,
            JobStatus.UNKNOWN,
            JobStatus.FAILED,
            JobStatus.RETRY_WAIT,
        }
    ),
    JobStatus.PROCESSING: frozenset(
        {
            JobStatus.COMPLETED,
            JobStatus.FAILED,
            JobStatus.UNKNOWN,
            JobStatus.RETRY_WAIT,
            JobStatus.CANCELLED,
        }
    ),
    JobStatus.COMPLETED: frozenset(
        {
            JobStatus.DOWNLOADING,
            JobStatus.FAILED,
            JobStatus.CANCELLED,
        }
    ),
    JobStatus.DOWNLOADING: frozenset(
        {
            JobStatus.VERIFIED,
            JobStatus.COMPLETED,
            JobStatus.FAILED,
            JobStatus.RETRY_WAIT,
        }
    ),
    JobStatus.VERIFIED: frozenset(),
    JobStatus.FAILED: frozenset(
        {
            JobStatus.PENDING,
            JobStatus.COMPLETED,
            JobStatus.DOWNLOADING,
            JobStatus.RETRY_WAIT,
        }
    ),
    JobStatus.RETRY_WAIT: frozenset(
        {
            JobStatus.PENDING,
            JobStatus.SUBMITTING,
            JobStatus.PROCESSING,
            JobStatus.COMPLETED,
            JobStatus.DOWNLOADING,
            JobStatus.FAILED,
            JobStatus.CANCELLED,
        }
    ),
    JobStatus.UNKNOWN: frozenset(
        {
            JobStatus.PROCESSING,
            JobStatus.COMPLETED,
            JobStatus.FAILED,
            JobStatus.PENDING,
            JobStatus.CANCELLED,
        }
    ),
    JobStatus.CANCELLED: frozenset({JobStatus.PENDING}),
}


class InvalidStateTransitionError(RuntimeError):
    """Raised when attempting an illegal job state transition."""

    def __init__(self, job_id: int, from_status: JobStatus, to_status: JobStatus) -> None:
        super().__init__(
            f"Illegal job state transition for job={job_id}: {from_status.value} -> {to_status.value}"
        )
        self.job_id = job_id
        self.from_status = from_status
        self.to_status = to_status


class JobStateMachine:
    """Validates, persists, and broadcasts generation job state transitions."""

    def __init__(self, job_repo: JobRepository, event_bus: EventBus | None = None) -> None:
        self._job_repo = job_repo
        self._event_bus = event_bus

    @staticmethod
    def can_transition(from_status: JobStatus, to_status: JobStatus) -> bool:
        return to_status in ALLOWED_TRANSITIONS.get(from_status, frozenset())

    def transition(
        self,
        job_id: int,
        to_status: JobStatus,
        *,
        task_id: str | None = _UNSET,
        dreamina_node_id: str | None = _UNSET,
        resource_id: str | None = _UNSET,
        error_message: str | None = _UNSET,
        retry_count: int = _UNSET,
        submitted_at: str | None = _UNSET,
        completed_at: str | None = _UNSET,
        reason: str | None = None,
    ) -> GenerationJob:
        """Validate transition from current DB state, persist atomically, and emit event."""
        current = self._job_repo.get_by_id(job_id)
        if current is None:
            raise ValueError(f"Job {job_id} does not exist.")

        if not self.can_transition(current.status, to_status):
            raise InvalidStateTransitionError(job_id, current.status, to_status)

        effective_submitted_at = submitted_at
        effective_completed_at = completed_at
        if to_status in (JobStatus.FAILED, JobStatus.CANCELLED, JobStatus.VERIFIED):
            if effective_completed_at is _UNSET:
                effective_completed_at = utc_now_iso()
        elif to_status == JobStatus.PENDING:
            if effective_submitted_at is _UNSET:
                effective_submitted_at = None
            if effective_completed_at is _UNSET:
                effective_completed_at = None

        updated = self._job_repo.update_state(
            job_id,
            to_status,
            task_id=task_id,
            dreamina_node_id=dreamina_node_id,
            resource_id=resource_id,
            error_message=error_message,
            retry_count=retry_count,
            submitted_at=effective_submitted_at,
            completed_at=effective_completed_at,
        )
        assert updated is not None

        logger.info(
            "Job %s (scene %s): %s -> %s%s",
            job_id,
            updated.scene_number,
            current.status.value,
            to_status.value,
            f" ({reason})" if reason else "",
        )

        if self._event_bus is not None:
            self._event_bus.publish(
                "job.state_changed",
                {
                    "job_id": updated.id,
                    "project_id": updated.project_id,
                    "scene_number": updated.scene_number,
                    "from_status": current.status.value,
                    "to_status": to_status.value,
                    "task_id": updated.task_id,
                    "resource_id": updated.resource_id,
                    "error_message": updated.error_message,
                    "reason": reason,
                },
            )
        return updated
