"""Subprocess runner for dreamina-canvas.exe."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from dreamina_controller.adapters.dreamina.errors import CliNotFoundError, CliTimeoutError
from dreamina_controller.core.logger import get_logger


logger = get_logger("adapters.dreamina.process_runner")


@dataclass(frozen=True, slots=True)
class ProcessExecutionResult:
    """Raw output captured from a single dreamina-canvas subprocess invocation."""

    exit_code: int
    stdout: str
    stderr: str
    args: tuple[str, ...]


class ProcessRunner:
    """Executes dreamina-canvas CLI commands headlessly with UTF-8 output."""

    def __init__(
        self,
        executable: Path | str,
        *,
        profile: str = "default",
        default_timeout_seconds: int = 120,
    ) -> None:
        self.executable = Path(executable)
        self.profile = profile
        self.default_timeout_seconds = default_timeout_seconds

    def build_command(self, args: Sequence[str]) -> list[str]:
        """Build full argument vector with global JSON and non-interactive flags."""
        return [
            str(self.executable),
            "--format",
            "json",
            "--non-interactive",
            "--profile",
            self.profile,
            *args,
        ]

    def run(
        self,
        args: Sequence[str],
        *,
        timeout_seconds: int | None = None,
    ) -> ProcessExecutionResult:
        """Run a CLI command synchronously and return captured stdout/stderr/exit_code."""
        cmd = self.build_command(args)
        timeout = timeout_seconds if timeout_seconds is not None else self.default_timeout_seconds

        kwargs: dict = {
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": timeout,
            "check": False,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        logger.debug("Running CLI command: %s", " ".join(args))
        try:
            proc = subprocess.run(cmd, **kwargs)
        except FileNotFoundError as exc:
            raise CliNotFoundError(
                f"Dreamina CLI executable not found: {self.executable}"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise CliTimeoutError(
                f"Dreamina CLI command timed out after {timeout}s: {' '.join(args)}",
                stderr=(exc.stderr or "") if isinstance(exc.stderr, str) else "",
            ) from exc

        return ProcessExecutionResult(
            exit_code=int(proc.returncode),
            stdout=(proc.stdout or "").strip(),
            stderr=(proc.stderr or "").strip(),
            args=tuple(args),
        )
