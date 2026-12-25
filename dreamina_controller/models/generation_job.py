"""GenerationJob domain model and canonical job states."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class JobStatus(str, Enum):
    """Finite states for a scene generation job."""

    PENDING = "PENDING"
    SUBMITTING = "SUBMITTING"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    DOWNLOADING = "DOWNLOADING"
    VERIFIED = "VERIFIED"
    FAILED = "FAILED"
    RETRY_WAIT = "RETRY_WAIT"
    UNKNOWN = "UNKNOWN"
    CANCELLED = "CANCELLED"


@dataclass(slots=True)
class GenerationSettings:
    """Typed generation configuration persisted inside settings_json."""

    mode: str = "t2v"
    ratio: str = "16:9"
    resolution: str = "720p"
    duration: int = 5
    count: int = 1
    quality: str | None = None
    background: str | None = None
    reference_images: list[str] = field(default_factory=list)
    credit_ceiling: int | None = None

    def to_json(self) -> str:
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: str | dict[str, Any] | None) -> GenerationSettings:
        if raw is None or raw == "":
            return cls()
        data = json.loads(raw) if isinstance(raw, str) else dict(raw)
        return cls(
            mode=str(data.get("mode", "t2v")),
            ratio=str(data.get("ratio", "16:9")),
            resolution=str(data.get("resolution", "720p")),
            duration=int(data.get("duration", 5)),
            count=int(data.get("count", 1)),
            quality=str(data["quality"]) if data.get("quality") else None,
            background=str(data["background"]) if data.get("background") else None,
            reference_images=list(data.get("reference_images") or []),
            credit_ceiling=data.get("credit_ceiling"),
        )


@dataclass(slots=True)
class GenerationJob:
    """Represents one scene video generation job in SQLite."""

    id: int
    project_id: int
    scene_number: int
    prompt: str
    model: str
    settings_json: str
    task_id: str | None
    dreamina_node_id: str | None
    resource_id: str | None
    status: JobStatus
    retry_count: int
    error_message: str | None
    submitted_at: str | None
    completed_at: str | None
    created_at: str
    updated_at: str

    @property
    def settings(self) -> GenerationSettings:
        return GenerationSettings.from_json(self.settings_json)

    @property
    def scene_filename(self) -> str:
        """Canonical output filename anchored to scene_number."""
        return f"scene_{self.scene_number:03d}.mp4"
