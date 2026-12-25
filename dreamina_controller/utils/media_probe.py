"""FFprobe and container-level media verification utilities."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from dreamina_controller.core.logger import get_logger


logger = get_logger("utils.media_probe")


class MediaVerificationError(RuntimeError):
    """Raised when a downloaded video fails integrity or FFprobe checks."""


@dataclass(frozen=True, slots=True)
class MediaProbeResult:
    """Verified video metadata extracted by FFprobe (or header fallback)."""

    file_size: int
    duration: float | None
    width: int | None
    height: int | None
    format_name: str | None
    video_codec: str | None
    audio_codec: str | None
    ffprobe_used: bool


def find_ffprobe_executable(explicit_path: str | Path | None = None) -> Path | None:
    """Locate ffprobe binary on PATH or at an explicit path."""
    if explicit_path is not None and str(explicit_path).strip():
        candidate = Path(explicit_path)
        return candidate if candidate.is_file() else None
    for name in ("ffprobe", "ffprobe.exe"):
        hit = shutil.which(name)
        if hit:
            return Path(hit)
    return None


def _has_mp4_ftyp_header(file_path: Path) -> bool:
    """Basic ISO-BMFF container check when ffprobe is unavailable."""
    with file_path.open("rb") as fh:
        header = fh.read(16)
    return len(header) >= 12 and header[4:8] == b"ftyp"


def probe_and_verify_video(
    file_path: Path | str,
    *,
    ffprobe_path: str | Path | None = None,
    require_ffprobe: bool = False,
) -> MediaProbeResult:
    """Verify file existence, non-zero size, container format, and video stream via FFprobe."""
    path = Path(file_path)
    if not path.is_file():
        raise MediaVerificationError(f"Video file does not exist: {path}")

    file_size = path.stat().st_size
    if file_size <= 0:
        raise MediaVerificationError(f"Video file is empty (0 bytes): {path}")

    ffprobe_bin = find_ffprobe_executable(ffprobe_path)
    if ffprobe_bin is None:
        if require_ffprobe:
            raise MediaVerificationError("ffprobe executable not found.")
        if not _has_mp4_ftyp_header(path):
            raise MediaVerificationError(
                f"ffprobe unavailable and file lacks valid MP4 header: {path}"
            )
        logger.warning("ffprobe not found; verified MP4 header and size only for %s", path)
        return MediaProbeResult(
            file_size=file_size,
            duration=None,
            width=None,
            height=None,
            format_name="mp4_header_only",
            video_codec=None,
            audio_codec=None,
            ffprobe_used=False,
        )

    kwargs: dict = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": 30,
        "check": False,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    proc = subprocess.run(
        [
            str(ffprobe_bin),
            "-v",
            "error",
            "-show_entries",
            "format=format_name,duration,size:stream=codec_type,codec_name,width,height",
            "-of",
            "json",
            str(path),
        ],
        **kwargs,
    )
    if proc.returncode != 0:
        raise MediaVerificationError(
            f"ffprobe rejected video '{path.name}': {(proc.stderr or '').strip() or f'exit {proc.returncode}'}"
        )

    try:
        payload = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError as exc:
        raise MediaVerificationError(f"Invalid JSON from ffprobe for {path}: {exc}") from exc

    streams = payload.get("streams") or []
    fmt = payload.get("format") or {}

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if video_stream is None:
        raise MediaVerificationError(f"No video stream found in '{path.name}'.")

    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    duration_raw = fmt.get("duration")
    duration = float(duration_raw) if duration_raw not in (None, "", "N/A") else None
    if duration is not None and duration <= 0:
        raise MediaVerificationError(f"Invalid non-positive duration ({duration}) in '{path.name}'.")

    width = int(video_stream["width"]) if video_stream.get("width") is not None else None
    height = int(video_stream["height"]) if video_stream.get("height") is not None else None
    if (width is not None and width <= 0) or (height is not None and height <= 0):
        raise MediaVerificationError(f"Invalid video dimensions {width}x{height} in '{path.name}'.")

    return MediaProbeResult(
        file_size=file_size,
        duration=duration,
        width=width,
        height=height,
        format_name=str(fmt.get("format_name")) if fmt.get("format_name") else None,
        video_codec=str(video_stream.get("codec_name")) if video_stream.get("codec_name") else None,
        audio_codec=str(audio_stream.get("codec_name")) if audio_stream and audio_stream.get("codec_name") else None,
        ffprobe_used=True,
    )


def detect_image_extension(file_path: Path | str) -> str | None:
    """Identify image format extension (.png/.jpg/.webp/.gif/.bmp) from magic bytes."""
    path = Path(file_path)
    with path.open("rb") as fh:
        head = fh.read(16)
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return ".webp"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if head.startswith(b"BM"):
        return ".bmp"
    return None


def probe_and_verify_image(
    file_path: Path | str,
    *,
    ffprobe_path: str | Path | None = None,
) -> tuple[MediaProbeResult, str]:
    """Verify downloaded image file is non-empty and valid image format; return (probe, ext)."""
    path = Path(file_path)
    if not path.is_file():
        raise MediaVerificationError(f"Image file does not exist: {path}")
    file_size = path.stat().st_size
    if file_size <= 0:
        raise MediaVerificationError(f"Image file is empty (0 bytes): {path}")

    ext = detect_image_extension(path)
    if ext is None:
        raise MediaVerificationError(f"Unrecognized or corrupt image file header: {path.name}")

    width: int | None = None
    height: int | None = None
    format_name = ext.lstrip(".")
    ffprobe_used = False

    ffprobe_bin = find_ffprobe_executable(ffprobe_path)
    if ffprobe_bin is not None:
        kwargs: dict = {
            "capture_output": True,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "timeout": 20,
            "check": False,
        }
        if sys.platform == "win32":
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            [
                str(ffprobe_bin),
                "-v",
                "error",
                "-show_entries",
                "format=format_name:stream=codec_type,codec_name,width,height",
                "-of",
                "json",
                str(path),
            ],
            **kwargs,
        )
        if proc.returncode == 0:
            try:
                payload = json.loads(proc.stdout or "{}")
                streams = payload.get("streams") or []
                v = next((s for s in streams if s.get("codec_type") == "video"), None)
                if v:
                    width = int(v["width"]) if v.get("width") is not None else None
                    height = int(v["height"]) if v.get("height") is not None else None
                    ffprobe_used = True
            except (json.JSONDecodeError, ValueError, TypeError):
                pass

    return (
        MediaProbeResult(
            file_size=file_size,
            duration=None,
            width=width,
            height=height,
            format_name=format_name,
            video_codec=None,
            audio_codec=None,
            ffprobe_used=ffprobe_used,
        ),
        ext,
    )
