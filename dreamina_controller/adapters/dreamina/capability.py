"""Video model capability discovery and local request validation."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from dreamina_controller.adapters.dreamina.errors import CliInvalidInputError


@dataclass(frozen=True, slots=True)
class FlagSpec:
    """Constraint specification for a CLI generation flag."""

    flag: str
    required: bool
    values: tuple[str, ...] = ()
    min_value: float | None = None
    max_value: float | None = None
    step: float | None = None
    min_length: int | None = None
    max_length: int | None = None
    default_value: str | None = None


@dataclass(frozen=True, slots=True)
class ReferenceTypeLimit:
    """Allowed count bounds for a single reference media type."""

    media_type: str
    min_count: int
    max_count: int


@dataclass(frozen=True, slots=True)
class ReferenceSpec:
    """Allowed reference media constraints for a generation mode."""

    min_total: int = 0
    max_total: int = 0
    types: tuple[ReferenceTypeLimit, ...] = ()
    require_any_of_types: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class VideoModeSpec:
    """One supported generation mode entry on a video model."""

    name: str
    flags: dict[str, FlagSpec] = field(default_factory=dict)
    references: ReferenceSpec = field(default_factory=ReferenceSpec)
    vip_required: bool = False
    vip_resolutions: tuple[str, ...] = ()

    @property
    def ratios(self) -> tuple[str, ...]:
        flag = self.flags.get("--ratio")
        return flag.values if flag else ()

    @property
    def resolutions(self) -> tuple[str, ...]:
        flag = self.flags.get("--resolution")
        return flag.values if flag else ()

    @property
    def duration_range(self) -> tuple[int, int, int] | None:
        flag = self.flags.get("--duration")
        if flag is None:
            return None
        if flag.values:
            nums = [int(float(v)) for v in flag.values]
            return (min(nums), max(nums), 1)
        if flag.min_value is not None and flag.max_value is not None:
            return (int(flag.min_value), int(flag.max_value), int(flag.step or 1))
        return None

    @property
    def max_count(self) -> int:
        flag = self.flags.get("--count")
        if flag and flag.max_value is not None:
            return int(flag.max_value)
        return 1


@dataclass(frozen=True, slots=True)
class VideoModelSpec:
    """Parsed capability specification for a Dreamina video model."""

    model: str
    display_name: str
    aliases: tuple[str, ...] = ()
    modes: tuple[VideoModeSpec, ...] = ()

    @property
    def mode_names(self) -> tuple[str, ...]:
        seen: list[str] = []
        for m in self.modes:
            if m.name not in seen:
                seen.append(m.name)
        return tuple(seen)

    def matching_modes(self, mode_name: str) -> list[VideoModeSpec]:
        return [m for m in self.modes if m.name == mode_name]


@dataclass(frozen=True, slots=True)
class ValidatedVideoRequest:
    """Normalized parameters guaranteed to satisfy the discovered CLI model spec."""

    model: str
    mode: str
    prompt: str
    ratio: str
    resolution: str
    duration: int
    count: int


def _parse_flag(raw: dict[str, Any]) -> FlagSpec:
    return FlagSpec(
        flag=str(raw["flag"]),
        required=bool(raw.get("required", False)),
        values=tuple(str(v) for v in (raw.get("values") or ())),
        min_value=float(raw["min"]) if raw.get("min") is not None else None,
        max_value=float(raw["max"]) if raw.get("max") is not None else None,
        step=float(raw["step"]) if raw.get("step") is not None else None,
        min_length=int(raw["minLength"]) if raw.get("minLength") is not None else None,
        max_length=int(raw["maxLength"]) if raw.get("maxLength") is not None else None,
        default_value=str(raw["defaultValue"]) if raw.get("defaultValue") is not None else None,
    )


def _parse_references(raw: dict[str, Any] | None) -> ReferenceSpec:
    if not raw:
        return ReferenceSpec()
    types = tuple(
        ReferenceTypeLimit(
            media_type=str(t["mediaType"]),
            min_count=int(t.get("min", 0)),
            max_count=int(t.get("max", 0)),
        )
        for t in (raw.get("types") or ())
    )
    return ReferenceSpec(
        min_total=int(raw.get("min", 0)),
        max_total=int(raw.get("max", 0)),
        types=types,
        require_any_of_types=tuple(str(x) for x in (raw.get("requireAnyOfTypes") or ())),
    )


def parse_video_models(
    data: dict[str, Any],
    *,
    only_seedance: bool = False,
) -> list[VideoModelSpec]:
    """Parse `model ls --type video --format json` data into VideoModelSpec objects."""
    specs: list[VideoModelSpec] = []
    for item in data.get("items") or ():
        if str(item.get("type") or "") != "video":
            continue
        model_id = str(item.get("model") or "")
        display = str(item.get("displayName") or model_id)
        if only_seedance and "seedance" not in model_id.lower() and "seedance" not in display.lower():
            continue

        mode_specs: list[VideoModeSpec] = []
        for raw_mode in item.get("modes") or ():
            flags = {
                str(f["flag"]): _parse_flag(f)
                for f in (raw_mode.get("flags") or ())
                if isinstance(f, dict) and f.get("flag")
            }
            mode_specs.append(
                VideoModeSpec(
                    name=str(raw_mode["name"]),
                    flags=flags,
                    references=_parse_references(raw_mode.get("references")),
                    vip_required=bool(raw_mode.get("vipRequired", False)),
                    vip_resolutions=tuple(str(r) for r in (raw_mode.get("vipResolutions") or ())),
                )
            )
        specs.append(
            VideoModelSpec(
                model=model_id,
                display_name=display,
                aliases=tuple(str(a) for a in (item.get("aliases") or ())),
                modes=tuple(mode_specs),
            )
        )
    return specs


def validate_video_request(
    spec: VideoModelSpec,
    *,
    mode: str,
    prompt: str,
    ratio: str,
    resolution: str,
    duration: int,
    count: int = 1,
    image_ref_count: int = 0,
) -> ValidatedVideoRequest:
    """Validate and normalize generation parameters against a live VideoModelSpec."""
    candidates = spec.matching_modes(mode)
    if not candidates:
        raise CliInvalidInputError(
            f"Model '{spec.model}' does not support mode '{mode}'. Supported: {', '.join(spec.mode_names)}"
        )

    matched_mode: VideoModeSpec | None = None
    for candidate in candidates:
        if candidate.references.min_total <= image_ref_count <= candidate.references.max_total:
            if image_ref_count > 0:
                img_limits = [t for t in candidate.references.types if t.media_type == "image"]
                if not img_limits or not (img_limits[0].min_count <= image_ref_count <= img_limits[0].max_count):
                    continue
            matched_mode = candidate
            break

    if matched_mode is None:
        raise CliInvalidInputError(
            f"Model '{spec.model}' mode '{mode}' does not accept {image_ref_count} reference image(s)."
        )

    prompt_flag = matched_mode.flags.get("--prompt")
    if prompt_flag:
        if prompt_flag.required and not prompt.strip():
            raise CliInvalidInputError(f"Prompt is required for {spec.model} in mode '{mode}'.")
        if prompt_flag.min_length is not None and len(prompt) < prompt_flag.min_length:
            raise CliInvalidInputError(
                f"Prompt length {len(prompt)} is below minimum {prompt_flag.min_length}."
            )
        if prompt_flag.max_length is not None and len(prompt) > prompt_flag.max_length:
            raise CliInvalidInputError(
                f"Prompt length {len(prompt)} exceeds maximum {prompt_flag.max_length} for {spec.model}."
            )

    ratio_flag = matched_mode.flags.get("--ratio")
    if ratio_flag and ratio_flag.values and ratio not in ratio_flag.values:
        raise CliInvalidInputError(
            f"Unsupported ratio '{ratio}' for {spec.model}. Allowed: {', '.join(ratio_flag.values)}"
        )

    normalized_resolution = resolution
    res_flag = matched_mode.flags.get("--resolution")
    if res_flag and res_flag.values:
        lookup = {v.lower(): v for v in res_flag.values}
        if resolution.lower() not in lookup:
            raise CliInvalidInputError(
                f"Unsupported resolution '{resolution}' for {spec.model}. Allowed: {', '.join(res_flag.values)}"
            )
        normalized_resolution = lookup[resolution.lower()]

    dur_flag = matched_mode.flags.get("--duration")
    if dur_flag:
        if dur_flag.values:
            allowed_durs = {int(float(v)) for v in dur_flag.values}
            if duration not in allowed_durs:
                raise CliInvalidInputError(
                    f"Unsupported duration {duration}s for {spec.model}. Allowed: {sorted(allowed_durs)}"
                )
        else:
            if dur_flag.min_value is not None and duration < int(dur_flag.min_value):
                raise CliInvalidInputError(
                    f"Duration {duration}s is below minimum {int(dur_flag.min_value)}s for {spec.model}."
                )
            if dur_flag.max_value is not None and duration > int(dur_flag.max_value):
                raise CliInvalidInputError(
                    f"Duration {duration}s exceeds maximum {int(dur_flag.max_value)}s for {spec.model}."
                )
            if dur_flag.step and dur_flag.min_value is not None:
                step = int(dur_flag.step)
                if (duration - int(dur_flag.min_value)) % step != 0:
                    raise CliInvalidInputError(
                        f"Duration {duration}s does not match step {step}s for {spec.model}."
                    )

    count_flag = matched_mode.flags.get("--count")
    if count_flag:
        min_c = int(count_flag.min_value or 1)
        max_c = int(count_flag.max_value or 1)
        if not (min_c <= count <= max_c):
            raise CliInvalidInputError(
                f"Count {count} out of range [{min_c}, {max_c}] for {spec.model}."
            )

    return ValidatedVideoRequest(
        model=spec.model,
        mode=mode,
        prompt=prompt,
        ratio=ratio,
        resolution=normalized_resolution,
        duration=duration,
        count=count,
    )
