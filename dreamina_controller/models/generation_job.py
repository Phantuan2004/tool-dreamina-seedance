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


def compose_reference_images(
    shared_refs: list[str] | tuple[str, ...],
    scene_refs: list[str] | tuple[str, ...],
    *,
    scene_ref_first: bool = False,
) -> list[str]:
    """Combine shared and per-scene reference paths preserving order without duplicates."""
    ordered = (
        list(scene_refs) + list(shared_refs)
        if scene_ref_first
        else list(shared_refs) + list(scene_refs)
    )
    result: list[str] = []
    seen: set[str] = set()
    for item in ordered:
        cleaned = str(item).strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            result.append(cleaned)
    return result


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
    shared_reference_images: list[str] = field(default_factory=list)
    scene_reference_images: list[str] = field(default_factory=list)
    scene_ref_first: bool = False
    credit_ceiling: int | None = None

    def effective_reference_images(self) -> list[str]:
        """Return the ordered reference list sent to Dreamina CLI."""
        if self.shared_reference_images or self.scene_reference_images:
            return compose_reference_images(
                self.shared_reference_images,
                self.scene_reference_images,
                scene_ref_first=self.scene_ref_first,
            )
        return [str(r).strip() for r in self.reference_images if str(r).strip()]

    def sync_reference_images(self) -> None:
        """Keep legacy reference_images synchronized with layered reference lists."""
        if self.shared_reference_images or self.scene_reference_images:
            self.reference_images = compose_reference_images(
                self.shared_reference_images,
                self.scene_reference_images,
                scene_ref_first=self.scene_ref_first,
            )

    def to_json(self) -> str:
        self.sync_reference_images()
        return json.dumps(asdict(self), ensure_ascii=False)

    @classmethod
    def from_json(cls, raw: str | dict[str, Any] | None) -> GenerationSettings:
        if raw is None or raw == "":
            return cls()
        data = json.loads(raw) if isinstance(raw, str) else dict(raw)
        shared = [str(r).strip() for r in (data.get("shared_reference_images") or []) if str(r).strip()]
        scene = [str(r).strip() for r in (data.get("scene_reference_images") or []) if str(r).strip()]
        scene_first = bool(data.get("scene_ref_first", False))
        legacy = [str(r).strip() for r in (data.get("reference_images") or []) if str(r).strip()]
        if shared or scene:
            combined = compose_reference_images(shared, scene, scene_ref_first=scene_first)
        else:
            combined = legacy
        return cls(
            mode=str(data.get("mode", "t2v")),
            ratio=str(data.get("ratio", "16:9")),
            resolution=str(data.get("resolution", "720p")),
            duration=int(data.get("duration", 5)),
            count=int(data.get("count", 1)),
            quality=str(data["quality"]) if data.get("quality") else None,
            background=str(data["background"]) if data.get("background") else None,
            reference_images=combined,
            shared_reference_images=shared,
            scene_reference_images=scene,
            scene_ref_first=scene_first,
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
