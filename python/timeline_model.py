"""Non-destructive multi-track timeline model for aural Studio.

The model is intentionally independent from Qt and media decoders. Clips refer
to project asset IDs (or script line IDs); trimming changes source_in/duration
without modifying original media.
"""
from __future__ import annotations

import math
import uuid
from dataclasses import asdict, dataclass, field, replace
from typing import Any


TIMELINE_SCHEMA_VERSION = 1
TRACK_KINDS = frozenset({"video", "audio", "overlay", "motion", "other"})
CLIP_KINDS = frozenset({
    "video", "audio", "image", "voice", "text", "character", "motion", "other",
})
MIN_CLIP_DURATION_SEC = 0.05
KEYFRAME_INTERPOLATIONS = frozenset({"linear", "hold", "ease_in_out", "cubic"})
MAX_CLIP_KEYFRAMES = 10_000
VISUAL_CLIP_KINDS = frozenset({"video", "image", "character"})
KEYFRAME_PROPERTY_RANGES = {
    "volume": (0.0, 1.0),
    "position_x": (0.0, 1.0),
    "position_y": (0.0, 1.0),
    "scale": (0.1, 2.5),
    "opacity": (0.0, 1.0),
    "rotation_deg": (-180.0, 180.0),
}
TRACK_CLIP_KINDS = {
    "video": frozenset({"video"}),
    "audio": frozenset({"audio", "voice"}),
    "overlay": frozenset({"image", "text", "character"}),
    "motion": frozenset({"motion"}),
    "other": CLIP_KINDS,
}


class TimelineError(ValueError):
    """Raised when timeline data or an edit operation is invalid."""


def _number(value: Any, label: str) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError) as exc:
        raise TimelineError(f"{label} must be a number") from exc
    if not math.isfinite(result):
        raise TimelineError(f"{label} must be finite")
    return result


def _validate_audio_properties(
    volume: Any, fade_in: Any, fade_out: Any, duration: Any
) -> None:
    volume_value = _number(volume, "clip volume")
    fade_in_value = _number(fade_in, "clip fade_in")
    fade_out_value = _number(fade_out, "clip fade_out")
    duration_value = _number(duration, "clip duration")
    if not 0.0 <= volume_value <= 1.0:
        raise TimelineError("Clip volume must be between 0 and 1")
    if fade_in_value < 0.0 or fade_out_value < 0.0:
        raise TimelineError("Clip fade durations cannot be negative")
    if fade_in_value > duration_value or fade_out_value > duration_value:
        raise TimelineError("Clip fade duration cannot exceed clip duration")


def _normalize_clip_keyframes(kind: str, duration: float, keyframes: Any) -> list[dict[str, Any]]:
    """Validate clip-local audio and visual automation keyframes."""
    if not isinstance(keyframes, list):
        raise TimelineError("Clip keyframes must be an array")
    if len(keyframes) > MAX_CLIP_KEYFRAMES:
        raise TimelineError("Too many clip keyframes")
    allowed_properties = (
        {"volume"} if kind in {"audio", "voice"}
        else {"position_x", "position_y", "scale", "opacity", "rotation_deg"}
        if kind in VISUAL_CLIP_KINDS else set()
    )
    if keyframes and not allowed_properties:
        raise TimelineError("Keyframes are not supported on this clip type")
    normalized = []
    for item in keyframes:
        if not isinstance(item, dict):
            raise TimelineError("Every clip keyframe must be an object")
        property_name = item.get("property", "volume")
        if not isinstance(property_name, str) or property_name not in allowed_properties:
            raise TimelineError(f"Unsupported keyframe property: {property_name}")
        raw_time, raw_value = item.get("time"), item.get("value")
        if isinstance(raw_time, bool) or isinstance(raw_value, bool):
            raise TimelineError("Keyframe time and value must be numbers")
        key_time = _number(raw_time, "keyframe time")
        key_value = _number(raw_value, "keyframe value")
        interpolation = item.get("interpolation", "linear")
        if not isinstance(interpolation, str) or interpolation not in KEYFRAME_INTERPOLATIONS:
            raise TimelineError(f"Unsupported keyframe interpolation: {interpolation}")
        if not 0.0 <= key_time <= duration:
            raise TimelineError("Keyframe time must be within the clip duration")
        minimum, maximum = KEYFRAME_PROPERTY_RANGES[property_name]
        if not minimum <= key_value <= maximum:
            raise TimelineError(
                f"{property_name} keyframe value must be between {minimum:g} and {maximum:g}"
            )
        keyframe = {
            "property": property_name,
            "time": key_time,
            "value": key_value,
            "interpolation": interpolation,
        }
        for tangent_name in ("in_tangent", "out_tangent"):
            if tangent_name in item:
                tangent = _number(item[tangent_name], f"keyframe {tangent_name}")
                tangent_limit = 2.0 if property_name == "volume" else 1000.0
                if abs(tangent) > tangent_limit:
                    raise TimelineError(
                        f"Keyframe tangents must be between -{tangent_limit:g} and {tangent_limit:g}"
                    )
                keyframe[tangent_name] = tangent
        normalized.append(keyframe)
    normalized.sort(key=lambda item: (item["time"], item["property"]))
    for previous, current in zip(normalized, normalized[1:]):
        if (
            previous["property"] == current["property"]
            and abs(current["time"] - previous["time"]) <= 1e-9
        ):
            raise TimelineError("A clip cannot have duplicate keyframes for the same property and time")
    return normalized


def _validate_character_transform(
    kind: str,
    position_x: Any,
    position_y: Any,
    scale: Any,
    rotation_deg: Any,
) -> tuple[float | None, float | None, float, float]:
    """Validate clip-level visual transforms while keeping legacy defaults."""
    if (position_x is None) != (position_y is None):
        raise TimelineError("Character position_x and position_y must both be set or both be automatic")

    normalized_x = None if position_x is None else _number(position_x, "character position_x")
    normalized_y = None if position_y is None else _number(position_y, "character position_y")
    normalized_scale = _number(scale, "character scale")
    normalized_rotation = _number(rotation_deg, "character rotation_deg")

    if normalized_x is not None and not 0.0 <= normalized_x <= 1.0:
        raise TimelineError("Character position_x must be between 0 and 1")
    if normalized_y is not None and not 0.0 <= normalized_y <= 1.0:
        raise TimelineError("Character position_y must be between 0 and 1")
    if not 0.1 <= normalized_scale <= 2.5:
        raise TimelineError("Character scale must be between 0.1 and 2.5")
    if not -180.0 <= normalized_rotation <= 180.0:
        raise TimelineError("Character rotation_deg must be between -180 and 180")
    if kind not in VISUAL_CLIP_KINDS and (
        normalized_x is not None
        or normalized_y is not None
        or normalized_scale != 1.0
        or normalized_rotation != 0.0
    ):
        raise TimelineError("Visual transforms are only supported on video, image, and character clips")

    return normalized_x, normalized_y, normalized_scale, normalized_rotation


@dataclass
class TimelineTrack:
    id: str
    name: str
    kind: str
    muted: bool = False
    locked: bool = False
    visible: bool = True

    @classmethod
    def create(cls, name: str, kind: str) -> "TimelineTrack":
        return cls(id=uuid.uuid4().hex, name=name.strip(), kind=kind)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TimelineTrack":
        if not isinstance(data, dict):
            raise TimelineError("Timeline track must be an object")
        try:
            track = cls(
                id=str(data["id"]),
                name=str(data["name"]),
                kind=str(data["kind"]),
                muted=data.get("muted", False),
                locked=data.get("locked", False),
                visible=data.get("visible", True),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise TimelineError(f"Invalid timeline track: {exc}") from exc
        if not track.id or not track.name.strip():
            raise TimelineError("Timeline track id and name must not be empty")
        if track.kind not in TRACK_KINDS:
            raise TimelineError(f"Unsupported timeline track kind: {track.kind}")
        if not all(isinstance(flag, bool) for flag in (track.muted, track.locked, track.visible)):
            raise TimelineError("Timeline track flags must be booleans")
        return track

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TimelineClip:
    id: str
    track_id: str
    kind: str
    name: str
    start: float
    duration: float
    source_in: float = 0.0
    asset_id: str | None = None
    script_line_id: str | None = None
    auto_generated: bool = False
    enabled: bool = True
    # Qt QAudioOutput uses a normalized linear gain in the [0, 1] range.
    volume: float = 1.0
    fade_in: float = 0.0
    fade_out: float = 0.0
    # Character stage position is normalized to [0, 1]; None keeps auto layout.
    position_x: float | None = None
    position_y: float | None = None
    scale: float = 1.0
    rotation_deg: float = 0.0
    # Append-only fields keep the positional constructor signature compatible.
    group_id: str | None = None
    keyframes: list[dict[str, Any]] = field(default_factory=list)
    opacity: float = 1.0

    @property
    def end(self) -> float:
        return self.start + self.duration

    @property
    def source_out(self) -> float:
        return self.source_in + self.duration

    def source_time_at(self, timeline_seconds: float) -> float:
        """Convert a timeline position to its clamped source-media position."""
        timeline_value = _number(timeline_seconds, "timeline time")
        offset = min(max(0.0, timeline_value - self.start), self.duration)
        return self.source_in + offset

    def timeline_time_at(self, source_seconds: float) -> float:
        """Convert a source-media timestamp to its clamped timeline position."""
        source_value = _number(source_seconds, "source time")
        offset = min(max(0.0, source_value - self.source_in), self.duration)
        return self.start + offset

    def keyframed_value(self, property_name: str, local_time: float) -> float:
        """Evaluate a clip property at a time relative to this clip's start."""
        base_values = {
            "volume": self.volume,
            "position_x": 0.5 if self.position_x is None else self.position_x,
            "position_y": 0.5 if self.position_y is None else self.position_y,
            "scale": self.scale,
            "opacity": self.opacity,
            "rotation_deg": self.rotation_deg,
        }
        if property_name not in base_values:
            raise TimelineError(f"Unsupported keyframe property: {property_name}")
        keys = [
            item for item in self.keyframes
            if item.get("property", "volume") == property_name
        ]
        if not keys:
            return float(base_values[property_name])
        sample_time = min(max(0.0, _number(local_time, "keyframe sample time")), self.duration)
        if sample_time <= keys[0]["time"]:
            return float(keys[0]["value"])
        for left, right in zip(keys, keys[1:]):
            if sample_time < right["time"]:
                if left["interpolation"] == "hold":
                    return float(left["value"])
                amount = (sample_time - left["time"]) / (right["time"] - left["time"])
                if left["interpolation"] == "ease_in_out":
                    amount = amount * amount * (3.0 - 2.0 * amount)
                    return float(left["value"] + (right["value"] - left["value"]) * amount)
                if left["interpolation"] == "cubic":
                    amount2 = amount * amount
                    amount3 = amount2 * amount
                    h00 = 2.0 * amount3 - 3.0 * amount2 + 1.0
                    h10 = amount3 - 2.0 * amount2 + amount
                    h01 = -2.0 * amount3 + 3.0 * amount2
                    h11 = amount3 - amount2
                    return float(
                        h00 * left["value"]
                        + h10 * left.get("out_tangent", 0.0)
                        + h01 * right["value"]
                        + h11 * right.get("in_tangent", 0.0)
                    )
                return float(left["value"] + (right["value"] - left["value"]) * amount)
        return float(keys[-1]["value"])

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TimelineClip":
        if not isinstance(data, dict):
            raise TimelineError("Timeline clip must be an object")
        try:
            clip = cls(
                id=str(data["id"]),
                track_id=str(data["track_id"]),
                kind=str(data["kind"]),
                name=str(data.get("name") or data["kind"]),
                start=_number(data["start"], "clip start"),
                duration=_number(data["duration"], "clip duration"),
                source_in=_number(data.get("source_in", 0.0), "clip source_in"),
                asset_id=str(data["asset_id"]) if data.get("asset_id") is not None else None,
                script_line_id=(
                    str(data["script_line_id"]) if data.get("script_line_id") is not None else None
                ),
                group_id=(
                    str(data["group_id"]) if data.get("group_id") is not None else None
                ),
                auto_generated=data.get("auto_generated", False),
                enabled=data.get("enabled", True),
                volume=_number(data.get("volume", 1.0), "clip volume"),
                fade_in=_number(data.get("fade_in", 0.0), "clip fade_in"),
                fade_out=_number(data.get("fade_out", 0.0), "clip fade_out"),
                position_x=(
                    None if data.get("position_x") is None
                    else _number(data.get("position_x"), "character position_x")
                ),
                position_y=(
                    None if data.get("position_y") is None
                    else _number(data.get("position_y"), "character position_y")
                ),
                scale=_number(data.get("scale", 1.0), "character scale"),
                rotation_deg=_number(data.get("rotation_deg", 0.0), "character rotation_deg"),
                keyframes=data.get("keyframes", []),
                opacity=_number(data.get("opacity", 1.0), "clip opacity"),
            )
        except (KeyError, TypeError, ValueError) as exc:
            if isinstance(exc, TimelineError):
                raise
            raise TimelineError(f"Invalid timeline clip: {exc}") from exc
        if not clip.id or not clip.track_id or not clip.name.strip():
            raise TimelineError("Timeline clip id, track_id and name must not be empty")
        if clip.group_id is not None and not clip.group_id.strip():
            raise TimelineError("Timeline clip group_id must not be empty")
        if clip.kind not in CLIP_KINDS:
            raise TimelineError(f"Unsupported timeline clip kind: {clip.kind}")
        if clip.start < 0 or clip.source_in < 0:
            raise TimelineError("Clip start and source_in cannot be negative")
        if clip.duration < MIN_CLIP_DURATION_SEC:
            raise TimelineError(f"Clip duration must be at least {MIN_CLIP_DURATION_SEC} seconds")
        if not isinstance(clip.enabled, bool):
            raise TimelineError("Timeline clip enabled flag must be a boolean")
        if not isinstance(clip.auto_generated, bool):
            raise TimelineError("Timeline clip auto_generated flag must be a boolean")
        if clip.asset_id is None and clip.script_line_id is None:
            raise TimelineError("Timeline clip must reference an asset or a script line")
        _validate_audio_properties(clip.volume, clip.fade_in, clip.fade_out, clip.duration)
        if not 0.0 <= clip.opacity <= 1.0:
            raise TimelineError("Clip opacity must be between 0 and 1")
        clip.keyframes = _normalize_clip_keyframes(clip.kind, clip.duration, clip.keyframes)
        if clip.kind not in {"audio", "voice"} and (
            clip.volume != 1.0 or clip.fade_in != 0.0 or clip.fade_out != 0.0
        ):
            raise TimelineError("Audio properties are only supported on audio and voice clips")
        (
            clip.position_x,
            clip.position_y,
            clip.scale,
            clip.rotation_deg,
        ) = _validate_character_transform(
            clip.kind, clip.position_x, clip.position_y, clip.scale, clip.rotation_deg
        )
        return clip

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TimelineModel:
    tracks: list[TimelineTrack] = field(default_factory=list)
    clips: list[TimelineClip] = field(default_factory=list)
    frame_rate: float = 30.0

    @classmethod
    def create_default(cls, frame_rate: float = 30.0) -> "TimelineModel":
        return cls(
            frame_rate=_number(frame_rate, "timeline frame_rate"),
            tracks=[
                TimelineTrack.create("Video 1", "video"),
                TimelineTrack.create("Audio 1", "audio"),
                TimelineTrack.create("Overlay 1", "overlay"),
                TimelineTrack.create("Motion 1", "motion"),
            ],
        )

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "TimelineModel":
        if data is None or data == {}:
            return cls.create_default()
        if not isinstance(data, dict):
            raise TimelineError("Timeline root must be an object")
        version = data.get("schema_version")
        if type(version) is not int or version != TIMELINE_SCHEMA_VERSION:
            raise TimelineError(
                f"Unsupported timeline schema version: {version!r} "
                f"(supported: {TIMELINE_SCHEMA_VERSION})"
            )
        raw_tracks = data.get("tracks", [])
        raw_clips = data.get("clips", [])
        if not isinstance(raw_tracks, list) or not isinstance(raw_clips, list):
            raise TimelineError("Timeline tracks and clips must be arrays")
        model = cls(
            frame_rate=_number(data.get("frame_rate", 30.0), "timeline frame_rate"),
            tracks=[TimelineTrack.from_dict(item) for item in raw_tracks],
            clips=[TimelineClip.from_dict(item) for item in raw_clips],
        )
        if not 1.0 <= model.frame_rate <= 240.0:
            raise TimelineError("Timeline frame_rate must be between 1 and 240")
        model._validate()
        return model

    def to_dict(self) -> dict[str, Any]:
        self._validate()
        return {
            "schema_version": TIMELINE_SCHEMA_VERSION,
            "frame_rate": self.frame_rate,
            "tracks": [track.to_dict() for track in self.tracks],
            "clips": [clip.to_dict() for clip in self.clips],
        }

    def _validate(self) -> None:
        track_ids = [track.id for track in self.tracks]
        clip_ids = [clip.id for clip in self.clips]
        if len(track_ids) != len(set(track_ids)):
            raise TimelineError("Timeline contains duplicate track IDs")
        if len(clip_ids) != len(set(clip_ids)):
            raise TimelineError("Timeline contains duplicate clip IDs")
        if not 1.0 <= self.frame_rate <= 240.0 or not math.isfinite(self.frame_rate):
            raise TimelineError("Timeline frame_rate must be between 1 and 240")
        track_map = {track.id: track for track in self.tracks}
        for clip in self.clips:
            track = track_map.get(clip.track_id)
            if track is None:
                raise TimelineError(f"Clip references an unknown track: {clip.track_id}")
            if clip.kind not in TRACK_CLIP_KINDS[track.kind]:
                raise TimelineError(
                    f"Clip kind {clip.kind} is not supported on {track.kind} tracks"
                )
            if clip.start < 0 or clip.source_in < 0 or clip.duration < MIN_CLIP_DURATION_SEC:
                raise TimelineError(f"Clip has invalid timing values: {clip.id}")
            _validate_audio_properties(clip.volume, clip.fade_in, clip.fade_out, clip.duration)
            if not 0.0 <= clip.opacity <= 1.0:
                raise TimelineError("Clip opacity must be between 0 and 1")
            clip.keyframes = _normalize_clip_keyframes(clip.kind, clip.duration, clip.keyframes)
            if clip.kind not in {"audio", "voice"} and (
                clip.volume != 1.0 or clip.fade_in != 0.0 or clip.fade_out != 0.0
            ):
                raise TimelineError("Audio properties are only supported on audio and voice clips")
            _validate_character_transform(
                clip.kind, clip.position_x, clip.position_y, clip.scale, clip.rotation_deg
            )

    @property
    def duration_sec(self) -> float:
        return max((clip.end for clip in self.clips), default=0.0)

    def get_track(self, track_id: str) -> TimelineTrack | None:
        return next((track for track in self.tracks if track.id == track_id), None)

    def get_clip(self, clip_id: str) -> TimelineClip | None:
        return next((clip for clip in self.clips if clip.id == clip_id), None)

    def clips_for_track(self, track_id: str) -> list[TimelineClip]:
        return sorted(
            (clip for clip in self.clips if clip.track_id == track_id),
            key=lambda clip: (clip.start, clip.id),
        )

    def next_clip_after(self, clip_id: str) -> TimelineClip | None:
        """Return the next enabled clip on the same track without crossing overlaps."""
        current = self.get_clip(clip_id)
        if current is None:
            return None
        candidates = (
            clip for clip in self.clips
            if clip.id != current.id
            and clip.track_id == current.track_id
            and clip.kind == current.kind
            and clip.enabled
            and clip.start >= current.end - 1e-6
        )
        return min(candidates, key=lambda clip: (clip.start, clip.id), default=None)

    def add_track(self, name: str, kind: str) -> TimelineTrack:
        if kind not in TRACK_KINDS:
            raise TimelineError(f"Unsupported timeline track kind: {kind}")
        if not name.strip():
            raise TimelineError("Timeline track name must not be empty")
        track = TimelineTrack.create(name, kind)
        self.tracks.append(track)
        return track

    def remove_track(self, track_id: str, *, remove_clips: bool = False) -> bool:
        track = self.get_track(track_id)
        if track is None:
            return False
        linked = [clip for clip in self.clips if clip.track_id == track_id]
        if linked and not remove_clips:
            raise TimelineError("Track still contains clips; remove clips or use remove_clips=True")
        self.clips = [clip for clip in self.clips if clip.track_id != track_id]
        self.tracks = [item for item in self.tracks if item.id != track_id]
        return True

    def add_clip(
        self,
        track_id: str,
        kind: str,
        name: str,
        duration: float,
        *,
        start: float = 0.0,
        source_in: float = 0.0,
        asset_id: str | None = None,
        script_line_id: str | None = None,
        auto_generated: bool = False,
        volume: float = 1.0,
        fade_in: float = 0.0,
        fade_out: float = 0.0,
        position_x: float | None = None,
        position_y: float | None = None,
        scale: float = 1.0,
        rotation_deg: float = 0.0,
    ) -> TimelineClip:
        track = self.get_track(track_id)
        if track is None:
            raise TimelineError(f"Unknown timeline track: {track_id}")
        if kind not in CLIP_KINDS or kind not in TRACK_CLIP_KINDS[track.kind]:
            raise TimelineError(f"Clip kind {kind!r} is not supported on {track.kind} tracks")
        start_value = _number(start, "clip start")
        duration_value = _number(duration, "clip duration")
        source_value = _number(source_in, "clip source_in")
        if start_value < 0 or source_value < 0:
            raise TimelineError("Clip start and source_in cannot be negative")
        if duration_value < MIN_CLIP_DURATION_SEC:
            raise TimelineError(f"Clip duration must be at least {MIN_CLIP_DURATION_SEC} seconds")
        if asset_id is None and script_line_id is None:
            raise TimelineError("Timeline clip must reference an asset or a script line")
        if not isinstance(auto_generated, bool):
            raise TimelineError("Timeline clip auto_generated flag must be a boolean")
        if not name.strip():
            raise TimelineError("Timeline clip name must not be empty")
        volume_value = _number(volume, "clip volume")
        fade_in_value = _number(fade_in, "clip fade_in")
        fade_out_value = _number(fade_out, "clip fade_out")
        _validate_audio_properties(volume_value, fade_in_value, fade_out_value, duration_value)
        if kind not in {"audio", "voice"} and (
            volume_value != 1.0 or fade_in_value != 0.0 or fade_out_value != 0.0
        ):
            raise TimelineError("Audio properties are only supported on audio and voice clips")
        (
            position_x_value,
            position_y_value,
            scale_value,
            rotation_value,
        ) = _validate_character_transform(kind, position_x, position_y, scale, rotation_deg)
        clip = TimelineClip(
            id=uuid.uuid4().hex,
            track_id=track_id,
            kind=kind,
            name=name.strip(),
            start=start_value,
            duration=duration_value,
            source_in=source_value,
            asset_id=asset_id,
            script_line_id=script_line_id,
            auto_generated=auto_generated,
            volume=volume_value,
            fade_in=fade_in_value,
            fade_out=fade_out_value,
            position_x=position_x_value,
            position_y=position_y_value,
            scale=scale_value,
            rotation_deg=rotation_value,
        )
        self.clips.append(clip)
        return clip

    def upsert_voice_clip(
        self,
        preferred_track_id: str,
        name: str,
        duration: float,
        *,
        start: float,
        asset_id: str,
        script_line_id: str,
    ) -> tuple[TimelineClip, bool]:
        """Create a generated voice clip, but never overwrite an existing edit.

        A valid generated clip may have been moved, trimmed, or renamed by the
        user. Reopening/reconciling the script must preserve that timeline edit.
        Only its source asset reference is refreshed if the cached WAV changed.
        """
        existing = next(
            (
                clip for clip in self.clips
                if clip.kind == "voice" and clip.script_line_id == script_line_id
            ),
            None,
        )
        if existing is not None:
            changed = existing.asset_id != asset_id
            if changed:
                existing.asset_id = asset_id
            if existing.auto_generated:
                start_value = _number(start, "clip start")
                duration_value = _number(duration, "clip duration")
                if start_value < 0 or duration_value < MIN_CLIP_DURATION_SEC:
                    raise TimelineError("Generated voice timing is invalid")
                changed = changed or (
                    existing.name != name
                    or existing.start != start_value
                    or existing.duration != duration_value
                    or existing.source_in != 0.0
                )
                existing.name = name.strip()
                existing.start = start_value
                existing.duration = duration_value
                existing.source_in = 0.0
            return existing, changed

        created = self.add_clip(
            preferred_track_id,
            "voice",
            name,
            duration,
            start=start,
            asset_id=asset_id,
            script_line_id=script_line_id,
            auto_generated=True,
        )
        return created, True

    def upsert_script_subtitle_clip(
        self,
        preferred_track_id: str,
        name: str,
        duration: float,
        *,
        start: float,
        script_line_id: str,
    ) -> tuple[TimelineClip, bool]:
        """Create a script-linked subtitle once and preserve subsequent timeline edits."""
        existing = next(
            (
                clip for clip in self.clips
                if clip.kind == "text" and clip.script_line_id == script_line_id
            ),
            None,
        )
        if existing is not None:
            if not existing.auto_generated:
                return existing, False
            start_value = _number(start, "clip start")
            duration_value = _number(duration, "clip duration")
            if start_value < 0 or duration_value < MIN_CLIP_DURATION_SEC:
                raise TimelineError("Generated subtitle timing is invalid")
            changed = (
                existing.name != name
                or existing.start != start_value
                or existing.duration != duration_value
                or existing.source_in != 0.0
            )
            existing.name = name.strip()
            existing.start = start_value
            existing.duration = duration_value
            existing.source_in = 0.0
            return existing, changed

        created = self.add_clip(
            preferred_track_id,
            "text",
            name,
            duration,
            start=start,
            script_line_id=script_line_id,
            auto_generated=True,
        )
        return created, True

    @staticmethod
    def _snap(value: float, snap_seconds: float | None) -> float:
        if snap_seconds is None or snap_seconds <= 0:
            return value
        return round(value / snap_seconds) * snap_seconds

    def move_clips(
        self, moves: dict[str, tuple[float, str | None]]
    ) -> list[TimelineClip]:
        """Move clips atomically, expanding every touched persistent group.

        A grouped move uses the same timeline delta and track-row offset for
        every member. Callers may provide one member or the complete group;
        conflicting per-member destinations are rejected before mutation.
        """
        if not isinstance(moves, dict) or not moves:
            return []

        requested: dict[str, tuple[float, TimelineTrack]] = {}
        for clip_id, destination in moves.items():
            clip = self.get_clip(clip_id)
            if clip is None:
                raise TimelineError(f"Unknown timeline clip: {clip_id}")
            if not isinstance(destination, (tuple, list)) or len(destination) != 2:
                raise TimelineError("Each clip move must contain start and track_id")
            start = _number(destination[0], "clip start")
            if start < 0:
                raise TimelineError("Clip start cannot be negative")
            source_track = self.get_track(clip.track_id)
            destination_track = self.get_track(destination[1] or clip.track_id)
            if source_track is None or destination_track is None:
                raise TimelineError("Source or destination track does not exist")
            requested[clip_id] = (start, destination_track)

        planned = dict(requested)
        track_indexes = {track.id: index for index, track in enumerate(self.tracks)}
        touched_group_ids = {
            clip.group_id
            for clip_id in requested
            if (clip := self.get_clip(clip_id)) is not None and clip.group_id is not None
        }
        for group_id in touched_group_ids:
            members = [clip for clip in self.clips if clip.group_id == group_id]
            requested_members = [clip for clip in members if clip.id in requested]
            if not requested_members:
                continue

            reference = requested_members[0]
            reference_start, reference_track = requested[reference.id]
            reference_source = self.get_track(reference.track_id)
            if reference_source is None:
                raise TimelineError("Source or destination track does not exist")
            time_delta = reference_start - reference.start
            row_delta = (
                track_indexes[reference_track.id] - track_indexes[reference_source.id]
            )

            for member in requested_members[1:]:
                member_start, member_track = requested[member.id]
                member_source = self.get_track(member.track_id)
                if member_source is None:
                    raise TimelineError("Source or destination track does not exist")
                member_delta = member_start - member.start
                member_row_delta = (
                    track_indexes[member_track.id] - track_indexes[member_source.id]
                )
                if (
                    not math.isclose(member_delta, time_delta, rel_tol=0.0, abs_tol=1e-9)
                    or member_row_delta != row_delta
                ):
                    raise TimelineError("Grouped clips must move together with one offset")

            for member in members:
                source_index = track_indexes.get(member.track_id)
                if source_index is None:
                    raise TimelineError("Source or destination track does not exist")
                destination_index = source_index + row_delta
                if not 0 <= destination_index < len(self.tracks):
                    raise TimelineError("Grouped clip move exceeds the available tracks")
                destination_track = self.tracks[destination_index]
                planned[member.id] = (
                    _number(member.start + time_delta, "clip start"),
                    destination_track,
                )

        validated: dict[str, tuple[TimelineClip, float, TimelineTrack]] = {}
        for clip_id, (start, destination_track) in planned.items():
            clip = self.get_clip(clip_id)
            if clip is None:
                raise TimelineError(f"Unknown timeline clip: {clip_id}")
            source_track = self.get_track(clip.track_id)
            if source_track is None:
                raise TimelineError("Source or destination track does not exist")
            if source_track.locked or destination_track.locked:
                raise TimelineError("Locked tracks cannot be moved")
            if clip.kind not in TRACK_CLIP_KINDS[destination_track.kind]:
                raise TimelineError("Clip cannot be moved to a track of a different kind")
            validated[clip_id] = (clip, start, destination_track)

        moved = []
        for clip, start, track in validated.values():
            clip.start = start
            clip.track_id = track.id
            clip.auto_generated = False
            moved.append(clip)
        return moved

    def _expand_grouped_clip_ids(self, clip_ids) -> set[str]:
        """Include every member of a selected group and reject stale IDs."""
        selected_ids = {str(clip_id) for clip_id in clip_ids}
        known_ids = {clip.id for clip in self.clips}
        unknown_ids = selected_ids - known_ids
        if unknown_ids:
            raise TimelineError(f"Unknown timeline clip: {sorted(unknown_ids)[0]}")
        selected_group_ids = {
            clip.group_id for clip in self.clips
            if clip.id in selected_ids and clip.group_id is not None
        }
        return selected_ids | {
            clip.id for clip in self.clips
            if clip.group_id is not None and clip.group_id in selected_group_ids
        }

    def group_clips(self, clip_ids) -> list[TimelineClip]:
        """Persistently group selected clips; selecting one member expands its group."""
        selected_ids = self._expand_grouped_clip_ids(clip_ids)
        if len(selected_ids) < 2:
            raise TimelineError("At least two clips are required to create a group")
        selected = [clip for clip in self.clips if clip.id in selected_ids]
        for clip in selected:
            track = self.get_track(clip.track_id)
            if track is None:
                raise TimelineError(f"Clip references an unknown track: {clip.track_id}")
            if track.locked:
                raise TimelineError(f"Track is locked: {track.name}")
        group_id = uuid.uuid4().hex
        for clip in selected:
            clip.group_id = group_id
        return selected

    def ungroup_clips(self, clip_ids) -> list[TimelineClip]:
        """Ungroup selected clips and all members of any group they touch."""
        selected_ids = self._expand_grouped_clip_ids(clip_ids)
        selected = [
            clip for clip in self.clips
            if clip.id in selected_ids and clip.group_id is not None
        ]
        for clip in selected:
            track = self.get_track(clip.track_id)
            if track is None:
                raise TimelineError(f"Clip references an unknown track: {clip.track_id}")
            if track.locked:
                raise TimelineError(f"Track is locked: {track.name}")
        for clip in selected:
            clip.group_id = None
        return selected

    def duplicate_clips(
        self,
        clip_ids,
        *,
        offset_seconds: float | None = None,
    ) -> list[TimelineClip]:
        """Duplicate clips atomically, preserving edits and group relationships.

        By default the copy is placed immediately after the selected time span.
        A selected member duplicates its complete group so grouping is never
        silently broken by a normal duplicate operation.
        """
        selected_ids = self._expand_grouped_clip_ids(clip_ids)
        if not selected_ids:
            return []
        selected = [clip for clip in self.clips if clip.id in selected_ids]
        for clip in selected:
            track = self.get_track(clip.track_id)
            if track is None:
                raise TimelineError(f"Clip references an unknown track: {clip.track_id}")
            if track.locked:
                raise TimelineError(f"Track is locked: {track.name}")
        span_start = min(clip.start for clip in selected)
        span_end = max(clip.end for clip in selected)
        offset = (
            span_end - span_start
            if offset_seconds is None
            else _number(offset_seconds, "duplicate offset")
        )
        if offset < 0.0:
            raise TimelineError("Duplicate offset cannot be negative")

        duplicated = []
        duplicated_groups: dict[str, str] = {}
        for clip in selected:
            group_id = None
            if clip.group_id is not None:
                group_id = duplicated_groups.setdefault(
                    clip.group_id, uuid.uuid4().hex
                )
            duplicated.append(replace(
                clip,
                id=uuid.uuid4().hex,
                name=f"{clip.name} コピー",
                start=_number(clip.start + offset, "duplicate clip start"),
                group_id=group_id,
                keyframes=[dict(item) for item in clip.keyframes],
                auto_generated=False,
            ))
        self.clips.extend(duplicated)
        return duplicated

    def paste_clips(
        self,
        clip_snapshots: list[dict[str, Any]],
        start_seconds: float,
    ) -> list[TimelineClip]:
        """Paste copied clip snapshots at a timeline position, preserving relative offsets.

        Validation is completed before the model is changed, so a locked or
        incompatible destination cannot leave a partially pasted selection.
        """
        if not isinstance(clip_snapshots, list):
            raise TimelineError("Clipboard clips must be an array")
        if not clip_snapshots:
            return []
        target_start = _number(start_seconds, "paste start")
        if target_start < 0.0:
            raise TimelineError("Paste start cannot be negative")

        sources = [TimelineClip.from_dict(item) for item in clip_snapshots]
        for clip in sources:
            track = self.get_track(clip.track_id)
            if track is None:
                raise TimelineError(f"Clip references an unknown track: {clip.track_id}")
            if track.locked:
                raise TimelineError(f"Track is locked: {track.name}")
            if clip.kind not in TRACK_CLIP_KINDS[track.kind]:
                raise TimelineError(
                    f"Clip kind {clip.kind} is not supported on {track.kind} tracks"
                )

        origin = min(clip.start for clip in sources)
        pasted_groups: dict[str, str] = {}
        pasted = []
        for clip in sources:
            group_id = None
            if clip.group_id is not None:
                group_id = pasted_groups.setdefault(clip.group_id, uuid.uuid4().hex)
            pasted.append(replace(
                clip,
                id=uuid.uuid4().hex,
                name=f"{clip.name} コピー",
                start=_number(target_start + clip.start - origin, "pasted clip start"),
                group_id=group_id,
                keyframes=[dict(item) for item in clip.keyframes],
                auto_generated=False,
            ))

        original_clips = self.clips
        self.clips = [*self.clips, *pasted]
        try:
            self._validate()
        except Exception:
            self.clips = original_clips
            raise
        return pasted

    def move_clip(
        self,
        clip_id: str,
        start: float,
        *,
        track_id: str | None = None,
        snap_seconds: float | None = 0.1,
    ) -> TimelineClip:
        clip = self.get_clip(clip_id)
        if clip is None:
            raise TimelineError(f"Unknown timeline clip: {clip_id}")
        new_start = self._snap(_number(start, "clip start"), snap_seconds)
        if new_start < 0:
            raise TimelineError("Clip start cannot be negative")
        destination_track = self.get_track(track_id or clip.track_id)
        if destination_track is None:
            raise TimelineError(f"Unknown timeline track: {track_id}")
        self.move_clips({clip_id: (new_start, destination_track.id)})
        return clip

    def trim_clip(
        self,
        clip_id: str,
        *,
        source_in: float | None = None,
        duration: float | None = None,
    ) -> TimelineClip:
        clip = self.get_clip(clip_id)
        if clip is None:
            raise TimelineError(f"Unknown timeline clip: {clip_id}")
        new_source_in = clip.source_in if source_in is None else _number(source_in, "clip source_in")
        new_duration = clip.duration if duration is None else _number(duration, "clip duration")
        if new_source_in < 0:
            raise TimelineError("Clip source_in cannot be negative")
        if new_duration < MIN_CLIP_DURATION_SEC:
            raise TimelineError(f"Clip duration must be at least {MIN_CLIP_DURATION_SEC} seconds")
        clip.source_in = new_source_in
        clip.duration = new_duration
        clip.auto_generated = False
        # A shorter trim must not leave an invalid fade outside the new clip bounds.
        clip.fade_in = min(clip.fade_in, new_duration)
        clip.fade_out = min(clip.fade_out, new_duration)
        clip.keyframes = [item for item in clip.keyframes if item["time"] <= new_duration + 1e-9]
        return clip

    def slip_clips(self, source_ins: dict[str, float]) -> list[TimelineClip]:
        """Atomically adjust source in-points without moving or resizing clips.

        A slip edit changes which part of the source media is visible while
        preserving each clip's timeline start and duration.
        """
        if not isinstance(source_ins, dict) or not source_ins:
            return []
        validated: dict[str, tuple[TimelineClip, float]] = {}
        for clip_id, source_in in source_ins.items():
            clip = self.get_clip(clip_id)
            if clip is None:
                raise TimelineError(f"Unknown timeline clip: {clip_id}")
            new_source_in = _number(source_in, "clip source_in")
            if new_source_in < 0.0:
                raise TimelineError("Clip source_in cannot be negative")
            track = self.get_track(clip.track_id)
            if track is None:
                raise TimelineError(f"Clip references an unknown track: {clip.track_id}")
            if track.locked:
                raise TimelineError(f"Track is locked: {track.name}")
            validated[clip_id] = (clip, new_source_in)

        slipped: list[TimelineClip] = []
        for clip, new_source_in in validated.values():
            clip.source_in = new_source_in
            clip.auto_generated = False
            slipped.append(clip)
        return slipped

    def roll_edit(
        self,
        left_clip_id: str,
        right_clip_id: str,
        delta_seconds: float,
    ) -> tuple[TimelineClip, TimelineClip]:
        """Move the cut between two adjacent clips without changing sequence length.

        The left clip grows by delta_seconds. The right clip moves by the same
        amount, shrinks by that amount, and advances its source in-point so its
        source out-point remains unchanged. All validation happens before any
        clip is mutated.
        """
        if left_clip_id == right_clip_id:
            raise TimelineError("Roll edit requires two different clips")
        left = self.get_clip(left_clip_id)
        right = self.get_clip(right_clip_id)
        if left is None or right is None:
            raise TimelineError("Roll edit references an unknown clip")
        if left.track_id != right.track_id:
            raise TimelineError("Roll edit clips must be on the same track")
        track = self.get_track(left.track_id)
        if track is None:
            raise TimelineError("Roll edit track no longer exists")
        if track.locked:
            raise TimelineError(f"Track is locked: {track.name}")

        tolerance = max(1e-6, 0.5 / max(1.0, self.frame_rate))
        if abs(right.start - left.end) > tolerance:
            raise TimelineError("Roll edit requires adjacent clips with a shared cut")

        delta = _number(delta_seconds, "roll edit delta")
        new_left_duration = left.duration + delta
        new_right_start = right.start + delta
        new_right_duration = right.duration - delta
        new_right_source_in = right.source_in + delta
        if new_left_duration < MIN_CLIP_DURATION_SEC:
            raise TimelineError("Roll edit would make the left clip too short")
        if new_right_duration < MIN_CLIP_DURATION_SEC:
            raise TimelineError("Roll edit would make the right clip too short")
        if new_right_start < 0.0:
            raise TimelineError("Roll edit would move the right clip before zero")
        if new_right_source_in < 0.0:
            raise TimelineError("Roll edit would move the right source in-point before zero")

        new_left_fade_in = min(left.fade_in, new_left_duration)
        new_left_fade_out = min(left.fade_out, new_left_duration)
        new_right_fade_in = min(right.fade_in, new_right_duration)
        new_right_fade_out = min(right.fade_out, new_right_duration)

        left.duration = new_left_duration
        left.fade_in = new_left_fade_in
        left.fade_out = new_left_fade_out
        left.auto_generated = False
        right.start = new_right_start
        right.duration = new_right_duration
        right.source_in = new_right_source_in
        right.fade_in = new_right_fade_in
        right.fade_out = new_right_fade_out
        right.auto_generated = False
        return left, right

    def set_audio_properties(
        self,
        clip_id: str,
        *,
        volume: float | None = None,
        fade_in: float | None = None,
        fade_out: float | None = None,
    ) -> TimelineClip:
        """Set non-destructive preview gain and edge fades for an audio clip."""
        clip = self.get_clip(clip_id)
        if clip is None:
            raise TimelineError(f"Unknown timeline clip: {clip_id}")
        track = self.get_track(clip.track_id)
        if clip.kind not in {"audio", "voice"} or track is None or track.kind != "audio":
            raise TimelineError("Audio properties require an audio or voice clip on an audio track")
        new_volume = clip.volume if volume is None else _number(volume, "clip volume")
        new_fade_in = clip.fade_in if fade_in is None else _number(fade_in, "clip fade_in")
        new_fade_out = clip.fade_out if fade_out is None else _number(fade_out, "clip fade_out")
        _validate_audio_properties(new_volume, new_fade_in, new_fade_out, clip.duration)
        clip.volume = new_volume
        clip.fade_in = new_fade_in
        clip.fade_out = new_fade_out
        clip.auto_generated = False
        return clip

    def set_keyframe(
        self,
        clip_id: str,
        local_time: float,
        value: float,
        *,
        interpolation: str = "linear",
        property_name: str = "volume",
    ) -> dict[str, Any]:
        """Add or replace a frame-snapped clip-property keyframe."""
        clip = self.get_clip(clip_id)
        if clip is None:
            raise TimelineError(f"Unknown timeline clip: {clip_id}")
        track = self.get_track(clip.track_id)
        if property_name == "volume":
            if clip.kind not in {"audio", "voice"} or track is None or track.kind != "audio":
                raise TimelineError("Volume keyframes require an audio or voice clip on an audio track")
        elif property_name in KEYFRAME_PROPERTY_RANGES and property_name != "volume":
            if clip.kind not in VISUAL_CLIP_KINDS or track is None or track.kind not in {"video", "overlay", "other"}:
                raise TimelineError("Visual keyframes require a video, image, or character clip")
        else:
            raise TimelineError(f"Unsupported keyframe property: {property_name}")
        if not isinstance(interpolation, str) or interpolation not in KEYFRAME_INTERPOLATIONS:
            raise TimelineError(f"Unsupported keyframe interpolation: {interpolation}")
        requested_time = _number(local_time, "keyframe time")
        if isinstance(local_time, bool) or isinstance(value, bool):
            raise TimelineError("Keyframe time and value must be numbers")
        if not 0.0 <= requested_time <= clip.duration:
            raise TimelineError("Keyframe time must be within the clip duration")
        key_value = _number(value, "keyframe value")
        minimum, maximum = KEYFRAME_PROPERTY_RANGES[property_name]
        if not minimum <= key_value <= maximum:
            raise TimelineError(
                f"{property_name} keyframe value must be between {minimum:g} and {maximum:g}"
            )
        key_time = min(
            clip.duration,
            max(0.0, round(requested_time * self.frame_rate) / self.frame_rate),
        )
        property_keys = [
            item for item in clip.keyframes
            if item.get("property", "volume") == property_name
        ]
        replacing = any(abs(item["time"] - key_time) <= 1e-9 for item in property_keys)
        if not replacing and len(clip.keyframes) >= MAX_CLIP_KEYFRAMES:
            raise TimelineError(f"A clip cannot contain more than {MAX_CLIP_KEYFRAMES} keyframes")
        clip.keyframes = [
            item for item in clip.keyframes
            if not (
                item.get("property", "volume") == property_name
                and abs(item["time"] - key_time) <= 1e-9
            )
        ]
        keyframe = {
            "property": property_name,
            "time": key_time,
            "value": key_value,
            "interpolation": interpolation,
        }
        clip.keyframes.append(keyframe)
        clip.keyframes.sort(key=lambda item: (item["time"], item["property"]))
        clip.auto_generated = False
        return dict(keyframe)

    def remove_keyframe(
        self,
        clip_id: str,
        local_time: float,
        *,
        tolerance: float | None = None,
        property_name: str = "volume",
    ) -> bool:
        """Remove the nearest keyframe for one property within the supplied tolerance."""
        clip = self.get_clip(clip_id)
        if clip is None:
            raise TimelineError(f"Unknown timeline clip: {clip_id}")
        if property_name not in KEYFRAME_PROPERTY_RANGES:
            raise TimelineError(f"Unsupported keyframe property: {property_name}")
        if property_name == "volume" and clip.kind not in {"audio", "voice"}:
            raise TimelineError("Volume keyframes require an audio or voice clip")
        if property_name != "volume" and clip.kind not in VISUAL_CLIP_KINDS:
            raise TimelineError("Visual keyframes require a video, image, or character clip")
        sample_time = _number(local_time, "keyframe time")
        limit = max(1e-6, 0.5 / self.frame_rate) if tolerance is None else _number(
            tolerance, "keyframe removal tolerance"
        )
        if limit < 0.0:
            raise TimelineError("Keyframe removal tolerance cannot be negative")
        property_keys = [
            item for item in clip.keyframes
            if item.get("property", "volume") == property_name
        ]
        if not property_keys:
            return False
        nearest = min(property_keys, key=lambda item: abs(item["time"] - sample_time))
        if abs(nearest["time"] - sample_time) > limit:
            return False
        clip.keyframes.remove(nearest)
        clip.auto_generated = False
        return True

    def set_visual_transform(
        self,
        clip_id: str,
        *,
        position_x: float | None = None,
        position_y: float | None = None,
        scale: float = 1.0,
        rotation_deg: float = 0.0,
        opacity: float | None = None,
    ) -> TimelineClip:
        """Set the base transform for a video, image, or character clip."""
        clip = self.get_clip(clip_id)
        if clip is None:
            raise TimelineError(f"Unknown timeline clip: {clip_id}")
        if clip.kind not in VISUAL_CLIP_KINDS:
            raise TimelineError("Visual transforms require a video, image, or character clip")
        (
            clip.position_x,
            clip.position_y,
            clip.scale,
            clip.rotation_deg,
        ) = _validate_character_transform(
            clip.kind, position_x, position_y, scale, rotation_deg
        )
        if opacity is not None:
            normalized_opacity = _number(opacity, "clip opacity")
            if not 0.0 <= normalized_opacity <= 1.0:
                raise TimelineError("Clip opacity must be between 0 and 1")
            clip.opacity = normalized_opacity
        return clip

    def set_character_transform(
        self,
        clip_id: str,
        *,
        position_x: float | None = None,
        position_y: float | None = None,
        scale: float = 1.0,
        rotation_deg: float = 0.0,
    ) -> TimelineClip:
        """Set normalized stage position, relative size, and rotation on a character."""
        clip = self.get_clip(clip_id)
        if clip is None:
            raise TimelineError(f"Unknown timeline clip: {clip_id}")
        if clip.kind != "character":
            raise TimelineError("Visual transforms require a character clip")
        return self.set_visual_transform(
            clip_id,
            position_x=position_x,
            position_y=position_y,
            scale=scale,
            rotation_deg=rotation_deg,
        )

    def split_clip(self, clip_id: str, at_seconds: float) -> tuple[TimelineClip, TimelineClip]:
        clip = self.get_clip(clip_id)
        if clip is None:
            raise TimelineError(f"Unknown timeline clip: {clip_id}")
        split_at = _number(at_seconds, "split time")
        if not clip.start + MIN_CLIP_DURATION_SEC <= split_at <= clip.end - MIN_CLIP_DURATION_SEC:
            raise TimelineError("Split point must leave at least 0.05 seconds on both sides")
        left_duration = split_at - clip.start
        original_keyframes = [dict(item) for item in clip.keyframes]
        split_local_time = split_at - clip.start
        left_keyframes: list[dict[str, Any]] = []
        right_keyframes: list[dict[str, Any]] = []
        property_names = sorted({item.get("property", "volume") for item in original_keyframes})
        for property_name in property_names:
            property_keys = [
                dict(item) for item in original_keyframes
                if item.get("property", "volume") == property_name
            ]
            if not property_keys:
                continue
            split_value = clip.keyframed_value(property_name, split_local_time)
            exact_keyframe = next(
                (
                    item for item in property_keys
                    if abs(item["time"] - split_local_time) <= 1e-9
                ),
                None,
            )
            split_segment = next(
                (
                    (left, right) for left, right in zip(property_keys, property_keys[1:])
                    if left["time"] < split_local_time < right["time"]
                ),
                None,
            )
            left_property_keys = [
                dict(item) for item in property_keys
                if item["time"] < left_duration - 1e-9
            ]
            left_boundary = {
                "property": property_name,
                "time": left_duration,
                "value": split_value,
                "interpolation": "linear",
            }
            right_anchor = {
                "property": property_name,
                "time": 0.0,
                "value": split_value,
                "interpolation": "linear",
            }
            right_property_keys: list[dict[str, Any]] = []
            if exact_keyframe is not None:
                left_boundary.update(exact_keyframe)
                left_boundary["time"] = left_duration
                right_anchor.update(exact_keyframe)
                right_anchor["time"] = 0.0
            elif split_segment is not None:
                left_key, right_key = split_segment
                progress = (
                    (split_local_time - left_key["time"])
                    / (right_key["time"] - left_key["time"])
                )
                if left_key["interpolation"] in {"ease_in_out", "cubic"}:
                    if left_key["interpolation"] == "ease_in_out":
                        start_tangent = end_tangent = 0.0
                    else:
                        start_tangent = float(left_key.get("out_tangent", 0.0))
                        end_tangent = float(right_key.get("in_tangent", 0.0))
                    p0 = float(left_key["value"])
                    p1 = p0 + start_tangent / 3.0
                    p3 = float(right_key["value"])
                    p2 = p3 - end_tangent / 3.0
                    lerp = lambda a, b: a + (b - a) * progress
                    q0, q1, q2 = lerp(p0, p1), lerp(p1, p2), lerp(p2, p3)
                    r0, r1 = lerp(q0, q1), lerp(q1, q2)
                    split_curve_value = lerp(r0, r1)
                    left_out = 3.0 * (q0 - p0)
                    left_in = 3.0 * (split_curve_value - r0)
                    right_out = 3.0 * (r1 - split_curve_value)
                    right_in = 3.0 * (p3 - q2)
                    if left_property_keys:
                        left_property_keys[-1]["interpolation"] = "cubic"
                        left_property_keys[-1]["out_tangent"] = left_out
                    left_boundary["value"] = split_curve_value
                    left_boundary["in_tangent"] = left_in
                    right_anchor.update({
                        "value": split_curve_value,
                        "interpolation": "cubic",
                        "out_tangent": right_out,
                    })
                    next_key = {
                        **right_key,
                        "time": right_key["time"] - left_duration,
                        "in_tangent": right_in,
                    }
                    right_property_keys = [right_anchor, next_key]
                    right_property_keys.extend(
                        {**item, "time": item["time"] - left_duration}
                        for item in property_keys
                        if item["time"] > right_key["time"] + 1e-9
                    )
                else:
                    right_anchor["interpolation"] = left_key["interpolation"]
            if not right_property_keys:
                right_property_keys = [right_anchor]
                right_property_keys.extend(
                    {**item, "time": item["time"] - left_duration}
                    for item in property_keys
                    if item["time"] > left_duration + 1e-9
                )
            left_property_keys.append(left_boundary)
            left_keyframes.extend(left_property_keys)
            right_keyframes.extend(right_property_keys)
        left_keyframes.sort(key=lambda item: (item["time"], item["property"]))
        right_keyframes.sort(key=lambda item: (item["time"], item["property"]))
        right = TimelineClip(
            id=uuid.uuid4().hex,
            track_id=clip.track_id,
            kind=clip.kind,
            name=f"{clip.name} (2)",
            start=split_at,
            duration=clip.duration - left_duration,
            source_in=clip.source_in + left_duration,
            asset_id=clip.asset_id,
            script_line_id=clip.script_line_id,
            group_id=clip.group_id,
            auto_generated=False,
            enabled=clip.enabled,
            volume=clip.volume,
            fade_in=0.0,
            fade_out=min(clip.fade_out, clip.duration - left_duration),
            position_x=clip.position_x,
            position_y=clip.position_y,
            scale=clip.scale,
            rotation_deg=clip.rotation_deg,
            keyframes=right_keyframes,
            opacity=clip.opacity,
        )
        clip.duration = left_duration
        clip.keyframes = left_keyframes
        clip.auto_generated = False
        clip.fade_in = min(clip.fade_in, left_duration)
        clip.fade_out = 0.0
        self.clips.append(right)
        return clip, right

    def ripple_delete_clips(self, clip_ids: list[str] | set[str] | tuple[str, ...]) -> list[str]:
        """Remove clips and close their time ranges on each affected unlocked track.

        Selected intervals on a track are merged before following clips move,
        preventing overlapping selections from double-counting deleted time.
        """
        selected_ids = {str(clip_id) for clip_id in clip_ids}
        selected = [clip for clip in self.clips if clip.id in selected_ids]
        if not selected:
            return []
        by_track: dict[str, list[tuple[float, float]]] = {}
        for clip in selected:
            track = self.get_track(clip.track_id)
            if track is None:
                raise TimelineError(f"Clip references an unknown track: {clip.track_id}")
            if track.locked:
                raise TimelineError(f"Track is locked: {track.name}")
            by_track.setdefault(track.id, []).append((clip.start, clip.end))

        merged_by_track: dict[str, list[tuple[float, float]]] = {}
        for track_id, intervals in by_track.items():
            merged: list[list[float]] = []
            for start, end in sorted(intervals):
                if merged and start <= merged[-1][1] + 1e-9:
                    merged[-1][1] = max(merged[-1][1], end)
                else:
                    merged.append([start, end])
            merged_by_track[track_id] = [(start, end) for start, end in merged]

        deleted_ids = {clip.id for clip in selected}
        for clip in self.clips:
            intervals = merged_by_track.get(clip.track_id)
            if not intervals or clip.id in deleted_ids:
                continue
            shift = sum(end - start for start, end in intervals if end <= clip.start + 1e-9)
            if shift > 0.0:
                clip.start = max(0.0, clip.start - shift)
                clip.auto_generated = False

        self.clips = [clip for clip in self.clips if clip.id not in deleted_ids]
        return [clip.id for clip in selected]

    def remove_clip(self, clip_id: str) -> bool:
        if self.get_clip(clip_id) is None:
            return False
        self.clips = [clip for clip in self.clips if clip.id != clip_id]
        return True
