"""Validated VMC-to-VRM humanoid and expression name mapping."""
from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

_VMC_BONE_MAP = {
    "Hips": "hips",
    "Spine": "spine",
    "Chest": "chest",
    "UpperChest": "upperChest",
    "Neck": "neck",
    "Head": "head",
    "LeftShoulder": "leftShoulder",
    "LeftUpperArm": "leftUpperArm",
    "LeftLowerArm": "leftLowerArm",
    "LeftHand": "leftHand",
    "RightShoulder": "rightShoulder",
    "RightUpperArm": "rightUpperArm",
    "RightLowerArm": "rightLowerArm",
    "RightHand": "rightHand",
    "LeftUpperLeg": "leftUpperLeg",
    "LeftLowerLeg": "leftLowerLeg",
    "LeftFoot": "leftFoot",
    "LeftToes": "leftToes",
    "RightUpperLeg": "rightUpperLeg",
    "RightLowerLeg": "rightLowerLeg",
    "RightFoot": "rightFoot",
    "RightToes": "rightToes",
    "LeftEye": "leftEye",
    "RightEye": "rightEye",
    "Jaw": "jaw",
    "LeftThumbMetacarpal": "leftThumbMetacarpal",
    "LeftThumbProximal": "leftThumbProximal",
    "LeftThumbDistal": "leftThumbDistal",
    "LeftIndexProximal": "leftIndexProximal",
    "LeftIndexIntermediate": "leftIndexIntermediate",
    "LeftIndexDistal": "leftIndexDistal",
    "LeftMiddleProximal": "leftMiddleProximal",
    "LeftMiddleIntermediate": "leftMiddleIntermediate",
    "LeftMiddleDistal": "leftMiddleDistal",
    "LeftRingProximal": "leftRingProximal",
    "LeftRingIntermediate": "leftRingIntermediate",
    "LeftRingDistal": "leftRingDistal",
    "LeftLittleProximal": "leftLittleProximal",
    "LeftLittleIntermediate": "leftLittleIntermediate",
    "LeftLittleDistal": "leftLittleDistal",
    "RightThumbMetacarpal": "rightThumbMetacarpal",
    "RightThumbProximal": "rightThumbProximal",
    "RightThumbDistal": "rightThumbDistal",
    "RightIndexProximal": "rightIndexProximal",
    "RightIndexIntermediate": "rightIndexIntermediate",
    "RightIndexDistal": "rightIndexDistal",
    "RightMiddleProximal": "rightMiddleProximal",
    "RightMiddleIntermediate": "rightMiddleIntermediate",
    "RightMiddleDistal": "rightMiddleDistal",
    "RightRingProximal": "rightRingProximal",
    "RightRingIntermediate": "rightRingIntermediate",
    "RightRingDistal": "rightRingDistal",
    "RightLittleProximal": "rightLittleProximal",
    "RightLittleIntermediate": "rightLittleIntermediate",
    "RightLittleDistal": "rightLittleDistal",
}

_VMC_EXPRESSION_MAP = {
    "joy": "happy",
    "happy": "happy",
    "angry": "angry",
    "sorrow": "sad",
    "sad": "sad",
    "fun": "relaxed",
    "relaxed": "relaxed",
    "surprised": "surprised",
    "blink": "blink",
    "blink_l": "blinkLeft",
    "blinkleft": "blinkLeft",
    "blink_r": "blinkRight",
    "blinkright": "blinkRight",
    "a": "aa",
    "aa": "aa",
    "i": "ih",
    "ih": "ih",
    "u": "ou",
    "ou": "ou",
    "e": "ee",
    "ee": "ee",
    "o": "oh",
    "oh": "oh",
}


def vmc_bone_to_vrm(name: str) -> str | None:
    """Return the VRM normalized humanoid bone name for a VMC bone name."""
    return _VMC_BONE_MAP.get(str(name).strip())


def normalize_quaternion(values: Sequence[float]) -> tuple[float, float, float, float]:
    """Normalize a finite XYZW quaternion; zero-length input becomes identity."""
    if len(values) != 4:
        raise ValueError("A quaternion must contain exactly four values")
    components = tuple(float(value) for value in values)
    if not all(math.isfinite(value) for value in components):
        raise ValueError("Quaternion components must be finite")
    norm = math.sqrt(sum(value * value for value in components))
    if norm < 1e-8:
        return (0.0, 0.0, 0.0, 1.0)
    return tuple(value / norm for value in components)  # type: ignore[return-value]


def motion_state_to_vrm_pose(state: Mapping) -> dict:
    """Convert sampled aural-motion v1/v2 data into the VRM viewer payload."""
    if not isinstance(state, Mapping):
        raise ValueError("motion state must be an object")

    bones: dict[str, dict] = {}
    normalized_vrm_bones = set(_VMC_BONE_MAP.values())
    vrm_state = state.get("vrm", {})
    if not isinstance(vrm_state, Mapping):
        vrm_state = {}
    head = vrm_state.get("head", {})
    if isinstance(head, Mapping) and head:
        bones["head"] = dict(head)
    vrm_bones = vrm_state.get("bones", {})
    if isinstance(vrm_bones, Mapping):
        for name, transform in vrm_bones.items():
            if name in normalized_vrm_bones and isinstance(transform, Mapping):
                bones[name] = dict(transform)

    # Legacy v1 motion stores 2D head offsets/tilt and four arm rotations.
    if "head" not in bones:
        head_2d = state.get("head", {})
        if isinstance(head_2d, Mapping):
            angle = math.radians(float(head_2d.get("tilt_deg", 0.0))) * 0.5
            bones["head"] = {
                "position": (
                    float(head_2d.get("x", 0.0)),
                    float(head_2d.get("y", 0.0)),
                    0.0,
                ),
                "rotation": (0.0, 0.0, math.sin(angle), math.cos(angle)),
            }
    legacy_bones = state.get("bones", {})
    if isinstance(legacy_bones, Mapping):
        for name, rotation in legacy_bones.items():
            normalized_name = vmc_bone_to_vrm(name)
            if normalized_name is not None and isinstance(rotation, (tuple, list)):
                bones.setdefault(normalized_name, {"rotation": rotation})

    weights = {}
    for field in ("blend_shapes", "vowels"):
        values = state.get(field, {})
        if not isinstance(values, Mapping):
            continue
        for name, weight in values.items():
            try:
                weights[name] = max(float(weights.get(name, 0.0)), float(weight))
            except (TypeError, ValueError, OverflowError):
                continue
    return {
        "bones": bones,
        "expressions": normalize_blend_shapes(weights),
    }


def normalize_blend_shapes(values: Mapping[str, float]) -> dict[str, float]:
    """Map VMC/VRM0 aliases to VRM expression presets and clamp to [0, 1]."""
    normalized: dict[str, float] = {}
    for raw_name, raw_weight in values.items():
        name = _VMC_EXPRESSION_MAP.get(str(raw_name).strip().lower())
        if name is None:
            continue
        try:
            weight = float(raw_weight)
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(weight):
            continue
        normalized[name] = max(normalized.get(name, 0.0), min(1.0, max(0.0, weight)))
    return normalized

def merge_lipsync_expressions(
    expressions: Mapping[str, float],
    lipsync_state: Mapping | None,
) -> dict[str, float]:
    """Merge Japanese vowel weights into normalized VRM mouth expressions."""
    merged = normalize_blend_shapes(
        expressions if isinstance(expressions, Mapping) else {}
    )
    if not isinstance(lipsync_state, Mapping):
        return merged
    try:
        openness = float(lipsync_state.get("mouth_openness", 0.0))
    except (TypeError, ValueError, OverflowError):
        openness = 0.0
    if not math.isfinite(openness):
        openness = 0.0
    openness = min(1.0, max(0.0, openness))
    aliases = {"A": "aa", "I": "ih", "U": "ou", "E": "ee", "O": "oh"}
    vowels = lipsync_state.get("vowels", {})
    if isinstance(vowels, Mapping):
        for vowel, preset in aliases.items():
            try:
                weight = float(vowels.get(vowel, vowels.get(vowel.lower(), 0.0)))
            except (TypeError, ValueError, OverflowError):
                continue
            # Missing/zero vowel weights should not create inactive presets.
            # Keep the expression payload sparse so downstream VRM viewers do not
            # receive four extra zero-valued mouth shapes on formant fallback.
            if math.isfinite(weight) and weight > 0.0:
                merged[preset] = max(
                    merged.get(preset, 0.0), min(1.0, weight)
                )
    if not any(merged.get(name, 0.0) > 0.0 for name in aliases.values()) and openness > 0.0:
        merged["aa"] = openness
    return merged


def should_add_character_clip_for_recording(
    *,
    has_any_character_clip: bool,
    has_vrm_character_clip: bool,
    has_loaded_vrm_model: bool,
) -> bool:
    """Decide whether a recording needs a new character clip.

    A loaded VRM model needs a matching VRM timeline reference even if a
    built-in 2D character clip already overlaps the take. Without a loaded
    VRM model, preserve the previous behavior and only add the 2D placeholder
    when no character clip overlaps.
    """
    if has_loaded_vrm_model:
        return not has_vrm_character_clip
    return not has_any_character_clip

