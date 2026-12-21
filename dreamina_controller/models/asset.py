"""Downloaded video asset domain model."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class Asset:
    """Represents a downloaded and verified output media file for a job."""

    id: int
    job_id: int
    file_path: str
    file_size: int
    duration: float | None
    sha256: str | None
    width: int | None
    height: int | None
    format_name: str | None
    verified: bool
    created_at: str
