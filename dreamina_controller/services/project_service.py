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
    compose_reference_images,
)
from dreamina_controller.repositories import AssetRepository, JobRepository, ProjectRepository
from dreamina_controller.utils.file_manager import (
    index_images_by_scene_number,
    list_image_files,
)
from dreamina_controller.utils.prompt_parser import (
    DEFAULT_IMAGE_NEGATIVE_PROMPT,
    SCENE_HEADER_RE,
    count_prompt_shots,
    extract_image_prompt,
    infer_video_duration_from_prompt,
)


@dataclass(frozen=True, slots=True)
class PromptImportItem:
    """Normalized prompt entry parsed from TXT, CSV, or JSON."""

    prompt: str
    scene_number: int | None = None
    model: str | None = None
    settings: GenerationSettings | None = None
    reference_images: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class ReferenceAssignmentResult:
    """Summary returned when assigning ordered images to scenes by scene number."""

    updated_count: int
    matched_scenes: tuple[tuple[int, str], ...]
    unmatched_scenes: tuple[int, ...]
    warnings: tuple[str, ...] = ()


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

    def get_scene(self, job_id: int) -> GenerationJob | None:
        return self._job_repo.get_by_id(job_id)

    def add_scenes(
        self,
        project_id: int,
        items: list[PromptImportItem],
        *,
        default_model: str = "seedance_2.0_fast",
        default_settings: GenerationSettings | None = None,
        auto_duration_from_prompt: bool = True,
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
            if project.media_type == "image":
                prompt_text = extract_image_prompt(prompt_text)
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
                scene_refs = list(item.reference_images) if item.reference_images else list(base_settings.scene_reference_images)
                shared_refs = list(base_settings.shared_reference_images)
                scene_duration = base_settings.duration
                if project.media_type == "video" and auto_duration_from_prompt:
                    inferred = infer_video_duration_from_prompt(prompt_text)
                    if inferred is not None:
                        scene_duration = inferred
                item_settings = GenerationSettings(
                    mode=base_settings.mode,
                    ratio=base_settings.ratio,
                    resolution=base_settings.resolution,
                    duration=scene_duration,
                    count=base_settings.count,
                    quality=base_settings.quality,
                    background=base_settings.background,
                    reference_images=compose_reference_images(
                        shared_refs,
                        scene_refs,
                        scene_ref_first=base_settings.scene_ref_first,
                    )
                    if (shared_refs or scene_refs)
                    else list(base_settings.reference_images),
                    shared_reference_images=shared_refs,
                    scene_reference_images=scene_refs,
                    scene_ref_first=base_settings.scene_ref_first,
                    credit_ceiling=base_settings.credit_ceiling,
                )
            batch.append((scene_num, prompt_text, item.model or default_model, item_settings))

        return self._job_repo.create_batch(project_id, batch)

    def apply_settings_to_pending(
        self,
        project_id: int,
        *,
        model: str,
        template_settings: GenerationSettings,
        preserve_per_scene_duration: bool = False,
        auto_duration_from_prompt: bool = False,
    ) -> int:
        """Apply model, parameters, and shared references to PENDING scenes while keeping per-scene images."""
        project = self._project_repo.get_by_id(project_id)
        is_video = project is not None and project.media_type == "video"
        pending = self._job_repo.list_by_project(project_id, status=JobStatus.PENDING)
        updated_count = 0
        shared_refs = list(template_settings.shared_reference_images)
        for job in pending:
            current = job.settings
            preserved_scene_refs = list(current.scene_reference_images)
            if not preserved_scene_refs and not current.shared_reference_images and current.reference_images:
                # Preserve legacy per-scene references when migrating onto layered settings.
                preserved_scene_refs = list(current.reference_images)

            if preserve_per_scene_duration and is_video:
                inferred = (
                    infer_video_duration_from_prompt(job.prompt)
                    if auto_duration_from_prompt
                    else None
                )
                if inferred is not None:
                    scene_duration = inferred
                elif current.duration > 0:
                    scene_duration = current.duration
                else:
                    scene_duration = template_settings.duration
            else:
                scene_duration = template_settings.duration

            new_settings = GenerationSettings(
                mode=template_settings.mode,
                ratio=template_settings.ratio,
                resolution=template_settings.resolution,
                duration=scene_duration,
                count=template_settings.count,
                quality=template_settings.quality,
                background=template_settings.background,
                shared_reference_images=shared_refs,
                scene_reference_images=preserved_scene_refs,
                scene_ref_first=template_settings.scene_ref_first,
                credit_ceiling=template_settings.credit_ceiling,
            )
            new_settings.sync_reference_images()
            self.update_scene(job.id, model=model, settings=new_settings)
            updated_count += 1
        return updated_count

    def assign_ordered_scene_references(
        self,
        project_id: int,
        *,
        source_folder: Path | str | None = None,
        source_image_project_id: int | None = None,
        asset_repo: AssetRepository | None = None,
        match_mode: str = "scene_number",
        shared_references: list[str] | tuple[str, ...] | None = None,
        scene_ref_first: bool | None = None,
        max_refs_per_scene: int | None = None,
        include_failed: bool = False,
    ) -> ReferenceAssignmentResult:
        """Assign ordered per-scene reference images (matched by scene # or sequentially) to scenes."""
        if source_folder is None and source_image_project_id is None:
            raise ValueError("Either source_folder or source_image_project_id must be provided.")
        if match_mode not in ("scene_number", "sequential"):
            raise ValueError(f"Unsupported match_mode '{match_mode}'.")

        allowed_statuses = (
            {JobStatus.PENDING, JobStatus.FAILED, JobStatus.CANCELLED}
            if include_failed
            else {JobStatus.PENDING}
        )
        all_scenes = self._job_repo.list_by_project(project_id)
        target_scenes = [j for j in all_scenes if j.status in allowed_statuses]

        by_scene_num: dict[int, Path] = {}
        sequential_files: list[Path] = []
        if source_image_project_id is not None:
            img_project = self._project_repo.get_by_id(source_image_project_id)
            if img_project is None:
                raise ValueError(f"Image project {source_image_project_id} not found.")
            out_dir = Path(img_project.output_dir)
            if out_dir.is_dir():
                by_scene_num.update(index_images_by_scene_number(out_dir))
                sequential_files = list_image_files(out_dir)

            if asset_repo is not None:
                img_jobs = {j.id: j for j in self._job_repo.list_by_project(source_image_project_id)}
                asset_pairs: list[tuple[int, Path]] = []
                for asset in asset_repo.list_by_project(source_image_project_id):
                    img_job = img_jobs.get(asset.job_id)
                    p = Path(asset.file_path)
                    if img_job is not None and asset.verified and p.is_file():
                        by_scene_num[img_job.scene_number] = p
                        asset_pairs.append((img_job.scene_number, p))
                if asset_pairs:
                    asset_pairs.sort(key=lambda pair: pair[0])
                    sequential_files = [pair[1] for pair in asset_pairs]
        elif source_folder is not None:
            folder_path = Path(source_folder)
            by_scene_num = index_images_by_scene_number(folder_path)
            sequential_files = list_image_files(folder_path)

        matched: list[tuple[int, str]] = []
        unmatched: list[int] = []
        warnings: list[str] = []

        for idx, job in enumerate(target_scenes):
            chosen_path: Path | None = None
            if match_mode == "scene_number":
                chosen_path = by_scene_num.get(job.scene_number)
            elif idx < len(sequential_files):
                chosen_path = sequential_files[idx]

            if chosen_path is None:
                unmatched.append(job.scene_number)
                continue

            current = job.settings
            shared = (
                [str(r).strip() for r in shared_references if str(r).strip()]
                if shared_references is not None
                else list(current.shared_reference_images)
            )
            order_scene_first = current.scene_ref_first if scene_ref_first is None else bool(scene_ref_first)
            updated_settings = GenerationSettings(
                mode=current.mode,
                ratio=current.ratio,
                resolution=current.resolution,
                duration=current.duration,
                count=current.count,
                quality=current.quality,
                background=current.background,
                shared_reference_images=shared,
                scene_reference_images=[str(chosen_path)],
                scene_ref_first=order_scene_first,
                credit_ceiling=current.credit_ceiling,
            )
            updated_settings.sync_reference_images()
            self.update_scene(job.id, settings=updated_settings)
            matched.append((job.scene_number, str(chosen_path)))

            if max_refs_per_scene is not None and len(updated_settings.reference_images) > max_refs_per_scene:
                warnings.append(
                    f"Scene {job.scene_number:03d}: {len(updated_settings.reference_images)} ref(s) "
                    f"exceeds mode '{updated_settings.mode}' limit ({max_refs_per_scene})."
                )

        return ReferenceAssignmentResult(
            updated_count=len(matched),
            matched_scenes=tuple(matched),
            unmatched_scenes=tuple(unmatched),
            warnings=tuple(warnings),
        )

    def update_scene(
        self,
        job_id: int,
        *,
        prompt: str | None = None,
        model: str | None = None,
        settings: GenerationSettings | None = None,
        auto_duration_from_prompt: bool = False,
    ) -> GenerationJob:
        """Edit a scene's prompt or settings before submission (or after failure/cancel)."""
        job = self._job_repo.get_by_id(job_id)
        if job is None:
            raise ValueError(f"Scene job {job_id} not found.")
        if job.status not in (JobStatus.PENDING, JobStatus.FAILED, JobStatus.CANCELLED):
            raise ValueError(f"Cannot edit scene while job is in state {job.status.value}.")
        project = self._project_repo.get_by_id(job.project_id)
        normalized_prompt: str | None = None
        if prompt is not None:
            normalized_prompt = prompt.strip()
            if project is not None and project.media_type == "image":
                normalized_prompt = extract_image_prompt(normalized_prompt)
            elif project is not None and project.media_type == "video" and auto_duration_from_prompt:
                inferred = infer_video_duration_from_prompt(normalized_prompt)
                if inferred is not None:
                    target_settings = settings or job.settings
                    target_settings.duration = inferred
                    settings = target_settings
        updated = self._job_repo.update_prompt_and_settings(
            job_id,
            prompt=normalized_prompt,
            model=model,
            settings=settings,
        )
        assert updated is not None
        return updated

    @staticmethod
    def parse_pasted_prompts(text: str) -> list[PromptImportItem]:
        """Parse pasted text into 1 or many PromptImportItem(s) without forcing line-splits on single prompts."""
        raw = str(text or "").strip()
        if not raw:
            return []
        if raw.startswith("[") or raw.startswith("{"):
            try:
                parsed = ProjectService._parse_json(raw)
                if parsed:
                    return parsed
            except Exception:
                pass
        lines = raw.splitlines()
        has_scene_headers = any(SCENE_HEADER_RE.match(line.strip()) for line in lines if line.strip())
        has_blank_separator = ProjectService._has_internal_blank_lines(lines)
        if has_scene_headers or has_blank_separator:
            return ProjectService._parse_txt(raw)
        return [PromptImportItem(prompt=raw)]

    @staticmethod
    def parse_prompts_file(file_path: str | Path) -> list[PromptImportItem]:
        """Parse prompts from a .txt, .md, .markdown, .csv, or .json file."""
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"Prompt file not found: {path}")

        suffix = path.suffix.lower()
        text = path.read_text(encoding="utf-8-sig")

        if suffix == ".txt":
            return ProjectService._parse_txt(text)
        if suffix in (".md", ".markdown"):
            return ProjectService._parse_markdown(text)
        if suffix == ".csv":
            return ProjectService._parse_csv(text)
        if suffix == ".json":
            return ProjectService._parse_json(text)
        raise ValueError(
            f"Unsupported prompt file extension '{suffix}'. Expected .txt, .md, .csv, or .json."
        )

    @staticmethod
    def _parse_markdown(text: str) -> list[PromptImportItem]:
        """Normalize Markdown headings/bullets/bold markers and parse into scenes."""
        cleaned_lines: list[str] = []
        raw_lines = text.splitlines()
        in_code_fence = False
        first_scene_idx: int | None = None

        for raw in raw_lines:
            s = raw.strip()
            if s.startswith("```"):
                in_code_fence = not in_code_fence
                continue
            if re.match(r"^(?:-{3,}|\*{3,}|_{3,})$", s):
                cleaned_lines.append("")
                continue
            line = re.sub(r"^\s*(?:>{1,}\s*|#{1,6}\s*|[-*+]\s+)", "", raw)
            line = line.replace("**", "").replace("__", "")
            stripped = line.strip()
            if first_scene_idx is None and stripped and SCENE_HEADER_RE.match(stripped):
                first_scene_idx = len(cleaned_lines)
            cleaned_lines.append(stripped)

        if first_scene_idx is not None and first_scene_idx > 0:
            # Drop document title / preamble headings before the first explicit Scene header.
            cleaned_lines = cleaned_lines[first_scene_idx:]

        return ProjectService._parse_txt("\n".join(cleaned_lines))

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
                # When explicit Scene headers are present, only split on the next Scene header
                # so internal blank lines inside a Scene block stay intact.
                if not has_scene_headers:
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
                {k.strip().lower(): v for k, v in row.items() if k},
                prompt=raw_prompt,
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
            settings = ProjectService._extract_settings_from_mapping(raw_settings, prompt=raw_prompt)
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
    def _extract_settings_from_mapping(
        mapping: dict[str, Any],
        *,
        prompt: str = "",
    ) -> GenerationSettings | None:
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
        if mapping.get("duration") not in (None, ""):
            duration_val = int(mapping["duration"])
        else:
            inferred = infer_video_duration_from_prompt(prompt) if prompt else None
            duration_val = inferred if inferred is not None else 5
        return GenerationSettings(
            mode=str(mapping.get("mode") or "t2v"),
            ratio=str(mapping.get("ratio") or "16:9"),
            resolution=str(mapping.get("resolution") or "720p"),
            duration=duration_val,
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
