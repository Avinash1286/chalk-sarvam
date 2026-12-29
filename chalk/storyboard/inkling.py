"""Reconstruct Animator's full scene from the compact Inkling response."""

from . import compact
from .planning import scene_direction_payload


def allocate_opening_words(plan: dict, brief: dict) -> None:
    """Stabilize the opening budget, preserving the full lesson's calibrated word count."""
    scenes = plan["scenes"]
    if all(s.get("spoken_steps") for s in scenes) and len(scenes) >= 4:
        # Use the word budgets the teacher actually received. Moving words
        # from the last scene to the first would discard a well-timed draft.
        for scene, target in zip(scenes, brief["per_scene_word_guide"], strict=True):
            scene["target_words"] = target
        return
    if len(scenes) == 3:
        # Keep the opening near one utterance. Give the explanation and
        # worked example the remaining words without shortening the lesson.
        excess = max(0, scenes[0]["target_words"] - round(brief["target_word_count"] / 3))
        scenes[0]["target_words"] -= excess
        scenes[1]["target_words"] += (excess + 1) // 2
        scenes[2]["target_words"] += excess // 2
        return
    if len(scenes) < 4:
        return
    words = round(brief["target_word_count"] * 1.15 / brief["scene_count"])
    change = words - scenes[0]["target_words"]
    scenes[0]["target_words"] = words
    for scene in reversed(scenes[1:]):
        applied = min(change, max(0, scene["target_words"] - 20))
        scene["target_words"] -= applied
        change -= applied
        if not change:
            break


def direction_payload(lesson: dict, index: int, brief: dict) -> dict:
    payload = scene_direction_payload(lesson, index, brief)
    # Shorten only the outline. The opening still needs the planned visual resolution.
    if index == 0 and len(lesson["scenes"]) >= 4:
        payload["lesson_plan"]["outline"] = payload["lesson_plan"]["outline"][:2]
    return payload


def expand_direction(value, payload, *, legacy_limits=False, normalize_inventory=True):
    """Restore the full canonical structure before the normal director validators."""
    scene, design = value.get("scene"), value.get("design")
    if not isinstance(scene, dict) or not isinstance(design, dict):
        return value
    if "connectors" in design or "labels" in design:
        compact.expand(
            scene,
            design,
            payload,
            legacy_limits=legacy_limits,
            normalize_inventory=normalize_inventory,
        )
    for items, keys in (
        (scene.get("beats"), ("id",)),
        (design.get("graphics"), ("id", "beat_id")),
        (design.get("texts"), ("text", "beat_id")),
    ):
        if not isinstance(items, list) or any(
            not isinstance(i, dict) or not all(k in i for k in keys) for i in items
        ):
            return value  # Leave malformed replies to the regular bounded validation path.
    plan = payload["scene_plan"]
    for key, source in (
        ("id", "id"),
        ("title", "title"),
        ("learning_goal", "micro_idea"),
        ("handoff_question", "handoff_question"),
    ):
        scene.setdefault(key, plan[source])
    scene.setdefault("heading_beat_id", "title")
    for graphic in design["graphics"]:
        graphic.setdefault("stroke_width_px", 5)
        graphic.setdefault("outline_color", "#080808")
    for beat in scene["beats"]:
        beat.setdefault(
            "graphic_ids", [g["id"] for g in design["graphics"] if g["beat_id"] == beat["id"]]
        )
        beat.setdefault(
            "painted_text", [t["text"] for t in design["texts"] if t["beat_id"] == beat["id"]]
        )
    return value
