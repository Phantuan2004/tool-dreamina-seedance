"""Milestone 4 tests for DownloadService, FFprobe verification, file naming, and asset tracking."""

from __future__ import annotations

import json
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from dreamina_controller.adapters.dreamina import (
    CliExecutionError,
    DownloadResult,
    OperationResource,
    OperationStatus,
    SubmissionResult,
)
from dreamina_controller.core.database import Database
from dreamina_controller.core.events import EventBus
from dreamina_controller.models import JobStatus
from dreamina_controller.repositories import AssetRepository, JobRepository, ProjectRepository
from dreamina_controller.scheduler import JobScheduler, JobStateMachine, JobWorker
from dreamina_controller.services import DownloadService, GenerationService, RecoveryService
from dreamina_controller.utils import (
    MediaVerificationError,
    build_scene_filename,
    compute_sha256,
    probe_and_verify_video,
)


def _wait_until(predicate, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("Timed out waiting for condition.")


class TestMilestone4DownloadAndAssets(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.out_dir = Path(self.tmp_dir.name) / "outputs"
        self.db = Database(Path(self.tmp_dir.name) / "m4.db")
        self.db.migrate()
        self.event_bus = EventBus()
        self.project_repo = ProjectRepository(self.db)
        self.job_repo = JobRepository(self.db)
        self.asset_repo = AssetRepository(self.db)
        self.state_machine = JobStateMachine(self.job_repo, self.event_bus)
        self.adapter = MagicMock()

    def tearDown(self) -> None:
        self.db.close()
        self.tmp_dir.cleanup()

    def test_scene_filename_formatting(self) -> None:
        self.assertEqual(build_scene_filename(1), "scene_001.mp4")
        self.assertEqual(build_scene_filename(10), "scene_010.mp4")
        self.assertEqual(build_scene_filename(1234), "scene_1234.mp4")

    def test_out_of_order_completion_names_by_scene_number(self) -> None:
        proj = self.project_repo.create("OutOfOrder", self.out_dir, dreamina_project_id="canvas-ooo")
        j2 = self.job_repo.create(proj.id, 2, "Scene 2", "seedance_2.0_fast")
        j10 = self.job_repo.create(proj.id, 10, "Scene 10", "seedance_2.0_fast")

        # Mark both jobs submitted/processing
        self.state_machine.transition(j2.id, JobStatus.SUBMITTING, task_id="sub-2")
        self.state_machine.transition(j2.id, JobStatus.PROCESSING)
        self.state_machine.transition(j10.id, JobStatus.SUBMITTING, task_id="sub-10")
        self.state_machine.transition(j10.id, JobStatus.PROCESSING)

        # First poll: scene 10 finishes while scene 2 is still running
        # Second poll: scene 2 finishes
        poll_phase = {"sub-2": 0}

        def fake_query(*, project_id, submit_id):
            if submit_id == "sub-10":
                return OperationStatus(
                    operation_ref="sub-10",
                    state="succeeded",
                    resources=(OperationResource(resource_id="res-10", state="succeeded"),),
                )
            poll_phase["sub-2"] += 1
            if poll_phase["sub-2"] >= 2:
                return OperationStatus(
                    operation_ref="sub-2",
                    state="succeeded",
                    resources=(OperationResource(resource_id="res-2", state="succeeded"),),
                )
            return OperationStatus(
                operation_ref="sub-2",
                state="running",
                resources=(OperationResource(resource_id="res-2", state="running"),),
            )

        self.adapter.query_operation.side_effect = fake_query

        def fake_download(*, project_id, resource_id, output_path):
            payload = f"FAKE_MP4_{resource_id}".encode("utf-8")
            Path(output_path).write_bytes(payload)
            return DownloadResult(
                resource_id=resource_id,
                path=str(output_path),
                size=len(payload),
                sha256=compute_sha256(output_path),
            )

        self.adapter.download_resource.side_effect = fake_download

        fake_probe_stdout = json.dumps(
            {
                "streams": [{"codec_type": "video", "codec_name": "h264", "width": 864, "height": 496}],
                "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "4.1"},
            }
        )

        with patch("dreamina_controller.utils.media_probe.find_ffprobe_executable", return_value=Path("ffprobe")), \
             patch("dreamina_controller.utils.media_probe.subprocess.run") as mock_ffprobe:
            mock_ffprobe.return_value = subprocess.CompletedProcess(
                args=["ffprobe"], returncode=0, stdout=fake_probe_stdout, stderr=""
            )

            dl_service = DownloadService(
                adapter=self.adapter,
                project_repo=self.project_repo,
                job_repo=self.job_repo,
                asset_repo=self.asset_repo,
                state_machine=self.state_machine,
                event_bus=self.event_bus,
            )
            worker = JobWorker(
                adapter=self.adapter,
                project_repo=self.project_repo,
                job_repo=self.job_repo,
                state_machine=self.state_machine,
            )
            scheduler = JobScheduler(
                job_repo=self.job_repo,
                worker=worker,
                download_worker=dl_service.download_and_verify_job,
                concurrency=2,
                polling_interval_seconds=1.0,
            )

            # Pass 1: poll -> scene 10 completes; Pass 2: download scene 10 + poll scene 2
            scheduler.run_once(proj.id)
            _wait_until(lambda: scheduler.active_job_count() == 0)
            scheduler._last_polled_at[j2.id] = 0.0
            scheduler.run_once(proj.id)
            _wait_until(lambda: scheduler.active_job_count() == 0)
            # Pass 3: download scene 2
            scheduler.run_once(proj.id)
            _wait_until(lambda: scheduler.active_job_count() == 0)
            scheduler.stop(wait=True)

        asset10 = self.asset_repo.get_by_job_id(j10.id)
        asset2 = self.asset_repo.get_by_job_id(j2.id)
        assert asset10 is not None and asset2 is not None
        self.assertEqual(Path(asset10.file_path).name, "scene_010.mp4")
        self.assertEqual(Path(asset2.file_path).name, "scene_002.mp4")
        self.assertTrue(Path(asset10.file_path).is_file())
        self.assertTrue(Path(asset2.file_path).is_file())
        self.assertTrue(asset10.verified and asset2.verified)
        self.assertEqual(self.job_repo.get_by_id(j10.id).status, JobStatus.VERIFIED)  # type: ignore[union-attr]
        self.assertEqual(self.job_repo.get_by_id(j2.id).status, JobStatus.VERIFIED)  # type: ignore[union-attr]

    def test_download_failure_and_retry_without_regeneration(self) -> None:
        proj = self.project_repo.create("RetryDL", self.out_dir, dreamina_project_id="canvas-dl")
        job = self.job_repo.create(proj.id, 1, "Prompt", "seedance_2.0_fast")
        self.state_machine.transition(job.id, JobStatus.SUBMITTING, task_id="sub-1")
        self.state_machine.transition(job.id, JobStatus.PROCESSING)
        self.state_machine.transition(job.id, JobStatus.COMPLETED, resource_id="res-1")

        self.adapter.download_resource.side_effect = CliExecutionError("Network reset during download")

        dl_service = DownloadService(
            adapter=self.adapter,
            project_repo=self.project_repo,
            job_repo=self.job_repo,
            asset_repo=self.asset_repo,
            state_machine=self.state_machine,
        )
        failed = dl_service.download_and_verify_job(job.id)
        self.assertEqual(failed.status, JobStatus.FAILED)
        self.assertEqual(failed.task_id, "sub-1")
        self.assertEqual(failed.resource_id, "res-1")

        # Now mock download succeeds + ffprobe succeeds
        def ok_dl(*, project_id, resource_id, output_path):
            data = b"\x00\x00\x00\x18ftypmp42validbytes"
            Path(output_path).write_bytes(data)
            return DownloadResult(
                resource_id=resource_id,
                path=str(output_path),
                size=len(data),
                sha256=compute_sha256(output_path),
            )

        self.adapter.download_resource.side_effect = ok_dl
        with patch("dreamina_controller.utils.media_probe.find_ffprobe_executable", return_value=None):
            verified = dl_service.retry_download_sync(job.id)

        self.assertEqual(verified.status, JobStatus.VERIFIED)
        self.assertEqual(verified.retry_count, 1)
        self.adapter.submit_video_job.assert_not_called()

    def test_corrupt_or_mismatched_file_fails_verification_and_cleans_temp(self) -> None:
        proj = self.project_repo.create("CorruptTest", self.out_dir, dreamina_project_id="canvas-c")
        job = self.job_repo.create(proj.id, 1, "Prompt", "seedance_2.0_fast")
        self.state_machine.transition(job.id, JobStatus.SUBMITTING, task_id="sub-c")
        self.state_machine.transition(job.id, JobStatus.PROCESSING)
        self.state_machine.transition(job.id, JobStatus.COMPLETED, resource_id="res-c")

        def corrupt_dl(*, project_id, resource_id, output_path):
            Path(output_path).write_bytes(b"corrupted-not-mp4")
            return DownloadResult(
                resource_id=resource_id,
                path=str(output_path),
                size=17,
                sha256=compute_sha256(output_path),
            )

        self.adapter.download_resource.side_effect = corrupt_dl

        with patch("dreamina_controller.utils.media_probe.find_ffprobe_executable", return_value=Path("ffprobe")), \
             patch("dreamina_controller.utils.media_probe.subprocess.run") as mock_ffprobe:
            mock_ffprobe.return_value = subprocess.CompletedProcess(
                args=["ffprobe"], returncode=1, stdout="", stderr="moov atom not found"
            )
            dl_service = DownloadService(
                adapter=self.adapter,
                project_repo=self.project_repo,
                job_repo=self.job_repo,
                asset_repo=self.asset_repo,
                state_machine=self.state_machine,
            )
            res = dl_service.download_and_verify_job(job.id)

        self.assertEqual(res.status, JobStatus.FAILED)
        self.assertIn("moov atom not found", res.error_message or "")
        self.assertFalse((self.out_dir / "scene_001.mp4").exists())
        self.assertEqual(list(self.out_dir.glob(".tmp_*")), [])

    def test_does_not_overwrite_unowned_existing_file(self) -> None:
        self.out_dir.mkdir(parents=True, exist_ok=True)
        foreign_file = self.out_dir / "scene_001.mp4"
        foreign_file.write_bytes(b"USER_ORIGINAL_VIDEO_KEEP_ME")

        proj = self.project_repo.create("NoOverwrite", self.out_dir, dreamina_project_id="canvas-no")
        job = self.job_repo.create(proj.id, 1, "Prompt", "seedance_2.0_fast")
        self.state_machine.transition(job.id, JobStatus.SUBMITTING, task_id="sub-no")
        self.state_machine.transition(job.id, JobStatus.PROCESSING)
        self.state_machine.transition(job.id, JobStatus.COMPLETED, resource_id="res-no")

        def ok_dl(*, project_id, resource_id, output_path):
            data = b"\x00\x00\x00\x18ftypmp42newvideo"
            Path(output_path).write_bytes(data)
            return DownloadResult(
                resource_id=resource_id,
                path=str(output_path),
                size=len(data),
                sha256=compute_sha256(output_path),
            )

        self.adapter.download_resource.side_effect = ok_dl
        with patch("dreamina_controller.utils.media_probe.find_ffprobe_executable", return_value=None):
            dl_service = DownloadService(
                adapter=self.adapter,
                project_repo=self.project_repo,
                job_repo=self.job_repo,
                asset_repo=self.asset_repo,
                state_machine=self.state_machine,
            )
            res = dl_service.download_and_verify_job(job.id)

        self.assertEqual(res.status, JobStatus.VERIFIED)
        # Foreign file remains untouched!
        self.assertEqual(foreign_file.read_bytes(), b"USER_ORIGINAL_VIDEO_KEEP_ME")
        asset = self.asset_repo.get_by_job_id(job.id)
        assert asset is not None
        self.assertEqual(Path(asset.file_path).name, f"scene_001_job{job.id}.mp4")
        self.assertTrue(Path(asset.file_path).is_file())

    def test_real_ffprobe_on_poc_video_if_present(self) -> None:
        poc_mp4 = Path("prototype/output/scene_001.mp4")
        if poc_mp4.is_file():
            probe = probe_and_verify_video(poc_mp4, require_ffprobe=True)
            self.assertTrue(probe.ffprobe_used)
            self.assertEqual(probe.video_codec, "h264")
            self.assertGreater(probe.duration or 0.0, 3.0)

    def test_image_download_and_png_extension_verification(self) -> None:
        proj = self.project_repo.create(
            "ImageDL",
            self.out_dir,
            dreamina_project_id="canvas-img",
            media_type="image",
        )
        job = self.job_repo.create(proj.id, 3, "Golden monkey", "seedream_5.5")
        self.state_machine.transition(job.id, JobStatus.SUBMITTING, task_id="sub-img")
        self.state_machine.transition(job.id, JobStatus.PROCESSING)
        self.state_machine.transition(job.id, JobStatus.COMPLETED, resource_id="res-img")

        png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRfake-png-content"

        def ok_img_dl(*, project_id, resource_id, output_path):
            Path(output_path).write_bytes(png_bytes)
            return DownloadResult(
                resource_id=resource_id,
                path=str(output_path),
                size=len(png_bytes),
                sha256=compute_sha256(output_path),
            )

        self.adapter.download_resource.side_effect = ok_img_dl
        with patch("dreamina_controller.utils.media_probe.find_ffprobe_executable", return_value=None):
            dl_service = DownloadService(
                adapter=self.adapter,
                project_repo=self.project_repo,
                job_repo=self.job_repo,
                asset_repo=self.asset_repo,
                state_machine=self.state_machine,
            )
            res = dl_service.download_and_verify_job(job.id)

        self.assertEqual(res.status, JobStatus.VERIFIED)
        asset = self.asset_repo.get_by_job_id(job.id)
        assert asset is not None
        self.assertEqual(Path(asset.file_path).name, "scene_003.png")
        self.assertEqual(asset.format_name, "png")
        self.assertTrue(Path(asset.file_path).is_file())


if __name__ == "__main__":
    unittest.main()
