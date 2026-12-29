from __future__ import annotations

import json
import math
import re
from collections import Counter
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, ValidationError

from ..lesson import LessonPlan
from ..lesson import Scene as ScenePlan  # noqa: F401 (shared planning schema)
from .core import (
    HEADING_CENTER_TOLERANCE,
    SCRIPT_WORD,
    Box,
    PlanError,
    StrictModel,
    phrase_matches,
    script_tokens,
)
from .illustration import illustration_direction

MAX_SCENES = 14


class CuedBeat(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    phrase: str = Field(min_length=1)
    illustration: str = Field(min_length=3)
    graphic_ids: list[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")]] = Field(
        max_length=4
    )
    painted_text: list[Annotated[str, Field(min_length=1)]] = Field(max_length=12)


class Graphic(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    beat_id: str
    kind: Literal["illustration", "arrow", "leader_line"]
    bounds: Box
    description: str = Field(min_length=3)
    fill_color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    outline_color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    stroke_width_px: int = Field(ge=2, le=12)
    internal_details: list[str]
    source_id: str
    destination_id: str
    arrow_route: str


class PaintedText(StrictModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    text: str = Field(min_length=1)
    beat_id: str
    bounds: Box
    alignment: Literal["left", "center", "right"]
    relative_size: Literal["title", "label", "symbol"]
    embedded_in: str


class HeadingPlacement(StrictModel):
    alignment: Literal["left", "center", "right"]
    user_quote: str = Field(
        max_length=2000,
        description="Verbatim instruction in the original user "
        "brief requesting the heading position. Empty string for the centered default.",
    )


class LessonArc(StrictModel):
    learner_level: str = Field(default="", max_length=100)
    aha_sentence: str = ""
    core_misconception: str = ""
    running_example: str = ""
    analogy_map: str = ""


class V15Scene(StrictModel):
    id: str = Field(pattern=r"^s[0-9]{2}$")
    title: str = Field(min_length=1, max_length=75)
    learning_goal: str = Field(min_length=3)
    handoff_question: str = ""
    narration: str = Field(min_length=1)
    visual_explanation: str = Field(min_length=3)
    accuracy_constraints: list[str] = Field(min_length=1)
    heading_beat_id: str
    hold_beat_id: str = Field(default="", max_length=40)
    beats: list[CuedBeat] = Field(min_length=2, max_length=8)
    claims_risk: Literal["low", "high"] = "low"


class V15SceneDesign(StrictModel):
    model_config = ConfigDict(title="SceneDesign")
    master_prompt: str = Field(min_length=1)
    composition: str = Field(min_length=5)
    graphics: list[Graphic] = Field(min_length=1, max_length=12)
    texts: list[PaintedText] = Field(min_length=1, max_length=12)
    layout_constraints: list[str] = Field(min_length=1)
    visual_hierarchy: str = Field(min_length=5)
    reading_path: str = Field(min_length=5)
    acceptance_checks: list[Annotated[str, Field(min_length=3)]] = Field(min_length=1)
    scene_exclusions: list[Annotated[str, Field(min_length=2)]] = Field(min_length=1)


class DirectedStoryboard(StrictModel):
    model_config = ConfigDict(title="Storyboard")
    title: str = Field(min_length=1, max_length=100)
    lesson_arc: LessonArc = Field(default_factory=LessonArc)
    visual_conventions: list[Annotated[str, Field(min_length=1)]] = Field(min_length=1)
    heading_placement: HeadingPlacement
    scenes: list[V15Scene] = Field(min_length=2, max_length=MAX_SCENES)


class SceneDirection(StrictModel):
    scene: V15Scene
    design: V15SceneDesign


STORY_ROLES = (
    "hook",
    "analogy",
    "mechanism",
    "worked_example",
    "correction",
    "problem",
    "fix",
    "comparison",
    "result",
    "recap",
    "limits",
)


def design_model() -> type[V15SceneDesign]:
    return V15SceneDesign


SCENE_SECONDS = 20  # Measured reference explainers hold each board for ~16-23s (median ~19s).

MAX_PAINTED_WORDS = 8


def scene_count(duration_seconds: int) -> int:
    return min(MAX_SCENES, max(2, math.ceil(duration_seconds / SCENE_SECONDS)))


def _check_placement(placement: dict, heading_brief: str) -> None:
    quote = placement["user_quote"].strip()
    if (placement["alignment"] != "center" and not quote) or (quote and quote not in heading_brief):
        raise PlanError(
            "Center the headings by default. Another heading alignment needs a verbatim "
            "instruction from the original user request."
        )


MAX_OPENING_LEAD_WORDS = 6


def _check_story_scene(scene: dict, index: int, *, warnings: list[str] | None = None) -> None:
    if scene["id"] != f"s{index:02}":
        raise PlanError("Scene IDs must follow sequential s01, s02 order")
    _normalize_v15_heading_cue(scene)
    seen, previous = set(), -1
    for beat in scene["beats"]:
        if beat["id"] in seen:
            raise PlanError("Duplicate teaching beat ID")
        seen.add(beat["id"])
        matches = phrase_matches(scene["narration"], beat["phrase"])
        if len(matches) != 1 or matches[0][0] <= previous:
            detail = (
                f"appeared {len(matches)} times in narration"
                if len(matches) != 1
                else f"appears out of spoken order (word {matches[0][0]} <= {previous})"
            )
            raise PlanError(
                f"Teaching phrases must be unique and in narration order "
                f"({scene['id']} {beat['id']}: {beat['phrase']!r} {detail})"
            )
        previous = matches[0][0]
    first_word_index = phrase_matches(scene["narration"], scene["beats"][0]["phrase"])[0][0]
    max_lead_words = MAX_OPENING_LEAD_WORDS
    if first_word_index > max_lead_words:
        if warnings is None:
            raise PlanError(
                f"{scene['id']}: First drawing cue is too far into the narration "
                f"(starts at word {first_word_index}; must start within the first {max_lead_words + 1} words)"
            )
        # Every cue above was verified in order. Keep the actual spoken cue
        # and let the renderer measure the real lead-in after alignment.
        warnings.append("late_opening")
    if scene.get("hold_beat_id") and scene["hold_beat_id"] not in seen:
        scene["hold_beat_id"] = ""
    _check_cue_inventory(scene)


def _check_top_level_keys(value: dict, model_cls: type[StrictModel]) -> None:
    if not isinstance(value, dict):
        model_cls.model_validate(value)
    extra = set(value) - set(model_cls.model_fields)
    if extra:
        model_cls.model_validate(value)


def check_lesson_plan(value: dict, brief: dict, *, warnings: list[str] | None = None) -> dict:
    if isinstance(value, dict) and isinstance(value.get("scenes"), list):
        value = {
            **value,
            "scenes": [
                {**scene, "id": f"s{index:02}"} if isinstance(scene, dict) else scene
                for index, scene in enumerate(value["scenes"], 1)
            ],
        }
        for scene in value["scenes"]:
            if isinstance(scene, dict) and isinstance(scene.get("story_role", ""), str):
                role = re.sub(r"[^a-z]+", "_", scene.get("story_role", "").strip().lower()).strip(
                    "_"
                )
                scene["story_role"] = role if role in STORY_ROLES else ""
    plan = LessonPlan.model_validate(value).model_dump()
    try:
        _check_placement(plan["heading_placement"], brief["topic"])
    except PlanError:
        if warnings is None:
            raise
        # An unsupported placement instruction cannot override centered headings.
        plan["heading_placement"] = {"alignment": "center", "user_quote": ""}
        warnings.append("centered_heading")
    if len(plan["scenes"]) != brief["scene_count"]:
        raise PlanError(f"The lesson plan needs exactly {brief['scene_count']} scenes")
    # Rescale the per-scene word budgets locally so their sum matches the measured voice budget.
    total = brief["target_word_count"]
    proposed = [max(1, scene["target_words"]) for scene in plan["scenes"]]
    scale = total / sum(proposed)
    budgets = [max(20, round(words * scale)) for words in proposed]
    budgets[-1] = max(20, budgets[-1] + total - sum(budgets))
    for scene, words in zip(plan["scenes"], budgets, strict=True):
        scene["target_words"] = words
    return plan


def scene_context(plan: dict, index: int) -> dict:
    """Give parallel directors the planned state at each cut, including the hook's resolution."""
    scenes = plan["scenes"]

    def neighbor(i):
        if not 0 <= i < len(scenes):
            return None
        return {
            key: scenes[i][key]
            for key in (
                "id",
                "title",
                "micro_idea",
                "story_role",
                "opens_on",
                "handoff_question",
                "visual_topology",
            )
        }

    context = {
        "previous_scene": neighbor(index - 1),
        "next_scene": neighbor(index + 1),
        "is_opening": index == 0,
        "is_finale": index == len(scenes) - 1,
    }
    # The opening and ending must describe the same object even when directed out of order.
    if len(scenes) > 2 and index in (0, len(scenes) - 1):
        other = scenes[-1] if index == 0 else scenes[0]
        context["callback_board"] = {
            key: other[key] for key in ("id", "opens_on", "micro_idea", "visual_topology")
        }
    return context


def scene_direction_payload(plan: dict, index: int, brief: dict) -> dict:
    """Static-first ordering lets providers cache the shared lesson prefix across parallel scene turns."""
    scenes = plan["scenes"]
    outline = [
        {key: scene[key] for key in ("id", "title", "micro_idea", "handoff_question")}
        for scene in scenes
    ]
    return {
        "topic": brief["topic"],
        "target_seconds": brief["target_seconds"],
        "quality_contract": brief.get("quality_contract"),
        "lesson_plan": {
            **{
                key: plan[key]
                for key in (
                    "title",
                    "lesson_arc",
                    "hook_object",
                    "visual_conventions",
                    "heading_placement",
                )
            },
            "outline": outline,
        },
        "scene_plan": scenes[index],
        **scene_context(plan, index),
        "target_words": scenes[index]["target_words"],
    }


def _trim_repeated_question(scene: dict, previous: str) -> None:
    """Drop an uncued repetition of the handoff before freezing the spoken script."""
    question, mark, answer = scene["narration"].partition("?")
    if not mark or not answer.strip() or not previous.strip().endswith("?"):
        return
    words = script_tokens(question)
    if len(words) < 3 or script_tokens(previous)[: len(words)] != words:
        return
    # Preserve the entire opening if any drawing or printed label uses it.
    if all(
        len(phrase_matches(answer, beat["phrase"])) == 1
        and len(phrase_matches(scene["narration"], beat["phrase"])) == 1
        for beat in scene["beats"]
    ):
        scene["narration"] = answer.strip()


def _match_heading_case(scene: dict, design: dict) -> None:
    """Honor case in notation and in any heading already authored exactly."""
    title, texts = scene.get("title"), design.get("texts")
    if not isinstance(title, str) or not isinstance(texts, list):
        return
    title = title.strip()
    supplied = next(
        (t.get("text") for t in texts if isinstance(t, dict) and t.get("relative_size") == "title"),
        None,
    )
    if not isinstance(supplied, str) or supplied == title or supplied.upper() != title.upper():
        return
    # Older designs often choose all caps for prose. Keep any math, scientific
    # notation or mixed-case word (pH, mRNA, NaCl, x) exactly as planned.
    prose = re.fullmatch(r"[A-Za-z ]+", title) and all(
        (len(word) > 1 or word in {"a", "A", "I"})
        and (word.islower() or word.istitle() or word.isupper())
        for word in title.split()
    )
    if prose and supplied.isupper():
        scene["title"] = supplied
    elif supplied and isinstance(design.get("master_prompt"), str):
        design["master_prompt"] = re.sub(
            rf"(?<!\w){re.escape(supplied)}(?!\w)", lambda _: title, design["master_prompt"]
        )


def check_scene_direction(
    value: dict,
    plan: dict,
    index: int,
    size: str,
    quality: str,
    *,
    version: int = 17,
    final_layout: bool = False,
    extra_final_words: int = 0,
    warnings: list[str] | None = None,
) -> dict:
    _check_top_level_keys(value, SceneDirection)
    planned = plan["scenes"][index]
    raw_scene = value.get("scene")
    if not isinstance(raw_scene, dict):
        SceneDirection.model_validate(value)
    raw_scene = {**raw_scene, "id": planned["id"]}
    if planned["claims_risk"] == "high":
        raw_scene["claims_risk"] = "high"
    _normalize_pedagogy_fields({"scene": raw_scene})
    _repair_scene_beats(raw_scene)
    scene = V15Scene.model_validate(raw_scene).model_dump()
    if index:
        _trim_repeated_question(scene, plan["scenes"][index - 1]["handoff_question"])
    _check_story_scene(scene, index + 1, warnings=warnings if final_layout else None)
    words, target = len(script_tokens(scene["narration"])), planned["target_words"]
    tolerance = max(8, round(target * (0.35 if final_layout else 0.2)))
    if words < target - tolerance or words > target + tolerance + (
        extra_final_words if final_layout else 0
    ):
        if warnings is None or not final_layout:
            raise PlanError(
                f"{scene['id']} narration has {words} words. Write about {target} words "
                f"(within {tolerance}) so the film keeps its requested duration."
            )
        # The calibrated word budget is an estimate. Keep the real narration
        # and all its verified cue anchors when both direction turns are spent.
        warnings.append("scene_pacing")
    context = {
        **scene,
        "pipeline_version": version,
        "heading_layout": plan["heading_placement"]["alignment"],
        "visual_conventions": plan["visual_conventions"],
    }
    raw_design = value.get("design")
    if not final_layout and isinstance(raw_design, dict):
        # Image models misspell long painted sentences; spend the one correction turn shortening them.
        wordy = [
            str(item.get("text", ""))
            for item in raw_design.get("texts") or []
            if isinstance(item, dict) and len(str(item.get("text", "")).split()) > MAX_PAINTED_WORDS
        ]
        if wordy:
            raise PlanError(
                f"{scene['id']}: shorten painted text to at most {MAX_PAINTED_WORDS} words "
                f"(a 3-8 word takeaway or 1-4 word label): {wordy[0]!r}"
            )
    try:
        if not isinstance(raw_design, dict):
            raise PlanError(f"{scene['id']}: SceneDirection requires a complete design")
        design = check_image_budget(
            auto_repair_design(raw_design, context),
            context,
            size,
            quality,
            final_layout=final_layout,
        )
    except (PlanError, ValidationError) as error:
        if not final_layout:
            raise
        # Pass the failed constraint to the authorized SceneDesign turn, without
        # echoing arbitrary model values from validation errors or rejected labels.
        if isinstance(error, ValidationError):
            feedback = " | ".join(
                f"{'.'.join(map(str, item['loc']))}: {item['msg']}"
                for item in error.errors(include_input=False)[:5]
            )
        else:
            feedback = str(error).partition(" Missing ")[0]
        return {"scene": scene, "design": None, "design_feedback": feedback[:600]}
    return {"scene": scene, "design": design}


def check_storyboard(
    value: dict,
    duration_seconds: int,
    *,
    heading_brief: str | None = None,
    calibrated_words: int | None = None,
    scene_total: int | None = None,
    warnings: list[str] | None = None,
) -> dict:
    board = DirectedStoryboard.model_validate(value).model_dump()
    if heading_brief is not None:
        _check_placement(board["heading_placement"], heading_brief)
    expected = scene_total or scene_count(duration_seconds)
    if len(board["scenes"]) != expected:
        raise PlanError(f"Storyboard needs exactly {expected} scenes")
    for index, scene in enumerate(board["scenes"], 1):
        _check_story_scene(scene, index, warnings=warnings)
    words = sum(len(script_tokens(s["narration"])) for s in board["scenes"])
    if calibrated_words is None:
        target = duration_seconds * 2.2
        if not 0.75 * target <= words <= 1.25 * target:
            raise PlanError("Narration word count is outside the requested duration budget")
    elif abs(words - calibrated_words) > max(12, calibrated_words * 0.12):
        if warnings is None:
            raise PlanError(
                f"The full narration has {words} words. The measured voice needs about "
                f"{calibrated_words} words. Adjust only the remaining scenes to reach the duration."
            )
        warnings.append("lesson_pacing")
    return board


def _normalize_v15_heading_cue(scene: dict) -> None:
    """Fix mechanical heading_beat_id vs painted_text and accidental id='title' beats locally."""
    heading = scene.get("title", "").strip().upper()
    beats = scene.get("beats") or []
    if not heading or not beats:
        return
    heading_beat = scene.get("heading_beat_id", "title")
    beat_ids = {beat["id"] for beat in beats}
    if heading_beat == "title":
        # Strip accidental duplicate heading from painted_text when heading opens the scene.
        for beat in beats:
            cleaned = [lbl for lbl in beat["painted_text"] if lbl.strip().upper() != heading]
            if len(cleaned) != len(beat["painted_text"]) and (
                beat["graphic_ids"] or cleaned or beat["id"] == "title"
            ):
                beat["painted_text"] = cleaned
        # If the model explicitly listed a beat with id='title', either drop it when it was a pure
        # opening-title placeholder or rename it to a fresh spoken beat ID (e.g. 'b0') when it carries
        # opening graphics/labels, avoiding an avoidable full-plan validation retry.
        title_idx = next((idx for idx, b in enumerate(beats) if b["id"] == "title"), None)
        if title_idx is not None:
            tbeat = beats[title_idx]
            if not tbeat["graphic_ids"] and not tbeat["painted_text"] and len(beats) > 2:
                removed_phrase = tbeat.get("phrase", "")
                beats.pop(title_idx)
                if title_idx == 0 and removed_phrase:
                    narration = scene.get("narration", "")
                    new_first_m = phrase_matches(narration, beats[0]["phrase"])
                    rem_m = phrase_matches(narration, removed_phrase)
                    second_m = (
                        phrase_matches(narration, beats[1]["phrase"]) if len(beats) > 1 else []
                    )
                    if (
                        len(rem_m) == 1
                        and rem_m[0][0] <= 6
                        and (not new_first_m or new_first_m[0][0] > 6)
                        and (not second_m or rem_m[0][0] < second_m[0][0])
                    ):
                        beats[0]["phrase"] = removed_phrase
            else:
                existing = {b["id"] for b in beats}
                new_id = next(
                    cand
                    for cand in ("b0", "b0_open", *(f"b0_{n}" for n in range(1, 20)))
                    if cand not in existing
                )
                tbeat["id"] = new_id
    elif heading_beat in beat_ids:
        has_heading = any(
            lbl.strip().upper() == heading for beat in beats for lbl in beat["painted_text"]
        )
        if not has_heading:
            total = sum(len(beat["painted_text"]) for beat in beats)
            target = next(beat for beat in beats if beat["id"] == heading_beat)
            if total < 12 and len(target["painted_text"]) < 12:
                target["painted_text"] = [scene["title"].strip(), *target["painted_text"]]


def _check_cue_inventory(scene: dict) -> None:
    beats = scene["beats"]
    if not beats[0]["graphic_ids"] and not beats[0]["painted_text"]:
        raise PlanError("The first spoken teaching beat must introduce the main drawing")
    heading = scene["title"].strip()
    if not heading:
        raise PlanError("Give the scene its literal painted heading")
    scene["title"] = heading
    graphics = [item for beat in beats for item in beat["graphic_ids"]]
    if not graphics:
        raise PlanError("Plan at least one teaching graphic for this scene")
    if len(graphics) != len(set(graphics)) or len(graphics) > 12:
        raise PlanError(
            "Plan up to 12 distinct graphics; introduce each complete drawing only once"
        )
    heading_cues = []
    total = 0
    for beat in beats:
        if not beat["graphic_ids"] and not beat["painted_text"]:
            raise PlanError(
                f"{beat['id']}: add a meaningful painted label or a new teaching graphic"
            )
        for index, label in enumerate(beat["painted_text"]):
            if not label.strip():
                raise PlanError("A planned text cue needs a visible label, number or symbol")
            if label.upper() == heading.upper():
                beat["painted_text"][index] = heading
                heading_cues.append(beat["id"])
            total += 1
    heading_beat = scene["heading_beat_id"]
    if "title" in {beat["id"] for beat in beats} or heading_cues != (
        [] if heading_beat == "title" else [heading_beat]
    ):
        raise PlanError(
            f"Paint the exact scene heading {heading!r} once at {heading_beat!r}. "
            "Use 'title' only for the scene-opening cue, or list the heading on its named beat"
        )
    if total + int(heading_beat == "title") > 12:
        raise PlanError("Plan up to 12 text regions for this scene, including its painted heading")


def design_brief(scene: dict, video_title: str) -> dict:
    # Static-first key ordering allows provider prompt-prefix caching.
    trimmed_scene = {k: v for k, v in scene.items() if k != "quality_contract"}
    return {
        "video_title": video_title,
        "required_painted_heading": scene["title"],
        "heading_beat_id": scene["heading_beat_id"],
        "beat_evidence": scene["beats"],
        "scene": trimmed_scene,
    }


def _normalize_hex_color(color: object, default: str = "#080808") -> str:
    if not isinstance(color, str):
        return default
    c = color.strip()
    if not c.startswith("#"):
        c = "#" + c
    if re.fullmatch(r"#[0-9A-Fa-f]{3}", c):
        c = "#" + "".join(ch * 2 for ch in c[1:])
    if re.fullmatch(r"#[0-9A-Fa-f]{6}", c):
        return c.upper()
    return default


def auto_repair_design(value: dict, scene: dict) -> dict:
    """Fix purely mechanical design errors locally to avoid wasting a model retry turn."""
    if not isinstance(value, dict):
        return value
    repaired = json.loads(json.dumps(value))
    valid_beat_ids = {beat["id"] for beat in scene.get("beats", [])}
    graphic_owner_beat = {
        gid: beat["id"] for beat in scene.get("beats", []) for gid in beat.get("graphic_ids", [])
    }
    graphics_by_id = {}
    for g in repaired.get("graphics") or []:
        if not isinstance(g, dict):
            continue
        box = g.get("bounds")
        if isinstance(box, dict):
            x = max(0.0, min(999.0, float(box.get("x", 0))))
            y = max(0.0, min(999.0, float(box.get("y", 0))))
            w = max(1.0, min(1000.0 - x, float(box.get("width", 1))))
            h = max(1.0, min(1000.0 - y, float(box.get("height", 1))))
            g["bounds"] = {
                "x": round(x, 2),
                "y": round(y, 2),
                "width": round(w, 2),
                "height": round(h, 2),
            }
        if "fill_color" in g:
            g["fill_color"] = _normalize_hex_color(g.get("fill_color"), "#E6ECF5")
        if "outline_color" in g:
            g["outline_color"] = _normalize_hex_color(g.get("outline_color"), "#080808")
        if "stroke_width_px" in g:
            try:
                g["stroke_width_px"] = max(2, min(12, int(round(float(g["stroke_width_px"])))))
            except (TypeError, ValueError):
                g["stroke_width_px"] = 5
        desc = g.get("description")
        if not isinstance(desc, str) or len(desc.strip()) < 3:
            route = g.get("arrow_route") if isinstance(g.get("arrow_route"), str) else ""
            fallback = (
                route.strip()
                or f"{g.get('kind', 'graphic')} {str(g.get('id', 'item')).replace('_', ' ')}"
            )
            g["description"] = fallback
        else:
            g["description"] = desc.strip()
        if g.get("kind") == "illustration":
            g.setdefault("source_id", "")
            g.setdefault("destination_id", "")
            g.setdefault("arrow_route", "")
        if isinstance(g.get("id"), str):
            # Snap graphic beat_id to the scene beat owning this graphic_id (e.g. after 'title' -> 'b0' rename).
            if g["id"] in graphic_owner_beat and g.get("beat_id") != graphic_owner_beat[g["id"]]:
                g["beat_id"] = graphic_owner_beat[g["id"]]
            graphics_by_id[g["id"]] = g

    # The plan owns spelling. Uppercasing notation, units or a code sample
    # can change its meaning even if the title and label look similar.
    exact_title = str(scene.get("title") or "").strip()
    required_title = exact_title.upper()
    alignment = scene.get("heading_layout")
    expected_texts_by_beat: dict[str, list[str]] = {}
    text_owner_beats: dict[str, list[str]] = {}
    for beat in scene.get("beats", []):
        expected_texts_by_beat[beat["id"]] = list(beat.get("painted_text", []))
        for lbl in beat.get("painted_text", []):
            text_owner_beats.setdefault(lbl.strip().casefold(), []).append(beat["id"])
    if scene.get("heading_beat_id") == "title":
        expected_texts_by_beat["title"] = [exact_title]

    title_texts = [
        t
        for t in repaired.get("texts") or []
        if isinstance(t, dict) and t.get("relative_size") == "title"
    ]
    if (
        len(title_texts) > 1
        and sum(str(t.get("text", "")).strip().upper() == required_title for t in title_texts) == 1
    ):
        # A closing takeaway painted at title size is a label on its own beat, not a second heading.
        last_beat = (scene.get("beats") or [{}])[-1].get("id")
        for t in title_texts:
            if str(t.get("text", "")).strip().upper() != required_title:
                owners = text_owner_beats.get(str(t.get("text", "")).strip().casefold(), [])
                t["relative_size"] = "label"
                if owners or last_beat:
                    t["beat_id"] = owners[0] if len(owners) == 1 else last_beat

    for t in repaired.get("texts") or []:
        if not isinstance(t, dict):
            continue
        if isinstance(t.get("text"), str):
            t["text"] = t["text"].strip()
        box = t.get("bounds")
        if isinstance(box, dict):
            x = max(0.0, min(999.0, float(box.get("x", 0))))
            y = max(0.0, min(999.0, float(box.get("y", 0))))
            w = max(1.0, min(1000.0 - x, float(box.get("width", 1))))
            h = max(1.0, min(1000.0 - y, float(box.get("height", 1))))
            t["bounds"] = {
                "x": round(x, 2),
                "y": round(y, 2),
                "width": round(w, 2),
                "height": round(h, 2),
            }
        if t.get("relative_size") == "title":
            if isinstance(t.get("text"), str) and t["text"].upper() == required_title:
                t["text"] = exact_title
            if scene.get("heading_beat_id"):
                t["beat_id"] = scene["heading_beat_id"]
            if alignment:
                t["alignment"] = alignment
                if alignment == "center" and isinstance(t.get("bounds"), dict):
                    w = float(t["bounds"]["width"])
                    t["bounds"]["x"] = round(max(0.0, min(1000.0 - w, 500.0 - w / 2.0)), 2)
        elif isinstance(t.get("text"), str):
            # If a non-title label still references 'title' or a renamed beat, snap to its unique planned beat.
            if t.get("beat_id") not in valid_beat_ids:
                owners = text_owner_beats.get(t["text"].casefold(), [])
                if len(owners) == 1:
                    t["beat_id"] = owners[0]
            # Normalize casing against exact planned text on the same beat.
            beat_expected = expected_texts_by_beat.get(t.get("beat_id", ""), [])
            for expected in beat_expected:
                if t["text"].casefold() == expected.casefold():
                    t["text"] = expected
                    break
        parent = t.get("embedded_in", "")
        if parent and parent in graphics_by_id:
            t["beat_id"] = graphics_by_id[parent].get("beat_id", t.get("beat_id"))

    # Eliminate the Catch-22 where Storyboard places a connector arrow and its endpoint in the same beat
    # (or an earlier beat than its endpoint), which SceneDesign cannot resolve by moving beat_id.
    beat_rank = {"title": -1, **{b["id"]: idx for idx, b in enumerate(scene.get("beats", []))}}
    all_by_id = {**graphics_by_id}
    for t in repaired.get("texts") or []:
        if isinstance(t, dict) and isinstance(t.get("id"), str):
            all_by_id[t["id"]] = t
    for g in repaired.get("graphics") or []:
        if not isinstance(g, dict) or g.get("kind") not in {"arrow", "leader_line"}:
            continue
        gid = g.get("id")
        src, dst = g.get("source_id", ""), g.get("destination_id", "")
        cur_rank = beat_rank.get(g.get("beat_id", ""), -99)
        endpoints_valid = (
            src in all_by_id
            and dst in all_by_id
            and gid not in {src, dst}
            and isinstance(g.get("arrow_route"), str)
            and bool(g["arrow_route"].strip())
        )
        if not endpoints_valid:
            g["kind"] = "illustration"
            continue
        endpoint_ranks = [beat_rank.get(all_by_id[ep].get("beat_id", ""), -99) for ep in (src, dst)]
        graphic_endpoint_ranks = [
            beat_rank.get(all_by_id[ep].get("beat_id", ""), -99)
            for ep in (src, dst)
            if ep in graphics_by_id
        ]
        if g["kind"] == "arrow":
            needs_later = any(r > cur_rank for r in endpoint_ranks) or any(
                r == cur_rank for r in graphic_endpoint_ranks
            )
            if needs_later:
                if all(r <= cur_rank for r in graphic_endpoint_ranks):
                    g["kind"] = "leader_line"
                else:
                    g["kind"] = "illustration"
        elif g["kind"] == "leader_line":
            if any(r > cur_rank for r in graphic_endpoint_ranks):
                g["kind"] = "illustration"
    return repaired


def _normalize_pedagogy_fields(container: dict) -> None:
    """Normalize optional fields without shortening the teacher's explanation."""
    arc = container.get("lesson_arc")
    if isinstance(arc, dict):
        container["lesson_arc"] = {
            key: str(arc.get(key) or "").strip() for key in LessonArc.model_fields
        }
    scenes_to_check = []
    if isinstance(container.get("scene"), dict):
        scenes_to_check.append(container["scene"])
    if isinstance(container.get("scenes"), list):
        scenes_to_check.extend(s for s in container["scenes"] if isinstance(s, dict))
    for sc in scenes_to_check:
        if "handoff_question" in sc:
            sc["handoff_question"] = str(sc.get("handoff_question") or "").strip()
        if "hold_beat_id" in sc:
            raw_hold = str(sc.get("hold_beat_id") or "").strip()
            beat_ids = {b.get("id") for b in (sc.get("beats") or []) if isinstance(b, dict)}
            sc["hold_beat_id"] = (
                raw_hold if (raw_hold and raw_hold != "title" and raw_hold in beat_ids) else ""
            )


def _repair_scene_beats(scene: dict) -> None:
    """Fix mechanical beat ordering and uniquely disambiguable repeated phrases locally.

    Avoids discarding an entire multi-scene plan when the director lists target beats before
    arrow/source beats out of narration order, or chooses a short phrase that repeats elsewhere
    in the narration while having a unique occurrence strictly between neighboring beats.
    """
    if not isinstance(scene, dict):
        return
    narration = scene.get("narration")
    beats = scene.get("beats")
    if not isinstance(narration, str) or not isinstance(beats, list) or len(beats) < 2:
        return
    if any(not isinstance(b, dict) or not isinstance(b.get("phrase"), str) for b in beats):
        return
    _normalize_v15_heading_cue(scene)
    beats = scene.get("beats")
    if not isinstance(beats, list) or len(beats) < 2:
        return

    spans = [(m.start(), m.end()) for m in SCRIPT_WORD.finditer(narration.replace("\u2019", "'"))]
    matches_list = [phrase_matches(narration, b["phrase"]) for b in beats]
    if spans and any(len(m) > 1 for m in matches_list):
        for idx, mlist in enumerate(matches_list):
            if len(mlist) <= 1:
                continue
            low = -1
            for prev in range(idx - 1, -1, -1):
                if len(matches_list[prev]) == 1:
                    low = matches_list[prev][0][0]
                    break
            high = len(spans)
            for nxt in range(idx + 1, len(matches_list)):
                if len(matches_list[nxt]) == 1:
                    high = matches_list[nxt][0][0]
                    break
            in_window = [span for span in mlist if low < span[0] < high]
            # The first drawing has a tighter window than later beats. If a
            # phrase repeats after the opening, only an occurrence within the
            # existing lead-in limit can be the cue. Expand it verbatim below.
            if idx == 0:
                in_window = [span for span in in_window if span[0] <= MAX_OPENING_LEAD_WORDS]
            if len(in_window) != 1:
                continue
            s_tok, e_tok = in_window[0]
            expanded = None
            for extra_right in range(1, 5):
                if e_tok + extra_right > len(spans):
                    break
                cand = narration[spans[s_tok][0] : spans[e_tok + extra_right - 1][1]]
                if phrase_matches(narration, cand) == [(s_tok, e_tok + extra_right)]:
                    expanded = cand
                    break
            if expanded is None and s_tok > low + 1:
                for extra_left in (1, 2):
                    ns = s_tok - extra_left
                    if ns <= low:
                        break
                    for extra_right in range(0, 4):
                        ne = e_tok + extra_right
                        if ne > len(spans):
                            break
                        cand = narration[spans[ns][0] : spans[ne - 1][1]]
                        if phrase_matches(narration, cand) == [(ns, ne)]:
                            expanded = cand
                            break
                    if expanded is not None:
                        break
            if expanded is not None:
                beats[idx]["phrase"] = expanded
                matches_list[idx] = phrase_matches(narration, expanded)

    if all(len(m) == 1 for m in matches_list):
        starts = [m[0][0] for m in matches_list]
        if len(set(starts)) == len(starts) and starts != sorted(starts):
            ordered = [
                b for _, b in sorted(zip(starts, beats, strict=True), key=lambda item: item[0])
            ]
            if ordered[0].get("graphic_ids"):
                scene["beats"] = ordered


def lint_design(design: dict) -> list[str]:
    """Deterministic pre-flight lint warnings for a validated design."""
    warnings: list[str] = []
    texts = design.get("texts", [])
    graphics = design.get("graphics", [])
    if len(texts) > 10:
        warnings.append(
            f"Scene has {len(texts)} painted text items (recommended <=10 for crisp readability and high first-pass accuracy)."
        )
    if len(graphics) > 9:
        warnings.append(
            f"Scene has {len(graphics)} graphics (recommended <=9 for balanced spacing and high first-pass accuracy)."
        )
    for t in texts:
        words = t["text"].split()
        if t.get("relative_size") == "title" and len(words) > 4:
            warnings.append(f"Title {t['text']!r} has {len(words)} words (recommended <=3-4).")
        elif t.get("relative_size") != "title" and len(words) > 3:
            warnings.append(f"Label {t['text']!r} has {len(words)} words (recommended 1-3 words).")
    elements = [(g["id"], g["beat_id"], g["bounds"], "graphic", "") for g in graphics] + [
        (t["id"], t["beat_id"], t["bounds"], "text", t.get("embedded_in", "")) for t in texts
    ]
    for i, (id_a, beat_a, a, kind_a, emb_a) in enumerate(elements):
        ax1, ay1, ax2, ay2 = a["x"], a["y"], a["x"] + a["width"], a["y"] + a["height"]
        for id_b, beat_b, b, kind_b, emb_b in elements[i + 1 :]:
            if beat_a == beat_b or emb_a == id_b or emb_b == id_a:
                continue
            bx1, by1, bx2, by2 = b["x"], b["y"], b["x"] + b["width"], b["y"] + b["height"]
            if ax1 < bx2 and ax2 > bx1 and ay1 < by2 and ay2 > by1:
                warnings.append(
                    f"Differently cued elements {id_a} ({beat_a}) and {id_b} ({beat_b}) have overlapping design boxes."
                )
            elif kind_a != kind_b:
                dx = max(0.0, max(ax1 - bx2, bx1 - ax2))
                dy = max(0.0, max(ay1 - by2, by1 - ay2))
                if math.hypot(dx, dy) < 20.0:
                    warnings.append(
                        f"Label and graphic ({id_a}, {id_b}) are within 2% of canvas width."
                    )
    return warnings


def _reveal_lane_warnings(design: dict) -> list[str]:
    """Identify planned crossings for direction before paying for the board."""
    warnings = []

    def role(element, pattern):
        label = element["id"].replace("_", " ") + " " + element.get("description", "")
        return re.search(pattern, label, re.I) is not None

    for graphic in design["graphics"]:
        box = graphic["bounds"]
        is_cluster = graphic["kind"] == "illustration" and role(
            graphic, r"\b(?:ions?|particles?|molecules?)\b"
        )
        # A curved or diagonal route's bounding rectangle includes unrelated white space.
        # Limit the geometric check to narrow, axis-aligned shafts.
        route = graphic.get("arrow_route", "").lower()
        straight = graphic["kind"] in ("arrow", "leader_line") and (
            max(box["width"], box["height"]) >= 2.5 * min(box["width"], box["height"])
            and not re.search(r"curv|diagonal|bend|dogleg|arc\b|elbow", route)
        )
        if not is_cluster and not straight:
            continue
        for other in design["graphics"] + design["texts"]:
            if graphic["beat_id"] == other["beat_id"]:
                continue
            if not straight and not role(
                other, r"\b(?:membranes?|bilayers?|cross section|cutaway)\b"
            ):
                continue
            target = other["bounds"]
            dx = min(box["x"] + box["width"], target["x"] + target["width"]) - max(
                box["x"], target["x"]
            )
            dy = min(box["y"] + box["height"], target["y"] + target["height"]) - max(
                box["y"], target["y"]
            )
            if dx <= 0 or dy <= 0:
                continue
            small = min(box["width"] * box["height"], target["width"] * target["height"])
            if dx * dy < 0.20 * small:
                continue
            if straight:
                # A deliberately routed shaft within a clear aperture can be revealed independently.
                if re.search(
                    r"\b(?:white|clear|empty|open) (?:pore|aperture|opening|gap)\b", route
                ) and role(other, r"\b(?:pore|aperture|opening|channel|gate|doorway|gap)\b"):
                    continue
                problem = "Reserve a clear lane or explain the white aperture and how the shaft clears its contour"
            else:
                problem = (
                    "Put each particle cluster on its own side of the membrane with a white gap"
                )
            warnings.append(
                f"Differently cued {graphic['id']} and {other['id']} cross in the design. {problem}."
            )
    return warnings


def _open_strokes(outer: dict, enclosed: list[dict]) -> bool:
    """A rectangle around spaced strokes includes the white gaps between them.

    Only accept a later, distinct ink crossing earlier objects. The renderer
    still has to separate the actual painted strokes from the objects.
    """
    if outer["kind"] != "illustration" or not enclosed:
        return False
    description = outer["description"]
    if not re.match(
        r"^(?:(?:two|three|several|fine|thin|straight|curved|diverging|parallel|"
        r"spaced|separate|dashed|solid|colored|[a-z]+-colored)\s+)*"
        r"(?:rays|ray set|lines|strokes|light rays|field lines)\b",
        description,
        re.I,
    ):
        return False
    details = " ".join([description, *outer["internal_details"]])
    if re.search(
        r"\b(?:filled|shaded|shading|wedge|panel|band|cone|wash|envelope)\b", details, re.I
    ):
        return False
    if not re.search(r"\b(?:graz\w*|skim\w*|gap|clearance|spaced|around)\b", details, re.I):
        return False
    swatch = outer["fill_color"].lower()
    if not re.fullmatch(r"#[a-f0-9]{6}", swatch):
        return False
    channels = bytes.fromhex(swatch[1:])
    return max(channels) - min(channels) >= 64 and all(
        g["fill_color"].lower() != swatch for g in enclosed
    )


def check_design(value: dict, scene: dict, *, final_layout: bool = False) -> dict:
    design = design_model().model_validate(value).model_dump()
    elements = design["graphics"] + design["texts"]
    ids = [v["id"] for v in elements]
    if len(set(ids)) != len(ids):
        raise PlanError("Image elements need unique IDs")
    beats = {v["id"] for v in scene["beats"]}
    rank = {"title": -1, **{v["id"]: index for index, v in enumerate(scene["beats"])}}
    graphics = {v["id"]: v for v in design["graphics"]}
    by_id = {v["id"]: v for v in elements}
    for element in elements:
        box = element["bounds"]
        if box["x"] + box["width"] > 1000 or box["y"] + box["height"] > 1000:
            raise PlanError("Image design extends outside the canvas")
        if element["beat_id"] not in beats | {"title"}:
            raise PlanError("Image element refers to an unknown narration beat")
    for graphic in design["graphics"]:
        if graphic["beat_id"] == "title":
            raise PlanError("Graphics must be bound to narration, not the title cue")
        if graphic["kind"] in {"arrow", "leader_line"}:
            if (
                graphic["source_id"] not in ids
                or graphic["destination_id"] not in ids
                or not graphic["arrow_route"].strip()
            ):
                raise PlanError("Each arrow needs known endpoints and an explicit route")
            if graphic["id"] in {graphic["source_id"], graphic["destination_id"]}:
                raise PlanError("A connector cannot use itself as an endpoint")
            for endpoint in (graphic["source_id"], graphic["destination_id"]):
                earlier = rank[by_id[endpoint]["beat_id"]]
                current = rank[graphic["beat_id"]]
                if graphic["kind"] == "arrow" and (
                    earlier > current or (endpoint in graphics and earlier == current)
                ):
                    raise PlanError(
                        "Directional arrows need already introduced endpoints; assign a later narration beat"
                    )
                if graphic["kind"] == "leader_line" and endpoint in graphics and earlier > current:
                    raise PlanError("A leader line cannot precede its target graphic")
    if any(sum(g["beat_id"] == beat for g in design["graphics"]) > 4 for beat in beats):
        raise PlanError(
            "One cue introduces too much artwork; use at most four graphics per teaching beat"
        )
    titles = [v for v in design["texts"] if v["relative_size"] == "title"]
    required_title = scene["title"].strip()
    if len(titles) != 1 or titles[0]["text"].upper() != required_title.upper():
        raise PlanError("The generated title must exactly match the planned title")
    if alignment := scene.get("heading_layout"):
        box = titles[0]["bounds"]
        if titles[0]["alignment"] != alignment:
            raise PlanError(f"Use the planned main heading alignment {alignment!r}.")
        if (
            alignment == "center"
            and abs(box["x"] + box["width"] / 2 - 500) > 1000 * HEADING_CENTER_TOLERANCE
        ):
            raise PlanError(
                "Center the main heading bounds on x=500 across the full canvas. "
                "Preserve the teaching layout and narration cue."
            )
    # Casing is part of the fixed typography contract. Apply it to the
    # design before an image is requested; keep the director's raw response.
    supplied_title = titles[0]["text"]
    if supplied_title != required_title:
        titles[0]["text"] = required_title
        design["master_prompt"] = design["master_prompt"].replace(supplied_title, required_title)
    first = scene["beats"][0]["id"]
    first_has_text = bool(scene["beats"][0].get("painted_text"))
    if not any(g["beat_id"] == first and g["kind"] == "illustration" for g in design["graphics"]):
        if not (first_has_text and any(g["kind"] == "illustration" for g in design["graphics"])):
            raise PlanError(f"The opening teaching cue {first!r} needs the main illustration")
    if titles[0]["beat_id"] != scene["heading_beat_id"]:
        raise PlanError(
            f"Show the painted heading {required_title!r} on its specified cue {scene['heading_beat_id']!r}"
        )
    expected_graphics = {
        (beat["id"], graphic) for beat in scene["beats"] for graphic in beat["graphic_ids"]
    }
    drawn = {(item["beat_id"], item["id"]) for item in design["graphics"]}
    if drawn != expected_graphics:
        raise PlanError(
            "Use the exact beat_evidence graphic IDs on their assigned cues. "
            f"Missing {sorted(expected_graphics - drawn)}; unplanned {sorted(drawn - expected_graphics)}"
        )
    expected_text = Counter(
        (beat["id"], text) for beat in scene["beats"] for text in beat["painted_text"]
    )
    if scene["heading_beat_id"] == "title":
        expected_text["title", required_title] += 1
    painted = Counter((item["beat_id"], item["text"]) for item in design["texts"])
    if painted != expected_text:
        raise PlanError(
            "Show each exact planned text on its assigned cue. "
            f"Missing {list((expected_text - painted).elements())}; unplanned {list((painted - expected_text).elements())}"
        )
    for text in design["texts"]:
        parent = text["embedded_in"]
        if parent and (parent not in graphics or text["beat_id"] != graphics[parent]["beat_id"]):
            raise PlanError("Embedded text must share its graphic's cue")
    if scene.get("pipeline_version", 0) >= 15:
        for outer in design["graphics"]:
            ob = outer["bounds"]
            ox1, oy1, ox2, oy2 = ob["x"], ob["y"], ob["x"] + ob["width"], ob["y"] + ob["height"]
            enclosed = []
            for inner in design["graphics"]:
                if inner["id"] == outer["id"] or inner["beat_id"] == outer["beat_id"]:
                    continue
                ib = inner["bounds"]
                ix1, iy1, ix2, iy2 = ib["x"], ib["y"], ib["x"] + ib["width"], ib["y"] + ib["height"]
                inter = max(0.0, min(ox2, ix2) - max(ox1, ix1)) * max(
                    0.0, min(oy2, iy2) - max(oy1, iy1)
                )
                area = max(1e-6, ib["width"] * ib["height"])
                if inter / area >= 0.60:
                    enclosed.append(inner["id"])
            if len(enclosed) >= 2 and not final_layout:
                if (
                    scene["pipeline_version"] >= 18
                    and all(rank[graphics[i]["beat_id"]] < rank[outer["beat_id"]] for i in enclosed)
                    and _open_strokes(outer, [graphics[i] for i in enclosed])
                ):
                    continue
                raise PlanError(
                    f"Graphic {outer['id']!r} encloses multiple differently cued graphics {enclosed}; "
                    "separate them into non-overlapping white zones instead of nesting later beats inside one container"
                )
        if not final_layout:
            _text_only_graphic = re.compile(
                r"\b(?:line of|centered|hand[- ]drawn|printed|written|painted)\s+"
                r"(?:hand[- ]drawn\s+)?(?:mathematical\s+notation|equation|formula|expression|text|label)\b",
                re.I,
            )
            _visual_drawing = re.compile(
                r"\b(?:plot|curve|wave|waveform|trace|axis|axes|graph|bar|box|tile|circle|disc|cell|"
                r"arrow|diagram|track|strip|grid|square|membrane|channel|icon|gauge|scale|badge)\b",
                re.I,
            )
            for graphic in design["graphics"]:
                desc = graphic.get("description", "")
                if _text_only_graphic.search(desc) and not _visual_drawing.search(desc):
                    raise PlanError(
                        f"Graphic {graphic['id']!r} describes painted text/mathematical notation; "
                        "declare formulas and equations in texts so they appear instantaneously on cue"
                    )
    if scene.get("pipeline_version", 0) >= 16 and not final_layout:
        warnings = _reveal_lane_warnings(design)
        if warnings:
            raise PlanError(" ".join(warnings))
    return design


def image_request(design: dict, scene: dict, size: str, quality: str) -> dict:
    width, height = map(int, size.split("x"))
    return _v15_image_request(design, scene, width, height, quality)


def _v15_image_request(design: dict, scene: dict, width: int, height: int, quality: str) -> dict:
    """Describe the complete board privately before projecting the artist's compact input."""
    lettering = "Readable uppercase rounded black handwritten marker"
    if any(text["text"] != text["text"].upper() for text in design["texts"]):
        lettering = "Rounded black marker. Match each label's exact case."
    text_strings = [v["text"] for v in design["texts"]]
    title = next(text for text in design["texts"] if text["relative_size"] == "title")
    alignment = scene.get("heading_layout") or title["alignment"]
    heading_note = {
        "element_id": title["id"],
        "text": title["text"],
        "position": f"top {alignment} of the full canvas",
        "alignment": alignment,
        "proportion": "Single line, letter height roughly 6-8% of canvas height, clear open space above the first drawing.",
    }
    if alignment == "center":
        heading_note["centering"] = (
            "Give the first and last painted letter edges equal white space to the left and right canvas edges (x=500)."
        )
    prompt: dict = {
        "task": "Create one complete final educational whiteboard scene",
        "output": {
            "type": "image",
            "format": "PNG",
            "aspect_ratio": "16:9",
            "orientation": "strict widescreen 16:9 horizontal landscape (never square 1:1, portrait, or 3:2 cropped frame; zero painted borders or outer frame)",
            "target_resolution": {"width": width, "height": height},
            "background_color": "#FFFFFF",
            "quality": quality,
        },
        "exact_text_inventory": {
            "strings": text_strings,
            "additional_text": False,
            "spelling": "Exact verbatim spelling and case; no extra or missing words.",
        },
        "master_prompt": design["master_prompt"],
        "visual_style": {
            "rendering": "Airy, clean flat 2D hand-drawn whiteboard explainer illustration on pure white (#FFFFFF) with ~80% open white breathing room; compact expressive icons and authentic 2D STEM morphology.",
            "linework": "Uniform crisp closed rounded black marker outlines (#080808, ~4-5px) around every outer contour and internal detail.",
            "coloring": "Clean flat pastel semantic fills inside dark outlines (muted light gray for inactive/unused items, consistent recurring cast colors); zero 3D, shading, gradients, textures or watermark.",
            "palette": list(
                dict.fromkeys(
                    color
                    for graphic in design["graphics"]
                    for color in (graphic["fill_color"], graphic["outline_color"])
                )
            ),
        },
        "composition": {
            "description": design["composition"],
            "visual_hierarchy": design["visual_hierarchy"],
            "reading_path": design["reading_path"],
            "coordinates": "x, y, width, height normalized 0..1000 (top-left origin).",
            "spacing": (
                "Keep every graphic in its own non-overlapping zone with >=3% canvas width of pure white "
                "between neighbors; stop arrow/leader tips 1-2 marker widths short of outlines."
            ),
        },
        "typography": {
            "style": lettering,
            "color": "#050505",
            "main_heading": heading_note,
            "painted_text": design["texts"],
        },
        "elements": design["graphics"],
        "scientific_or_logical_constraints": scene["accuracy_constraints"],
        "video_wide_visual_conventions": scene.get("visual_conventions", []),
        "layout_constraints": design["layout_constraints"],
        "artist_checklist": [
            "Render on a full-bleed 16:9 widescreen horizontal pure-white (#FFFFFF) canvas (never square, portrait, 3:2 cropped, or framed with borders).",
            "Center the single-line main heading at x=500 (equal left/right white margins) and keep bottom labels above y=840 (>=15% bottom whitespace).",
            "Keep the whiteboard airy (~80% pure white) with compact crisp icons, >=4% pure-white gutters between every object and row, and authentic 2D STEM anatomy—never oversized bloated boxes or touching rows.",
            "Paint every exact_text_inventory string verbatim once on a clean single horizontal line strictly on pure #FFFFFF white space (NEVER paint text, digits, or symbols inside colored fills/tiles/circles unless embedded_in is nonempty), with ZERO extra words.",
            "Verify every arrow's tail and arrowhead direction (short arrows stopping 1-2 marker widths short of outlines) and paint any symmetric math error bands with equal vertical allowance above and below their center curve.",
            *(
                design.get("acceptance_checks", [])
                if scene.get("illustration_version", 0) >= 6
                else design.get("acceptance_checks", [])[:5]
            ),
        ],
        "negative_prompt": [
            "3D",
            "photorealism",
            "watermark",
            "logos",
            "asset sheets",
            "square 1:1 aspect ratio",
            "portrait orientation",
            "outer border or canvas frame",
            "oversized bloated boxes",
            "cluttered cramped layout",
            "touching or overlapping icons across rows",
            "rings or circles enclosing earlier icons",
            "oversimplified featureless cartoon blobs",
            "floating disembodied membrane channels",
            "backwards arrowheads",
            "extra unplanned pointer arrows",
            "unlisted text or objects",
            "cut-off art",
            "overlapping labels",
            "text or digits inside colored boxes, tiles, or circles",
            "labels inside colored fills",
            "arrows piercing outlines",
            "asymmetric lopsided error envelopes",
            "misspelled labels",
            "paper texture",
            "colored background",
            *design.get("scene_exclusions", []),
        ],
        "required_text_check": {
            "paint_every_string_verbatim_once": text_strings,
            "no_other_text": True,
        },
    }
    if scene.get("detailed_image_direction"):
        prompt["visual_style"]["rendering"] = (
            "Pure white (#FFFFFF), flat 2D hand-drawn whiteboard with textbook-accurate structure. "
            "Make physical subjects recognizable by their proportions, defining parts and connections. "
            "Simplify surface detail. Preserve conventional notation and relationships in abstract diagrams."
        )
        prompt["artist_checklist"][2] = (
            "Keep connected parts of one illustration together. Give the main subject room for "
            "its defining details. Keep neighboring views distinct on white. Match the orientation, "
            "landmarks and colors of the same structure in close-ups."
        )
    if any(item["embedded_in"] for item in design["texts"]):
        prompt["typography"]["embedded_letters"] = (
            "For entries with embedded_in, paint solid neutral #080808 letters centered inside the parent graphic's flat pale fill, separated from its border."
        )
    if any(item["kind"] in {"arrow", "leader_line"} for item in design["graphics"]):
        prompt["composition"]["connectors"] = (
            "Follow each connector's route, source and destination with a clear white gap from target outlines unless contact is explicitly requested."
        )
    if scene.get("pipeline_version", 0) >= 16:
        prompt["composition"]["spacing"] = (
            "Keep the painted pixels of separately cued objects, labels, and arrowheads in distinct "
            "white lanes. Maintain a visible gap between near neighbors. Preserve every earlier "
            "object's complete outline. Follow the specified routes through any intentional white openings."
        )
        if alignment != "center":
            prompt["artist_checklist"][1] = (
                f"Place the heading at the requested {alignment} alignment across the top of the full canvas."
            )
    if scene.get("pipeline_version", 0) >= 17:
        warnings = _reveal_lane_warnings(design)
        if warnings:
            prompt["composition"]["white_lane_directions"] = warnings
    if scene.get("illustration_version"):
        prompt["visual_style"]["structure"] = illustration_direction(scene, design)
        if scene["illustration_version"] >= 4:
            prompt["visual_style"]["illustration_version"] = scene["illustration_version"]
        prompt["composition"]["spacing"] = (
            "Separate independent views with white space. Keep connected anatomy and interacting "
            "parts together at their true contact points within each view. Preserve actual gaps."
        )
    return prompt


def check_image_budget(
    value: dict, scene: dict, size: str, quality: str, *, final_layout: bool = False
) -> dict:
    """Validate the board. Pruna enforces the byte budget on the actual compact request."""
    design = check_design(value, scene, final_layout=final_layout)
    json.dumps(image_request(design, scene, size, quality), allow_nan=False)
    return design


def pre_repair_structured_response(
    name: str, submitted: object, payload: dict | None = None, *, classic: bool = False
) -> object:

    if not isinstance(submitted, dict):
        return submitted
    if name == "SceneDesign":
        scene = (
            payload.get("scene")
            if isinstance(payload, dict) and isinstance(payload.get("scene"), dict)
            else {}
        )
        return auto_repair_design(submitted, scene)
    if name == "LessonPlan":
        out = json.loads(json.dumps(submitted))
        _normalize_pedagogy_fields(out)
        for scene in out.get("scenes") if isinstance(out.get("scenes"), list) else []:
            if isinstance(scene, dict):
                for field in (
                    "handoff_question",
                    "visual_topology",
                    "micro_idea",
                    "opens_on",
                    "title",
                    "story_role",
                ):
                    if isinstance(scene.get(field), str):
                        scene[field] = scene[field].strip()
        if isinstance(out.get("hook_object"), str):
            out["hook_object"] = out["hook_object"].strip()
        return out
    if name == "SceneDirection":
        out = json.loads(json.dumps(submitted))
        if isinstance(out.get("scene"), dict):
            _normalize_pedagogy_fields(out)
            _repair_scene_beats(out["scene"])
            if isinstance(out.get("design"), dict):
                if not classic:
                    _match_heading_case(out["scene"], out["design"])
                out["design"] = auto_repair_design(out["design"], out["scene"])
        return out
    if name in ("Storyboard", "RevisedCuedScenes"):
        out = json.loads(json.dumps(submitted))
        _normalize_pedagogy_fields(out)
        for sc in out.get("scenes") or []:
            _repair_scene_beats(sc)
        return out
    return submitted
