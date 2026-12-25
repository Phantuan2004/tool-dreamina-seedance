"""Scene-anchored output file naming, hashing, and safe non-destructive placement."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path


class FileConflictError(RuntimeError):
    """Raised when destination already contains an unowned or mismatched file."""


def build_scene_filename(scene_number: int, ext: str = ".mp4") -> str:
    """Return canonical filename anchored strictly to scene_number (e.g. scene_001.mp4)."""
    if scene_number < 0:
        raise ValueError(f"scene_number must be non-negative, got {scene_number}")
    clean_ext = ext if ext.startswith(".") else f".{ext}"
    return f"scene_{scene_number:03d}{clean_ext}"


def build_temp_download_path(
    output_dir: Path | str,
    scene_number: int,
    job_id: int,
    *,
    ext: str = ".mp4",
) -> Path:
    """Return temporary staging path in output_dir for atomic download & verification."""
    directory = Path(output_dir)
    directory.mkdir(parents=True, exist_ok=True)
    clean_ext = ext if ext.startswith(".") else f".{ext}"
    return directory / f".tmp_scene_{scene_number:03d}_job{job_id}.part{clean_ext}"


def compute_sha256(file_path: Path | str, *, chunk_size: int = 1024 * 1024) -> str:
    """Compute lowercase hexadecimal SHA-256 digest of a file."""
    path = Path(file_path)
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def commit_verified_file(
    temp_path: Path,
    *,
    output_dir: Path | str,
    scene_number: int,
    job_id: int,
    ext: str = ".mp4",
    owned_asset_path: str | None = None,
    allow_overwrite_owned: bool = True,
) -> Path:
    """Move a verified temp media file into scene_XXX.<ext> without overwriting unrelated files."""
    dest_dir = Path(output_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    clean_ext = ext if ext.startswith(".") else f".{ext}"
    canonical_path = dest_dir / build_scene_filename(scene_number, ext=clean_ext)

    if canonical_path.exists():
        is_owned = (
            allow_overwrite_owned
            and owned_asset_path is not None
            and _paths_equal(Path(owned_asset_path), canonical_path)
        )
        if not is_owned:
            # Never overwrite an existing file whose asset identity is not verified for this job.
            fallback_path = _next_non_conflicting_path(dest_dir, scene_number, job_id, ext=clean_ext)
            os.replace(temp_path, fallback_path)
            return fallback_path

    os.replace(temp_path, canonical_path)
    return canonical_path


def _next_non_conflicting_path(
    dest_dir: Path,
    scene_number: int,
    job_id: int,
    *,
    ext: str = ".mp4",
) -> Path:
    clean_ext = ext if ext.startswith(".") else f".{ext}"
    base = dest_dir / f"scene_{scene_number:03d}_job{job_id}{clean_ext}"
    if not base.exists():
        return base
    idx = 2
    while True:
        candidate = dest_dir / f"scene_{scene_number:03d}_job{job_id}_{idx}{clean_ext}"
        if not candidate.exists():
            return candidate
        idx += 1


def _paths_equal(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return os.path.normcase(str(a)) == os.path.normcase(str(b))
