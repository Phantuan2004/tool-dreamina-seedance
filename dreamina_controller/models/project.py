"""Project domain model."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class Project:
    """Represents a local generation project (video or image) mapped to a Dreamina Canvas."""

    id: int
    name: str
    output_dir: str
    dreamina_project_id: str | None
    dreamina_web_url: str | None
    created_at: str
    updated_at: str
    media_type: str = "video"


@dataclass(frozen=True, slots=True)
class ProjectStats:
    """Aggregated scene/job counts for a project or dashboard."""

    total: int = 0
    pending: int = 0
    submitting: int = 0
    processing: int = 0
    completed: int = 0
    downloading: int = 0
    verified: int = 0
    failed: int = 0
    retry_wait: int = 0
    unknown: int = 0
    cancelled: int = 0
