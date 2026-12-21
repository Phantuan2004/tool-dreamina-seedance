"""Milestone 1 Proof-of-Concept for Dreamina Canvas CLI (Seedance video)."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


EXIT_SUCCESS = 0
EXIT_GENERAL_ERROR = 1
EXIT_INVALID_INPUT = 2
EXIT_CONFIRMATION_REQUIRED = 10
EXIT_LOGIN_REQUIRED = 11
EXIT_POLICY_BLOCK = 13
EXIT_INCOMPLETE_OPERATION = 20


class CliError(RuntimeError):
    """Structured error raised when a Dreamina CLI invocation fails."""

    def __init__(
        self,
        message: str,
        *,
        exit_code: int | None = None,
        error_code: int | None = None,
        payload: dict[str, Any] | None = None,
        stderr: str = "",
    ) -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.error_code = error_code
        self.payload = payload or {}
        self.stderr = stderr


@dataclass(slots=True)
class CliResult:
    """Parsed JSON envelope returned by dreamina-canvas."""

    exit_code: int
    ok: bool
    data: dict[str, Any]
    error: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)
    raw_payload: dict[str, Any] = field(default_factory=dict)
    stderr: str = ""


def find_dreamina_cli(explicit_path: str | None = None) -> Path:
    """Locate dreamina-canvas.exe via explicit path, PATH, or default user bin."""
    if explicit_path:
        candidate = Path(explicit_path)
        if candidate.is_file():
            return candidate
        raise CliError(f"Dreamina CLI not found at explicit path: {candidate}")

    which_hit = shutil.which("dreamina-canvas") or shutil.which("dreamina-canvas.exe")
    if which_hit:
        return Path(which_hit)

    default_win = Path(os.environ.get("USERPROFILE", "")) / "bin" / "dreamina-canvas.exe"
    if default_win.is_file():
        return default_win

    raise CliError("dreamina-canvas.exe is not installed or not found in PATH.")


def find_ffprobe(explicit_path: str | None = None) -> Path | None:
    """Locate ffprobe executable if available."""
    if explicit_path:
        p = Path(explicit_path)
        return p if p.is_file() else None
    hit = shutil.which("ffprobe") or shutil.which("ffprobe.exe")
    return Path(hit) if hit else None


class DreaminaCliPoC:
    """Minimal PoC wrapper over dreamina-canvas.exe using JSON output."""

    def __init__(self, cli_path: Path, profile: str = "default") -> None:
        self.cli_path = cli_path
        self.profile = profile

    def run_json(
        self,
        args: list[str],
        *,
        timeout_seconds: int = 120,
        allow_exit_codes: tuple[int, ...] = (0,),
    ) -> CliResult:
        """Execute dreamina-canvas with --format json --non-interactive."""
        cmd = [
            str(self.cli_path),
            "--format",
            "json",
            "--non-interactive",
            "--profile",
            self.profile,
            *args,
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_seconds,
                check=False,
            )
        except FileNotFoundError as exc:
            raise CliError(f"Executable missing: {self.cli_path}") from exc
        except subprocess.TimeoutExpired as exc:
            raise CliError(f"CLI command timed out after {timeout_seconds}s: {' '.join(args)}") from exc

        stdout = (proc.stdout or "").strip()
        stderr = (proc.stderr or "").strip()

        payload: dict[str, Any] = {}
        if stdout:
            # Parse the last non-empty JSON line in case extra lines precede the envelope.
            for line in reversed(stdout.splitlines()):
                line = line.strip()
                if line.startswith("{"):
                    try:
                        payload = json.loads(line)
                        break
                    except json.JSONDecodeError:
                        continue
            if not payload:
                try:
                    payload = json.loads(stdout)
                except json.JSONDecodeError as exc:
                    raise CliError(
                        f"Invalid JSON from CLI (exit={proc.returncode}): {stdout[:300]}",
                        exit_code=proc.returncode,
                        stderr=stderr,
                    ) from exc

        result = CliResult(
            exit_code=proc.returncode,
            ok=bool(payload.get("ok", False)),
            data=payload.get("data") or {},
            error=payload.get("error") or {},
            meta=payload.get("meta") or {},
            raw_payload=payload,
            stderr=stderr,
        )

        if proc.returncode not in allow_exit_codes:
            err_msg = result.error.get("message") or stderr or f"CLI exited with code {proc.returncode}"
            raise CliError(
                err_msg,
                exit_code=proc.returncode,
                error_code=result.error.get("code"),
                payload=payload,
                stderr=stderr,
            )

        return result

    def version(self) -> dict[str, Any]:
        return self.run_json(["version"]).data

    def auth_status(self) -> dict[str, Any]:
        return self.run_json(["auth", "status"]).data

    def auth_account(self) -> dict[str, Any]:
        return self.run_json(["auth", "account"]).data

    def list_seedance_models(self) -> list[dict[str, Any]]:
        data = self.run_json(["model", "ls", "--type", "video"]).data
        items = data.get("items") or []
        return [
            item
            for item in items
            if "seedance" in str(item.get("model", "")).lower()
            or "seedance" in str(item.get("displayName", "")).lower()
        ]

    def create_canvas(self, name: str) -> dict[str, Any]:
        return self.run_json(["canvas", "create", name]).data

    def dry_run_video(
        self,
        *,
        project_id: str,
        prompt: str,
        model: str = "seedance_2.0_fast",
        ratio: str = "16:9",
        resolution: str = "480p",
        duration: int = 4,
    ) -> dict[str, Any]:
        return self.run_json(
            [
                "node",
                "create",
                "video",
                "--project-id",
                project_id,
                "--mode",
                "t2v",
                "--model",
                model,
                "--ratio",
                ratio,
                "--resolution",
                resolution,
                "--duration",
                str(duration),
                "--count",
                "1",
                "--prompt",
                prompt,
                "--run",
                "--dry-run",
            ]
        ).data

    def submit_video_t2v(
        self,
        *,
        project_id: str,
        prompt: str,
        model: str = "seedance_2.0_fast",
        ratio: str = "16:9",
        resolution: str = "480p",
        duration: int = 4,
        title: str = "PoC Scene 001",
        submit_id: str | None = None,
        credit_ceiling: int | None = None,
        approve_yes: bool = False,
    ) -> dict[str, Any]:
        """Create and submit a video node with a pre-generated submit_id for idempotency."""
        chosen_submit_id = submit_id or str(uuid.uuid4())
        args = [
            "node",
            "create",
            "video",
            "--project-id",
            project_id,
            "--mode",
            "t2v",
            "--model",
            model,
            "--ratio",
            ratio,
            "--resolution",
            resolution,
            "--duration",
            str(duration),
            "--count",
            "1",
            "--prompt",
            prompt,
            "--title",
            title,
            "--submit-id",
            chosen_submit_id,
            "--run",
        ]
        if credit_ceiling is not None:
            args.extend(["--credit-ceiling", str(credit_ceiling)])
        elif approve_yes:
            args.append("--yes")

        res = self.run_json(
            args,
            timeout_seconds=120,
            allow_exit_codes=(EXIT_SUCCESS, EXIT_CONFIRMATION_REQUIRED),
        )
        if res.exit_code == EXIT_CONFIRMATION_REQUIRED:
            raise CliError(
                "Credit confirmation required before execution.",
                exit_code=res.exit_code,
                error_code=res.error.get("code"),
                payload=res.raw_payload,
            )

        submission = res.data.get("submission") or {}
        node = res.data.get("node") or {}
        return {
            "projectId": project_id,
            "nodeId": node.get("nodeId"),
            "submitId": submission.get("submitId") or chosen_submit_id,
            "submissionState": submission.get("state"),
            "quote": res.data.get("quote"),
            "raw": res.data,
        }

    def query_operation_status(self, *, project_id: str, submit_id: str) -> CliResult:
        return self.run_json(
            ["operation", "status", submit_id, "--project-id", project_id],
            allow_exit_codes=(EXIT_SUCCESS, EXIT_INCOMPLETE_OPERATION),
        )

    def poll_until_done(
        self,
        *,
        project_id: str,
        submit_id: str,
        poll_interval_seconds: float = 5.0,
        max_wait_seconds: float = 600.0,
    ) -> dict[str, Any]:
        """Poll operation status until a terminal resource state is observed."""
        deadline = time.monotonic() + max_wait_seconds
        last_snapshot: str | None = None
        while True:
            res = self.query_operation_status(project_id=project_id, submit_id=submit_id)
            data = res.data
            state = str(data.get("state") or "").lower()
            resources = data.get("resources") or []
            snapshot = json.dumps({"state": data.get("state"), "submissionOutcome": data.get("submissionOutcome"), "resources": resources}, ensure_ascii=False)
            if snapshot != last_snapshot:
                print(f"[poll] {snapshot}", flush=True)
                last_snapshot = snapshot

            if resources:
                states = [str(r.get("state") or "").lower() for r in resources]
                if any(s in {"failed", "error", "rejected", "canceled", "cancelled"} for s in states):
                    raise CliError(
                        f"Generation failed on server: {resources}",
                        exit_code=res.exit_code,
                        payload=res.raw_payload,
                    )
                if all(s in {"succeeded", "success", "completed"} for s in states):
                    return data

            if state in {"failed", "error", "rejected", "canceled", "cancelled"}:
                raise CliError(
                    f"Operation terminated with state={state}",
                    exit_code=res.exit_code,
                    payload=res.raw_payload,
                )

            if time.monotonic() >= deadline:
                raise CliError(
                    f"Timed out waiting for submitId={submit_id}",
                    exit_code=EXIT_INCOMPLETE_OPERATION,
                    payload=res.raw_payload,
                )
            time.sleep(poll_interval_seconds)

    def download_resource(
        self,
        *,
        project_id: str,
        resource_id: str,
        output_path: Path,
    ) -> dict[str, Any]:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        return self.run_json(
            [
                "resource",
                "download",
                resource_id,
                "--project-id",
                project_id,
                "--output",
                str(output_path),
            ],
            timeout_seconds=300,
        ).data


def probe_video_file(file_path: Path, ffprobe_path: Path | None = None) -> dict[str, Any]:
    """Verify downloaded video file exists, is non-empty, and inspect with ffprobe if present."""
    if not file_path.is_file():
        raise CliError(f"Downloaded file does not exist: {file_path}")
    size = file_path.stat().st_size
    if size <= 0:
        raise CliError(f"Downloaded file is empty (0 bytes): {file_path}")

    probe_bin = ffprobe_path or find_ffprobe()
    if probe_bin is None:
        return {"verified": False, "reason": "ffprobe_not_found", "size": size}

    proc = subprocess.run(
        [
            str(probe_bin),
            "-v",
            "error",
            "-show_entries",
            "format=format_name,duration,size:stream=codec_type,codec_name,width,height",
            "-of",
            "json",
            str(file_path),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        raise CliError(f"ffprobe failed on {file_path}: {proc.stderr}")

    info = json.loads(proc.stdout)
    streams = info.get("streams") or []
    has_video = any(s.get("codec_type") == "video" for s in streams)
    if not has_video:
        raise CliError(f"No video stream detected in {file_path}")
    return {"verified": True, "size": size, "probe": info}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dreamina CLI Milestone 1 PoC")
    parser.add_argument("--cli-path", default=None, help="Optional path to dreamina-canvas.exe")
    parser.add_argument(
        "--mode",
        choices=("check", "live"),
        default="check",
        help="'check' runs non-spending discovery + dry-run; 'live' executes a real Seedance job",
    )
    parser.add_argument(
        "--confirm-spend",
        action="store_true",
        help="Required safety flag with --mode live to authorize spending credits",
    )
    parser.add_argument("--model", default="seedance_2.0_fast", help="Canonical Seedance model ID")
    parser.add_argument("--prompt", default="A cute monkey walking in a sunlit bamboo forest", help="Test prompt")
    parser.add_argument("--resolution", default="480p", help="Target resolution")
    parser.add_argument("--duration", type=int, default=4, help="Duration in seconds")
    parser.add_argument("--credit-ceiling", type=int, default=None, help="Optional credit ceiling")
    parser.add_argument("--output", default="prototype/output/scene_001.mp4", help="Output video path")
    args = parser.parse_args(argv)

    cli_path = find_dreamina_cli(args.cli_path)
    client = DreaminaCliPoC(cli_path)

    version_info = client.version()
    auth_info = client.auth_status()
    if not auth_info.get("loggedIn"):
        print(json.dumps({"ok": False, "stage": "auth_status", "detail": auth_info}, indent=2))
        return 11

    account_info = client.auth_account()
    seedance_models = client.list_seedance_models()
    dry_run_plan = client.dry_run_video(
        project_id=str(uuid.uuid4()),
        prompt=args.prompt,
        model=args.model,
        resolution=args.resolution,
        duration=args.duration,
    )

    summary: dict[str, Any] = {
        "cliPath": str(cli_path),
        "version": version_info.get("version"),
        "loggedIn": auth_info.get("loggedIn"),
        "account": {
            "displayName": account_info.get("displayName"),
            "availableCredits": account_info.get("availableCredits"),
            "vipLevel": account_info.get("vipLevel"),
        },
        "seedanceModels": [m.get("model") for m in seedance_models],
        "dryRunSteps": dry_run_plan.get("plan", {}).get("steps"),
    }

    if args.mode == "check":
        print(json.dumps(summary, indent=2, ensure_ascii=False))
        return 0

    if not args.confirm_spend:
        print("Refusing --mode live without --confirm-spend safety flag.", file=sys.stderr)
        return 2

    canvas_res = client.create_canvas("DreaminaController_M1_PoC")
    project_id = canvas_res["project"]["projectId"]

    submit_res = client.submit_video_t2v(
        project_id=project_id,
        prompt=args.prompt,
        model=args.model,
        resolution=args.resolution,
        duration=args.duration,
        credit_ceiling=args.credit_ceiling,
        approve_yes=(args.credit_ceiling is None),
    )
    print("Submitted:", json.dumps(submit_res, indent=2, ensure_ascii=False))

    terminal = client.poll_until_done(
        project_id=project_id,
        submit_id=submit_res["submitId"],
        poll_interval_seconds=5.0,
        max_wait_seconds=600.0,
    )
    print("Terminal operation:", json.dumps(terminal, indent=2, ensure_ascii=False))

    resource_id = terminal["resources"][0]["resourceId"]
    out_path = Path(args.output)
    dl = client.download_resource(project_id=project_id, resource_id=resource_id, output_path=out_path)
    probe = probe_video_file(out_path)
    print("Download & Probe:", json.dumps({"download": dl, "probe": probe}, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
