"""Scene prompt parsing and smart image-prompt extraction utilities."""

from __future__ import annotations

import re


SCENE_HEADER_RE = re.compile(r"^\s*scene\s+(\d+)\s*(?:[:.\-·•|—–]+\s*)?(.*)$", re.IGNORECASE)
_INLINE_SCENE_PREFIX_RE = re.compile(r"^\s*scene\s+\d+\s*(?:[:.\-·•|—–]+\s*)", re.IGNORECASE)
_IMAGE_SECTION_RE = re.compile(
    r"^\s*(?:scene\s+\d+\s*(?:[:.\-·•|—–]+\s*))?"
    r"(?:style\s*&\s*setting|characters\s*&\s*props|opening\s*frame|starting\s*expression|negative\s*prompt)\s*:",
    re.IGNORECASE,
)
_VIDEO_ONLY_SECTION_RE = re.compile(
    r"^\s*(?:shot\s*\d*(?:\s*\([^)]*\))?|audio|rules\s*(?:&\s*negative\s*prompt)?|voices|dialogue|sound)\s*:",
    re.IGNORECASE,
)
_INLINE_VIDEO_MARKER_RE = re.compile(
    r"(?:^|\s)(?:shot\s*\d+(?:\s*\([^)]*\))?|audio|rules\s*(?:&\s*negative\s*prompt)?)\s*:",
    re.IGNORECASE,
)
_HAS_NEGATIVE_PROMPT_RE = re.compile(r"(?:^|\n)\s*negative\s*prompt\s*:", re.IGNORECASE)
_HAS_STRUCTURED_IMG_MARKER_RE = re.compile(
    r"(?:^|\n)\s*(?:scene\s+\d+\s*(?:[:.\-·•|—–]+\s*))?(?:style\s*&\s*setting|characters\s*&\s*props|opening\s*frame)\s*:",
    re.IGNORECASE,
)
_SHOT_MARKER_RE = re.compile(
    r"(?:^|\n|\s)shot\s+(\d+)(?:\s*\([^)]*\))?\s*:",
    re.IGNORECASE,
)
DEFAULT_IMAGE_NEGATIVE_PROMPT = "Negative prompt: No text, no subtitles, no split-screen."


def count_prompt_shots(raw_prompt: str) -> int:
    """Count distinct numbered Shot markers (e.g. 'Shot 1 (0-4s):') in a scene prompt."""
    text = str(raw_prompt or "")
    if not text.strip():
        return 0
    shot_nums = {
        int(m.group(1))
        for m in _SHOT_MARKER_RE.finditer(text)
        if int(m.group(1)) > 0
    }
    return len(shot_nums)


def infer_video_duration_from_prompt(raw_prompt: str) -> int | None:
    """Return smart duration in seconds from shot count (1->5s, +2s per extra shot), or None."""
    shot_count = count_prompt_shots(raw_prompt)
    if shot_count <= 0:
        return None
    return 5 + (shot_count - 1) * 2


def extract_image_prompt(raw_prompt: str) -> str:
    """Filter a full structured video prompt down to the 4-part Image prompt structure.

    Preserves ordinary non-structured prompts unchanged.
    """
    text = str(raw_prompt or "").strip()
    if not text:
        return ""

    lines = text.splitlines()
    has_structured_header = any(
        _IMAGE_SECTION_RE.match(line.strip()) or _VIDEO_ONLY_SECTION_RE.match(line.strip())
        for line in lines
        if line.strip()
    )
    has_inline_video = bool(_INLINE_VIDEO_MARKER_RE.search(text))
    if not has_structured_header and not has_inline_video:
        return text

    kept_lines: list[str] = []
    current_kind = "other"

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue

        if _VIDEO_ONLY_SECTION_RE.match(line):
            current_kind = "video"
            continue

        if _IMAGE_SECTION_RE.match(line):
            current_kind = "image"
            cleaned = _INLINE_SCENE_PREFIX_RE.sub("", line, count=1).strip()
            inline_vid = _INLINE_VIDEO_MARKER_RE.search(cleaned)
            if inline_vid:
                cleaned = cleaned[: inline_vid.start()].strip()
                current_kind = "video"
            if cleaned:
                kept_lines.append(cleaned)
            continue

        if current_kind == "video":
            continue

        inline_vid = _INLINE_VIDEO_MARKER_RE.search(line)
        if inline_vid:
            prefix = line[: inline_vid.start()].strip()
            current_kind = "video"
            if prefix:
                kept_lines.append(prefix)
            continue

        kept_lines.append(line)

    result = "\n".join(kept_lines).strip()
    if not result:
        return text

    if _HAS_STRUCTURED_IMG_MARKER_RE.search(result) and not _HAS_NEGATIVE_PROMPT_RE.search(result):
        result = f"{result}\n{DEFAULT_IMAGE_NEGATIVE_PROMPT}"
    return result
