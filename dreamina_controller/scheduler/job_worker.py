"""Worker execution logic for submitting and polling individual generation jobs."""

from __future__ import annotations

import threading
import uuid
from pathlib import Path
from typing import Callable

from dreamina_controller.adapters.dreamina import (
    CliAuthRequiredError,
    CliConfirmationRequiredError,
    CliExecutionError,
    CliIncompleteOperationError,
    CliInvalidInputError,
    CliOutputParseError,
    CliPolicyBlockedError,
    CliTimeoutError,
    DreaminaAdapter,
    DreaminaCliError,
)
from dreamina_controller.core.database import utc_now_iso
from dreamina_controller.core.events import EventBus
from dreamina_controller.core.logger import get_logger
from dreamina_controller.models import GenerationJob, JobStatus, Project
from dreamina_controller.repositories import JobRepository, ProjectRepository
from dreamina_controller.scheduler.state_machine import JobStateMachine
from dreamina_controller.utils.prompt_parser import extract_image_prompt


logger = get_logger("scheduler.job_worker")

TERMINAL_RESOURCE_FAILURES = frozenset({"failed", "error", "rejected", "canceled", "cancelled"})
TERMINAL_RESOURCE_SUCCESSES = frozenset({"succeeded", "success", "completed"})


class JobWorker:
    """Handles single-job submission and status polling against DreaminaAdapter."""

    def __init__(
        self,
        *,
        adapter: DreaminaAdapter,
        project_repo: ProjectRepository,
        job_repo: JobRepository,
        state_machine: JobStateMachine,
        event_bus: EventBus | None = None,
        on_job_completed: Callable[[GenerationJob], None] | None = None,
    ) -> None:
        self._adapter = adapter
        self._project_repo = project_repo
        self._job_repo = job_repo
        self._state_machine = state_machine
        self._event_bus = event_bus
        self._on_job_completed = on_job_completed
        self._canvas_lock = threading.Lock()
        self._upload_lock = threading.Lock()
        self._upload_cache: dict[tuple[str, str, int, int], str] = {}
        self._inflight_uploads: dict[tuple[str, str, int, int], threading.Event] = {}

    def _upload_reference_cached(self, canvas_id: str, ref_path: str) -> str:
        """Upload a local reference file once per canvas (reused across scenes)."""
        raw = str(ref_path).strip()
        if raw.startswith("res:") or raw.startswith("node:"):
            return raw

        path = Path(raw)
        try:
            st = path.stat()
            if not path.is_file():
                return self._adapter.upload_image(canvas_id, raw).resource_id
            cache_key = (canvas_id, str(path.resolve()), int(st.st_size), int(st.st_mtime_ns))
        except OSError:
            return self._adapter.upload_image(canvas_id, raw).resource_id

        while True:
            wait_event: threading.Event | None = None
            is_owner = False
            with self._upload_lock:
                cached = self._upload_cache.get(cache_key)
                if cached:
                    return cached
                existing_evt = self._inflight_uploads.get(cache_key)
                if existing_evt is not None:
                    wait_event = existing_evt
                else:
                    wait_event = threading.Event()
                    self._inflight_uploads[cache_key] = wait_event
                    is_owner = True

            if not is_owner:
                wait_event.wait(timeout=180)
                continue

            try:
                uploaded = self._adapter.upload_image(canvas_id, raw)
                with self._upload_lock:
                    self._upload_cache[cache_key] = uploaded.resource_id
                return uploaded.resource_id
            finally:
                with self._upload_lock:
                    evt = self._inflight_uploads.pop(cache_key, None)
                    if evt is not None:
                        evt.set()

    @staticmethod
    def _is_canvas_unavailable_error(exc: DreaminaCliError) -> bool:
        msg = (exc.message or "").lower()
        return "canvas is unavailable" in msg or "canvas not found" in msg

    def _recreate_dreamina_canvas(self, project: Project, stale_canvas_id: str) -> str:
        """Recreate and persist a new Dreamina Canvas when the bound canvas is unavailable."""
        with self._canvas_lock:
            fresh = self._project_repo.get_by_id(project.id)
            if fresh and fresh.dreamina_project_id and fresh.dreamina_project_id != stale_canvas_id:
                return fresh.dreamina_project_id
            canvas = self._adapter.create_canvas(project.name)
            self._project_repo.bind_dreamina_canvas(
                project.id,
                canvas.project_id,
                canvas.web_url,
            )
            logger.warning(
                "Recreated Dreamina Canvas for project %s ('%s'): %s -> %s",
                project.id,
                project.name,
                stale_canvas_id,
                canvas.project_id,
            )
            return canvas.project_id

    def ensure_dreamina_canvas(self, project: Project) -> str:
        """Return existing Dreamina Canvas project_id or create and persist one atomically."""
        if project.dreamina_project_id:
            return project.dreamina_project_id
        with self._canvas_lock:
            fresh = self._project_repo.get_by_id(project.id)
            if fresh and fresh.dreamina_project_id:
                return fresh.dreamina_project_id
            canvas = self._adapter.create_canvas(project.name)
            self._project_repo.bind_dreamina_canvas(
                project.id,
                canvas.project_id,
                canvas.web_url,
            )
            logger.info(
                "Bound local project %s ('%s') to Dreamina Canvas %s",
                project.id,
                project.name,
                canvas.project_id,
            )
            return canvas.project_id

    def submit_job(self, job_id: int) -> GenerationJob:
        """Submit a PENDING job safely with pre-persisted client submit_id."""
        job = self._job_repo.get_by_id(job_id)
        if job is None:
            raise ValueError(f"Job {job_id} not found.")
        if job.status != JobStatus.PENDING:
            return job

        # Guard against duplicate submission if job already carries a task_id.
        if job.task_id:
            return self._state_machine.transition(
                job.id,
                JobStatus.UNKNOWN,
                error_message="Job in PENDING already has task_id; reconciliation required.",
                reason="prevent_duplicate_submit",
            )

        project = self._project_repo.get_by_id(job.project_id)
        if project is None:
            return self._state_machine.transition(
                job.id,
                JobStatus.FAILED,
                error_message=f"Project {job.project_id} not found.",
                reason="missing_project",
            )

        try:
            canvas_id = self.ensure_dreamina_canvas(project)
        except CliAuthRequiredError as exc:
            self._publish_auth_required(exc.message)
            return self._state_machine.transition(
                job.id,
                JobStatus.FAILED,
                error_message=exc.message,
                reason="auth_required_before_submit",
            )
        except DreaminaCliError as exc:
            return self._state_machine.transition(
                job.id,
                JobStatus.FAILED,
                error_message=f"Failed to prepare Dreamina canvas: {exc.message}",
                reason="canvas_create_failed",
            )

        settings = job.settings
        ref_paths = settings.effective_reference_images()
        uploaded_refs: list[str] = []
        retried_stale_canvas = False
        while True:
            uploaded_refs.clear()
            try:
                for ref_path in ref_paths:
                    uploaded_refs.append(self._upload_reference_cached(canvas_id, ref_path))
                break
            except CliAuthRequiredError as exc:
                self._publish_auth_required(exc.message)
                return self._state_machine.transition(
                    job.id,
                    JobStatus.FAILED,
                    error_message=exc.message,
                    reason="auth_required_during_upload",
                )
            except DreaminaCliError as exc:
                if not retried_stale_canvas and self._is_canvas_unavailable_error(exc):
                    retried_stale_canvas = True
                    try:
                        canvas_id = self._recreate_dreamina_canvas(project, canvas_id)
                        continue
                    except CliAuthRequiredError as auth_exc:
                        self._publish_auth_required(auth_exc.message)
                        return self._state_machine.transition(
                            job.id,
                            JobStatus.FAILED,
                            error_message=auth_exc.message,
                            reason="auth_required_before_submit",
                        )
                    except DreaminaCliError as create_exc:
                        return self._state_machine.transition(
                            job.id,
                            JobStatus.FAILED,
                            error_message=f"Failed to recreate Dreamina canvas: {create_exc.message}",
                            reason="canvas_create_failed",
                        )
                return self._state_machine.transition(
                    job.id,
                    JobStatus.FAILED,
                    error_message=f"Reference upload failed ({ref_path}): {exc.message}",
                    reason="reference_upload_failed",
                )

        submit_id = str(uuid.uuid4())
        submitting_job = self._state_machine.transition(
            job.id,
            JobStatus.SUBMITTING,
            task_id=submit_id,
            error_message=None,
            submitted_at=utc_now_iso(),
            reason="dispatching_to_cli",
        )

        try:
            effective_prompt = (
                extract_image_prompt(submitting_job.prompt)
                if project.media_type == "image"
                else submitting_job.prompt
            )
            common_kwargs = {
                "project_id": canvas_id,
                "prompt": effective_prompt,
                "model": submitting_job.model,
                "submit_id": submit_id,
                "mode": settings.mode,
                "ratio": settings.ratio,
                "resolution": settings.resolution,
                "count": settings.count,
                "reference_resource_ids": uploaded_refs,
                "title": f"Scene {submitting_job.scene_number:03d}",
                "node_id": submitting_job.dreamina_node_id,
                "credit_ceiling": settings.credit_ceiling,
                "approve_yes": (settings.credit_ceiling is None),
            }
            if project.media_type == "image":
                result = self._adapter.submit_image_job(
                    **common_kwargs,
                    quality=settings.quality,
                    background=settings.background,
                )
            else:
                result = self._adapter.submit_video_job(
                    **common_kwargs,
                    duration=settings.duration,
                )
        except CliInvalidInputError as exc:
            # Local validation / invalid parameters (exit 2) never sent to server.
            return self._state_machine.transition(
                job.id,
                JobStatus.FAILED,
                task_id=None,
                error_message=exc.message,
                reason="invalid_input",
            )
        except CliAuthRequiredError as exc:
            self._publish_auth_required(exc.message)
            return self._state_machine.transition(
                job.id,
                JobStatus.FAILED,
                task_id=None,
                error_message=exc.message,
                reason="auth_required",
            )
        except CliPolicyBlockedError as exc:
            return self._state_machine.transition(
                job.id,
                JobStatus.FAILED,
                error_message=exc.message,
                reason="policy_blocked",
            )
        except CliConfirmationRequiredError as exc:
            node_id = (
                exc.partial_items[0].get("nodeId")
                if exc.partial_items
                else submitting_job.dreamina_node_id
            )
            ceiling_hint = (
                f" (minimum credit ceiling: {exc.minimum_credit_ceiling})"
                if exc.minimum_credit_ceiling is not None
                else ""
            )
            return self._state_machine.transition(
                job.id,
                JobStatus.FAILED,
                dreamina_node_id=node_id,
                error_message=f"Credit approval required{ceiling_hint}: {exc.message}",
                reason="credit_confirmation_required",
            )
        except (
            CliTimeoutError,
            CliExecutionError,
            CliIncompleteOperationError,
            CliOutputParseError,
            DreaminaCliError,
            Exception,
        ) as exc:
            # Uncertain submission outcome: preserve task_id and require reconciliation.
            logger.warning(
                "Uncertain submission result for job %s (task_id=%s): %s",
                job.id,
                submit_id,
                exc,
            )
            return self._state_machine.transition(
                job.id,
                JobStatus.UNKNOWN,
                error_message=f"Uncertain submission outcome: {exc}",
                reason="uncertain_submission",
            )

        if not result.submit_id:
            return self._state_machine.transition(
                job.id,
                JobStatus.UNKNOWN,
                dreamina_node_id=result.node_id,
                error_message="CLI returned success without a valid submitId.",
                reason="missing_submit_id",
            )

        initial_resource = result.resource_ids[0] if result.resource_ids else None
        return self._state_machine.transition(
            job.id,
            JobStatus.PROCESSING,
            task_id=result.submit_id,
            dreamina_node_id=result.node_id,
            resource_id=initial_resource,
            error_message=None,
            reason="submission_accepted",
        )

    def poll_job(self, job_id: int) -> GenerationJob:
        """Poll Dreamina operation status once for a PROCESSING job."""
        job = self._job_repo.get_by_id(job_id)
        if job is None:
            raise ValueError(f"Job {job_id} not found.")
        if job.status != JobStatus.PROCESSING:
            return job

        project = self._project_repo.get_by_id(job.project_id)
        if project is None or not project.dreamina_project_id or not job.task_id:
            return self._state_machine.transition(
                job.id,
                JobStatus.UNKNOWN,
                error_message="Missing Dreamina projectId or task_id for polling.",
                reason="missing_poll_identity",
            )

        try:
            op = self._adapter.query_operation(
                project_id=project.dreamina_project_id,
                submit_id=job.task_id,
            )
        except CliAuthRequiredError as exc:
            self._publish_auth_required(exc.message)
            return job
        except (CliTimeoutError, CliExecutionError, CliOutputParseError) as exc:
            logger.warning("Transient poll failure for job %s (task_id=%s): %s", job.id, job.task_id, exc)
            return job

        if op.submission_state == "absent":
            return self._state_machine.transition(
                job.id,
                JobStatus.UNKNOWN,
                error_message="Remote submission record is absent; manual inspection required.",
                reason="submission_absent",
            )

        failed_resources = [
            r for r in op.resources if r.state.lower() in TERMINAL_RESOURCE_FAILURES
        ]
        if failed_resources:
            first = failed_resources[0]
            detail = first.message or op.submission_error_message or f"Resource {first.state}"
            if first.service_code is not None:
                detail = f"{detail} (serviceCode={first.service_code})"
            return self._state_machine.transition(
                job.id,
                JobStatus.FAILED,
                resource_id=first.resource_id or job.resource_id,
                error_message=detail,
                reason="remote_resource_failed",
            )

        op_state = op.state.lower()
        if op_state in TERMINAL_RESOURCE_FAILURES:
            msg = op.submission_error_message or f"Operation terminated with state={op.state}"
            return self._state_machine.transition(
                job.id,
                JobStatus.FAILED,
                error_message=msg,
                reason="remote_operation_failed",
            )

        if op_state in TERMINAL_RESOURCE_SUCCESSES:
            succeeded = [
                r
                for r in op.resources
                if r.state.lower() in TERMINAL_RESOURCE_SUCCESSES and r.resource_id
            ]
            if not succeeded:
                return self._state_machine.transition(
                    job.id,
                    JobStatus.UNKNOWN,
                    error_message="Operation succeeded without any usable resourceId.",
                    reason="empty_resources_on_success",
                )
            completed_job = self._state_machine.transition(
                job.id,
                JobStatus.COMPLETED,
                resource_id=succeeded[0].resource_id,
                completed_at=utc_now_iso(),
                error_message=None,
                reason="generation_succeeded",
            )
            if self._on_job_completed is not None:
                self._on_job_completed(completed_job)
            return completed_job

        return job

    def _publish_auth_required(self, message: str) -> None:
        if self._event_bus is not None:
            self._event_bus.publish("scheduler.auth_required", {"message": message})
