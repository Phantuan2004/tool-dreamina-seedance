"""High-level facade adapter for Dreamina Canvas CLI."""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from dreamina_controller.adapters.dreamina.capability import (
    VideoModelSpec,
    parse_image_models,
    parse_video_models,
    validate_image_request,
    validate_video_request,
)
from dreamina_controller.adapters.dreamina.detector import (
    detect_cli_executable,
    get_cli_version,
)
from dreamina_controller.adapters.dreamina.errors import (
    CliAuthRequiredError,
    CliInvalidInputError,
    DreaminaCliError,
)
from dreamina_controller.adapters.dreamina.output_parser import (
    AccountInfo,
    AuthChallenge,
    AuthLoginResult,
    AuthStatus,
    CanvasInfo,
    CliVersionInfo,
    DownloadResult,
    OperationStatus,
    QuoteInfo,
    SubmissionResult,
    UploadedResource,
    parse_account_info,
    parse_auth_login_result,
    parse_auth_logout_result,
    parse_auth_status,
    parse_canvas_info,
    parse_download_result,
    parse_envelope,
    parse_operation_status,
    parse_quote_info,
    parse_submission_result,
    parse_uploaded_resource,
    raise_for_error,
)
from dreamina_controller.adapters.dreamina.process_runner import ProcessRunner
from dreamina_controller.core.logger import get_logger


logger = get_logger("adapters.dreamina.adapter")


@dataclass(frozen=True, slots=True)
class ConnectionStatus:
    """Aggregated CLI installation, version, and authentication status."""

    cli_found: bool
    executable_path: str | None
    version_info: CliVersionInfo | None
    logged_in: bool
    auth_status: AuthStatus | None
    account_info: AccountInfo | None = None
    seedance_available: bool = False
    error_message: str | None = None


class DreaminaAdapter:
    """Application-facing gateway over dreamina-canvas.exe."""

    def __init__(
        self,
        *,
        cli_path: str | Path | None = None,
        profile: str = "default",
        timeout_seconds: int = 120,
        download_timeout_seconds: int = 300,
    ) -> None:
        self._explicit_cli_path = cli_path
        self._profile = profile
        self._timeout_seconds = timeout_seconds
        self._download_timeout_seconds = download_timeout_seconds
        self._lock = threading.RLock()
        self._executable: Path | None = None
        self._video_cache: list[VideoModelSpec] | None = None
        self._image_cache: list[VideoModelSpec] | None = None

    def set_cli_path(self, cli_path: str | Path | None) -> None:
        """Update configured CLI path and clear cached executable/capabilities."""
        with self._lock:
            self._explicit_cli_path = cli_path
            self._executable = None
            self._video_cache = None
            self._image_cache = None

    def get_executable(self) -> Path:
        """Resolve and cache the dreamina-canvas.exe path."""
        with self._lock:
            if self._executable is None:
                self._executable = detect_cli_executable(self._explicit_cli_path)
            return self._executable

    def _runner(self, *, timeout_seconds: int | None = None) -> ProcessRunner:
        return ProcessRunner(
            self.get_executable(),
            profile=self._profile,
            default_timeout_seconds=timeout_seconds or self._timeout_seconds,
        )

    def _invoke(
        self,
        args: Sequence[str],
        *,
        timeout_seconds: int | None = None,
        allow_incomplete: bool = False,
    ):
        runner = self._runner(timeout_seconds=timeout_seconds)
        exec_res = runner.run(args, timeout_seconds=timeout_seconds)
        envelope = parse_envelope(exec_res)
        raise_for_error(exec_res, envelope, allow_incomplete=allow_incomplete)
        return envelope

    def get_version(self) -> CliVersionInfo:
        return get_cli_version(self.get_executable(), profile=self._profile)

    def get_auth_status(self) -> AuthStatus:
        env = self._invoke(["auth", "status"], timeout_seconds=30)
        return parse_auth_status(env.data)

    def start_login(self, *, force: bool = False, no_browser: bool = False) -> AuthLoginResult:
        """Start official OAuth device authorization flow via Dreamina CLI."""
        args = ["auth", "login"]
        if force:
            args.append("--force")
        if no_browser:
            args.append("--no-browser")
        env = self._invoke(args, timeout_seconds=30)
        return parse_auth_login_result(env.data)

    def wait_for_login(self, device_code: str, *, timeout_seconds: int = 15) -> AuthLoginResult:
        """Poll `auth wait` for up to timeout_seconds; returns pending if code 40011."""
        if not device_code.strip():
            raise CliInvalidInputError("device_code is required for auth wait.")
        cli_timeout = max(5, int(timeout_seconds))
        runner = self._runner(timeout_seconds=cli_timeout + 15)
        exec_res = runner.run(
            ["auth", "wait", "--device-code", device_code, "--timeout", f"{cli_timeout}s"],
            timeout_seconds=cli_timeout + 15,
        )
        envelope = parse_envelope(exec_res)
        if not envelope.ok and envelope.error.get("code") == 40011:
            return AuthLoginResult(status="pending")
        raise_for_error(exec_res, envelope)
        with self._lock:
            self._video_cache = None
            self._image_cache = None
        return parse_auth_login_result(envelope.data)

    def logout(self) -> bool:
        """Sign out of the current CLI profile using official `auth logout`."""
        env = self._invoke(["auth", "logout"], timeout_seconds=30)
        with self._lock:
            self._video_cache = None
            self._image_cache = None
        return parse_auth_logout_result(env.data)

    def get_account(self) -> AccountInfo:
        env = self._invoke(["auth", "account"], timeout_seconds=30)
        return parse_account_info(env.data)

    def check_connection(self, *, verify_server_account: bool = True) -> ConnectionStatus:
        """Inspect CLI detection, version, login state, and Seedance capability safely."""
        try:
            exe = self.get_executable()
        except DreaminaCliError as exc:
            return ConnectionStatus(
                cli_found=False,
                executable_path=None,
                version_info=None,
                logged_in=False,
                auth_status=None,
                error_message=exc.message,
            )

        try:
            version_info = get_cli_version(exe, profile=self._profile)
            auth_status = self.get_auth_status()
        except DreaminaCliError as exc:
            return ConnectionStatus(
                cli_found=True,
                executable_path=str(exe),
                version_info=None,
                logged_in=False,
                auth_status=None,
                error_message=exc.message,
            )

        if not auth_status.logged_in:
            return ConnectionStatus(
                cli_found=True,
                executable_path=str(exe),
                version_info=version_info,
                logged_in=False,
                auth_status=auth_status,
                error_message="Dreamina CLI is not logged in. Run 'dreamina-canvas auth login'.",
            )

        account: AccountInfo | None = None
        seedance_ok = False
        if verify_server_account:
            try:
                account = self.get_account()
                models = self.list_seedance_models()
                seedance_ok = len(models) > 0
            except CliAuthRequiredError as exc:
                return ConnectionStatus(
                    cli_found=True,
                    executable_path=str(exe),
                    version_info=version_info,
                    logged_in=False,
                    auth_status=auth_status,
                    error_message=exc.message,
                )
            except DreaminaCliError as exc:
                return ConnectionStatus(
                    cli_found=True,
                    executable_path=str(exe),
                    version_info=version_info,
                    logged_in=True,
                    auth_status=auth_status,
                    account_info=account,
                    seedance_available=False,
                    error_message=exc.message,
                )

        return ConnectionStatus(
            cli_found=True,
            executable_path=str(exe),
            version_info=version_info,
            logged_in=True,
            auth_status=auth_status,
            account_info=account,
            seedance_available=seedance_ok,
        )

    def list_video_models(
        self,
        *,
        refresh: bool = False,
        only_seedance: bool = False,
    ) -> list[VideoModelSpec]:
        """Fetch and cache video models available to the signed-in account."""
        with self._lock:
            if self._video_cache is not None and not refresh:
                cached = list(self._video_cache)
                return [m for m in cached if not only_seedance or "seedance" in m.model.lower() or "seedance" in m.display_name.lower()]
        args = ["model", "ls", "--type", "video"]
        if refresh:
            args.append("--refresh")
        env = self._invoke(args, timeout_seconds=60)
        all_models = parse_video_models(env.data, only_seedance=False)
        # Put Seedance models first while preserving all account-available models.
        all_models.sort(key=lambda m: (0 if "seedance" in m.model.lower() else 1, m.display_name.lower()))
        with self._lock:
            self._video_cache = all_models
        if only_seedance:
            return [m for m in all_models if "seedance" in m.model.lower() or "seedance" in m.display_name.lower()]
        return list(all_models)

    def list_seedance_models(self, *, refresh: bool = False) -> list[VideoModelSpec]:
        """Fetch and cache Seedance video models supported by the CLI."""
        return self.list_video_models(refresh=refresh, only_seedance=True)

    def list_image_models(self, *, refresh: bool = False) -> list[VideoModelSpec]:
        """Fetch and cache image models available to the signed-in account."""
        with self._lock:
            if self._image_cache is not None and not refresh:
                return list(self._image_cache)
        args = ["model", "ls", "--type", "image"]
        if refresh:
            args.append("--refresh")
        env = self._invoke(args, timeout_seconds=60)
        models = parse_image_models(env.data)
        models.sort(key=lambda m: (0 if "seedream" in m.model.lower() else 1, m.display_name.lower()))
        with self._lock:
            self._image_cache = models
        return list(models)

    def get_model_spec(
        self,
        model_name: str,
        *,
        media_type: str = "video",
        refresh: bool = False,
    ) -> VideoModelSpec:
        """Resolve a video or image model spec by canonical ID or alias."""
        models = (
            self.list_image_models(refresh=refresh)
            if media_type == "image"
            else self.list_video_models(refresh=refresh, only_seedance=False)
        )
        needle = model_name.strip().lower()
        for spec in models:
            if spec.model.lower() == needle or any(a.lower() == needle for a in spec.aliases):
                return spec
        raise CliInvalidInputError(f"Unknown or unsupported {media_type} model: '{model_name}'")

    def list_canvases(self) -> list[CanvasInfo]:
        env = self._invoke(["canvas", "ls"], timeout_seconds=30)
        return [parse_canvas_info(item) for item in (env.data.get("items") or ())]

    def create_canvas(self, name: str, *, project_uuid: str | None = None) -> CanvasInfo:
        args = ["canvas", "create", name]
        if project_uuid:
            args.extend(["--project-id", project_uuid])
        env = self._invoke(args, timeout_seconds=30)
        return parse_canvas_info(env.data["project"])

    def upload_image(
        self,
        project_id: str,
        file_path: Path | str,
        *,
        resource_id: str | None = None,
    ) -> UploadedResource:
        path = Path(file_path)
        if not path.is_file():
            raise CliInvalidInputError(f"Reference image file does not exist: {path}")
        args = [
            "resource",
            "upload",
            "--project-id",
            project_id,
            "--file",
            str(path),
            "--type",
            "image",
        ]
        if resource_id:
            args.extend(["--resource-id", resource_id])
        env = self._invoke(args, timeout_seconds=120)
        return parse_uploaded_resource(env.data)

    def save_video_node(
        self,
        *,
        project_id: str,
        prompt: str,
        model: str,
        mode: str = "t2v",
        ratio: str = "16:9",
        resolution: str = "720p",
        duration: int = 5,
        count: int = 1,
        reference_resource_ids: Sequence[str] = (),
        title: str | None = None,
        node_id: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """Save a video generation node draft without running or charging credits."""
        spec = self.get_model_spec(model)
        validated = validate_video_request(
            spec,
            mode=mode,
            prompt=prompt,
            ratio=ratio,
            resolution=resolution,
            duration=duration,
            count=count,
            image_ref_count=len(reference_resource_ids),
        )
        args = self._build_video_node_args(
            project_id=project_id,
            model=validated.model,
            mode=validated.mode,
            prompt=validated.prompt,
            ratio=validated.ratio,
            resolution=validated.resolution,
            duration=validated.duration,
            count=validated.count,
            reference_resource_ids=reference_resource_ids,
            title=title,
            node_id=node_id,
        )
        env = self._invoke(args)
        saved_node = env.data.get("node") or {}
        return str(saved_node["nodeId"]), env.data

    def quote_nodes(self, project_id: str, node_ids: Sequence[str]) -> QuoteInfo:
        if not node_ids:
            raise CliInvalidInputError("At least one node_id is required to quote.")
        args = ["node", "quote", "--project-id", project_id]
        for nid in node_ids:
            args.extend(["--node-id", nid])
        env = self._invoke(args, timeout_seconds=60)
        return parse_quote_info(env.data)

    def submit_video_job(
        self,
        *,
        project_id: str,
        prompt: str,
        model: str,
        submit_id: str,
        mode: str = "t2v",
        ratio: str = "16:9",
        resolution: str = "720p",
        duration: int = 5,
        count: int = 1,
        reference_resource_ids: Sequence[str] = (),
        title: str | None = None,
        node_id: str | None = None,
        credit_ceiling: int | None = None,
        approve_yes: bool = False,
    ) -> SubmissionResult:
        """Create and submit a video generation node using a client-supplied submit_id."""
        if not submit_id:
            raise CliInvalidInputError("submit_id must be a non-empty UUID for idempotency.")
        # Validate UUID shape early before invoking CLI.
        uuid.UUID(submit_id)

        spec = self.get_model_spec(model)
        validated = validate_video_request(
            spec,
            mode=mode,
            prompt=prompt,
            ratio=ratio,
            resolution=resolution,
            duration=duration,
            count=count,
            image_ref_count=len(reference_resource_ids),
        )
        args = self._build_video_node_args(
            project_id=project_id,
            model=validated.model,
            mode=validated.mode,
            prompt=validated.prompt,
            ratio=validated.ratio,
            resolution=validated.resolution,
            duration=validated.duration,
            count=validated.count,
            reference_resource_ids=reference_resource_ids,
            title=title,
            node_id=node_id,
        )
        args.extend(["--submit-id", submit_id, "--run"])
        if credit_ceiling is not None:
            args.extend(["--credit-ceiling", str(credit_ceiling)])
        elif approve_yes:
            args.append("--yes")

        env = self._invoke(args, timeout_seconds=self._timeout_seconds)
        return parse_submission_result(env, project_id=project_id, fallback_submit_id=submit_id)

    def submit_image_job(
        self,
        *,
        project_id: str,
        prompt: str,
        model: str,
        submit_id: str,
        mode: str = "t2i",
        ratio: str = "1:1",
        resolution: str = "2K",
        quality: str | None = None,
        background: str | None = None,
        count: int = 1,
        reference_resource_ids: Sequence[str] = (),
        title: str | None = None,
        node_id: str | None = None,
        credit_ceiling: int | None = None,
        approve_yes: bool = False,
    ) -> SubmissionResult:
        """Create and submit an image generation node using a client-supplied submit_id."""
        if not submit_id:
            raise CliInvalidInputError("submit_id must be a non-empty UUID for idempotency.")
        uuid.UUID(submit_id)

        spec = self.get_model_spec(model, media_type="image")
        validated = validate_image_request(
            spec,
            mode=mode,
            prompt=prompt,
            ratio=ratio,
            resolution=resolution,
            quality=quality,
            background=background,
            count=count,
            image_ref_count=len(reference_resource_ids),
        )
        args = self._build_image_node_args(
            project_id=project_id,
            model=validated.model,
            mode=validated.mode,
            prompt=validated.prompt,
            ratio=validated.ratio,
            resolution=validated.resolution,
            quality=validated.quality,
            background=validated.background,
            count=validated.count,
            reference_resource_ids=reference_resource_ids,
            title=title,
            node_id=node_id,
        )
        args.extend(["--submit-id", submit_id, "--run"])
        if credit_ceiling is not None:
            args.extend(["--credit-ceiling", str(credit_ceiling)])
        elif approve_yes:
            args.append("--yes")

        env = self._invoke(args, timeout_seconds=self._timeout_seconds)
        return parse_submission_result(env, project_id=project_id, fallback_submit_id=submit_id)

    def run_existing_node(
        self,
        *,
        project_id: str,
        node_id: str,
        submit_id: str,
        credit_token: str | None = None,
    ) -> SubmissionResult:
        """Run an already-saved node with its original submit_id."""
        uuid.UUID(submit_id)
        args = [
            "node",
            "run",
            "--project-id",
            project_id,
            "--node-id",
            node_id,
            "--submit-id",
            submit_id,
        ]
        if credit_token:
            args.extend(["--credit-token", credit_token])
        env = self._invoke(args, timeout_seconds=self._timeout_seconds)
        items = env.data.get("items") or []
        first = items[0] if items else {}
        return SubmissionResult(
            project_id=project_id,
            node_id=first.get("nodeId") or node_id,
            submit_id=str(first.get("submitId") or submit_id),
            state=str(first.get("state") or "unknown"),
            request_id=env.meta.get("requestId"),
        )

    def query_operation(self, *, project_id: str, submit_id: str) -> OperationStatus:
        """Query single-shot status for a previously submitted operationRef / submitId."""
        env = self._invoke(
            ["operation", "status", submit_id, "--project-id", project_id],
            timeout_seconds=60,
            allow_incomplete=True,
        )
        return parse_operation_status(env.data)

    def download_resource(
        self,
        *,
        project_id: str,
        resource_id: str,
        output_path: Path | str,
    ) -> DownloadResult:
        """Download a completed resource to an explicit file path."""
        dest = Path(output_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        env = self._invoke(
            [
                "resource",
                "download",
                resource_id,
                "--project-id",
                project_id,
                "--output",
                str(dest),
            ],
            timeout_seconds=self._download_timeout_seconds,
        )
        return parse_download_result(env.data)

    def get_resource(self, *, project_id: str, resource_id: str) -> dict[str, Any]:
        """Inspect remote resource metadata and status."""
        env = self._invoke(
            ["resource", "get", resource_id, "--project-id", project_id],
            timeout_seconds=60,
        )
        return env.data

    @staticmethod
    def _build_image_node_args(
        *,
        project_id: str,
        model: str,
        mode: str,
        prompt: str,
        ratio: str,
        resolution: str,
        quality: str | None,
        background: str | None,
        count: int,
        reference_resource_ids: Sequence[str],
        title: str | None,
        node_id: str | None,
    ) -> list[str]:
        args = [
            "node",
            "create",
            "image",
            "--project-id",
            project_id,
            "--mode",
            mode,
            "--model",
            model,
            "--ratio",
            ratio,
            "--resolution",
            resolution,
            "--count",
            str(count),
            "--prompt",
            prompt,
        ]
        if quality:
            args.extend(["--quality", quality])
        if background:
            args.extend(["--background", background])
        if title:
            args.extend(["--title", title])
        if node_id:
            args.extend(["--node-id", node_id])
        for res_id in reference_resource_ids:
            ref_val = res_id if ":" in res_id else f"res:{res_id}"
            args.extend(["--ref", ref_val])
        return args

    @staticmethod
    def _build_video_node_args(
        *,
        project_id: str,
        model: str,
        mode: str,
        prompt: str,
        ratio: str,
        resolution: str,
        duration: int,
        count: int,
        reference_resource_ids: Sequence[str],
        title: str | None,
        node_id: str | None,
    ) -> list[str]:
        args = [
            "node",
            "create",
            "video",
            "--project-id",
            project_id,
            "--mode",
            mode,
            "--model",
            model,
            "--ratio",
            ratio,
            "--resolution",
            resolution,
            "--duration",
            str(duration),
            "--count",
            str(count),
            "--prompt",
            prompt,
        ]
        if title:
            args.extend(["--title", title])
        if node_id:
            args.extend(["--node-id", node_id])
        for res_id in reference_resource_ids:
            ref_val = res_id if ":" in res_id else f"res:{res_id}"
            args.extend(["--ref", ref_val])
        return args
