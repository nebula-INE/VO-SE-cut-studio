"""Timeline-positioned automatic lip-sync for character previews."""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Any

from lipsync import LipSyncFrame, mouth_openness_at, vowels_at
from timeline_audio import active_audio_clips, clip_volume_at
from timeline_model import TimelineModel


def timeline_lipsync_state(
    model: TimelineModel,
    timeline_seconds: float,
    frames_by_clip: Mapping[str, Sequence[LipSyncFrame]],
) -> dict[str, Any] | None:
    """Return lip-sync for an active character using the timeline audio clock.

    Voice source offsets, fades, gain, muted tracks, and clip boundaries all use
    the same timeline model as audio preview. Concurrent voices use the
    strongest effective mouth signal so vowel weights remain coherent.
    """
    try:
        position = float(timeline_seconds)
    except (TypeError, ValueError, OverflowError):
        return None
    if not math.isfinite(position) or position < 0.0:
        return None

    character_active = any(
        clip.kind == "character"
        and clip.enabled
        and clip.start <= position < clip.end
        and (track := model.get_track(clip.track_id)) is not None
        and track.kind in {"overlay", "other"}
        and track.visible
        and not track.muted
        for clip in model.clips
    )
    if not character_active:
        return None

    candidates: list[tuple[float, dict[str, float]]] = []
    for clip, _track in active_audio_clips(model, position):
        if clip.kind != "voice":
            continue
        frames = frames_by_clip.get(clip.id)
        if not frames:
            continue
        local_time = clip.source_time_at(position)
        gain = clip_volume_at(clip, position)
        openness = min(1.0, max(0.0, mouth_openness_at(list(frames), local_time) * gain))
        vowels = {
            name: min(1.0, max(0.0, float(weight) * gain))
            for name, weight in vowels_at(list(frames), local_time).items()
            if math.isfinite(float(weight))
        }
        total = sum(vowels.values())
        if total > openness and total > 0.0:
            factor = openness / total
            vowels = {name: weight * factor for name, weight in vowels.items()}
        candidates.append((openness, vowels))

    if not candidates:
        return {"mouth_openness": 0.0, "vowels": {}}
    openness, vowels = max(candidates, key=lambda item: item[0])
    return {"mouth_openness": openness, "vowels": vowels}
