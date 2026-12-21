"""Milestone 1 mock unit tests for the Dreamina CLI PoC."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from prototype.poc_seedance import (
    CliError,
    DreaminaCliPoC,
    find_dreamina_cli,
    probe_video_file,
)


def _completed(returncode: int, payload: dict, stderr: str = "") -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(
        args=["dreamina-canvas.exe"],
        returncode=returncode,
        stdout=json.dumps(payload),
        stderr=stderr,
    )


class TestMilestone1PoC(unittest.TestCase):
    def setUp(self) -> None:
        self.client = DreaminaCliPoC(Path("C:/Users/Tuan Izi/bin/dreamina-canvas.exe"))

    def test_cli_not_installed_raises(self) -> None:
        with self.assertRaises(CliError):
            find_dreamina_cli("C:/nonexistent/dreamina-canvas.exe")

    @patch("prototype.poc_seedance.subprocess.run")
    def test_not_logged_in_raises_exit_11(self, mock_run) -> None:
        mock_run.return_value = _completed(
            11,
            {"schemaVersion": "2", "ok": False, "error": {"code": 3, "message": "Authentication is required."}},
        )
        with self.assertRaises(CliError) as ctx:
            self.client.auth_account()
        self.assertEqual(ctx.exception.exit_code, 11)
        self.assertEqual(ctx.exception.error_code, 3)

    @patch("prototype.poc_seedance.subprocess.run")
    def test_list_seedance_models_filters_correctly(self, mock_run) -> None:
        mock_run.return_value = _completed(
            0,
            {
                "schemaVersion": "2",
                "ok": True,
                "data": {
                    "items": [
                        {"model": "seedance_2.0_fast", "displayName": "Dreamina Seedance 2.0 Fast"},
                        {"model": "veo_3.1", "displayName": "Veo 3.1"},
                        {"model": "seedance_2.5", "displayName": "Dreamina Seedance 2.5"},
                    ]
                },
            },
        )
        models = self.client.list_seedance_models()
        self.assertEqual([m["model"] for m in models], ["seedance_2.0_fast", "seedance_2.5"])

    @patch("prototype.poc_seedance.subprocess.run")
    def test_submit_video_returns_submit_id_and_node_id(self, mock_run) -> None:
        mock_run.return_value = _completed(
            0,
            {
                "schemaVersion": "2",
                "ok": True,
                "data": {
                    "node": {"nodeId": "node_abc123"},
                    "submission": {"submitId": "11111111-2222-3333-4444-555555555555", "state": "accepted"},
                    "quote": {"maxCredits": 20},
                },
            },
        )
        res = self.client.submit_video_t2v(
            project_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
            prompt="Monkey walking",
            submit_id="11111111-2222-3333-4444-555555555555",
            credit_ceiling=50,
        )
        self.assertEqual(res["nodeId"], "node_abc123")
        self.assertEqual(res["submitId"], "11111111-2222-3333-4444-555555555555")
        self.assertEqual(res["submissionState"], "accepted")

    @patch("prototype.poc_seedance.subprocess.run")
    def test_submit_credit_confirmation_required_preserves_partial_data(self, mock_run) -> None:
        mock_run.return_value = _completed(
            10,
            {
                "schemaVersion": "2",
                "ok": False,
                "error": {"code": 40018, "message": "This operation does not have the required approval."},
                "creditConfirmation": {"reason": "unconfirmed", "minimumCreditCeiling": 120},
                "partialData": {"items": [{"nodeId": "node_saved1", "submitId": "sub-1"}]},
            },
        )
        with self.assertRaises(CliError) as ctx:
            self.client.submit_video_t2v(
                project_id="aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee",
                prompt="Monkey walking",
            )
        self.assertEqual(ctx.exception.exit_code, 10)
        self.assertEqual(ctx.exception.error_code, 40018)
        self.assertEqual(ctx.exception.payload["partialData"]["items"][0]["nodeId"], "node_saved1")

    @patch("prototype.poc_seedance.time.sleep", return_value=None)
    @patch("prototype.poc_seedance.subprocess.run")
    def test_poll_until_done_transitions_to_succeeded(self, mock_run, _mock_sleep) -> None:
        mock_run.side_effect = [
            _completed(
                0,
                {
                    "schemaVersion": "2",
                    "ok": True,
                    "data": {
                        "operationRef": "sub-1",
                        "state": "running",
                        "resources": [{"resourceId": "res-1", "state": "running"}],
                    },
                },
            ),
            _completed(
                0,
                {
                    "schemaVersion": "2",
                    "ok": True,
                    "data": {
                        "operationRef": "sub-1",
                        "state": "succeeded",
                        "resources": [{"resourceId": "res-1", "state": "succeeded", "width": 854, "height": 480}],
                    },
                },
            ),
        ]
        res = self.client.poll_until_done(project_id="proj-1", submit_id="sub-1", poll_interval_seconds=0.01)
        self.assertEqual(res["resources"][0]["resourceId"], "res-1")
        self.assertEqual(mock_run.call_count, 2)

    @patch("prototype.poc_seedance.subprocess.run")
    def test_poll_failed_resource_raises_without_retry(self, mock_run) -> None:
        mock_run.return_value = _completed(
            0,
            {
                "schemaVersion": "2",
                "ok": True,
                "data": {
                    "operationRef": "sub-1",
                    "state": "failed",
                    "resources": [{"resourceId": "res-1", "state": "failed", "serviceCode": 5001}],
                },
            },
        )
        with self.assertRaises(CliError):
            self.client.poll_until_done(project_id="proj-1", submit_id="sub-1", poll_interval_seconds=0.01)
        self.assertEqual(mock_run.call_count, 1)

    @patch("prototype.poc_seedance.subprocess.run")
    def test_download_and_ffprobe_validation(self, mock_run) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_file = Path(tmp) / "scene_001.mp4"
            out_file.write_bytes(b"fake-mp4-bytes")

            mock_run.side_effect = [
                _completed(
                    0,
                    {
                        "schemaVersion": "2",
                        "ok": True,
                        "data": {
                            "resourceId": "res-1",
                            "path": str(out_file),
                            "size": 14,
                            "sha256": "abc123",
                            "contentType": "video/mp4",
                        },
                    },
                ),
                subprocess.CompletedProcess(
                    args=["ffprobe"],
                    returncode=0,
                    stdout=json.dumps(
                        {
                            "streams": [{"codec_type": "video", "codec_name": "h264", "width": 854, "height": 480}],
                            "format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "4.0"},
                        }
                    ),
                    stderr="",
                ),
            ]

            dl = self.client.download_resource(project_id="proj-1", resource_id="res-1", output_path=out_file)
            probe = probe_video_file(out_file, ffprobe_path=Path("ffprobe"))
            self.assertEqual(dl["resourceId"], "res-1")
            self.assertTrue(probe["verified"])

    def test_empty_file_fails_probe(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "empty.mp4"
            empty.write_bytes(b"")
            with self.assertRaises(CliError):
                probe_video_file(empty)


if __name__ == "__main__":
    unittest.main()
