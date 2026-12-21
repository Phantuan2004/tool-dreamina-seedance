"""Typed exceptions for the Dreamina CLI adapter."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class CliDiagnostic:
    """Single diagnostic detail returned by dreamina-canvas."""

    detail: str
    suggestion: str | None = None


class DreaminaCliError(RuntimeError):
    """Base error for Dreamina CLI adapter failures."""

    def __init__(
        self,
        message: str,
        *,
        exit_code: int | None = None,
        error_code: int | None = None,
        reason: str | None = None,
        diagnostics: tuple[CliDiagnostic, ...] = (),
        request_id: str | None = None,
        operation_ref: str | None = None,
        raw_payload: dict[str, Any] | None = None,
        stderr: str = "",
    ) -> None:
        super().__init__(message)
        self.message = message
        self.exit_code = exit_code
        self.error_code = error_code
        self.reason = reason
        self.diagnostics = diagnostics
        self.request_id = request_id
        self.operation_ref = operation_ref
        self.raw_payload = raw_payload or {}
        self.stderr = stderr


class CliNotFoundError(DreaminaCliError):
    """Raised when dreamina-canvas executable cannot be located."""


class CliTimeoutError(DreaminaCliError):
    """Raised when a CLI subprocess exceeds its execution timeout."""


class CliOutputParseError(DreaminaCliError):
    """Raised when CLI stdout cannot be parsed as a valid JSON envelope."""


class CliAuthRequiredError(DreaminaCliError):
    """Raised when CLI is not signed in or credentials expired (exit 11 / code 3)."""


class CliInvalidInputError(DreaminaCliError):
    """Raised when local validation or CLI parameter validation fails (exit 2)."""


class CliConfirmationRequiredError(DreaminaCliError):
    """Raised when server credit approval is required before run (exit 10 / code 40018)."""

    def __init__(
        self,
        message: str,
        *,
        minimum_credit_ceiling: int | None = None,
        confirmation_reason: str | None = None,
        partial_items: tuple[dict[str, Any], ...] = (),
        **kwargs: Any,
    ) -> None:
        super().__init__(message, **kwargs)
        self.minimum_credit_ceiling = minimum_credit_ceiling
        self.confirmation_reason = confirmation_reason
        self.partial_items = partial_items


class CliPolicyBlockedError(DreaminaCliError):
    """Raised when request is denied by safety/policy/permission checks (exit 13)."""


class CliIncompleteOperationError(DreaminaCliError):
    """Raised when operation wait/status returns incomplete or uncertain state (exit 20)."""


class CliExecutionError(DreaminaCliError):
    """Raised for transport, service, or general failures (exit 1)."""
