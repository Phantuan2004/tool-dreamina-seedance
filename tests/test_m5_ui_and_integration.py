"""Milestone 5 PyQt6 UI & end-to-end integration tests (mocked CLI adapter)."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QMessageBox

from dreamina_controller.adapters.dreamina import (
    AccountInfo,
    AuthChallenge,
    AuthLoginResult,
    AuthStatus,
    CanvasInfo,
    CliInvalidInputError,
    CliVersionInfo,
    ConnectionStatus,
    DownloadResult,
    OperationResource,
    OperationStatus,
    SubmissionResult,
    parse_image_models,
    parse_video_models,
)
from dreamina_controller.app import build_application_context
from dreamina_controller.core.config import AppConfig
from dreamina_controller.core.i18n import set_language
from dreamina_controller.core.logger import shutdown_logging
from dreamina_controller.models import JobStatus
from dreamina_controller.services import PromptImportItem
from dreamina_controller.ui import DARK_THEME_QSS, AuthLoginDialog, MainWindow
from dreamina_controller.utils import compute_sha256


SAMPLE_MODELS_PAYLOAD = {
    "items": [
        {
            "type": "video",
            "model": "seedance_2.0_fast",
            "displayName": "Dreamina Seedance 2.0 Fast",
            "aliases": ["seedance2.0fast"],
            "modes": [
                {
                    "name": "t2v",
                    "flags": [
                        {"flag": "--prompt", "required": True, "minLength": 1, "maxLength": 4000},
                        {"flag": "--ratio", "required": True, "values": ["16:9", "9:16", "1:1"]},
                        {"flag": "--resolution", "required": True, "values": ["480p", "720p"]},
                        {"flag": "--duration", "required": True, "min": 4, "max": 15, "step": 1},
                    ],
                    "references": {"min": 0, "max": 0, "types": []},
                },
                {
                    "name": "first_last_frame",
                    "flags": [
                        {"flag": "--prompt", "required": False, "minLength": 0, "maxLength": 4000},
                        {"flag": "--ratio", "required": True, "values": ["16:9", "9:16"]},
                        {"flag": "--resolution", "required": True, "values": ["480p", "720p"]},
                        {"flag": "--duration", "required": True, "min": 4, "max": 15, "step": 1},
                    ],
                    "references": {
                        "min": 1,
                        "max": 2,
                        "types": [{"mediaType": "image", "min": 1, "max": 2}],
                    },
                },
                {
                    "name": "m2v",
                    "flags": [
                        {"flag": "--prompt", "required": True, "minLength": 1, "maxLength": 4000},
                        {"flag": "--ratio", "required": True, "values": ["16:9", "9:16"]},
                        {"flag": "--resolution", "required": True, "values": ["480p", "720p"]},
                        {"flag": "--duration", "required": True, "min": 4, "max": 15, "step": 1},
                    ],
                    "references": {
                        "min": 0,
                        "max": 9,
                        "types": [{"mediaType": "image", "min": 0, "max": 9}],
                    },
                },
            ],
        }
    ]
}


def _pump_events_until(app: QApplication, predicate, timeout: float = 4.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError("Timed out waiting for Qt UI condition.")


class TestMilestone5UIAndIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyleSheet(DARK_THEME_QSS)

    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp_dir.name)
        self.config = AppConfig(
            app_data_dir=self.root / "appdata",
            db_path=self.root / "appdata" / "test.db",
            log_dir=self.root / "appdata" / "logs",
            default_output_dir=self.root / "outputs",
            polling_interval_seconds=1.0,
            concurrency=1,
        )
        self.adapter = MagicMock()
        self.adapter.check_connection.return_value = ConnectionStatus(
            cli_found=True,
            executable_path="C:/Users/Tuan Izi/bin/dreamina-canvas.exe",
            version_info=CliVersionInfo(version="1.5.2"),
            logged_in=True,
            auth_status=AuthStatus(
                logged_in=True,
                profile="default",
                region="auto",
                environment="prod",
                auth_mode="oauth",
                version="1.5.2",
            ),
            account_info=AccountInfo(
                user_id=1001,
                display_name="tester",
                available_credits="18000",
                is_vip=True,
                vip_level="maestro",
            ),
            seedance_available=True,
        )
        self.adapter.list_seedance_models.return_value = parse_video_models(
            SAMPLE_MODELS_PAYLOAD, only_seedance=True
        )
        self.adapter.list_video_models.return_value = parse_video_models(
            SAMPLE_MODELS_PAYLOAD, only_seedance=False
        )
        self.adapter.list_image_models.return_value = parse_image_models(
            {
                "items": [
                    {
                        "type": "image",
                        "model": "dreamina_gpt_image_2_6_flare",
                        "displayName": "GPT Image 2.6 Flare",
                        "modes": [
                            {
                                "name": "t2i",
                                "flags": [
                                    {"flag": "--prompt", "required": True, "minLength": 1, "maxLength": 7000},
                                    {"flag": "--ratio", "required": True, "values": ["1:1", "16:9", "9:16"], "defaultValue": "1:1"},
                                    {"flag": "--resolution", "required": True, "values": ["1K", "2K", "4K"], "defaultValue": "2K"},
                                    {"flag": "--quality", "required": False, "values": ["low", "medium", "high", "xhigh"], "defaultValue": "medium"},
                                    {"flag": "--count", "required": False, "min": 1, "max": 4},
                                ],
                                "references": {"min": 0, "max": 0, "types": []},
                                "vipRequired": False,
                                "vipResolutions": ["1K", "2K", "4K"],
                            },
                            {
                                "name": "i2i",
                                "flags": [
                                    {"flag": "--prompt", "required": False, "minLength": 0, "maxLength": 7000},
                                    {"flag": "--ratio", "required": True, "values": ["1:1", "16:9"], "defaultValue": "1:1"},
                                    {"flag": "--resolution", "required": True, "values": ["1K", "2K", "4K"], "defaultValue": "2K"},
                                    {"flag": "--quality", "required": False, "values": ["low", "medium", "high"], "defaultValue": "medium"},
                                    {"flag": "--count", "required": False, "min": 1, "max": 4},
                                ],
                                "references": {"min": 1, "max": 16, "types": [{"mediaType": "image", "min": 1, "max": 16}]},
                                "vipRequired": False,
                                "vipResolutions": ["1K", "2K", "4K"],
                            },
                        ],
                    },
                    {
                        "type": "image",
                        "model": "seedream_5.5",
                        "displayName": "Seedream 5.5",
                        "modes": [
                            {
                                "name": "t2i",
                                "flags": [
                                    {"flag": "--prompt", "required": True, "minLength": 1, "maxLength": 5000},
                                    {"flag": "--ratio", "required": False, "values": ["1:1", "16:9"], "defaultValue": "1:1"},
                                    {"flag": "--resolution", "required": True, "values": ["1.5K", "2K", "3K"], "defaultValue": "1.5K"},
                                    {"flag": "--background", "required": False, "values": ["auto", "opaque", "transparent"], "defaultValue": "auto"},
                                    {"flag": "--count", "required": False, "min": 1, "max": 8},
                                ],
                                "references": {"min": 0, "max": 0, "types": []},
                                "vipRequired": False,
                                "vipResolutions": ["1.5K", "2K", "3K"],
                            }
                        ],
                    },
                ]
            }
        )
        self.adapter.create_canvas.return_value = CanvasInfo(
            project_id="canvas-m5-uuid",
            name="M5 Project",
            web_url="https://dreamina.capcut.com/ai-tool/ai-canvas/canvas-m5-uuid",
        )

    def tearDown(self) -> None:
        set_language("en")
        shutdown_logging()
        self.tmp_dir.cleanup()

    def test_full_ui_workflow_end_to_end(self) -> None:
        def fake_submit(**kwargs):
            return SubmissionResult(
                project_id=kwargs["project_id"],
                node_id="node_m5_1",
                submit_id=kwargs["submit_id"],
                state="accepted",
            )

        def fake_query(*, project_id, submit_id):
            return OperationStatus(
                operation_ref=submit_id,
                state="succeeded",
                resources=(OperationResource(resource_id=f"res-{submit_id[:6]}", state="succeeded"),),
            )

        def fake_download(*, project_id, resource_id, output_path):
            payload = b"\x00\x00\x00\x18ftypmp42m5integration"
            Path(output_path).write_bytes(payload)
            return DownloadResult(
                resource_id=resource_id,
                path=str(output_path),
                size=len(payload),
                sha256=compute_sha256(output_path),
            )

        self.adapter.submit_video_job.side_effect = fake_submit
        self.adapter.query_operation.side_effect = fake_query
        self.adapter.download_resource.side_effect = fake_download

        ctx = build_application_context(self.config, adapter=self.adapter)
        window = MainWindow(
            config=ctx["config"],
            db=ctx["db"],
            event_bus=ctx["event_bus"],
            adapter=ctx["adapter"],
            project_service=ctx["project_service"],
            generation_service=ctx["generation_service"],
            download_service=ctx["download_service"],
            recovery_service=ctx["recovery_service"],
            scheduler=ctx["scheduler"],
            job_repo=ctx["job_repo"],
            asset_repo=ctx["asset_repo"],
            settings_repo=ctx["settings_repo"],
            auto_bootstrap=True,
        )

        # Wait for startup connection & capability discovery on background threads
        _pump_events_until(
            self.app,
            lambda: "Connected" in window.dashboard_page.cli_status_lbl.text()
            and window.project_editor_page.model_combo.count() > 0,
        )
        self.assertEqual(window.dashboard_page.auth_status_lbl.text(), "Authenticated")

        # Create project & add 2 scenes
        proj = ctx["project_service"].create_project("Monkey Batch", self.root / "outputs" / "monkey")
        ctx["project_service"].add_scenes(
            proj.id,
            [PromptImportItem("Monkey walking"), PromptImportItem("Monkey eating banana")],
            default_model="seedance_2.0_fast",
        )

        window.project_editor_page.reload_projects(select_project_id=proj.id)
        window.switch_page(1)
        self.assertEqual(window.project_editor_page.scene_table.rowCount(), 2)

        # Start generation from UI context (with ffprobe fallback mocked cleanly)
        with patch("dreamina_controller.utils.media_probe.find_ffprobe_executable", return_value=None):
            window.video_studio_page._start_generation()
            self.assertEqual(window.stack.currentIndex(), 3)
            _pump_events_until(
                self.app,
                lambda: ctx["project_service"].get_project_stats(proj.id).verified == 2,
                timeout=6.0,
            )

        # Verify UI dashboard metrics and monitor table updated
        window.switch_page(0)
        self.assertEqual(window.dashboard_page._metric_labels["projects"].text(), "1")
        self.assertEqual(window.dashboard_page._metric_labels["downloaded"].text(), "2")

        window.switch_page(3)
        self.assertEqual(window.monitor_page.table.rowCount(), 2)
        self.assertEqual(window.monitor_page.table.item(0, 3).text(), JobStatus.VERIFIED.value)
        self.assertTrue((self.root / "outputs" / "monkey" / "scene_001.mp4").is_file())
        self.assertTrue((self.root / "outputs" / "monkey" / "scene_002.mp4").is_file())

        # Verify Settings save & persistence across restart
        window.switch_page(4)
        window.settings_page.concurrency_spin.setValue(3)
        window.settings_page.polling_spin.setValue(8)
        with patch.object(QMessageBox, "information"):
            window.settings_page.save_settings()

        _pump_events_until(
            self.app,
            lambda: not window._workers
            and not window.dashboard_page._workers
            and not window.video_studio_page._workers
            and not window.image_studio_page._workers
            and not window.settings_page._workers,
        )
        window.close()
        window.deleteLater()
        self.app.processEvents()

        # Re-open context against same SQLite DB -> settings must persist
        ctx2 = build_application_context(
            AppConfig(
                app_data_dir=self.root / "appdata",
                db_path=self.root / "appdata" / "test.db",
                log_dir=self.root / "appdata" / "logs",
            ),
            adapter=self.adapter,
        )
        try:
            self.assertEqual(ctx2["config"].concurrency, 3)
            self.assertEqual(ctx2["config"].polling_interval_seconds, 8.0)
        finally:
            ctx2["db"].close()

    def test_startup_recovery_reconciles_interrupted_jobs_in_ui(self) -> None:
        # Pre-populate DB as if app crashed during SUBMITTING
        ctx = build_application_context(self.config, adapter=self.adapter)
        proj = ctx["project_service"].create_project(
            "Crash Recovery",
            self.root / "outputs" / "crash",
        )
        ctx["project_repo"].bind_dreamina_canvas(proj.id, "canvas-crash-1", None)
        job = ctx["job_repo"].create(proj.id, 1, "Interrupted prompt", "seedance_2.0_fast")
        ctx["job_repo"].update_state(job.id, JobStatus.SUBMITTING, task_id="sub-crash-uuid")

        self.adapter.query_operation.return_value = OperationStatus(
            operation_ref="sub-crash-uuid",
            state="succeeded",
            resources=(OperationResource(resource_id="res-crash-1", state="succeeded"),),
        )

        def fake_download(*, project_id, resource_id, output_path):
            payload = b"\x00\x00\x00\x18ftypmp42recovered"
            Path(output_path).write_bytes(payload)
            return DownloadResult(
                resource_id=resource_id,
                path=str(output_path),
                size=len(payload),
                sha256=compute_sha256(output_path),
            )

        self.adapter.download_resource.side_effect = fake_download

        with patch("dreamina_controller.utils.media_probe.find_ffprobe_executable", return_value=None):
            window = MainWindow(
                config=ctx["config"],
                db=ctx["db"],
                event_bus=ctx["event_bus"],
                adapter=ctx["adapter"],
                project_service=ctx["project_service"],
                generation_service=ctx["generation_service"],
                download_service=ctx["download_service"],
                recovery_service=ctx["recovery_service"],
                scheduler=ctx["scheduler"],
                job_repo=ctx["job_repo"],
                asset_repo=ctx["asset_repo"],
                settings_repo=ctx["settings_repo"],
                auto_bootstrap=True,
            )
            _pump_events_until(
                self.app,
                lambda: ctx["job_repo"].get_by_id(job.id).status == JobStatus.VERIFIED  # type: ignore[union-attr]
                and not window._workers
                and not window.dashboard_page._workers
                and not window.video_studio_page._workers
                and not window.image_studio_page._workers,
                timeout=6.0,
            )
            window.close()
            window.deleteLater()
            self.app.processEvents()

        # Critical rule: submit_video_job was NEVER called again for the recovered job!
        self.adapter.submit_video_job.assert_not_called()
        self.assertTrue((self.root / "outputs" / "crash" / "scene_001.mp4").is_file())

    def test_ui_login_dialog_and_dashboard_logout(self) -> None:
        # 1. Test AuthLoginDialog completes device flow asynchronously
        self.adapter.start_login.return_value = AuthLoginResult(
            status="authorization_required",
            challenge=AuthChallenge(
                device_code="dev-ui-1",
                user_code="UI99-PASS",
                verification_uri="https://dreamina.capcut.com/ai-tool/cli-auth-os",
                verification_uri_complete="https://dreamina.capcut.com/ai-tool/cli-auth-os?user_code=UI99-PASS",
            ),
        )
        self.adapter.wait_for_login.side_effect = [
            AuthLoginResult(status="pending"),
            AuthLoginResult(status="logged_in"),
        ]

        dlg = AuthLoginDialog(self.adapter, wait_chunk_seconds=1, max_wait_seconds=10)
        dlg.show()
        _pump_events_until(self.app, lambda: dlg.result() == dlg.DialogCode.Accepted, timeout=4.0)
        self.assertEqual(dlg.code_lbl.text(), "User Code: UI99-PASS")
        dlg.close()
        dlg.deleteLater()
        self.app.processEvents()

        # 2. Test Dashboard Sign Out button transitions UI to Not Signed In
        self.adapter.logout.return_value = True
        logged_out_status = ConnectionStatus(
            cli_found=True,
            executable_path="C:/Users/Tuan Izi/bin/dreamina-canvas.exe",
            version_info=CliVersionInfo(version="1.5.2"),
            logged_in=False,
            auth_status=AuthStatus(
                logged_in=False,
                profile="default",
                region="auto",
                environment="prod",
                auth_mode="oauth",
                version="1.5.2",
            ),
            error_message="Dreamina CLI is not logged in.",
        )

        ctx = build_application_context(self.config, adapter=self.adapter)
        window = MainWindow(
            config=ctx["config"],
            db=ctx["db"],
            event_bus=ctx["event_bus"],
            adapter=ctx["adapter"],
            project_service=ctx["project_service"],
            generation_service=ctx["generation_service"],
            download_service=ctx["download_service"],
            recovery_service=ctx["recovery_service"],
            scheduler=ctx["scheduler"],
            job_repo=ctx["job_repo"],
            asset_repo=ctx["asset_repo"],
            settings_repo=ctx["settings_repo"],
            auto_bootstrap=True,
        )
        _pump_events_until(self.app, lambda: window.dashboard_page.logout_btn.isEnabled())
        self.assertFalse(window.dashboard_page.login_btn.isEnabled())

        self.adapter.check_connection.return_value = logged_out_status
        with patch.object(QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes):
            window.dashboard_page._handle_logout()
            _pump_events_until(self.app, lambda: window.dashboard_page.login_btn.isEnabled())

        self.assertEqual(window.dashboard_page.auth_status_lbl.text(), "Not Signed In")
        self.assertFalse(window.dashboard_page.logout_btn.isEnabled())
        self.adapter.logout.assert_called_once()
        window.close()
        window.deleteLater()
        self.app.processEvents()

    def test_independent_video_and_image_studio_screens_and_tier(self) -> None:
        self.adapter.check_connection.return_value = ConnectionStatus(
            cli_found=True,
            executable_path="C:/Users/Tuan Izi/bin/dreamina-canvas.exe",
            version_info=CliVersionInfo(version="1.5.2"),
            logged_in=True,
            auth_status=AuthStatus(
                logged_in=True,
                profile="default",
                region="auto",
                environment="prod",
                auth_mode="oauth",
                version="1.5.2",
            ),
            account_info=AccountInfo(
                user_id=2002,
                display_name="Do Loc201",
                available_credits="38133",
                is_vip=True,
                vip_level="ultra",
            ),
            seedance_available=True,
        )

        def fake_submit_image(**kwargs):
            return SubmissionResult(
                project_id=kwargs["project_id"],
                node_id="node_img_ui",
                submit_id=kwargs["submit_id"],
                state="accepted",
            )

        def fake_query(*, project_id, submit_id):
            return OperationStatus(
                operation_ref=submit_id,
                state="succeeded",
                resources=(OperationResource(resource_id="res-img-ui-1", state="succeeded"),),
            )

        png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDRui-image-bytes"

        def fake_download(*, project_id, resource_id, output_path):
            Path(output_path).write_bytes(png_bytes)
            return DownloadResult(
                resource_id=resource_id,
                path=str(output_path),
                size=len(png_bytes),
                sha256=compute_sha256(output_path),
            )

        self.adapter.submit_image_job.side_effect = fake_submit_image
        self.adapter.query_operation.side_effect = fake_query
        self.adapter.download_resource.side_effect = fake_download

        ctx = build_application_context(self.config, adapter=self.adapter)
        vid_proj = ctx["project_service"].create_project(
            "Video Only Project",
            self.root / "outputs" / "vid",
            media_type="video",
        )
        img_proj = ctx["project_service"].create_project(
            "Image Only Project",
            self.root / "outputs" / "img",
            media_type="image",
        )
        ctx["project_service"].add_scenes(
            img_proj.id,
            [PromptImportItem("A futuristic bamboo temple")],
            default_model="dreamina_gpt_image_2_6_flare",
        )

        window = MainWindow(
            config=ctx["config"],
            db=ctx["db"],
            event_bus=ctx["event_bus"],
            adapter=ctx["adapter"],
            project_service=ctx["project_service"],
            generation_service=ctx["generation_service"],
            download_service=ctx["download_service"],
            recovery_service=ctx["recovery_service"],
            scheduler=ctx["scheduler"],
            job_repo=ctx["job_repo"],
            asset_repo=ctx["asset_repo"],
            settings_repo=ctx["settings_repo"],
            auto_bootstrap=True,
        )
        window.show()
        try:
            _pump_events_until(
                self.app,
                lambda: window.video_studio_page.model_combo.count() > 0
                and window.image_studio_page.model_combo.count() > 0
                and "ULTRA" in window.image_studio_page.tier_badge_lbl.text(),
            )

            # Verify independent project isolation between Video Studio and Image Studio
            self.assertEqual(window.video_studio_page.project_combo.count(), 1)
            self.assertEqual(window.video_studio_page.project_combo.itemData(0), vid_proj.id)
            self.assertEqual(window.image_studio_page.project_combo.count(), 1)
            self.assertEqual(window.image_studio_page.project_combo.itemData(0), img_proj.id)
            self.assertEqual(window.image_studio_page.tier_badge_lbl.text(), "Plan: ULTRA")
            self.assertEqual(window.video_studio_page.tier_badge_lbl.text(), "Plan: ULTRA")

            # Verify dynamic image controls (GPT Image exposes --quality, hides --duration; Seedream 5.5 exposes --background)
            window.switch_page(2)
            self.assertFalse(window.image_studio_page.duration_spin.isVisible())
            gpt_idx = window.image_studio_page.model_combo.findData("dreamina_gpt_image_2_6_flare")
            self.assertGreaterEqual(gpt_idx, 0)
            window.image_studio_page.model_combo.setCurrentIndex(gpt_idx)
            self.assertTrue(window.image_studio_page.quality_combo.isVisible())
            self.assertFalse(window.image_studio_page.background_combo.isVisible())

            seedream_idx = window.image_studio_page.model_combo.findData("seedream_5.5")
            self.assertGreaterEqual(seedream_idx, 0)
            window.image_studio_page.model_combo.setCurrentIndex(seedream_idx)
            self.assertFalse(window.image_studio_page.quality_combo.isVisible())
            self.assertTrue(window.image_studio_page.background_combo.isVisible())

            # Switch back to GPT Image, configure xhigh quality, save scene and generate -> scene_001.png
            window.image_studio_page.model_combo.setCurrentIndex(gpt_idx)
            q_idx = window.image_studio_page.quality_combo.findData("xhigh")
            self.assertGreaterEqual(q_idx, 0)
            window.image_studio_page.quality_combo.setCurrentIndex(q_idx)
            window.image_studio_page._save_selected_scene()

            with patch("dreamina_controller.utils.media_probe.find_ffprobe_executable", return_value=None):
                window.image_studio_page._start_generation()
                _pump_events_until(
                    self.app,
                    lambda: ctx["project_service"].get_project_stats(img_proj.id).verified == 1,
                    timeout=6.0,
                )

            self.adapter.submit_image_job.assert_called_once()
            self.assertEqual(self.adapter.submit_image_job.call_args.kwargs["quality"], "xhigh")
            self.assertTrue((self.root / "outputs" / "img" / "scene_001.png").is_file())
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_video_studio_layered_shared_and_scene_refs_ui(self) -> None:
        ref_dir = self.root / "refs"
        ref_dir.mkdir(parents=True, exist_ok=True)
        char_path = ref_dir / "char_monkey.png"
        bg_path = ref_dir / "bg_jungle.png"
        scene_folder = self.root / "ordered_scenes"
        scene_folder.mkdir(parents=True, exist_ok=True)
        s1_path = scene_folder / "scene_001.png"
        s2_path = scene_folder / "scene_002.png"
        for p in (char_path, bg_path, s1_path, s2_path):
            p.write_bytes(b"img")

        ctx = build_application_context(self.config, adapter=self.adapter)
        vid_proj = ctx["project_service"].create_project(
            "Multi Ref Film",
            self.root / "outputs" / "film",
            media_type="video",
        )
        ctx["project_service"].add_scenes(
            vid_proj.id,
            [
                PromptImportItem("Monkey wakes up in the jungle", scene_number=1),
                PromptImportItem("Monkey climbs the tall tree", scene_number=2),
            ],
            default_model="seedance_2.0_fast",
        )

        window = MainWindow(
            config=ctx["config"],
            db=ctx["db"],
            event_bus=ctx["event_bus"],
            adapter=ctx["adapter"],
            project_service=ctx["project_service"],
            generation_service=ctx["generation_service"],
            download_service=ctx["download_service"],
            recovery_service=ctx["recovery_service"],
            scheduler=ctx["scheduler"],
            job_repo=ctx["job_repo"],
            asset_repo=ctx["asset_repo"],
            settings_repo=ctx["settings_repo"],
            auto_bootstrap=True,
        )
        window.show()
        try:
            _pump_events_until(
                self.app,
                lambda: window.video_studio_page.model_combo.count() > 0,
            )
            window.switch_page(1)
            editor = window.video_studio_page

            # Switch to m2v and add Shared References (character + background)
            m2v_idx = editor.mode_combo.findData("m2v")
            self.assertGreaterEqual(m2v_idx, 0)
            editor.mode_combo.setCurrentIndex(m2v_idx)
            editor._append_ref_item(editor.shared_ref_list, str(char_path))
            editor._append_ref_item(editor.shared_ref_list, str(bg_path))

            # Assign ordered scene images by scene number while syncing shared refs
            res = ctx["project_service"].assign_ordered_scene_references(
                vid_proj.id,
                source_folder=scene_folder,
                match_mode="scene_number",
                shared_references=editor._list_ref_paths(editor.shared_ref_list),
                scene_ref_first=False,
                max_refs_per_scene=9,
            )
            self.assertEqual(res.updated_count, 2)

            # Change duration and Apply Settings to Pending: must keep each scene's own image!
            editor.duration_spin.setValue(10)
            with patch.object(QMessageBox, "information"):
                editor._apply_settings_to_pending()

            self.assertEqual(editor.scene_table.rowCount(), 2)
            self.assertIn("refs:2+1", editor.scene_table.item(0, 3).text())
            self.assertIn("refs:2+1", editor.scene_table.item(1, 3).text())
            self.assertIn("scene_001.png", editor.scene_table.item(0, 3).toolTip())
            self.assertIn("scene_002.png", editor.scene_table.item(1, 3).toolTip())

            # Selecting Scene 2 displays its own scene_002.png in ref_list and shared refs in shared_ref_list
            editor.scene_table.selectRow(1)
            self.app.processEvents()
            self.assertEqual(editor._list_ref_paths(editor.shared_ref_list), [str(char_path), str(bg_path)])
            self.assertEqual(editor._list_ref_paths(editor.ref_list), [str(s2_path)])
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_language_switch_to_vietnamese_and_persistence(self) -> None:
        ctx = build_application_context(self.config, adapter=self.adapter)
        window = MainWindow(
            config=ctx["config"],
            db=ctx["db"],
            event_bus=ctx["event_bus"],
            adapter=ctx["adapter"],
            project_service=ctx["project_service"],
            generation_service=ctx["generation_service"],
            download_service=ctx["download_service"],
            recovery_service=ctx["recovery_service"],
            scheduler=ctx["scheduler"],
            job_repo=ctx["job_repo"],
            asset_repo=ctx["asset_repo"],
            settings_repo=ctx["settings_repo"],
            auto_bootstrap=True,
        )
        try:
            _pump_events_until(
                self.app,
                lambda: "Connected" in window.dashboard_page.cli_status_lbl.text()
                and window.video_studio_page.model_combo.count() > 0,
            )
            self.assertEqual(window.nav_buttons[0].text(), "Dashboard")

            # Switch to Settings -> select Tiếng Việt -> Save Settings
            window.switch_page(4)
            vi_idx = window.settings_page.language_combo.findData("vi")
            self.assertGreaterEqual(vi_idx, 0)
            window.settings_page.language_combo.setCurrentIndex(vi_idx)
            with patch.object(QMessageBox, "information"):
                window.settings_page.save_settings()
            _pump_events_until(
                self.app,
                lambda: "Đã kết nối" in window.dashboard_page.cli_status_lbl.text()
                and not window._workers
                and not window.dashboard_page._workers
                and not window.video_studio_page._workers
                and not window.image_studio_page._workers
                and not window.settings_page._workers,
            )

            # Live UI retranslation across all screens
            self.assertEqual(window.nav_buttons[0].text(), "Tổng quan")
            self.assertEqual(window.nav_buttons[1].text(), "Tạo Video")
            self.assertEqual(window.nav_buttons[2].text(), "Tạo Ảnh")
            self.assertEqual(window.nav_buttons[3].text(), "Theo dõi tác vụ")
            self.assertEqual(window.nav_buttons[4].text(), "Cài đặt")
            self.assertEqual(window.dashboard_page.auth_status_lbl.text(), "Đã đăng nhập")
            self.assertEqual(window.video_studio_page.start_gen_btn.text(), "Bắt đầu tạo hàng loạt")
            self.assertEqual(window.image_studio_page.title_lbl.text(), "Tạo Ảnh")
            self.assertEqual(window.monitor_page.start_btn.text(), "Chạy hàng đợi")
            self.assertEqual(window.settings_page.save_btn.text(), "Lưu cài đặt")
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

        # Re-open against same SQLite DB -> starts directly in Vietnamese
        set_language("en")
        ctx2 = build_application_context(
            AppConfig(
                app_data_dir=self.root / "appdata",
                db_path=self.root / "appdata" / "test.db",
                log_dir=self.root / "appdata" / "logs",
            ),
            adapter=self.adapter,
        )
        self.assertEqual(ctx2["config"].language, "vi")
        window2 = MainWindow(
            config=ctx2["config"],
            db=ctx2["db"],
            event_bus=ctx2["event_bus"],
            adapter=ctx2["adapter"],
            project_service=ctx2["project_service"],
            generation_service=ctx2["generation_service"],
            download_service=ctx2["download_service"],
            recovery_service=ctx2["recovery_service"],
            scheduler=ctx2["scheduler"],
            job_repo=ctx2["job_repo"],
            asset_repo=ctx2["asset_repo"],
            settings_repo=ctx2["settings_repo"],
            auto_bootstrap=False,
        )
        try:
            self.assertEqual(window2.nav_buttons[4].text(), "Cài đặt")
            self.assertEqual(window2.settings_page.language_combo.currentData(), "vi")
        finally:
            window2.close()
            window2.deleteLater()
            self.app.processEvents()

    def test_configure_once_applies_to_all_pending_and_studios_stay_independent(self) -> None:
        shared_char = self.root / "shared_hero.png"
        sc1_img = self.root / "scene_001.png"
        sc2_img = self.root / "scene_002.png"
        for p in (shared_char, sc1_img, sc2_img):
            p.write_bytes(b"png")

        ctx = build_application_context(self.config, adapter=self.adapter)
        vid_proj = ctx["project_service"].create_project(
            "Batch Video",
            self.root / "outputs" / "vid_batch",
            media_type="video",
        )
        ctx["project_service"].add_scenes(
            vid_proj.id,
            [
                PromptImportItem("Scene 1", scene_number=1, reference_images=(str(sc1_img),)),
                PromptImportItem("Scene 2", scene_number=2, reference_images=(str(sc2_img),)),
                PromptImportItem("Scene 3", scene_number=3),
            ],
            default_model="seedance_2.0_fast",
        )

        img_proj = ctx["project_service"].create_project(
            "Batch Image",
            self.root / "outputs" / "img_batch",
            media_type="image",
        )
        ctx["project_service"].add_scenes(
            img_proj.id,
            [
                PromptImportItem("Image 1", scene_number=1),
                PromptImportItem("Image 2", scene_number=2),
            ],
            default_model="dreamina_gpt_image_2_6_flare",
        )

        window = MainWindow(
            config=ctx["config"],
            db=ctx["db"],
            event_bus=ctx["event_bus"],
            adapter=ctx["adapter"],
            project_service=ctx["project_service"],
            generation_service=ctx["generation_service"],
            download_service=ctx["download_service"],
            recovery_service=ctx["recovery_service"],
            scheduler=ctx["scheduler"],
            job_repo=ctx["job_repo"],
            asset_repo=ctx["asset_repo"],
            settings_repo=ctx["settings_repo"],
            auto_bootstrap=True,
        )
        try:
            _pump_events_until(
                self.app,
                lambda: "MAESTRO" in window.video_studio_page.tier_badge_lbl.text()
                and "Loaded" in window.video_studio_page.cap_status_lbl.text()
                and "Loaded" in window.image_studio_page.cap_status_lbl.text()
                and not window._workers
                and not window.dashboard_page._workers
                and not window.video_studio_page._workers
                and not window.image_studio_page._workers,
            )

            # Configure ONCE in Video Studio -> must auto-apply to ALL 3 PENDING scenes
            # First test with auto_duration_chk unchecked (manual shared duration = 12s)
            window.switch_page(1)
            vid_ed = window.video_studio_page
            self.assertTrue(vid_ed.auto_sync_chk.isChecked())
            self.assertTrue(vid_ed.auto_duration_chk.isChecked())
            vid_ed.auto_duration_chk.setChecked(False)
            m2v_idx = vid_ed.mode_combo.findData("m2v")
            self.assertGreaterEqual(m2v_idx, 0)
            vid_ed.mode_combo.setCurrentIndex(m2v_idx)
            res_480_idx = vid_ed.resolution_combo.findData("480p")
            self.assertGreaterEqual(res_480_idx, 0)
            vid_ed.resolution_combo.setCurrentIndex(res_480_idx)
            vid_ed.duration_spin.setValue(12)
            vid_ed._append_ref_item(vid_ed.shared_ref_list, str(shared_char))
            vid_ed._on_batch_setting_changed()

            vid_scenes = ctx["project_service"].list_scenes(vid_proj.id)
            self.assertEqual(len(vid_scenes), 3)
            for sc in vid_scenes:
                self.assertEqual(sc.settings.mode, "m2v")
                self.assertEqual(sc.settings.resolution, "480p")
                self.assertEqual(sc.settings.duration, 12)
                self.assertEqual(sc.settings.shared_reference_images, [str(shared_char)])
            # Per-scene images must stay intact on each scene!
            self.assertEqual(vid_scenes[0].settings.scene_reference_images, [str(sc1_img)])
            self.assertEqual(vid_scenes[1].settings.scene_reference_images, [str(sc2_img)])
            self.assertEqual(vid_scenes[2].settings.scene_reference_images, [])

            # Clicking between scenes preserves shared config & updates per-scene prompt/refs
            vid_ed.scene_table.selectRow(1)
            self.app.processEvents()
            self.assertEqual(vid_ed.duration_spin.value(), 12)
            self.assertEqual(vid_ed.prompt_edit.toPlainText(), "Scene 2")
            self.assertEqual(vid_ed._list_ref_paths(vid_ed.ref_list), [str(sc2_img)])
            vid_ed.scene_table.selectRow(2)
            self.app.processEvents()
            self.assertEqual(vid_ed.duration_spin.value(), 12)
            self.assertEqual(vid_ed.prompt_edit.toPlainText(), "Scene 3")
            self.assertEqual(vid_ed._list_ref_paths(vid_ed.ref_list), [])

            # Configure ONCE in Image Studio -> applies to ALL Image PENDING scenes without affecting Video!
            window.switch_page(2)
            img_ed = window.image_studio_page
            gpt_idx = img_ed.model_combo.findData("dreamina_gpt_image_2_6_flare")
            img_ed.model_combo.setCurrentIndex(gpt_idx)
            res_4k_idx = img_ed.resolution_combo.findData("4K")
            self.assertGreaterEqual(res_4k_idx, 0)
            img_ed.resolution_combo.setCurrentIndex(res_4k_idx)
            q_idx = img_ed.quality_combo.findData("xhigh")
            self.assertGreaterEqual(q_idx, 0)
            img_ed.quality_combo.setCurrentIndex(q_idx)

            img_scenes = ctx["project_service"].list_scenes(img_proj.id)
            for sc in img_scenes:
                self.assertEqual(sc.settings.resolution, "4K")
                self.assertEqual(sc.settings.quality, "xhigh")

            # Video Studio scenes & preset remain completely untouched!
            vid_scenes_after = ctx["project_service"].list_scenes(vid_proj.id)
            for sc in vid_scenes_after:
                self.assertEqual(sc.model, "seedance_2.0_fast")
                self.assertEqual(sc.settings.duration, 12)
                self.assertEqual(sc.settings.resolution, "480p")
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_default_mode_selects_max_reference_images_for_image_and_video(self) -> None:
        ctx = build_application_context(self.config, adapter=self.adapter)
        window = MainWindow(
            config=ctx["config"],
            db=ctx["db"],
            event_bus=ctx["event_bus"],
            adapter=ctx["adapter"],
            project_service=ctx["project_service"],
            generation_service=ctx["generation_service"],
            download_service=ctx["download_service"],
            recovery_service=ctx["recovery_service"],
            scheduler=ctx["scheduler"],
            job_repo=ctx["job_repo"],
            asset_repo=ctx["asset_repo"],
            settings_repo=ctx["settings_repo"],
            auto_bootstrap=True,
        )
        try:
            _pump_events_until(
                self.app,
                lambda: "MAESTRO" in window.video_studio_page.tier_badge_lbl.text()
                and "Loaded" in window.video_studio_page.cap_status_lbl.text()
                and "Loaded" in window.image_studio_page.cap_status_lbl.text()
                and not window._workers
                and not window.dashboard_page._workers
                and not window.video_studio_page._workers
                and not window.image_studio_page._workers,
            )

            # Video Studio picks 'm2v' (supports up to 9 image refs > 2 > 0)
            self.assertEqual(window.video_studio_page.mode_combo.currentData(), "m2v")
            self.assertTrue(window.video_studio_page.add_shared_ref_btn.isEnabled())
            self.assertTrue(window.video_studio_page.add_ref_btn.isEnabled())

            # Image Studio picks 'i2i' (supports up to 16 image refs > 0)
            self.assertEqual(window.image_studio_page.mode_combo.currentData(), "i2i")
            self.assertTrue(window.image_studio_page.add_shared_ref_btn.isEnabled())
            self.assertTrue(window.image_studio_page.add_ref_btn.isEnabled())

            # Saving a video-structured prompt in Image Studio UI filters it immediately
            img_proj = ctx["project_service"].create_project(
                "Filter UI Img",
                self.root / "outputs" / "filter_ui",
                media_type="image",
            )
            ctx["project_service"].add_scenes(
                img_proj.id,
                [PromptImportItem("Initial")],
                default_model="dreamina_gpt_image_2_6_flare",
            )
            window.image_studio_page.reload_projects(select_project_id=img_proj.id)
            window.switch_page(2)
            window.image_studio_page.prompt_edit.setPlainText(
                "Scene 1 · Style & Setting: 3D Pixar style, warm light, 16:9. Room.\n"
                "Characters & Props: Boy, 8yo.\n"
                "Opening frame: Wide shot. Starting expression: Smile.\n"
                "Negative prompt: No text, no subtitles, no split-screen.\n"
                "Shot 1 (0–4s): Push in.\n"
                "Audio: Dialogue: Hi!\n"
                "Rules & Negative prompt: Keep face. No subtitles.\n"
            )
            self.assertTrue(window.image_studio_page._save_selected_scene())
            filtered_text = window.image_studio_page.prompt_edit.toPlainText()
            self.assertNotIn("Shot 1", filtered_text)
            self.assertNotIn("Audio:", filtered_text)
            self.assertIn("Opening frame:", filtered_text)
            self.assertIn("Negative prompt: No text, no subtitles, no split-screen.", filtered_text)

            # Test Video Studio smart per-scene duration from shot counts (1->5s, 2->7s, 5->13s)
            vid_proj = ctx["project_service"].create_project(
                "Smart Shot Duration UI",
                self.root / "outputs" / "smart_dur",
                media_type="video",
            )
            ctx["project_service"].add_scenes(
                vid_proj.id,
                [
                    PromptImportItem("Style & Setting: Room.\nShot 1 (0–5s): Walk.", scene_number=1),
                    PromptImportItem("Style & Setting: Room.\nShot 1: A.\nShot 2: B.", scene_number=2),
                    PromptImportItem(
                        "Style & Setting: Room.\n" + "\n".join(f"Shot {i}: Step {i}." for i in range(1, 6)),
                        scene_number=3,
                    ),
                ],
                default_model="seedance_2.0_fast",
            )
            window.video_studio_page.reload_projects(select_project_id=vid_proj.id)
            window.switch_page(1)
            vid_ed = window.video_studio_page
            self.assertTrue(vid_ed.auto_duration_chk.isChecked())

            # Change ratio/resolution globally: durations MUST stay 5s, 7s, 13s!
            r916 = vid_ed.ratio_combo.findData("9:16")
            if r916 >= 0:
                vid_ed.ratio_combo.setCurrentIndex(r916)
            scenes_now = ctx["project_service"].list_scenes(vid_proj.id)
            self.assertEqual([s.settings.duration for s in scenes_now], [5, 7, 13])

            # Selecting Scene 2 shows 7s, selecting Scene 3 shows 13s in duration_spin
            vid_ed.scene_table.selectRow(1)
            self.app.processEvents()
            self.assertEqual(vid_ed.duration_spin.value(), 7)
            vid_ed.scene_table.selectRow(2)
            self.app.processEvents()
            self.assertEqual(vid_ed.duration_spin.value(), 13)

            # Manually tweaking duration_spin while Scene 3 selected modifies ONLY Scene 3!
            vid_ed.duration_spin.setValue(10)
            scenes_after_tweak = ctx["project_service"].list_scenes(vid_proj.id)
            self.assertEqual([s.settings.duration for s in scenes_after_tweak], [5, 7, 10])
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_failed_scene_stops_alone_other_scenes_continue_and_readd_stays_pending(self) -> None:
        self.adapter.submit_video_job.side_effect = [
            CliInvalidInputError("Invalid prompt parameter"),
            SubmissionResult(project_id="canvas-m5-uuid", submit_id="sub-scene-2", node_id="node-2", state="pending", resource_ids=()),
        ]
        self.adapter.query_operation.return_value = OperationStatus(
            operation_ref="sub-scene-2",
            state="succeeded",
            resources=(OperationResource(resource_id="res-scene-2", state="succeeded"),),
        )

        def fake_download(*, project_id, resource_id, output_path):
            payload = b"\x00\x00\x00\x18ftypmp42ok"
            Path(output_path).write_bytes(payload)
            return DownloadResult(
                resource_id=resource_id,
                path=str(output_path),
                size=len(payload),
                sha256=compute_sha256(output_path),
            )

        self.adapter.download_resource.side_effect = fake_download

        ctx = build_application_context(self.config, adapter=self.adapter)
        proj = ctx["project_service"].create_project(
            "Failed Batch UI",
            self.root / "outputs" / "fail_ui",
            media_type="video",
        )
        ctx["project_service"].add_scenes(
            proj.id,
            [PromptImportItem("Bad scene 1"), PromptImportItem("Good scene 2")],
            default_model="seedance_2.0_fast",
        )

        with patch("dreamina_controller.utils.media_probe.find_ffprobe_executable", return_value=None):
            window = MainWindow(
                config=ctx["config"],
                db=ctx["db"],
                event_bus=ctx["event_bus"],
                adapter=ctx["adapter"],
                project_service=ctx["project_service"],
                generation_service=ctx["generation_service"],
                download_service=ctx["download_service"],
                recovery_service=ctx["recovery_service"],
                scheduler=ctx["scheduler"],
                job_repo=ctx["job_repo"],
                asset_repo=ctx["asset_repo"],
                settings_repo=ctx["settings_repo"],
                auto_bootstrap=True,
            )
            try:
                _pump_events_until(
                    self.app,
                    lambda: "Loaded" in window.video_studio_page.cap_status_lbl.text()
                    and not window._workers
                    and not window.dashboard_page._workers
                    and not window.video_studio_page._workers
                    and not window.image_studio_page._workers,
                )

                window.video_studio_page.reload_projects(select_project_id=proj.id)
                window.switch_page(1)
                window.video_studio_page._start_generation()
                _pump_events_until(
                    self.app,
                    lambda: not ctx["scheduler"].is_running
                    and ctx["project_service"].get_project_stats(proj.id).failed == 1
                    and ctx["project_service"].get_project_stats(proj.id).verified == 1,
                    timeout=5.0,
                )

                self.assertFalse(ctx["scheduler"].is_running)
                self.assertEqual(ctx["scheduler"].last_stop_reason, "completed")
                self.assertNotIn("Failed", window.monitor_page.queue_state_lbl.text())
                self.assertFalse(window.monitor_page.stop_btn.isEnabled())
                self.assertTrue(window.monitor_page.start_btn.isEnabled())

                # Scene 1 is FAILED with frozen completed_at; Scene 2 ran normally to VERIFIED
                jobs = ctx["project_service"].list_scenes(proj.id)
                self.assertEqual([j.status for j in jobs], [JobStatus.FAILED, JobStatus.VERIFIED])
                self.assertIsNotNone(jobs[0].completed_at)

                # Delete failed scene in Video Studio and add a new scene -> MUST stay PENDING!
                window.switch_page(1)
                window.video_studio_page.scene_table.selectRow(0)
                window.video_studio_page._delete_selected_scene()
                ctx["project_service"].add_scenes(
                    proj.id,
                    [PromptImportItem("New replacement scene", scene_number=3)],
                    default_model="seedance_2.0_fast",
                )
                window.video_studio_page.refresh_scenes_only()
                window.monitor_page.refresh_table()
                self.app.processEvents()
                time.sleep(0.15)
                self.app.processEvents()
                self.assertFalse(ctx["scheduler"].is_running)
                self.assertNotIn("Failed", window.monitor_page.queue_state_lbl.text())
                remaining = ctx["project_service"].list_scenes(proj.id)
                self.assertEqual([j.status for j in remaining], [JobStatus.VERIFIED, JobStatus.PENDING])
            finally:
                window.close()
                window.deleteLater()
                self.app.processEvents()

    def test_monitor_preview_manual_regenerate_ref_thumbnails_and_auto_credit(self) -> None:
        from PyQt6.QtGui import QImage
        from dreamina_controller.models import GenerationSettings

        img_ref = self.root / "ref_char.png"
        qimg = QImage(32, 32, QImage.Format.Format_RGBA8888)
        qimg.fill(0xFF3399FF)
        self.assertTrue(qimg.save(str(img_ref), "PNG"))

        out_img = self.root / "outputs" / "preview_img" / "scene_001.png"
        out_img.parent.mkdir(parents=True, exist_ok=True)
        self.assertTrue(qimg.save(str(out_img), "PNG"))

        ctx = build_application_context(self.config, adapter=self.adapter)
        img_proj = ctx["project_service"].create_project(
            "Preview & Regen",
            out_img.parent,
            media_type="image",
        )
        jobs = ctx["project_service"].add_scenes(
            img_proj.id,
            [
                PromptImportItem(
                    "Verified image",
                    scene_number=1,
                    settings=GenerationSettings(
                        mode="m2i",
                        shared_reference_images=[str(img_ref)],
                        scene_reference_images=[str(img_ref)],
                        reference_images=[str(img_ref)],
                        credit_ceiling=None,
                    ),
                ),
                PromptImportItem("Failed scene", scene_number=2),
            ],
            default_model="seedream_5.5",
        )
        ctx["job_repo"].update_state(jobs[0].id, JobStatus.VERIFIED, task_id="sub-1", resource_id="res-1")
        ctx["asset_repo"].upsert(jobs[0].id, str(out_img), file_size=out_img.stat().st_size, verified=True)
        ctx["job_repo"].update_state(
            jobs[1].id,
            JobStatus.FAILED,
            task_id="sub-fail",
            resource_id="res-stale",
            error_message="Remote error",
        )

        # Even if a preset had credit_ceiling, loading it must default credit_ceiling to Auto (0)
        ctx["settings_repo"].set(
            "studio_preset.image",
            '{"model":"seedream_5.5","mode":"m2i","credit_ceiling":999}',
        )

        window = MainWindow(
            config=ctx["config"],
            db=ctx["db"],
            event_bus=ctx["event_bus"],
            adapter=ctx["adapter"],
            project_service=ctx["project_service"],
            generation_service=ctx["generation_service"],
            download_service=ctx["download_service"],
            recovery_service=ctx["recovery_service"],
            scheduler=ctx["scheduler"],
            job_repo=ctx["job_repo"],
            asset_repo=ctx["asset_repo"],
            settings_repo=ctx["settings_repo"],
            auto_bootstrap=True,
        )
        try:
            _pump_events_until(
                self.app,
                lambda: not window._workers
                and not window.dashboard_page._workers
                and not window.video_studio_page._workers
                and not window.image_studio_page._workers,
            )

            # 1. Default credit ceiling is Auto (0) in both Image & Video studios
            self.assertEqual(window.image_studio_page.credit_ceiling_spin.value(), 0)
            self.assertEqual(window.video_studio_page.credit_ceiling_spin.value(), 0)

            # 2. Image Studio displays thumbnails for both shared & per-scene references
            window.image_studio_page.reload_projects(select_project_id=img_proj.id)
            self.assertEqual(window.image_studio_page.shared_ref_list.count(), 1)
            self.assertFalse(window.image_studio_page.shared_ref_list.item(0).icon().isNull())
            self.assertEqual(window.image_studio_page.ref_list.count(), 1)
            self.assertFalse(window.image_studio_page.ref_list.item(0).icon().isNull())

            # 3. Generation Monitor preview shows image + link for VERIFIED scene
            window.monitor_page.select_project(img_proj.id)
            window.monitor_page.table.selectRow(0)
            self.app.processEvents()
            self.assertEqual(window.monitor_page.preview_stack.currentIndex(), 1)
            self.assertIn("scene_001.png", window.monitor_page.preview_link_lbl.text())
            self.assertTrue(window.monitor_page.preview_open_btn.isEnabled())
            self.assertTrue(window.monitor_page.preview_copy_btn.isEnabled())

            # 4. Manual regenerate resets FAILED job (even if stale resource_id was present) to PENDING
            retried = ctx["generation_service"].retry_job(jobs[1].id, force_regenerate=True)
            self.assertEqual(retried.status, JobStatus.PENDING)
            self.assertIsNone(retried.task_id)
            self.assertIsNone(retried.resource_id)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_monitor_separates_image_video_unknown_regen_and_multipaste(self) -> None:
        ctx = build_application_context(self.config, adapter=self.adapter)
        img_proj = ctx["project_service"].create_project(
            "Sep Image",
            self.root / "outputs" / "sep_img",
            media_type="image",
        )
        vid_proj = ctx["project_service"].create_project(
            "Sep Video",
            self.root / "outputs" / "sep_vid",
            media_type="video",
        )
        img_jobs = ctx["project_service"].add_scenes(
            img_proj.id, [PromptImportItem("Img scene 1", scene_number=1)]
        )
        ctx["job_repo"].update_state(img_jobs[0].id, JobStatus.UNKNOWN, task_id="sub-unk-1", error_message="Timeout")

        window = MainWindow(
            config=ctx["config"],
            db=ctx["db"],
            event_bus=ctx["event_bus"],
            adapter=ctx["adapter"],
            project_service=ctx["project_service"],
            generation_service=ctx["generation_service"],
            download_service=ctx["download_service"],
            recovery_service=ctx["recovery_service"],
            scheduler=ctx["scheduler"],
            job_repo=ctx["job_repo"],
            asset_repo=ctx["asset_repo"],
            settings_repo=ctx["settings_repo"],
            auto_bootstrap=True,
        )
        try:
            _pump_events_until(
                self.app,
                lambda: not window._workers
                and not window.dashboard_page._workers
                and not window.video_studio_page._workers
                and not window.image_studio_page._workers,
            )

            # 1. Paste multiple scenes directly into Video Studio without importing a file
            window.video_studio_page.reload_projects(select_project_id=vid_proj.id)
            pasted = (
                "Scene 1 · Style & Setting: 3D forest.\nOpening frame: Wide.\n\n"
                "Scene 2 · Style & Setting: 3D beach.\nOpening frame: Close."
            )
            added = window.video_studio_page.add_scenes_from_text(pasted)
            self.assertEqual(len(added), 2)
            self.assertEqual([j.scene_number for j in added], [1, 2])

            # Single multi-line prompt without Scene header stays 1 scene
            added_single = window.video_studio_page.add_scenes_from_text(
                "Style & Setting: Sunset.\nCharacters & Props: Boy."
            )
            self.assertEqual(len(added_single), 1)

            # 2. Monitor separates Image and Video into independent panes
            window.monitor_page.refresh_filters_and_table()
            self.assertEqual(window.monitor_page.image_pane.table.rowCount(), 1)
            self.assertEqual(window.monitor_page.video_pane.table.rowCount(), 3)

            # 3. UNKNOWN scene is enabled for regenerate in Studio and regeneratable via retry_all_failed
            window.image_studio_page.reload_projects(select_project_id=img_proj.id)
            self.assertTrue(window.image_studio_page.regen_scene_btn.isEnabled())
            count = ctx["generation_service"].retry_all_failed(
                img_proj.id, include_unknown=True, force_regenerate=True
            )
            self.assertEqual(count, 1)
            reloaded_unk = ctx["job_repo"].get_by_id(img_jobs[0].id)
            assert reloaded_unk is not None
            self.assertEqual(reloaded_unk.status, JobStatus.PENDING)
            self.assertIsNone(reloaded_unk.task_id)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
