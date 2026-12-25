"""Milestone 3 unit and mock-integration tests for Scheduler, State Machine, Import, and Recovery."""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from dreamina_controller.adapters.dreamina import (
    CanvasInfo,
    CliExecutionError,
    CliInvalidInputError,
    CliTimeoutError,
    OperationResource,
    OperationStatus,
    SubmissionResult,
)
from dreamina_controller.core.database import Database
from dreamina_controller.core.events import EventBus
from dreamina_controller.models import GenerationSettings, JobStatus
from dreamina_controller.repositories import (
    AssetRepository,
    JobRepository,
    ProjectRepository,
)
from dreamina_controller.scheduler import (
    InvalidStateTransitionError,
    JobScheduler,
    JobStateMachine,
    JobWorker,
)
from dreamina_controller.services import (
    GenerationService,
    ProjectService,
    PromptImportItem,
    RecoveryService,
)


def _wait_until(predicate, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("Timed out waiting for condition.")


class TestMilestone3SchedulerAndRecovery(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp_dir.name) / "m3.db")
        self.db.migrate()
        self.event_bus = EventBus()
        self.project_repo = ProjectRepository(self.db)
        self.job_repo = JobRepository(self.db)
        self.asset_repo = AssetRepository(self.db)
        self.state_machine = JobStateMachine(self.job_repo, self.event_bus)
        self.project_service = ProjectService(self.project_repo, self.job_repo)

        self.adapter = MagicMock()
        self.adapter.create_canvas.return_value = CanvasInfo(
            project_id="canvas-uuid-1",
            name="Test Project",
            web_url="https://dreamina.capcut.com/ai-tool/ai-canvas/canvas-uuid-1",
        )

    def tearDown(self) -> None:
        self.db.close()
        self.tmp_dir.cleanup()

    def test_state_machine_rejects_illegal_transitions(self) -> None:
        proj = self.project_service.create_project("SM Test", self.tmp_dir.name)
        job = self.job_repo.create(proj.id, 1, "Prompt 1", "seedance_2.0_fast")

        with self.assertRaises(InvalidStateTransitionError):
            self.state_machine.transition(job.id, JobStatus.VERIFIED)

        self.state_machine.transition(job.id, JobStatus.SUBMITTING, task_id="sub-1")
        self.state_machine.transition(job.id, JobStatus.PROCESSING)
        self.state_machine.transition(job.id, JobStatus.COMPLETED, resource_id="res-1")
        self.state_machine.transition(job.id, JobStatus.DOWNLOADING)
        self.state_machine.transition(job.id, JobStatus.VERIFIED)

        with self.assertRaises(InvalidStateTransitionError):
            self.state_machine.transition(job.id, JobStatus.PENDING)

    def test_prompt_imports_txt_csv_json_and_edit(self) -> None:
        tmp = Path(self.tmp_dir.name)
        txt_file = tmp / "prompts.txt"
        txt_file.write_text(
            "Scene 1: A cute monkey walking in the forest.\nScene 2: A monkey climbing a tree.\n",
            encoding="utf-8",
        )
        csv_file = tmp / "prompts.csv"
        csv_file.write_text(
            "scene_number,prompt,model,resolution,duration\n3,Monkey eating banana,seedance_2.5,1080p,8\n",
            encoding="utf-8",
        )
        json_file = tmp / "prompts.json"
        json_file.write_text(
            json.dumps([{"scene_number": 4, "prompt": "Monkey sleeping", "ratio": "9:16"}]),
            encoding="utf-8",
        )

        proj = self.project_service.create_project("Import Test", tmp / "out")
        txt_items = self.project_service.parse_prompts_file(txt_file)
        csv_items = self.project_service.parse_prompts_file(csv_file)
        json_items = self.project_service.parse_prompts_file(json_file)

        jobs = self.project_service.add_scenes(proj.id, txt_items + csv_items + json_items)
        self.assertEqual([j.scene_number for j in jobs], [1, 2, 3, 4])
        self.assertEqual(jobs[0].prompt, "A cute monkey walking in the forest.")
        self.assertEqual(jobs[2].model, "seedance_2.5")
        self.assertEqual(jobs[2].settings.resolution, "1080p")
        self.assertEqual(jobs[3].settings.ratio, "9:16")

        edited = self.project_service.update_scene(jobs[0].id, prompt="Edited monkey prompt")
        self.assertEqual(edited.prompt, "Edited monkey prompt")

    def test_txt_import_multiline_scene_blocks_and_plain_lines(self) -> None:
        tmp = Path(self.tmp_dir.name)

        # 1. Multi-line Scene blocks separated by blank line (requested layout)
        block_file = tmp / "blocks.txt"
        block_file.write_text(
            "Scene 1: Rừng tre buổi sáng\n"
            "Mục a: Chú khỉ đi bộ chậm\n"
            "Mục b: Ánh nắng xuyên qua tán lá\n"
            "\n"
            "Scene 2:\n"
            "Mục a: Khỉ trèo lên cây cao\n"
            "Mục b: Góc máy từ dưới lên\n",
            encoding="utf-8",
        )
        block_items = self.project_service.parse_prompts_file(block_file)
        self.assertEqual(len(block_items), 2)
        self.assertEqual(block_items[0].scene_number, 1)
        self.assertEqual(
            block_items[0].prompt,
            "Rừng tre buổi sáng\nMục a: Chú khỉ đi bộ chậm\nMục b: Ánh nắng xuyên qua tán lá",
        )
        self.assertEqual(block_items[1].scene_number, 2)
        self.assertEqual(
            block_items[1].prompt,
            "Mục a: Khỉ trèo lên cây cao\nMục b: Góc máy từ dưới lên",
        )

        # 2. Blank-line-separated blocks without Scene N: prefix
        unnumbered_blocks = tmp / "unnumbered_blocks.txt"
        unnumbered_blocks.write_text(
            "Dòng 1A\nDòng 1B\n\nDòng 2A\nDòng 2B\n",
            encoding="utf-8",
        )
        unnumbered_items = self.project_service.parse_prompts_file(unnumbered_blocks)
        self.assertEqual(len(unnumbered_items), 2)
        self.assertEqual(unnumbered_items[0].prompt, "Dòng 1A\nDòng 1B")
        self.assertEqual(unnumbered_items[1].prompt, "Dòng 2A\nDòng 2B")

        # 3. Plain single-line prompts without Scene N: or blank lines
        plain_file = tmp / "plain.txt"
        plain_file.write_text("Prompt A\nPrompt B\nPrompt C\n", encoding="utf-8")
        plain_items = self.project_service.parse_prompts_file(plain_file)
        self.assertEqual([i.prompt for i in plain_items], ["Prompt A", "Prompt B", "Prompt C"])

    def test_batch_concurrency_one_and_pause_resume(self) -> None:
        proj = self.project_service.create_project("Batch", self.tmp_dir.name)
        jobs = self.project_service.add_scenes(
            proj.id,
            [PromptImportItem("P1"), PromptImportItem("P2"), PromptImportItem("P3")],
        )

        submitted_order: list[str] = []

        def fake_submit(**kwargs):
            submitted_order.append(kwargs["prompt"])
            return SubmissionResult(
                project_id=kwargs["project_id"],
                node_id=f"node_{len(submitted_order)}",
                submit_id=kwargs["submit_id"],
                state="accepted",
            )

        self.adapter.submit_video_job.side_effect = fake_submit
        # First job completes on 2nd poll
        poll_counts: dict[str, int] = {}

        def fake_query(*, project_id, submit_id):
            poll_counts[submit_id] = poll_counts.get(submit_id, 0) + 1
            if poll_counts[submit_id] >= 2:
                return OperationStatus(
                    operation_ref=submit_id,
                    state="succeeded",
                    resources=(OperationResource(resource_id=f"res_{submit_id[:8]}", state="succeeded"),),
                )
            return OperationStatus(
                operation_ref=submit_id,
                state="running",
                resources=(OperationResource(resource_id=f"res_{submit_id[:8]}", state="running"),),
            )

        self.adapter.query_operation.side_effect = fake_query

        completed_ids: list[int] = []
        worker = JobWorker(
            adapter=self.adapter,
            project_repo=self.project_repo,
            job_repo=self.job_repo,
            state_machine=self.state_machine,
            event_bus=self.event_bus,
            on_job_completed=lambda j: completed_ids.append(j.id),
        )
        scheduler = JobScheduler(
            job_repo=self.job_repo,
            worker=worker,
            event_bus=self.event_bus,
            concurrency=1,
            polling_interval_seconds=1.0,
            tick_interval_seconds=0.05,
        )

        # Deterministic step-by-step run_once checks concurrency=1!
        scheduler.run_once(proj.id)
        _wait_until(lambda: scheduler.active_job_count() == 0)
        scenes = self.job_repo.list_by_project(proj.id)
        # Only job 1 should have moved to PROCESSING; job 2 and 3 remain PENDING due to concurrency=1
        self.assertEqual([s.status for s in scenes], [JobStatus.PROCESSING, JobStatus.PENDING, JobStatus.PENDING])

        # Pause queue: polling continues for PROCESSING job 1, but job 2 is NOT dispatched when job 1 finishes!
        scheduler.pause()
        scheduler._last_polled_at[jobs[0].id] = 0.0
        scheduler.run_once(proj.id)
        _wait_until(lambda: scheduler.active_job_count() == 0)
        scheduler._last_polled_at[jobs[0].id] = 0.0
        scheduler.run_once(proj.id)
        _wait_until(lambda: scheduler.active_job_count() == 0)

        scenes = self.job_repo.list_by_project(proj.id)
        self.assertEqual([s.status for s in scenes], [JobStatus.COMPLETED, JobStatus.PENDING, JobStatus.PENDING])
        self.assertEqual(completed_ids, [jobs[0].id])

        # Resume dispatches job 2
        scheduler.resume()
        scheduler.run_once(proj.id)
        _wait_until(lambda: scheduler.active_job_count() == 0)
        scenes = self.job_repo.list_by_project(proj.id)
        self.assertEqual([s.status for s in scenes], [JobStatus.COMPLETED, JobStatus.PROCESSING, JobStatus.PENDING])
        scheduler.stop(wait=True)

    def test_uncertain_submit_transitions_to_unknown_and_recovery_reconciles(self) -> None:
        proj = self.project_repo.create(
            "Recovery Project",
            self.tmp_dir.name,
            dreamina_project_id="canvas-uuid-rec",
        )
        j_sub_timeout = self.job_repo.create(proj.id, 1, "Timeout submit", "seedance_2.0_fast")
        j_crashed_sub = self.job_repo.create(proj.id, 2, "Crashed submitting", "seedance_2.0_fast")
        j_crashed_dl = self.job_repo.create(proj.id, 3, "Crashed downloading", "seedance_2.0_fast")
        j_absent = self.job_repo.create(proj.id, 4, "Absent record", "seedance_2.0_fast")

        # Job 1 hits timeout during submit -> UNKNOWN with task_id preserved
        self.adapter.submit_video_job.side_effect = CliTimeoutError("CLI timed out")
        worker = JobWorker(
            adapter=self.adapter,
            project_repo=self.project_repo,
            job_repo=self.job_repo,
            state_machine=self.state_machine,
        )
        res1 = worker.submit_job(j_sub_timeout.id)
        self.assertEqual(res1.status, JobStatus.UNKNOWN)
        self.assertIsNotNone(res1.task_id)

        # Simulate abrupt shutdown states in DB for jobs 2, 3, 4
        self.job_repo.update_state(j_crashed_sub.id, JobStatus.SUBMITTING, task_id="sub-crashed-2")
        self.job_repo.update_state(j_crashed_dl.id, JobStatus.DOWNLOADING, task_id="sub-dl-3", resource_id="res-dl-3")
        self.job_repo.update_state(j_absent.id, JobStatus.SUBMITTING, task_id="sub-absent-4")

        def fake_reconcile(*, project_id, submit_id):
            if submit_id == res1.task_id:
                return OperationStatus(
                    operation_ref=submit_id,
                    state="succeeded",
                    resources=(OperationResource(resource_id="res-rec-1", state="succeeded"),),
                )
            if submit_id == "sub-crashed-2":
                return OperationStatus(
                    operation_ref=submit_id,
                    state="running",
                    resources=(OperationResource(resource_id="res-rec-2", state="running"),),
                )
            if submit_id == "sub-absent-4":
                return OperationStatus(
                    operation_ref=submit_id,
                    state="unknown",
                    submission_state="absent",
                )
            raise AssertionError(f"Unexpected submit_id: {submit_id}")

        self.adapter.query_operation.side_effect = fake_reconcile

        recovery = RecoveryService(
            adapter=self.adapter,
            project_repo=self.project_repo,
            job_repo=self.job_repo,
            asset_repo=self.asset_repo,
            state_machine=self.state_machine,
        )
        report = recovery.recover_on_startup(reconcile_remote=True)

        self.assertEqual(report.interrupted_submitting, 2)
        self.assertEqual(report.reconciled_completed, 1)
        self.assertEqual(report.reconciled_processing, 1)
        self.assertEqual(report.resumed_downloading, 1)
        self.assertEqual(report.unresolved_unknown, 1)

        self.assertEqual(self.job_repo.get_by_id(j_sub_timeout.id).status, JobStatus.COMPLETED)  # type: ignore[union-attr]
        self.assertEqual(self.job_repo.get_by_id(j_crashed_sub.id).status, JobStatus.PROCESSING)  # type: ignore[union-attr]
        # Downloading never auto-marked VERIFIED; returned to COMPLETED for M4 download/verify
        self.assertEqual(self.job_repo.get_by_id(j_crashed_dl.id).status, JobStatus.COMPLETED)  # type: ignore[union-attr]
        # Absent submission stays UNKNOWN (no auto-resubmit!)
        self.assertEqual(self.job_repo.get_by_id(j_absent.id).status, JobStatus.UNKNOWN)  # type: ignore[union-attr]

    def test_retry_does_not_duplicate_job_or_regenerate_completed_resource(self) -> None:
        proj = self.project_repo.create("Retry Project", self.tmp_dir.name, dreamina_project_id="canvas-1")
        j_dl_fail = self.job_repo.create(proj.id, 1, "Download failed", "seedance_2.0_fast")
        j_gen_fail = self.job_repo.create(proj.id, 2, "Bad input", "seedance_2.0_fast")

        # Job 1 completed generation then failed download
        self.job_repo.update_state(j_dl_fail.id, JobStatus.FAILED, task_id="sub-1", resource_id="res-existing-1")
        # Job 2 failed invalid input
        self.adapter.submit_video_job.side_effect = CliInvalidInputError("Bad param")
        worker = JobWorker(
            adapter=self.adapter,
            project_repo=self.project_repo,
            job_repo=self.job_repo,
            state_machine=self.state_machine,
        )
        worker.submit_job(j_gen_fail.id)

        scheduler = JobScheduler(job_repo=self.job_repo, worker=worker)
        recovery = RecoveryService(
            adapter=self.adapter,
            project_repo=self.project_repo,
            job_repo=self.job_repo,
            asset_repo=self.asset_repo,
            state_machine=self.state_machine,
        )
        gen_svc = GenerationService(
            job_repo=self.job_repo,
            state_machine=self.state_machine,
            scheduler=scheduler,
            recovery_service=recovery,
        )

        # Retry job 1 -> returns to COMPLETED (download-only), NOT PENDING!
        retried1 = gen_svc.retry_job(j_dl_fail.id)
        self.assertEqual(retried1.status, JobStatus.COMPLETED)
        self.assertEqual(retried1.resource_id, "res-existing-1")
        self.assertEqual(retried1.retry_count, 1)

        # Retry job 2 -> returns same row to PENDING with incremented retry_count (no duplicate row)
        retried2 = gen_svc.retry_job(j_gen_fail.id)
        self.assertEqual(retried2.status, JobStatus.PENDING)
        self.assertEqual(retried2.retry_count, 1)
        self.assertEqual(len(self.job_repo.list_by_project(proj.id)), 2)


if __name__ == "__main__":
    unittest.main()
