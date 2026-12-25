"""JSON output parser for dreamina-canvas schemaVersion '2' responses."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from dreamina_controller.adapters.dreamina.errors import (
    CliAuthRequiredError,
    CliConfirmationRequiredError,
    CliDiagnostic,
    CliExecutionError,
    CliIncompleteOperationError,
    CliInvalidInputError,
    CliOutputParseError,
    CliPolicyBlockedError,
)
from dreamina_controller.adapters.dreamina.process_runner import ProcessExecutionResult


EXIT_SUCCESS = 0
EXIT_GENERAL_ERROR = 1
EXIT_INVALID_INPUT = 2
EXIT_CONFIRMATION_REQUIRED = 10
EXIT_LOGIN_REQUIRED = 11
EXIT_POLICY_BLOCK = 13
EXIT_INCOMPLETE_OPERATION = 20

ERROR_CODE_AUTH_REQUIRED = 3
ERROR_CODE_CONFIRMATION_REQUIRED = 40018


@dataclass(frozen=True, slots=True)
class CliEnvelope:
    """Normalized JSON envelope returned by dreamina-canvas."""

    exit_code: int
    schema_version: str
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    error: dict[str, Any] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)
    credit_confirmation: dict[str, Any] = field(default_factory=dict)
    partial_data: dict[str, Any] = field(default_factory=dict)
    raw_payload: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class CliVersionInfo:
    version: str
    commit: str | None = None
    build_time: str | None = None
    edition: str | None = None
    distribution: str | None = None


@dataclass(frozen=True, slots=True)
class AuthStatus:
    logged_in: bool
    profile: str
    region: str
    environment: str
    auth_mode: str
    version: str
    expires_at: str | None = None
    credential_storage: str | None = None


@dataclass(frozen=True, slots=True)
class AuthChallenge:
    device_code: str
    user_code: str
    verification_uri: str
    verification_uri_complete: str | None = None
    poll_seconds: int = 5
    expires_at: str | None = None


@dataclass(frozen=True, slots=True)
class AuthLoginResult:
    status: str
    challenge: AuthChallenge | None = None
    auth_status: AuthStatus | None = None


@dataclass(frozen=True, slots=True)
class AccountInfo:
    user_id: int
    display_name: str | None
    available_credits: str | None
    is_vip: bool
    vip_level: str | None
    vip_expires_at: str | None = None


@dataclass(frozen=True, slots=True)
class CanvasInfo:
    project_id: str
    name: str
    web_url: str | None = None
    created_at: int | None = None
    updated_at: int | None = None


@dataclass(frozen=True, slots=True)
class UploadedResource:
    resource_id: str
    source_project_id: str
    media_type: str


@dataclass(frozen=True, slots=True)
class QuoteInfo:
    max_credits: int | None
    confirmable: bool
    confirmation_required: bool
    draft_version: int | None = None


@dataclass(frozen=True, slots=True)
class SubmissionResult:
    project_id: str
    node_id: str | None
    submit_id: str
    state: str
    resource_ids: tuple[str, ...] = ()
    quote: QuoteInfo | None = None
    request_id: str | None = None


@dataclass(frozen=True, slots=True)
class OperationResource:
    resource_id: str
    state: str
    source_project_id: str | None = None
    service_code: int | None = None
    message: str | None = None
    width: int | None = None
    height: int | None = None
    file_format: str | None = None


@dataclass(frozen=True, slots=True)
class OperationStatus:
    operation_ref: str
    state: str
    submission_outcome: str | None = None
    submission_state: str | None = None
    resubmittable: bool | None = None
    resources: tuple[OperationResource, ...] = ()
    submission_error_code: int | None = None
    submission_error_message: str | None = None


@dataclass(frozen=True, slots=True)
class DownloadResult:
    resource_id: str
    path: str
    size: int
    sha256: str
    content_type: str | None = None


def _decode_json_object(stdout: str) -> dict[str, Any]:
    if not stdout:
        raise ValueError("Empty stdout")
    for line in reversed(stdout.splitlines()):
        stripped = line.strip()
        if stripped.startswith("{") and stripped.endswith("}"):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                continue
    parsed = json.loads(stdout)
    if not isinstance(parsed, dict):
        raise ValueError("CLI output JSON root is not an object")
    return parsed


def parse_envelope(exec_result: ProcessExecutionResult) -> CliEnvelope:
    """Parse ProcessExecutionResult stdout or stderr JSON envelope into CliEnvelope."""
    payload: dict[str, Any] | None = None
    last_exc: Exception | None = None
    for stream_text in (exec_result.stdout, exec_result.stderr):
        if not stream_text:
            continue
        try:
            payload = _decode_json_object(stream_text)
            break
        except Exception as exc:
            last_exc = exc

    if payload is None:
        snippet = (exec_result.stdout or exec_result.stderr)[:300]
        raise CliOutputParseError(
            f"Failed to parse CLI JSON output (exit={exec_result.exit_code}): {snippet}",
            exit_code=exec_result.exit_code,
            stderr=exec_result.stderr,
        ) from last_exc

    return CliEnvelope(
        exit_code=exec_result.exit_code,
        schema_version=str(payload.get("schemaVersion") or ""),
        ok=bool(payload.get("ok", False)),
        data=payload.get("data") or {},
        error=payload.get("error") or {},
        meta=payload.get("meta") or {},
        credit_confirmation=payload.get("creditConfirmation") or {},
        partial_data=payload.get("partialData") or {},
        raw_payload=payload,
    )


def raise_for_error(
    exec_result: ProcessExecutionResult,
    envelope: CliEnvelope,
    *,
    allow_incomplete: bool = False,
) -> None:
    """Raise a typed DreaminaCliError when CLI returns failure or disallowed exit code."""
    if allow_incomplete and exec_result.exit_code == EXIT_INCOMPLETE_OPERATION:
        return
    if exec_result.exit_code == EXIT_SUCCESS and envelope.ok:
        return

    err = envelope.error
    code = err.get("code")
    reason = err.get("reason")
    msg = str(err.get("message") or exec_result.stderr or f"CLI exited with code {exec_result.exit_code}")
    raw_diags = err.get("diagnostics") or []
    diagnostics = tuple(
        CliDiagnostic(detail=str(d.get("detail", "")), suggestion=d.get("suggestion"))
        for d in raw_diags
        if isinstance(d, dict)
    )
    common_kwargs = {
        "exit_code": exec_result.exit_code,
        "error_code": int(code) if code is not None else None,
        "reason": str(reason) if reason is not None else None,
        "diagnostics": diagnostics,
        "request_id": envelope.meta.get("requestId"),
        "operation_ref": err.get("operationRef") or envelope.meta.get("operationRef"),
        "raw_payload": envelope.raw_payload,
        "stderr": exec_result.stderr,
    }

    if exec_result.exit_code == EXIT_LOGIN_REQUIRED or code == ERROR_CODE_AUTH_REQUIRED:
        raise CliAuthRequiredError(msg, **common_kwargs)
    if exec_result.exit_code == EXIT_CONFIRMATION_REQUIRED or code == ERROR_CODE_CONFIRMATION_REQUIRED:
        cc = envelope.credit_confirmation
        items = tuple(envelope.partial_data.get("items") or ())
        min_ceiling = cc.get("minimumCreditCeiling")
        raise CliConfirmationRequiredError(
            msg,
            minimum_credit_ceiling=int(min_ceiling) if min_ceiling is not None else None,
            confirmation_reason=cc.get("reason"),
            partial_items=items,
            **common_kwargs,
        )
    if exec_result.exit_code == EXIT_INVALID_INPUT:
        raise CliInvalidInputError(msg, **common_kwargs)
    if exec_result.exit_code == EXIT_POLICY_BLOCK:
        raise CliPolicyBlockedError(msg, **common_kwargs)
    if exec_result.exit_code == EXIT_INCOMPLETE_OPERATION:
        raise CliIncompleteOperationError(msg, **common_kwargs)
    raise CliExecutionError(msg, **common_kwargs)


def parse_version_info(data: dict[str, Any]) -> CliVersionInfo:
    return CliVersionInfo(
        version=str(data.get("version") or ""),
        commit=data.get("commit"),
        build_time=data.get("buildTime"),
        edition=data.get("edition"),
        distribution=data.get("distribution"),
    )


def parse_auth_status(data: dict[str, Any]) -> AuthStatus:
    return AuthStatus(
        logged_in=bool(data.get("loggedIn", False)),
        profile=str(data.get("profile") or "default"),
        region=str(data.get("region") or "auto"),
        environment=str(data.get("environment") or "prod"),
        auth_mode=str(data.get("authMode") or "oauth"),
        version=str(data.get("version") or ""),
        expires_at=data.get("expiresAt"),
        credential_storage=data.get("credentialStorage"),
    )


def parse_auth_login_result(data: dict[str, Any]) -> AuthLoginResult:
    raw_challenge = data.get("challenge")
    challenge = None
    if isinstance(raw_challenge, dict) and raw_challenge.get("deviceCode"):
        challenge = AuthChallenge(
            device_code=str(raw_challenge["deviceCode"]),
            user_code=str(raw_challenge.get("userCode") or ""),
            verification_uri=str(raw_challenge.get("verificationUri") or ""),
            verification_uri_complete=raw_challenge.get("verificationUriComplete"),
            poll_seconds=int(raw_challenge.get("pollSeconds") or 5),
            expires_at=raw_challenge.get("expiresAt"),
        )

    raw_state = data.get("state")
    auth_state = None
    if isinstance(raw_state, dict):
        auth_state = AuthStatus(
            logged_in=bool(raw_state.get("loggedIn", False)),
            profile=str(data.get("profile") or "default"),
            region=str(data.get("region") or "auto"),
            environment=str(data.get("environment") or "prod"),
            auth_mode=str(data.get("authMode") or "oauth"),
            version=str(data.get("version") or ""),
            expires_at=raw_state.get("expiresAt"),
            credential_storage=raw_state.get("credentialStorage"),
        )

    return AuthLoginResult(
        status=str(data.get("status") or ""),
        challenge=challenge,
        auth_status=auth_state,
    )


def parse_auth_logout_result(data: dict[str, Any]) -> bool:
    return bool(data.get("loggedOut", False))


def parse_account_info(data: dict[str, Any]) -> AccountInfo:
    return AccountInfo(
        user_id=int(data.get("userId", 0)),
        display_name=data.get("displayName"),
        available_credits=str(data["availableCredits"]) if data.get("availableCredits") is not None else None,
        is_vip=bool(data.get("isVip", False)),
        vip_level=data.get("vipLevel"),
        vip_expires_at=data.get("vipLevelExpiresAt"),
    )


def parse_canvas_info(project: dict[str, Any]) -> CanvasInfo:
    return CanvasInfo(
        project_id=str(project["projectId"]),
        name=str(project.get("name") or ""),
        web_url=project.get("webUrl"),
        created_at=project.get("createdAt"),
        updated_at=project.get("updatedAt"),
    )


def parse_uploaded_resource(data: dict[str, Any]) -> UploadedResource:
    return UploadedResource(
        resource_id=str(data["resourceId"]),
        source_project_id=str(data.get("sourceProjectId") or ""),
        media_type=str(data.get("mediaType") or "image"),
    )


def parse_quote_info(quote: dict[str, Any]) -> QuoteInfo:
    max_credits = quote.get("maxCredits", quote.get("totalMaxCredits"))
    return QuoteInfo(
        max_credits=int(max_credits) if max_credits is not None else None,
        confirmable=bool(quote.get("confirmable", False)),
        confirmation_required=bool(quote.get("confirmationRequired", False)),
        draft_version=quote.get("draftVersion"),
    )


def parse_submission_result(
    envelope: CliEnvelope,
    *,
    project_id: str,
    fallback_submit_id: str,
) -> SubmissionResult:
    data = envelope.data
    node = data.get("node") or {}
    submission = data.get("submission") or {}
    quote_raw = data.get("quote")
    resources = tuple(
        str(r["resourceId"])
        for r in (submission.get("resources") or ())
        if isinstance(r, dict) and r.get("resourceId")
    )
    return SubmissionResult(
        project_id=str(node.get("projectId") or project_id),
        node_id=node.get("nodeId"),
        submit_id=str(submission.get("submitId") or fallback_submit_id),
        state=str(submission.get("state") or "unknown"),
        resource_ids=resources,
        quote=parse_quote_info(quote_raw) if isinstance(quote_raw, dict) else None,
        request_id=envelope.meta.get("requestId"),
    )


def parse_operation_status(data: dict[str, Any]) -> OperationStatus:
    sub = data.get("submission") or {}
    sub_err = data.get("submissionError") or {}
    resources = tuple(
        OperationResource(
            resource_id=str(r.get("resourceId") or ""),
            state=str(r.get("state") or ""),
            source_project_id=r.get("sourceProjectId"),
            service_code=r.get("serviceCode"),
            message=r.get("message"),
            width=r.get("width"),
            height=r.get("height"),
            file_format=r.get("format"),
        )
        for r in (data.get("resources") or ())
        if isinstance(r, dict)
    )
    return OperationStatus(
        operation_ref=str(data.get("operationRef") or ""),
        state=str(data.get("state") or ""),
        submission_outcome=data.get("submissionOutcome"),
        submission_state=sub.get("state") if isinstance(sub, dict) else None,
        resubmittable=sub.get("resubmittable") if isinstance(sub, dict) else None,
        resources=resources,
        submission_error_code=sub_err.get("code") if isinstance(sub_err, dict) else None,
        submission_error_message=sub_err.get("message") if isinstance(sub_err, dict) else None,
    )


def parse_download_result(data: dict[str, Any]) -> DownloadResult:
    return DownloadResult(
        resource_id=str(data["resourceId"]),
        path=str(data["path"]),
        size=int(data["size"]),
        sha256=str(data.get("sha256") or ""),
        content_type=data.get("contentType"),
    )
