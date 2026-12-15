from __future__ import annotations

import pytest

from timeline_model import TimelineError, TimelineModel


def _audio_clip():
    model = TimelineModel.create_default(frame_rate=30.0)
    track = next(item for item in model.tracks if item.kind == "audio")
    clip = model.add_clip(track.id, "audio", "music", 4.0, asset_id="music")
    return model, clip


def test_volume_keyframes_snap_to_frames_and_interpolate_linearly():
    model, clip = _audio_clip()
    first = model.set_keyframe(clip.id, 0.01, 0.2)
    second = model.set_keyframe(clip.id, 2.01, 0.8)
    assert first["time"] == pytest.approx(0.0)
    assert second["time"] == pytest.approx(2.0)
    assert clip.keyframed_value("volume", 1.0) == pytest.approx(0.5)
    assert clip.keyframed_value("volume", 3.0) == pytest.approx(0.8)


def test_volume_keyframes_support_hold_and_ease_in_out_interpolation():
    model, clip = _audio_clip()
    model.set_keyframe(clip.id, 0.0, 0.2, interpolation="hold")
    model.set_keyframe(clip.id, 2.0, 0.8)
    assert clip.keyframed_value("volume", 1.0) == pytest.approx(0.2)
    assert clip.keyframed_value("volume", 2.0) == pytest.approx(0.8)
    model.set_keyframe(clip.id, 0.0, 0.2, interpolation="ease_in_out")
    assert clip.keyframed_value("volume", 0.5) == pytest.approx(0.29375)
    assert clip.keyframed_value("volume", 1.0) == pytest.approx(0.5)


def test_volume_keyframe_upsert_and_remove_near_playhead():
    model, clip = _audio_clip()
    model.set_keyframe(clip.id, 1.0, 0.25)
    model.set_keyframe(clip.id, 1.0, 0.75, interpolation="hold")
    assert len(clip.keyframes) == 1
    assert clip.keyframes[0]["value"] == pytest.approx(0.75)
    assert clip.keyframes[0]["interpolation"] == "hold"
    assert model.remove_keyframe(clip.id, 1.0)
    assert not model.remove_keyframe(clip.id, 1.0)


def test_keyframes_round_trip_and_duplicate_without_shared_mutable_state():
    model, clip = _audio_clip()
    model.set_keyframe(clip.id, 0.0, 0.1)
    model.set_keyframe(clip.id, 2.0, 0.9, interpolation="ease_in_out")
    restored = TimelineModel.from_dict(model.to_dict())
    restored_clip = restored.get_clip(clip.id)
    assert restored_clip is not None
    assert restored_clip.keyframes == clip.keyframes
    duplicate = model.duplicate_clips([clip.id])[0]
    duplicate.keyframes[0]["value"] = 0.5
    assert clip.keyframes[0]["value"] == pytest.approx(0.1)


def test_keyframes_are_validated_on_load_and_pruned_when_clip_is_trimmed():
    model, clip = _audio_clip()
    model.set_keyframe(clip.id, 3.0, 0.9)
    payload = model.to_dict()
    payload["clips"][0]["keyframes"][0]["value"] = 1.2
    with pytest.raises(TimelineError, match="between 0 and 1"):
        TimelineModel.from_dict(payload)
    model.trim_clip(clip.id, duration=2.0)
    assert clip.keyframes == []


def test_keyframes_are_preserved_continuously_when_a_clip_is_split():
    model, clip = _audio_clip()
    model.set_keyframe(clip.id, 0.0, 0.0)
    model.set_keyframe(clip.id, 4.0, 1.0)
    expected = clip.keyframed_value("volume", 2.0)
    left, right = model.split_clip(clip.id, 2.0)
    assert left.keyframed_value("volume", left.duration) == pytest.approx(expected)
    assert right.keyframed_value("volume", 0.0) == pytest.approx(expected)
    assert right.keyframes[-1]["time"] == pytest.approx(2.0)


def test_volume_keyframes_reject_unsupported_properties_and_interpolation():
    model, clip = _audio_clip()
    payload = model.to_dict()
    payload["clips"][0]["keyframes"] = [
        {"property": "opacity", "time": 0.0, "value": 1.0}
    ]
    with pytest.raises(TimelineError, match="Unsupported keyframe property"):
        TimelineModel.from_dict(payload)
    with pytest.raises(TimelineError, match="Unsupported keyframe interpolation"):
        model.set_keyframe(clip.id, 0.0, 0.5, interpolation="spline")



@pytest.mark.parametrize(
    ("interpolation", "split_at", "sample"),
    [
        ("hold", 2.0, 1.0),
        ("ease_in_out", 2.0, 1.0),
        ("ease_in_out", 1.0, 0.5),
    ],
)
def test_clip_split_preserves_interpolation_to_the_right(
    interpolation, split_at, sample
):
    model, clip = _audio_clip()
    model.set_keyframe(clip.id, 0.0, 0.2, interpolation=interpolation)
    model.set_keyframe(clip.id, 4.0, 0.8)
    original_value = clip.keyframed_value("volume", split_at + sample)
    _left, right = model.split_clip(clip.id, split_at)
    assert right.keyframed_value("volume", sample) == pytest.approx(original_value)


def test_visual_keyframes_support_multiple_properties_and_round_trip():
    model = TimelineModel.create_default(frame_rate=30.0)
    overlay = next(item for item in model.tracks if item.kind == "overlay")
    clip = model.add_clip(
        overlay.id, "image", "logo", 4.0, asset_id="logo.png"
    )
    model.set_keyframe(clip.id, 0.0, 0.2, property_name="position_x")
    model.set_keyframe(clip.id, 2.0, 0.8, property_name="position_x")
    model.set_keyframe(clip.id, 0.0, 1.0, property_name="opacity")
    model.set_keyframe(clip.id, 2.0, 0.4, property_name="opacity")
    model.set_keyframe(clip.id, 0.0, 1.0, property_name="scale")
    model.set_keyframe(clip.id, 2.0, 2.0, property_name="scale")
    model.set_keyframe(clip.id, 0.0, -30.0, property_name="rotation_deg")
    model.set_keyframe(clip.id, 2.0, 30.0, property_name="rotation_deg")

    assert clip.keyframed_value("position_x", 1.0) == pytest.approx(0.5)
    assert clip.keyframed_value("opacity", 1.0) == pytest.approx(0.7)
    assert clip.keyframed_value("scale", 1.0) == pytest.approx(1.5)
    assert clip.keyframed_value("rotation_deg", 1.0) == pytest.approx(0.0)

    restored = TimelineModel.from_dict(model.to_dict())
    restored_clip = restored.get_clip(clip.id)
    assert restored_clip is not None
    assert restored_clip.keyframes == clip.keyframes

    duplicate = model.duplicate_clips([clip.id])[0]
    duplicate.keyframes[0]["value"] = 0.6
    assert duplicate.keyframes[0]["value"] == pytest.approx(0.6)
    assert clip.keyframes[0]["value"] != pytest.approx(0.6)


def test_visual_keyframes_are_split_per_property_without_losing_curve_values():
    model = TimelineModel.create_default(frame_rate=30.0)
    overlay = next(item for item in model.tracks if item.kind == "overlay")
    clip = model.add_clip(
        overlay.id, "image", "logo", 4.0, asset_id="logo.png"
    )
    model.set_keyframe(
        clip.id, 0.0, 0.1, property_name="position_x", interpolation="ease_in_out"
    )
    model.set_keyframe(clip.id, 4.0, 0.9, property_name="position_x")
    model.set_keyframe(
        clip.id, 0.0, 1.0, property_name="opacity", interpolation="hold"
    )
    model.set_keyframe(clip.id, 4.0, 0.25, property_name="opacity")
    expected_x = clip.keyframed_value("position_x", 2.0)
    expected_opacity = clip.keyframed_value("opacity", 2.0)

    left, right = model.split_clip(clip.id, 2.0)

    assert left.keyframed_value("position_x", left.duration) == pytest.approx(expected_x)
    assert right.keyframed_value("position_x", 0.0) == pytest.approx(expected_x)
    assert left.keyframed_value("opacity", left.duration) == pytest.approx(expected_opacity)
    assert right.keyframed_value("opacity", 0.0) == pytest.approx(expected_opacity)
    assert {item["property"] for item in left.keyframes} == {"position_x", "opacity"}
    assert {item["property"] for item in right.keyframes} == {"position_x", "opacity"}


def test_visual_keyframes_validate_property_ranges_and_remove_independently():
    model = TimelineModel.create_default()
    overlay = next(item for item in model.tracks if item.kind == "overlay")
    clip = model.add_clip(overlay.id, "image", "logo", 2.0, asset_id="logo.png")
    with pytest.raises(TimelineError, match="between 0 and 1"):
        model.set_keyframe(clip.id, 0.0, 1.5, property_name="opacity")
    model.set_keyframe(clip.id, 1.0, 0.4, property_name="opacity")
    model.set_keyframe(clip.id, 1.0, 0.7, property_name="position_x")
    assert model.remove_keyframe(clip.id, 1.0, property_name="opacity")
    assert [
        item["property"] for item in clip.keyframes
    ] == ["position_x"]
