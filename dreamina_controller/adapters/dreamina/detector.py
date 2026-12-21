"""Auto-detection of dreamina-canvas.exe on Windows."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from dreamina_controller.adapters.dreamina.errors import CliNotFoundError
from dreamina_controller.adapters.dreamina.output_parser import (
    CliVersionInfo,
    parse_envelope,
    parse_version_info,
    raise_for_error,
)
from dreamina_controller.adapters.dreamina.process_runner import ProcessRunner


def detect_cli_executable(explicit_path: str | Path | None = None) -> Path:
    """Locate dreamina-canvas.exe from explicit path, PATH, or default user bin."""
    if explicit_path is not None and str(explicit_path).strip():
        candidate = Path(explicit_path)
        if candidate.is_file():
            return candidate
        raise CliNotFoundError(f"Dreamina CLI not found at specified path: {candidate}")

    for name in ("dreamina-canvas", "dreamina-canvas.exe"):
        hit = shutil.which(name)
        if hit:
            return Path(hit)

    user_profile = os.environ.get("USERPROFILE")
    if user_profile:
        default_bin = Path(user_profile) / "bin" / "dreamina-canvas.exe"
        if default_bin.is_file():
            return default_bin

    local_bin = Path.home() / "bin" / "dreamina-canvas.exe"
    if local_bin.is_file():
        return local_bin

    raise CliNotFoundError(
        "dreamina-canvas.exe was not found in PATH or %USERPROFILE%\\bin."
    )


def get_cli_version(executable: Path, *, profile: str = "default") -> CliVersionInfo:
    """Invoke `dreamina-canvas version --format json` and parse build info."""
    runner = ProcessRunner(executable, profile=profile, default_timeout_seconds=30)
    exec_result = runner.run(["version"])
    envelope = parse_envelope(exec_result)
    raise_for_error(exec_result, envelope)
    return parse_version_info(envelope.data)
