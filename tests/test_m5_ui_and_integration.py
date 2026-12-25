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
    CliVersionInfo,
    ConnectionStatus,
    DownloadResult,
    OperationResource,
    OperationStatus,
    SubmissionResult,
    parse_video_models,
)
from dreamina_controller.app import build_application_context
from dreamina_controller.core.config import AppConfig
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
        self.adapter.create_canvas.return_value = CanvasInfo(
            project_id="canvas-m5-uuid",
            name="M5 Project",
            web_url="https://dreamina.capcut.com/ai-tool/ai-canvas/canvas-m5-uuid",
        )

    def tearDown(self) -> None:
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
            window.project_editor_page._start_generation()
            self.assertEqual(window.stack.currentIndex(), 2)
            _pump_events_until(
                self.app,
                lambda: ctx["project_service"].get_project_stats(proj.id).verified == 2,
                timeout=6.0,
            )

        # Verify UI dashboard metrics and monitor table updated
        window.switch_page(0)
        self.assertEqual(window.dashboard_page._metric_labels["projects"].text(), "1")
        self.assertEqual(window.dashboard_page._metric_labels["downloaded"].text(), "2")

        window.switch_page(2)
        self.assertEqual(window.monitor_page.table.rowCount(), 2)
        self.assertEqual(window.monitor_page.table.item(0, 3).text(), JobStatus.VERIFIED.value)
        self.assertTrue((self.root / "outputs" / "monkey" / "scene_001.mp4").is_file())
        self.assertTrue((self.root / "outputs" / "monkey" / "scene_002.mp4").is_file())

        # Verify Settings save & persistence across restart
        window.switch_page(3)
        window.settings_page.concurrency_spin.setValue(3)
        window.settings_page.polling_spin.setValue(8)
        with patch.object(QMessageBox, "information"):
            window.settings_page.save_settings()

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
                lambda: ctx["job_repo"].get_by_id(job.id).status == JobStatus.VERIFIED,  # type: ignore[union-attr]
                timeout=6.0,
            )
            window.close()
            window.deleteLater()
            self.app.processEvents()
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


if __name__ == "__main__":
    unittest.main()
