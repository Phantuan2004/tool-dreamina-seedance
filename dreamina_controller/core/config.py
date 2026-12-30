"""Application configuration and default paths for Dreamina Controller."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


APP_NAME = "DreaminaController"


def default_app_data_dir() -> Path:
    """Return a local non-synced directory for SQLite DB and logs on Windows."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / APP_NAME
    return Path.home() / f".{APP_NAME.lower()}"


def default_output_dir() -> Path:
    """Return the default directory for downloaded generated videos."""
    return Path.home() / "Videos" / APP_NAME


@dataclass(slots=True)
class AppConfig:
    """Runtime configuration values for core, adapter, and scheduler."""

    app_data_dir: Path = field(default_factory=default_app_data_dir)
    db_path: Path | None = None
    log_dir: Path | None = None
    default_output_dir: Path = field(default_factory=default_output_dir)
    cli_path: str | None = None
    cli_profile: str = "default"
    language: str = "en"
    concurrency: int = 1
    polling_interval_seconds: float = 6.0
    cli_timeout_seconds: int = 120
    download_timeout_seconds: int = 300
    max_retries: int = 2

    def __post_init__(self) -> None:
        if self.db_path is None:
            self.db_path = self.app_data_dir / "dreamina_controller.db"
        if self.log_dir is None:
            self.log_dir = self.app_data_dir / "logs"

    def ensure_directories(self) -> None:
        """Create required application data and log directories."""
        self.app_data_dir.mkdir(parents=True, exist_ok=True)
        assert self.db_path is not None
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        assert self.log_dir is not None
        self.log_dir.mkdir(parents=True, exist_ok=True)
