"""Dreamina Canvas CLI adapter package."""

from dreamina_controller.adapters.dreamina.adapter import ConnectionStatus, DreaminaAdapter
from dreamina_controller.adapters.dreamina.capability import (
    VideoModelSpec,
    VideoModeSpec,
    ValidatedVideoRequest,
    parse_video_models,
    validate_video_request,
)
from dreamina_controller.adapters.dreamina.detector import (
    detect_cli_executable,
    get_cli_version,
)
from dreamina_controller.adapters.dreamina.errors import (
    CliAuthRequiredError,
    CliConfirmationRequiredError,
    CliDiagnostic,
    CliExecutionError,
    CliIncompleteOperationError,
    CliInvalidInputError,
    CliNotFoundError,
    CliOutputParseError,
    CliPolicyBlockedError,
    CliTimeoutError,
    DreaminaCliError,
)
from dreamina_controller.adapters.dreamina.output_parser import (
    AccountInfo,
    AuthChallenge,
    AuthLoginResult,
    AuthStatus,
    CanvasInfo,
    CliEnvelope,
    CliVersionInfo,
    DownloadResult,
    OperationResource,
    OperationStatus,
    QuoteInfo,
    SubmissionResult,
    UploadedResource,
)
from dreamina_controller.adapters.dreamina.process_runner import (
    ProcessExecutionResult,
    ProcessRunner,
)

__all__ = [
    "AccountInfo",
    "AuthChallenge",
    "AuthLoginResult",
    "AuthStatus",
    "CanvasInfo",
    "CliAuthRequiredError",
    "CliConfirmationRequiredError",
    "CliDiagnostic",
    "CliEnvelope",
    "CliExecutionError",
    "CliIncompleteOperationError",
    "CliInvalidInputError",
    "CliNotFoundError",
    "CliOutputParseError",
    "CliPolicyBlockedError",
    "CliTimeoutError",
    "CliVersionInfo",
    "ConnectionStatus",
    "DownloadResult",
    "DreaminaAdapter",
    "DreaminaCliError",
    "OperationResource",
    "OperationStatus",
    "ProcessExecutionResult",
    "ProcessRunner",
    "QuoteInfo",
    "SubmissionResult",
    "UploadedResource",
    "ValidatedVideoRequest",
    "VideoModeSpec",
    "VideoModelSpec",
    "detect_cli_executable",
    "get_cli_version",
    "parse_video_models",
    "validate_video_request",
]
