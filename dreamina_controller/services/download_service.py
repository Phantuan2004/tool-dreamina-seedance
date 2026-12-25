"""Download, integrity verification, FFprobe inspection, and scene file organization."""

from __future__ import annotations

from pathlib import Path

from dreamina_controller.adapters.dreamina import DreaminaAdapter, DreaminaCliError
from dreamina_controller.core.events import EventBus
from dreamina_controller.core.logger import get_logger
from dreamina_controller.models import GenerationJob, JobStatus
from dreamina_controller.repositories import AssetRepository, JobRepository, ProjectRepository
from dreamina_controller.scheduler.state_machine import JobStateMachine
from dreamina_controller.utils.file_manager import (
    build_temp_download_path,
    commit_verified_file,
    compute_sha256,
)
from dreamina_controller.utils.media_probe import (
    MediaVerificationError,
    probe_and_verify_image,
    probe_and_verify_video,
)


logger = get_logger("services.download_service")


class DownloadService:
    """Downloads completed Dreamina video resources, verifies them, and registers Assets."""

    def __init__(
        self,
        *,
        adapter: DreaminaAdapter,
        project_repo: ProjectRepository,
        job_repo: JobRepository,
        asset_repo: AssetRepository,
        state_machine: JobStateMachine,
        event_bus: EventBus | None = None,
        ffprobe_path: str | Path | None = None,
    ) -> None:
        self._adapter = adapter
        self._project_repo = project_repo
        self._job_repo = job_repo
        self._asset_repo = asset_repo
        self._state_machine = state_machine
        self._event_bus = event_bus
        self._ffprobe_path = ffprobe_path

    def download_and_verify_job(self, job_id: int) -> GenerationJob:
        """Download, checksum-verify, FFprobe-verify, and organize scene_XXX.mp4 for a COMPLETED job."""
        job = self._job_repo.get_by_id(job_id)
        if job is None:
            raise ValueError(f"Job {job_id} not found.")
        if job.status != JobStatus.COMPLETED:
            return job

        project = self._project_repo.get_by_id(job.project_id)
        if project is None or not project.dreamina_project_id or not job.resource_id:
            return self._state_machine.transition(
                job.id,
                JobStatus.FAILED,
                error_message="Missing project, Dreamina canvas ID, or resource_id for download.",
                reason="download_missing_identity",
            )

        self._state_machine.transition(
            job.id,
            JobStatus.DOWNLOADING,
            error_message=None,
            reason="starting_download",
        )

        is_image = project.media_type == "image"
        temp_ext = ".img" if is_image else ".mp4"
        temp_path = build_temp_download_path(
            project.output_dir,
            job.scene_number,
            job.id,
            ext=temp_ext,
        )
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)

        try:
            dl_result = self._adapter.download_resource(
                project_id=project.dreamina_project_id,
                resource_id=job.resource_id,
                output_path=temp_path,
            )

            if not temp_path.is_file():
                raise MediaVerificationError(f"CLI reported download success but file is missing: {temp_path}")

            actual_size = temp_path.stat().st_size
            if actual_size <= 0:
                raise MediaVerificationError("Downloaded file is 0 bytes.")
            if dl_result.size > 0 and actual_size != dl_result.size:
                raise MediaVerificationError(
                    f"Downloaded file size mismatch: CLI reported {dl_result.size} bytes, got {actual_size}."
                )

            local_sha256 = compute_sha256(temp_path)
            if dl_result.sha256 and local_sha256.lower() != dl_result.sha256.lower():
                raise MediaVerificationError(
                    f"SHA-256 checksum mismatch: expected {dl_result.sha256}, got {local_sha256}."
                )

            if is_image:
                probe, final_ext = probe_and_verify_image(temp_path, ffprobe_path=self._ffprobe_path)
            else:
                probe = probe_and_verify_video(temp_path, ffprobe_path=self._ffprobe_path)
                final_ext = ".mp4"

            existing_asset = self._asset_repo.get_by_job_id(job.id)
            final_path = commit_verified_file(
                temp_path,
                output_dir=project.output_dir,
                scene_number=job.scene_number,
                job_id=job.id,
                ext=final_ext,
                owned_asset_path=existing_asset.file_path if existing_asset else None,
            )

            asset = self._asset_repo.upsert(
                job.id,
                str(final_path),
                file_size=probe.file_size,
                duration=probe.duration,
                sha256=local_sha256,
                width=probe.width,
                height=probe.height,
                format_name=probe.format_name,
                verified=True,
            )

            verified_job = self._state_machine.transition(
                job.id,
                JobStatus.VERIFIED,
                error_message=None,
                reason="download_and_probe_verified",
            )
            if self._event_bus is not None:
                self._event_bus.publish(
                    "asset.verified",
                    {
                        "job_id": verified_job.id,
                        "project_id": verified_job.project_id,
                        "scene_number": verified_job.scene_number,
                        "file_path": asset.file_path,
                        "file_size": asset.file_size,
                        "duration": asset.duration,
                        "sha256": asset.sha256,
                    },
                )
            logger.info(
                "Verified scene %03d (job %s) -> %s (%d bytes)",
                verified_job.scene_number,
                verified_job.id,
                asset.file_path,
                asset.file_size,
            )
            return verified_job

        except (DreaminaCliError, MediaVerificationError, OSError) as exc:
            temp_path.unlink(missing_ok=True)
            err_msg = getattr(exc, "message", None) or str(exc)
            logger.warning(
                "Download/verification failed for job %s (resource_id=%s): %s",
                job.id,
                job.resource_id,
                err_msg,
            )
            # Preserve task_id and resource_id so retry only re-downloads without regenerating video.
            return self._state_machine.transition(
                job.id,
                JobStatus.FAILED,
                error_message=f"Download failed: {err_msg}",
                reason="download_or_verify_failed",
            )

    def retry_download_sync(self, job_id: int) -> GenerationJob:
        """Retry downloading a FAILED job that already has a resource_id."""
        job = self._job_repo.get_by_id(job_id)
        if job is None:
            raise ValueError(f"Job {job_id} not found.")
        if not job.resource_id:
            raise ValueError(f"Job {job_id} has no resource_id; cannot retry download only.")
        if job.status == JobStatus.FAILED:
            self._state_machine.transition(
                job.id,
                JobStatus.COMPLETED,
                error_message=None,
                retry_count=job.retry_count + 1,
                reason="retry_download_sync",
            )
        return self.download_and_verify_job(job.id)
