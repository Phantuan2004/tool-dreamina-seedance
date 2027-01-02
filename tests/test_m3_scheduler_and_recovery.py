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
    UploadedResource,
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
    count_prompt_shots,
    extract_image_prompt,
    infer_video_duration_from_prompt,
)
from dreamina_controller.utils import (
    extract_scene_number_from_filename,
    index_images_by_scene_number,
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

        # 4. Markdown (.md) with document title, headings, bullets, bold markers, and dividers
        md_file = tmp / "prompts.md"
        md_file.write_text(
            "# Film Script Title\n\n"
            "## Scene 1 · Style & Setting: 3D forest.\n"
            "- **Characters & Props:** Hero monkey.\n"
            "- **Opening frame:** Wide shot.\n\n"
            "---\n\n"
            "### **Scene 2:** Style & Setting: 3D beach.\n"
            "Opening frame: Close-up.\n",
            encoding="utf-8",
        )
        md_items = self.project_service.parse_prompts_file(md_file)
        self.assertEqual(len(md_items), 2)
        self.assertEqual([it.scene_number for it in md_items], [1, 2])
        self.assertIn("Characters & Props: Hero monkey.", md_items[0].prompt)
        self.assertIn("Opening frame: Close-up.", md_items[1].prompt)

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

    def test_layered_shared_and_ordered_scene_references_with_upload_cache(self) -> None:
        root = Path(self.tmp_dir.name)
        char_img = root / "character_hero.png"
        bg_img = root / "bg_forest.png"
        char_img.write_bytes(b"char-bytes")
        bg_img.write_bytes(b"bg-bytes")

        img_dir = root / "img_outputs"
        img_dir.mkdir(parents=True, exist_ok=True)
        sc1_img = img_dir / "scene_001.png"
        sc1_alt = img_dir / "scene_001_job99.png"
        sc3_img = img_dir / "scene_003.png"
        sc1_img.write_bytes(b"sc1")
        sc1_alt.write_bytes(b"sc1-alt")
        sc3_img.write_bytes(b"sc3")

        # Filename scene extraction prefers canonical scene_001 over scene_001_job99
        self.assertEqual(extract_scene_number_from_filename("scene_001.png"), (1, 0))
        self.assertEqual(extract_scene_number_from_filename("002_forest.webp"), (2, 2))
        indexed = index_images_by_scene_number(img_dir)
        self.assertEqual(indexed[1], sc1_img)
        self.assertEqual(indexed[3], sc3_img)

        # Create an Image Studio project with verified asset for Scene 1 & Scene 2
        img_proj = self.project_service.create_project("Image Steps", img_dir, media_type="image")
        img_jobs = self.job_repo.create_batch(
            img_proj.id,
            [
                (1, "Img 1", "seedream_5.5", GenerationSettings(mode="t2i")),
                (2, "Img 2", "seedream_5.5", GenerationSettings(mode="t2i")),
            ],
        )
        sc2_img = img_dir / "scene_002.png"
        sc2_img.write_bytes(b"sc2")
        self.asset_repo.upsert(img_jobs[0].id, str(sc1_img), file_size=3, verified=True)
        self.asset_repo.upsert(img_jobs[1].id, str(sc2_img), file_size=3, verified=True)

        # Create Video Studio project with Scenes 1, 2, 3
        vid_proj = self.project_service.create_project("Video Component Film", root / "vid_out", media_type="video")
        vid_proj = self.project_repo.bind_dreamina_canvas(vid_proj.id, "canvas-comp-1")
        assert vid_proj is not None
        self.project_service.add_scenes(
            vid_proj.id,
            [
                PromptImportItem("Scene 1 action", scene_number=1),
                PromptImportItem("Scene 2 action", scene_number=2),
                PromptImportItem("Scene 3 action", scene_number=3),
            ],
            default_model="seedance_2.0_fast",
            default_settings=GenerationSettings(mode="m2v", ratio="16:9", resolution="720p", duration=5),
        )

        # Assign matched scene images from Image Studio Project + shared character & background
        result = self.project_service.assign_ordered_scene_references(
            vid_proj.id,
            source_image_project_id=img_proj.id,
            asset_repo=self.asset_repo,
            match_mode="scene_number",
            shared_references=[str(char_img), str(bg_img)],
            scene_ref_first=False,
            max_refs_per_scene=9,
        )
        # All 3 scenes matched (1 & 2 from verified assets, 3 from image project output_dir fallback)
        self.assertEqual(result.updated_count, 3)
        self.assertEqual(result.unmatched_scenes, ())
        self.assertEqual(result.warnings, ())

        # Apply updated settings & reorder scene_ref_first=True across PENDING without losing per-scene images
        changed = self.project_service.apply_settings_to_pending(
            vid_proj.id,
            model="seedance_2.0",
            template_settings=GenerationSettings(
                mode="m2v",
                ratio="16:9",
                resolution="1080p",
                duration=8,
                shared_reference_images=[str(char_img), str(bg_img)],
                scene_ref_first=True,
            ),
        )
        self.assertEqual(changed, 3)

        scenes = self.project_service.list_scenes(vid_proj.id)
        self.assertEqual(
            scenes[0].settings.effective_reference_images(),
            [str(sc1_img), str(char_img), str(bg_img)],
        )
        self.assertEqual(
            scenes[1].settings.effective_reference_images(),
            [str(sc2_img), str(char_img), str(bg_img)],
        )
        self.assertEqual(
            scenes[2].settings.effective_reference_images(),
            [str(sc3_img), str(char_img), str(bg_img)],
        )
        self.assertEqual(scenes[1].settings.resolution, "1080p")

        # Verify JobWorker caches shared uploads per canvas (2 shared + 3 per-scene = 5 uploads, not 9!)
        upload_calls: list[str] = []

        def fake_upload(canvas_id: str, file_path: str) -> UploadedResource:
            upload_calls.append(Path(file_path).name)
            return UploadedResource(
                resource_id=f"res_{Path(file_path).stem}",
                source_project_id=canvas_id,
                media_type="image",
            )

        self.adapter.upload_image.side_effect = fake_upload
        self.adapter.submit_video_job.side_effect = lambda **kw: SubmissionResult(
            project_id=kw["project_id"],
            node_id=f"node_{kw['title']}",
            submit_id=kw["submit_id"],
            state="accepted",
        )

        worker = JobWorker(
            adapter=self.adapter,
            project_repo=self.project_repo,
            job_repo=self.job_repo,
            state_machine=self.state_machine,
        )
        for j in scenes:
            worker.submit_job(j.id)

        self.assertEqual(len(upload_calls), 5)
        self.assertEqual(upload_calls.count("character_hero.png"), 1)
        self.assertEqual(upload_calls.count("bg_forest.png"), 1)
        self.assertEqual(self.adapter.submit_video_job.call_count, 3)

        submitted_refs_per_scene = [
            call.kwargs["reference_resource_ids"]
            for call in self.adapter.submit_video_job.call_args_list
        ]
        self.assertEqual(
            submitted_refs_per_scene,
            [
                ["res_scene_001", "res_character_hero", "res_bg_forest"],
                ["res_scene_002", "res_character_hero", "res_bg_forest"],
                ["res_scene_003", "res_character_hero", "res_bg_forest"],
            ],
        )

    def test_scene_dot_header_parsing_and_image_prompt_auto_filter(self) -> None:
        tmp = Path(self.tmp_dir.name)
        script_file = tmp / "structured_scenes.txt"
        script_file.write_text(
            "Scene 1 · Style & Setting: 3D Pixar style, warm palette, soft golden lighting, 16:9. Cozy kitchen.\n"
            "Characters & Props: Lan, 8yo, braided hair, yellow dress. Ceramic mug: blue, 10cm.\n"
            "Opening frame: Medium shot, eye-level. Lan stands holding the mug. Starting expression: Gentle smile, bright eyes.\n"
            "Negative prompt: No text, no subtitles, no split-screen.\n"
            "\n"
            "Shot 1 (0–4s): Static camera, medium shot. Lan lifts the mug. Expressions: Happy smile.\n"
            "Shot 2 (4–8s): Hard cut. Slow push-in, close-up. Lan waves. Expressions: Cheerful eyes.\n"
            "Audio: Voices: Young girl voice. Dialogue: Hello! Sound: Soft clink.\n"
            "Rules & Negative prompt: Keep face consistent. No subtitles, no text on screen, no split-screen, no background music.\n"
            "\n"
            "Scene 2 · Style & Setting: 3D Pixar style, cool blue twilight, 16:9. Garden bench.\n"
            "Characters & Props: Minh, 10yo, short hair, green hoodie. Toy lantern: brass, 15cm.\n"
            "Opening frame: Wide shot, low angle. Minh holds the brass lantern. Starting expression: Curious raised eyebrows.\n"
            "Shot 1 (0–5s): Slow pan right, medium wide shot. Minh lights the lantern. Expressions: Wonder.\n"
            "Audio: Sound: Evening crickets.\n"
            "Rules & Negative prompt: Keep outfit consistent. No subtitles.\n",
            encoding="utf-8",
        )

        items = self.project_service.parse_prompts_file(script_file)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0].scene_number, 1)
        self.assertEqual(items[1].scene_number, 2)
        self.assertTrue(items[0].prompt.startswith("Style & Setting: 3D Pixar style"))
        self.assertIn("Shot 1 (0–4s):", items[0].prompt)
        self.assertIn("Rules & Negative prompt:", items[0].prompt)

        # Video project keeps the full 8-line video structure
        vid_proj = self.project_service.create_project("Structured Video", tmp / "vid", media_type="video")
        vid_jobs = self.project_service.add_scenes(vid_proj.id, items)
        self.assertIn("Shot 2 (4–8s):", vid_jobs[0].prompt)
        self.assertIn("Audio:", vid_jobs[0].prompt)

        # Image project receives the SAME full video script and auto-filters down to Image structure!
        img_proj = self.project_service.create_project("Structured Image", tmp / "img", media_type="image")
        img_jobs = self.project_service.add_scenes(img_proj.id, items)
        self.assertEqual(
            img_jobs[0].prompt,
            "Style & Setting: 3D Pixar style, warm palette, soft golden lighting, 16:9. Cozy kitchen.\n"
            "Characters & Props: Lan, 8yo, braided hair, yellow dress. Ceramic mug: blue, 10cm.\n"
            "Opening frame: Medium shot, eye-level. Lan stands holding the mug. Starting expression: Gentle smile, bright eyes.\n"
            "Negative prompt: No text, no subtitles, no split-screen.",
        )
        # Scene 2 had no Negative prompt line above Shot 1 -> auto-appends standard Negative prompt line
        self.assertEqual(
            img_jobs[1].prompt,
            "Style & Setting: 3D Pixar style, cool blue twilight, 16:9. Garden bench.\n"
            "Characters & Props: Minh, 10yo, short hair, green hoodie. Toy lantern: brass, 15cm.\n"
            "Opening frame: Wide shot, low angle. Minh holds the brass lantern. Starting expression: Curious raised eyebrows.\n"
            "Negative prompt: No text, no subtitles, no split-screen.",
        )

        # Pasting full video block with 'Scene 3 · ' directly into update_scene on Image project also auto-filters
        updated = self.project_service.update_scene(
            img_jobs[0].id,
            prompt=(
                "Scene 3 · Style & Setting: 3D style, 16:9. Park.\n"
                "Characters & Props: Hero, 9yo.\n"
                "Opening frame: Close-up. Starting expression: Smile.\n"
                "Negative prompt: No text, no subtitles, no split-screen.\n"
                "Shot 1 (0–4s): Zoom in.\n"
                "Audio: Sound: Wind.\n"
            ),
        )
        self.assertTrue(updated.prompt.startswith("Style & Setting: 3D style, 16:9. Park."))
        self.assertNotIn("Shot 1", updated.prompt)
        self.assertNotIn("Audio:", updated.prompt)

        # Ordinary non-structured prompt stays untouched
        self.assertEqual(extract_image_prompt("A cute monkey walking"), "A cute monkey walking")

    def test_smart_video_duration_from_shot_count_1_to_5(self) -> None:
        tmp = Path(self.tmp_dir.name)
        self.assertIsNone(infer_video_duration_from_prompt("Opening frame: Medium shot, no numbered shots."))
        self.assertEqual(count_prompt_shots("Shot 1 (0–5s): One."), 1)
        self.assertEqual(infer_video_duration_from_prompt("Shot 1 (0–5s): One."), 5)
        self.assertEqual(
            infer_video_duration_from_prompt("Shot 1 (0–3s): A.\nShot 2 (3–7s): B."),
            7,
        )
        self.assertEqual(
            infer_video_duration_from_prompt("Shot 1: A\nShot 2: B\nShot 3: C"),
            9,
        )
        self.assertEqual(
            infer_video_duration_from_prompt("Shot 1: A\nShot 2: B\nShot 3: C\nShot 4: D"),
            11,
        )
        self.assertEqual(
            infer_video_duration_from_prompt("Shot 1: A\nShot 2: B\nShot 3: C\nShot 4: D\nShot 5: E"),
            13,
        )

        # Video project auto-computes per-scene durations 5,7,9,11,13 and keeps them when syncing other settings
        vid_proj = self.project_service.create_project("Shot Dur Video", tmp / "shot_vid", media_type="video")
        items = [
            PromptImportItem(
                "\n".join(f"Shot {k} (0–{k*2}s): Action {k}." for k in range(1, n + 1)),
                scene_number=n,
            )
            for n in range(1, 6)
        ]
        jobs = self.project_service.add_scenes(vid_proj.id, items)
        self.assertEqual([j.settings.duration for j in jobs], [5, 7, 9, 11, 13])

        # Apply shared batch settings with preserve_per_scene_duration=True -> durations stay 5,7,9,11,13!
        self.project_service.apply_settings_to_pending(
            vid_proj.id,
            model="seedance_2.0",
            template_settings=GenerationSettings(mode="m2v", ratio="9:16", resolution="1080p", duration=5),
            preserve_per_scene_duration=True,
            auto_duration_from_prompt=True,
        )
        updated = self.project_service.list_scenes(vid_proj.id)
        self.assertEqual([j.settings.duration for j in updated], [5, 7, 9, 11, 13])
        self.assertTrue(all(j.settings.resolution == "1080p" and j.settings.mode == "m2v" for j in updated))

    def test_failed_scene_stops_alone_while_other_scenes_continue(self) -> None:
        proj = self.project_repo.create("Fail Isolation", self.tmp_dir.name, dreamina_project_id="canvas-1")
        jobs = self.project_service.add_scenes(
            proj.id,
            [PromptImportItem("Scene 1 fail"), PromptImportItem("Scene 2 ok")],
        )

        self.adapter.submit_video_job.side_effect = [
            CliInvalidInputError("Bad parameter"),
            SubmissionResult(project_id="canvas-1", submit_id="sub-ok-2", node_id="node-2", state="pending", resource_ids=()),
        ]
        self.adapter.query_operation.return_value = OperationStatus(
            operation_ref="sub-ok-2",
            state="succeeded",
            resources=(OperationResource(resource_id="res-ok-2", state="succeeded"),),
        )
        worker = JobWorker(
            adapter=self.adapter,
            project_repo=self.project_repo,
            job_repo=self.job_repo,
            state_machine=self.state_machine,
            event_bus=self.event_bus,
        )
        scheduler = JobScheduler(
            job_repo=self.job_repo,
            worker=worker,
            event_bus=self.event_bus,
            concurrency=1,
            polling_interval_seconds=1.0,
            tick_interval_seconds=0.05,
        )
        scheduler.start(proj.id)
        try:
            _wait_until(lambda: not scheduler.is_running, timeout=4.0)

            self.assertEqual(scheduler.last_stop_reason, "completed")
            j1 = self.job_repo.get_by_id(jobs[0].id)
            j2 = self.job_repo.get_by_id(jobs[1].id)
            assert j1 is not None and j2 is not None
            self.assertEqual(j1.status, JobStatus.FAILED)
            self.assertIsNotNone(j1.completed_at)
            # Scene 2 still ran normally despite Scene 1 failing!
            self.assertEqual(j2.status, JobStatus.COMPLETED)
            self.assertEqual(self.adapter.submit_video_job.call_count, 2)

            # Deleting failed scene and adding a new PENDING scene must NOT auto-run!
            self.job_repo.delete(j1.id)
            new_jobs = self.project_service.add_scenes(proj.id, [PromptImportItem("Fresh scene", scene_number=3)])
            time.sleep(0.15)
            reloaded_new = self.job_repo.get_by_id(new_jobs[0].id)
            assert reloaded_new is not None
            self.assertEqual(reloaded_new.status, JobStatus.PENDING)
            self.assertFalse(scheduler.is_running)
        finally:
            if scheduler.is_running:
                scheduler.stop()

    def test_stale_unavailable_canvas_is_automatically_recreated_on_upload(self) -> None:
        ref_file = Path(self.tmp_dir.name) / "dad.png"
        ref_file.write_bytes(b"png-bytes")
        proj = self.project_repo.create(
            "Stale Canvas",
            self.tmp_dir.name,
            dreamina_project_id="stale-canvas-1",
        )
        jobs = self.project_service.add_scenes(
            proj.id,
            [
                PromptImportItem(
                    "Scene 1",
                    scene_number=1,
                    settings=GenerationSettings(reference_images=[str(ref_file)]),
                )
            ],
        )

        self.adapter.create_canvas.return_value = CanvasInfo(
            project_id="fresh-canvas-2",
            name="Stale Canvas",
            web_url="https://dreamina.capcut.com/canvas/fresh-canvas-2",
        )

        def fake_upload(canvas_id: str, path: str) -> UploadedResource:
            if canvas_id == "stale-canvas-1":
                raise CliExecutionError("The canvas is unavailable.")
            return UploadedResource(resource_id="res-fresh-1", source_project_id=canvas_id, media_type="image")

        self.adapter.upload_image.side_effect = fake_upload
        self.adapter.submit_video_job.return_value = SubmissionResult(
            project_id="fresh-canvas-2",
            submit_id="sub-fresh-1",
            node_id="node-fresh-1",
            state="pending",
            resource_ids=(),
        )

        worker = JobWorker(
            adapter=self.adapter,
            project_repo=self.project_repo,
            job_repo=self.job_repo,
            state_machine=self.state_machine,
            event_bus=self.event_bus,
        )
        res = worker.submit_job(jobs[0].id)
        self.assertEqual(res.status, JobStatus.PROCESSING)
        self.assertEqual(res.task_id, "sub-fresh-1")
        reloaded_proj = self.project_repo.get_by_id(proj.id)
        assert reloaded_proj is not None
        self.assertEqual(reloaded_proj.dreamina_project_id, "fresh-canvas-2")
        self.adapter.create_canvas.assert_called_once_with("Stale Canvas")

    def test_pre_submit_upload_failure_transitions_pending_to_failed_without_loop(self) -> None:
        proj = self.project_repo.create("PreSubmit Fail", self.tmp_dir.name, dreamina_project_id="canvas-1")
        bad_ref = str(Path(self.tmp_dir.name) / "missing_ref.png")
        jobs = self.project_service.add_scenes(
            proj.id,
            [
                PromptImportItem(
                    "Scene 1 bad ref",
                    scene_number=1,
                    settings=GenerationSettings(reference_images=[bad_ref]),
                ),
                PromptImportItem("Scene 2 ok", scene_number=2),
            ],
        )

        self.adapter.upload_image.side_effect = CliInvalidInputError("File not found")
        self.adapter.submit_video_job.return_value = SubmissionResult(
            project_id="canvas-1",
            submit_id="sub-ok-2",
            node_id="node-2",
            state="pending",
            resource_ids=(),
        )
        self.adapter.query_operation.return_value = OperationStatus(
            operation_ref="sub-ok-2",
            state="succeeded",
            resources=(OperationResource(resource_id="res-ok-2", state="succeeded"),),
        )
        worker = JobWorker(
            adapter=self.adapter,
            project_repo=self.project_repo,
            job_repo=self.job_repo,
            state_machine=self.state_machine,
            event_bus=self.event_bus,
        )
        scheduler = JobScheduler(
            job_repo=self.job_repo,
            worker=worker,
            event_bus=self.event_bus,
            concurrency=1,
            polling_interval_seconds=1.0,
            tick_interval_seconds=0.05,
        )
        scheduler.start(proj.id)
        try:
            _wait_until(lambda: not scheduler.is_running, timeout=4.0)
            j1 = self.job_repo.get_by_id(jobs[0].id)
            j2 = self.job_repo.get_by_id(jobs[1].id)
            assert j1 is not None and j2 is not None
            self.assertEqual(j1.status, JobStatus.FAILED)
            self.assertIsNotNone(j1.completed_at)
            self.assertIn("Reference upload failed", j1.error_message or "")
            self.assertEqual(self.adapter.upload_image.call_count, 1)
            self.assertEqual(j2.status, JobStatus.COMPLETED)
        finally:
            if scheduler.is_running:
                scheduler.stop()


if __name__ == "__main__":
    unittest.main()
