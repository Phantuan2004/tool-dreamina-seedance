"""Milestone 2 unit tests for Dreamina CLI detector, runner, parser, capability, and adapter."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from dreamina_controller.adapters.dreamina import (
    CliAuthRequiredError,
    CliConfirmationRequiredError,
    CliExecutionError,
    CliIncompleteOperationError,
    CliInvalidInputError,
    CliNotFoundError,
    CliOutputParseError,
    CliPolicyBlockedError,
    CliTimeoutError,
    DreaminaAdapter,
    ProcessExecutionResult,
    detect_cli_executable,
    parse_image_models,
    parse_video_models,
    validate_image_request,
    validate_video_request,
)
from dreamina_controller.adapters.dreamina.output_parser import parse_envelope, raise_for_error


SAMPLE_MODEL_LS_DATA = {
    "items": [
        {"type": "video", "model": "veo_3.1", "displayName": "Veo 3.1", "modes": []},
        {
            "type": "video",
            "model": "seedance_2.0",
            "displayName": "Dreamina Seedance 2.0",
            "aliases": ["seedance2.0"],
            "modes": [
                {
                    "name": "t2v",
                    "flags": [
                        {"flag": "--prompt", "required": True, "minLength": 1, "maxLength": 4000},
                        {"flag": "--ratio", "required": True, "values": ["16:9", "9:16", "1:1"]},
                        {"flag": "--resolution", "required": True, "values": ["480p", "720p", "1080p", "4K"]},
                        {"flag": "--duration", "required": True, "min": 4, "max": 15, "step": 1},
                        {"flag": "--count", "required": False, "min": 1, "max": 4},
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
                        "max": 1,
                        "types": [{"mediaType": "image", "min": 1, "max": 1}],
                    },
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
                        "min": 2,
                        "max": 2,
                        "types": [{"mediaType": "image", "min": 2, "max": 2}],
                    },
                },
            ],
        },
    ]
}


SAMPLE_IMAGE_LS_DATA = {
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
                        {"flag": "--quality", "required": False, "values": ["low", "medium", "high", "xhigh", "max"], "defaultValue": "medium"},
                        {"flag": "--count", "required": False, "min": 1, "max": 4},
                    ],
                    "references": {"min": 0, "max": 0, "types": []},
                    "vipRequired": False,
                    "vipResolutions": ["1K", "2K", "4K"],
                }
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
                }
            ],
        },
    ]
}


def _proc(returncode: int, payload: dict | str, stderr: str = "") -> subprocess.CompletedProcess[str]:
    stdout = payload if isinstance(payload, str) else json.dumps(payload)
    return subprocess.CompletedProcess(
        args=["dreamina-canvas.exe"],
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


class TestDreaminaAdapter(unittest.TestCase):
    def test_detect_missing_explicit_path_raises(self) -> None:
        with self.assertRaises(CliNotFoundError):
            detect_cli_executable("C:/definitely/missing/dreamina-canvas.exe")

    def test_capability_filtering_and_validation(self) -> None:
        specs = parse_video_models(SAMPLE_MODEL_LS_DATA, only_seedance=True)
        self.assertEqual(len(specs), 1)
        spec = specs[0]

        # Case-insensitive resolution normalization ("4k" -> "4K")
        validated = validate_video_request(
            spec,
            mode="t2v",
            prompt="A monkey in the forest",
            ratio="16:9",
            resolution="4k",
            duration=5,
        )
        self.assertEqual(validated.resolution, "4K")

        # first_last_frame supports 1 or 2 image refs
        flf = validate_video_request(
            spec,
            mode="first_last_frame",
            prompt="",
            ratio="16:9",
            resolution="720p",
            duration=5,
            image_ref_count=2,
        )
        self.assertEqual(flf.mode, "first_last_frame")

        # t2v rejects refs
        with self.assertRaises(CliInvalidInputError):
            validate_video_request(
                spec,
                mode="t2v",
                prompt="Test",
                ratio="16:9",
                resolution="720p",
                duration=5,
                image_ref_count=1,
            )

        # Out-of-range duration rejected
        with self.assertRaises(CliInvalidInputError):
            validate_video_request(
                spec,
                mode="t2v",
                prompt="Test",
                ratio="16:9",
                resolution="720p",
                duration=30,
            )

    def test_error_mapping_across_exit_codes(self) -> None:
        cases = [
            (11, {"schemaVersion": "2", "ok": False, "error": {"code": 3, "message": "Auth required"}}, CliAuthRequiredError),
            (2, {"schemaVersion": "2", "ok": False, "error": {"code": 2, "message": "Bad flag"}}, CliInvalidInputError),
            (13, {"schemaVersion": "2", "ok": False, "error": {"code": 13, "message": "Policy block"}}, CliPolicyBlockedError),
            (20, {"schemaVersion": "2", "ok": False, "error": {"code": 40012, "message": "Pending"}}, CliIncompleteOperationError),
            (1, {"schemaVersion": "2", "ok": False, "error": {"code": 1, "message": "Network err"}}, CliExecutionError),
        ]
        for exit_code, payload, exc_cls in cases:
            raw = ProcessExecutionResult(exit_code=exit_code, stdout=json.dumps(payload), stderr="", args=("test",))
            env = parse_envelope(raw)
            with self.assertRaises(exc_cls):
                raise_for_error(raw, env)

        # Exit 10 carries minimumCreditCeiling and partialData
        raw10 = ProcessExecutionResult(
            exit_code=10,
            stdout=json.dumps(
                {
                    "schemaVersion": "2",
                    "ok": False,
                    "error": {"code": 40018, "message": "Approval required"},
                    "creditConfirmation": {"reason": "unconfirmed", "minimumCreditCeiling": 120},
                    "partialData": {"items": [{"nodeId": "node_1", "submitId": "sub_1"}]},
                }
            ),
            stderr="",
            args=("node", "create"),
        )
        with self.assertRaises(CliConfirmationRequiredError) as ctx10:
            raise_for_error(raw10, parse_envelope(raw10))
        self.assertEqual(ctx10.exception.minimum_credit_ceiling, 120)
        self.assertEqual(ctx10.exception.partial_items[0]["nodeId"], "node_1")

        # Invalid JSON raises CliOutputParseError
        with self.assertRaises(CliOutputParseError):
            parse_envelope(ProcessExecutionResult(exit_code=0, stdout="not-json", stderr="", args=("version",)))

    def test_error_json_envelope_on_stderr_with_empty_stdout(self) -> None:
        stderr_payload = json.dumps(
            {
                "schemaVersion": "2",
                "ok": False,
                "error": {"code": 40011, "message": "No final result was observed within this wait period."},
            }
        )
        raw20 = ProcessExecutionResult(exit_code=20, stdout="", stderr=stderr_payload, args=("auth", "wait"))
        env = parse_envelope(raw20)
        self.assertFalse(env.ok)
        self.assertEqual(env.error["code"], 40011)
        with self.assertRaises(CliIncompleteOperationError):
            raise_for_error(raw20, env)

    @patch("dreamina_controller.adapters.dreamina.process_runner.subprocess.run")
    def test_timeout_raises_cli_timeout_error(self, mock_run) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = Path(tmp) / "dreamina-canvas.exe"
            fake_exe.write_bytes(b"")
            mock_run.side_effect = subprocess.TimeoutExpired(cmd="dreamina-canvas.exe", timeout=5)
            adapter = DreaminaAdapter(cli_path=fake_exe, timeout_seconds=5)
            with self.assertRaises(CliTimeoutError):
                adapter.get_auth_status()

    @patch("dreamina_controller.adapters.dreamina.process_runner.subprocess.run")
    def test_adapter_connection_submit_poll_and_download(self, mock_run) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = Path(tmp) / "dreamina-canvas.exe"
            fake_exe.write_bytes(b"")
            out_mp4 = Path(tmp) / "out" / "scene_001.mp4"

            mock_run.side_effect = [
                # 1. version
                _proc(0, {"schemaVersion": "2", "ok": True, "data": {"version": "1.5.2"}}),
                # 2. auth status
                _proc(
                    0,
                    {
                        "schemaVersion": "2",
                        "ok": True,
                        "data": {
                            "loggedIn": True,
                            "profile": "default",
                            "region": "auto",
                            "environment": "prod",
                            "authMode": "oauth",
                            "version": "1.5.2",
                        },
                    },
                ),
                # 3. auth account
                _proc(
                    0,
                    {
                        "schemaVersion": "2",
                        "ok": True,
                        "data": {"userId": 123, "displayName": "tester", "availableCredits": "1000", "isVip": True},
                    },
                ),
                # 4. model ls --type video
                _proc(0, {"schemaVersion": "2", "ok": True, "data": SAMPLE_MODEL_LS_DATA}),
                # 5. submit_video_job (uses cached models!)
                _proc(
                    0,
                    {
                        "schemaVersion": "2",
                        "ok": True,
                        "data": {
                            "node": {"projectId": "proj-uuid", "nodeId": "node_abc"},
                            "submission": {
                                "submitId": "11111111-2222-3333-4444-555555555555",
                                "state": "accepted",
                                "resources": [{"resourceId": "res-uuid-1"}],
                            },
                            "quote": {"maxCredits": 40, "confirmable": True, "confirmationRequired": False},
                        },
                        "meta": {"requestId": "req-1"},
                    },
                ),
                # 6. query_operation (exit 20 allowed)
                _proc(
                    20,
                    {
                        "schemaVersion": "2",
                        "ok": False,
                        "data": {
                            "operationRef": "11111111-2222-3333-4444-555555555555",
                            "state": "running",
                            "submissionOutcome": "accepted",
                            "resources": [{"resourceId": "res-uuid-1", "state": "running"}],
                        },
                    },
                ),
                # 7. download_resource (contentType omitted as observed in live CLI)
                _proc(
                    0,
                    {
                        "schemaVersion": "2",
                        "ok": True,
                        "data": {
                            "resourceId": "res-uuid-1",
                            "path": str(out_mp4),
                            "size": 4656983,
                            "sha256": "deadbeef",
                        },
                    },
                ),
            ]

            adapter = DreaminaAdapter(cli_path=fake_exe)
            conn = adapter.check_connection()
            self.assertTrue(conn.cli_found)
            self.assertTrue(conn.logged_in)
            self.assertTrue(conn.seedance_available)
            self.assertEqual(conn.version_info.version, "1.5.2")  # type: ignore[union-attr]

            sub = adapter.submit_video_job(
                project_id="proj-uuid",
                prompt="A cute monkey",
                model="seedance2.0",
                submit_id="11111111-2222-3333-4444-555555555555",
                ratio="16:9",
                resolution="720p",
                duration=5,
                approve_yes=True,
            )
            self.assertEqual(sub.node_id, "node_abc")
            self.assertEqual(sub.submit_id, "11111111-2222-3333-4444-555555555555")
            self.assertEqual(sub.resource_ids, ("res-uuid-1",))

            op = adapter.query_operation(
                project_id="proj-uuid",
                submit_id="11111111-2222-3333-4444-555555555555",
            )
            self.assertEqual(op.state, "running")
            self.assertEqual(op.resources[0].resource_id, "res-uuid-1")

            dl = adapter.download_resource(
                project_id="proj-uuid",
                resource_id="res-uuid-1",
                output_path=out_mp4,
            )
            self.assertEqual(dl.size, 4656983)
            self.assertIsNone(dl.content_type)

    @patch("dreamina_controller.adapters.dreamina.process_runner.subprocess.run")
    def test_auth_login_wait_and_logout(self, mock_run) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = Path(tmp) / "dreamina-canvas.exe"
            fake_exe.write_bytes(b"")
            mock_run.side_effect = [
                _proc(
                    0,
                    {
                        "schemaVersion": "2",
                        "ok": True,
                        "data": {
                            "status": "authorization_required",
                            "challenge": {
                                "deviceCode": "dev-123",
                                "userCode": "ABCD-1234",
                                "verificationUri": "https://dreamina.capcut.com/ai-tool/cli-auth-os",
                                "verificationUriComplete": "https://dreamina.capcut.com/ai-tool/cli-auth-os?user_code=ABCD-1234",
                                "pollSeconds": 5,
                            },
                        },
                    },
                ),
                # 40011 returns pending without raising
                _proc(
                    1,
                    {
                        "schemaVersion": "2",
                        "ok": False,
                        "error": {"code": 40011, "message": "Wait budget elapsed"},
                    },
                ),
                _proc(
                    0,
                    {
                        "schemaVersion": "2",
                        "ok": True,
                        "data": {
                            "status": "logged_in",
                            "state": {"loggedIn": True, "credentialStorage": "keyring"},
                            "profile": "default",
                            "region": "auto",
                            "environment": "prod",
                            "authMode": "oauth",
                            "version": "1.5.2",
                        },
                    },
                ),
                _proc(
                    0,
                    {"schemaVersion": "2", "ok": True, "data": {"loggedOut": True}},
                ),
            ]

            adapter = DreaminaAdapter(cli_path=fake_exe)
            login_res = adapter.start_login()
            self.assertEqual(login_res.status, "authorization_required")
            assert login_res.challenge is not None
            self.assertEqual(login_res.challenge.user_code, "ABCD-1234")

            pending_res = adapter.wait_for_login("dev-123", timeout_seconds=5)
            self.assertEqual(pending_res.status, "pending")

            done_res = adapter.wait_for_login("dev-123", timeout_seconds=5)
            self.assertEqual(done_res.status, "logged_in")
            assert done_res.auth_status is not None
            self.assertTrue(done_res.auth_status.logged_in)

            self.assertTrue(adapter.logout())

    @patch("dreamina_controller.adapters.dreamina.process_runner.subprocess.run")
    def test_list_all_video_and_image_models_and_submit_image(self, mock_run) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            fake_exe = Path(tmp) / "dreamina-canvas.exe"
            fake_exe.write_bytes(b"")
            mock_run.side_effect = [
                _proc(0, {"schemaVersion": "2", "ok": True, "data": SAMPLE_MODEL_LS_DATA}),
                _proc(0, {"schemaVersion": "2", "ok": True, "data": SAMPLE_IMAGE_LS_DATA}),
                _proc(
                    0,
                    {
                        "schemaVersion": "2",
                        "ok": True,
                        "data": {
                            "node": {"projectId": "proj-img", "nodeId": "node_img1"},
                            "submission": {
                                "submitId": "11111111-2222-3333-4444-555555555555",
                                "state": "accepted",
                                "resources": [{"resourceId": "res-img-1"}],
                            },
                        },
                    },
                ),
            ]
            adapter = DreaminaAdapter(cli_path=fake_exe)
            # list_video_models returns all account video models (both seedance_2.0 and veo_3.1)
            vids = adapter.list_video_models(only_seedance=False)
            self.assertEqual([m.model for m in vids], ["seedance_2.0", "veo_3.1"])

            imgs = adapter.list_image_models()
            self.assertEqual([m.model for m in imgs], ["seedream_5.5", "dreamina_gpt_image_2_6_flare"])

            res = adapter.submit_image_job(
                project_id="proj-img",
                prompt="A golden monkey portrait",
                model="dreamina_gpt_image_2_6_flare",
                submit_id="11111111-2222-3333-4444-555555555555",
                mode="t2i",
                ratio="16:9",
                resolution="4K",
                quality="xhigh",
                count=2,
                approve_yes=True,
            )
            self.assertEqual(res.node_id, "node_img1")
            cmd_used = mock_run.call_args_list[-1].args[0]
            self.assertIn("--quality", cmd_used)
            self.assertIn("xhigh", cmd_used)
            self.assertIn("--count", cmd_used)
            self.assertIn("2", cmd_used)


if __name__ == "__main__":
    unittest.main()
