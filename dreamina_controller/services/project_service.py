"""Project management and prompt import service (TXT, CSV, JSON)."""

from __future__ import annotations

import csv
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from dreamina_controller.models import (
    GenerationJob,
    GenerationSettings,
    JobStatus,
    Project,
    ProjectStats,
)
from dreamina_controller.repositories import JobRepository, ProjectRepository


SCENE_HEADER_RE = re.compile(r"^\s*scene\s+(\d+)\s*[:.\-]?\s*(.*)$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class PromptImportItem:
    """Normalized prompt entry parsed from TXT, CSV, or JSON."""

    prompt: str
    scene_number: int | None = None
    model: str | None = None
    settings: GenerationSettings | None = None
    reference_images: tuple[str, ...] = field(default_factory=tuple)


class ProjectService:
    """Handles project lifecycle, scene prompts, and prompt file imports."""

    def __init__(self, project_repo: ProjectRepository, job_repo: JobRepository) -> None:
        self._project_repo = project_repo
        self._job_repo = job_repo

    def create_project(
        self,
        name: str,
        output_dir: str | Path,
        *,
        media_type: str = "video",
    ) -> Project:
        if not name or not name.strip():
            raise ValueError("Project name cannot be empty.")
        return self._project_repo.create(
            name=name.strip(),
            output_dir=Path(output_dir),
            media_type=media_type,
        )

    def rename_project(self, project_id: int, new_name: str) -> Project:
        if not new_name or not new_name.strip():
            raise ValueError("Project name cannot be empty.")
        updated = self._project_repo.rename(project_id, new_name.strip())
        if updated is None:
            raise ValueError(f"Project {project_id} not found.")
        return updated

    def update_output_dir(self, project_id: int, output_dir: str | Path) -> Project:
        updated = self._project_repo.update_output_dir(project_id, Path(output_dir))
        if updated is None:
            raise ValueError(f"Project {project_id} not found.")
        return updated

    def delete_project(self, project_id: int) -> bool:
        return self._project_repo.delete(project_id)

    def get_project(self, project_id: int) -> Project | None:
        return self._project_repo.get_by_id(project_id)

    def list_projects(self, *, media_type: str | None = None) -> list[Project]:
        return self._project_repo.list_all(media_type=media_type)

    def get_project_stats(self, project_id: int | None = None) -> ProjectStats:
        return self._project_repo.get_stats(project_id)

    def list_scenes(self, project_id: int, status: JobStatus | None = None) -> list[GenerationJob]:
        return self._job_repo.list_by_project(project_id, status=status)

    def add_scenes(
        self,
        project_id: int,
        items: list[PromptImportItem],
        *,
        default_model: str = "seedance_2.0_fast",
        default_settings: GenerationSettings | None = None,
    ) -> list[GenerationJob]:
        """Append or insert scene jobs into a project atomically."""
        project = self._project_repo.get_by_id(project_id)
        if project is None:
            raise ValueError(f"Project {project_id} not found.")

        existing = self._job_repo.list_by_project(project_id)
        next_scene = max((j.scene_number for j in existing), default=0) + 1
        if default_settings is not None:
            base_settings = default_settings
        elif project.media_type == "image":
            base_settings = GenerationSettings(
                mode="t2i",
                ratio="1:1",
                resolution="2K",
                duration=0,
                count=1,
            )
        else:
            base_settings = GenerationSettings()

        batch: list[tuple[int, str, str, GenerationSettings]] = []
        for item in items:
            prompt_text = item.prompt.strip()
            if not prompt_text:
                continue
            if item.scene_number is not None:
                scene_num = item.scene_number
                next_scene = max(next_scene, scene_num + 1)
            else:
                scene_num = next_scene
                next_scene += 1

            if item.settings is not None:
                item_settings = item.settings
                if project.media_type == "image" and item_settings.mode == "t2v":
                    item_settings.mode = "t2i"
            else:
                item_settings = GenerationSettings(
                    mode=base_settings.mode,
                    ratio=base_settings.ratio,
                    resolution=base_settings.resolution,
                    duration=base_settings.duration,
                    count=base_settings.count,
                    quality=base_settings.quality,
                    background=base_settings.background,
                    reference_images=list(item.reference_images or base_settings.reference_images),
                    credit_ceiling=base_settings.credit_ceiling,
                )
            batch.append((scene_num, prompt_text, item.model or default_model, item_settings))

        return self._job_repo.create_batch(project_id, batch)

    def update_scene(
        self,
        job_id: int,
        *,
        prompt: str | None = None,
        model: str | None = None,
        settings: GenerationSettings | None = None,
    ) -> GenerationJob:
        """Edit a scene's prompt or settings before submission (or after failure/cancel)."""
        job = self._job_repo.get_by_id(job_id)
        if job is None:
            raise ValueError(f"Scene job {job_id} not found.")
        if job.status not in (JobStatus.PENDING, JobStatus.FAILED, JobStatus.CANCELLED):
            raise ValueError(f"Cannot edit scene while job is in state {job.status.value}.")
        updated = self._job_repo.update_prompt_and_settings(
            job_id,
            prompt=prompt.strip() if prompt is not None else None,
            model=model,
            settings=settings,
        )
        assert updated is not None
        return updated

    @staticmethod
    def parse_prompts_file(file_path: str | Path) -> list[PromptImportItem]:
        """Parse prompts from a .txt, .csv, or .json file."""
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"Prompt file not found: {path}")

        suffix = path.suffix.lower()
        text = path.read_text(encoding="utf-8-sig")

        if suffix == ".txt":
            return ProjectService._parse_txt(text)
        if suffix == ".csv":
            return ProjectService._parse_csv(text)
        if suffix == ".json":
            return ProjectService._parse_json(text)
        raise ValueError(f"Unsupported prompt file extension '{suffix}'. Expected .txt, .csv, or .json.")

    @staticmethod
    def _parse_txt(text: str) -> list[PromptImportItem]:
        """Parse TXT prompts supporting both multi-line Scene blocks and single-line lists."""
        lines = text.splitlines()
        if not any(line.strip() for line in lines):
            return []

        has_scene_headers = any(SCENE_HEADER_RE.match(line.strip()) for line in lines if line.strip())
        has_blank_separator = ProjectService._has_internal_blank_lines(lines)

        if not has_scene_headers and not has_blank_separator:
            return [
                PromptImportItem(prompt=line.strip())
                for line in lines
                if line.strip()
            ]

        items: list[PromptImportItem] = []
        current_scene_num: int | None = None
        current_lines: list[str] = []

        def flush_current() -> None:
            nonlocal current_scene_num, current_lines
            if current_lines:
                items.append(
                    PromptImportItem(
                        prompt="\n".join(current_lines),
                        scene_number=current_scene_num,
                    )
                )
            current_scene_num = None
            current_lines = []

        for line in lines:
            stripped = line.strip()
            if not stripped:
                flush_current()
                continue
            header_match = SCENE_HEADER_RE.match(stripped)
            if header_match:
                flush_current()
                current_scene_num = int(header_match.group(1))
                rest = header_match.group(2).strip()
                if rest:
                    current_lines.append(rest)
            else:
                current_lines.append(stripped)

        flush_current()
        return items

    @staticmethod
    def _has_internal_blank_lines(lines: list[str]) -> bool:
        seen_content = False
        seen_blank_after_content = False
        for line in lines:
            if line.strip():
                if seen_blank_after_content:
                    return True
                seen_content = True
            elif seen_content:
                seen_blank_after_content = True
        return False

    @staticmethod
    def _parse_csv(text: str) -> list[PromptImportItem]:
        reader = csv.DictReader(text.splitlines())
        if not reader.fieldnames:
            return []
        field_map = {name.strip().lower(): name for name in reader.fieldnames if name}
        if "prompt" not in field_map:
            raise ValueError("CSV file must contain a 'prompt' column.")

        items: list[PromptImportItem] = []
        for row in reader:
            raw_prompt = str(row.get(field_map["prompt"]) or "").strip()
            if not raw_prompt:
                continue
            scene_num = None
            for col in ("scene_number", "scene"):
                if col in field_map and str(row.get(field_map[col]) or "").strip():
                    scene_num = int(str(row[field_map[col]]).strip())
                    break

            model = (
                str(row[field_map["model"]]).strip()
                if "model" in field_map and str(row.get(field_map["model"]) or "").strip()
                else None
            )
            settings = ProjectService._extract_settings_from_mapping(
                {k.strip().lower(): v for k, v in row.items() if k}
            )
            items.append(
                PromptImportItem(
                    prompt=raw_prompt,
                    scene_number=scene_num,
                    model=model,
                    settings=settings,
                )
            )
        return items

    @staticmethod
    def _parse_json(text: str) -> list[PromptImportItem]:
        payload = json.loads(text)
        if isinstance(payload, dict) and "scenes" in payload:
            payload = payload["scenes"]
        if not isinstance(payload, list):
            raise ValueError("JSON prompt file must be an array or an object with a 'scenes' list.")

        items: list[PromptImportItem] = []
        for entry in payload:
            if isinstance(entry, str):
                if entry.strip():
                    items.append(PromptImportItem(prompt=entry.strip()))
                continue
            if not isinstance(entry, dict):
                raise ValueError("Each JSON entry must be a string or an object.")
            raw_prompt = str(entry.get("prompt") or "").strip()
            if not raw_prompt:
                continue
            scene_num = int(entry["scene_number"]) if entry.get("scene_number") is not None else None
            model = str(entry["model"]).strip() if entry.get("model") else None
            raw_settings = entry.get("settings") if isinstance(entry.get("settings"), dict) else entry
            settings = ProjectService._extract_settings_from_mapping(raw_settings)
            items.append(
                PromptImportItem(
                    prompt=raw_prompt,
                    scene_number=scene_num,
                    model=model,
                    settings=settings,
                )
            )
        return items

    @staticmethod
    def _extract_settings_from_mapping(mapping: dict[str, Any]) -> GenerationSettings | None:
        relevant_keys = {"mode", "ratio", "resolution", "duration", "count", "reference_images", "credit_ceiling"}
        if not any(mapping.get(k) not in (None, "") for k in relevant_keys):
            return None
        refs_raw = mapping.get("reference_images")
        if isinstance(refs_raw, str):
            refs = [r.strip() for r in refs_raw.split(";") if r.strip()]
        elif isinstance(refs_raw, list):
            refs = [str(r).strip() for r in refs_raw if str(r).strip()]
        else:
            refs = []
        return GenerationSettings(
            mode=str(mapping.get("mode") or "t2v"),
            ratio=str(mapping.get("ratio") or "16:9"),
            resolution=str(mapping.get("resolution") or "720p"),
            duration=int(mapping["duration"]) if mapping.get("duration") not in (None, "") else 5,
            count=int(mapping["count"]) if mapping.get("count") not in (None, "") else 1,
            quality=str(mapping["quality"]) if mapping.get("quality") not in (None, "") else None,
            background=str(mapping["background"]) if mapping.get("background") not in (None, "") else None,
            reference_images=refs,
            credit_ceiling=(
                int(mapping["credit_ceiling"])
                if mapping.get("credit_ceiling") not in (None, "")
                else None
            ),
        )
