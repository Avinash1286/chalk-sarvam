"""Turn relative scene weights and narrative choices into a reproducible lesson."""

import re
from typing import get_args

from .brief import cited_trials, comparison_variables, quality_contract
from .languages import DEFAULT_LANGUAGE
from .lesson import Heading, LessonPlan, LessonRequest, Role

# Allow scripts the same natural pace range that the narrator can accommodate.
PACE_ADJUSTMENT = 0.15


def distribute_words(total: int, weights: list[int]) -> list[int]:
    """Scale model suggestions to the available narration, preserving even very small scenes."""
    count = len(weights)
    minimum = 20
    if count < 2 or total < count * minimum or min(weights) < 1:
        raise ValueError("Impossible word allocation")
    scale = total / sum(weights)
    words = [max(minimum, round(w * scale)) for w in weights]

    def balance(start: int) -> None:
        delta = total - sum(words)
        for i in range(count - 1, start - 1, -1):
            if not delta:
                break
            change = max(delta, minimum - words[i])
            words[i] += change
            delta -= change

    balance(0)
    if count == 3:
        # Give the mechanism and payoff time when the hook runs long.
        shift = max(0, words[0] - round(total / 3))
        words[0] -= shift
        words[1] += (shift + 1) // 2
        words[2] += shift // 2
    elif count >= 4:
        words[0] = min(round(total * 1.15 / count), total - minimum * (count - 1))
        balance(1)
    return words


def normalize_plan(data: object, request: LessonRequest, *, prior: bool = False) -> LessonPlan:
    """Only repair mechanical fields. Missing teaching content remains an error."""
    if not isinstance(data, dict) or not isinstance(data.get("scenes"), list):
        raise ValueError("Expected a scene list")
    if len(data["scenes"]) != request.scene_count:
        raise ValueError("Scene count does not match duration")
    selected = {c.id for c in request.notes.concepts} if request.notes else set()
    # A planner can repeat an adjacent ID while quoting a different
    # selected page verbatim. Use only unambiguous whole-excerpt matches.
    citations: dict[str, set[str]] = {}
    if request.notes and not prior:
        for concept in request.notes.concepts:
            for item in concept.evidence:
                citations.setdefault(item.quote.strip(), set()).add(concept.id)
    ordered = []
    for index, proposed in enumerate(data["scenes"], start=1):
        if not isinstance(proposed, dict):
            raise ValueError("Expected a scene object")
        if not request.notes and "source_ids" in proposed:
            raise ValueError("A prompt-only scene cannot cite notes")
        role = proposed.get("story_role", "")
        if isinstance(role, str):
            role = re.sub(r"[^a-z]+", "_", role.lower()).strip("_")
            if role not in get_args(Role.__value__):
                role = ""
        ordered.append({**proposed, "id": f"s{index:02d}", "story_role": role})

    plan = LessonPlan.model_validate({**data, "scenes": ordered})
    heading = plan.heading_placement
    if not heading.user_quote or heading.user_quote not in request.topic:
        plan.heading_placement = Heading(alignment="center", user_quote="")

    words = distribute_words(request.target_words, [s.target_words for s in plan.scenes])
    for scene, allocation in zip(plan.scenes, words, strict=True):
        if selected:
            if not scene.source_ids or not selected.issuperset(scene.source_ids):
                raise ValueError("Missing or unknown source for scene")
            scene.source_ids = list(dict.fromkeys(scene.source_ids))
            matches = citations.get(scene.micro_idea.strip(), set())
            if len(matches) == 1 and len(scene.source_ids) == 1:
                scene.source_ids = list(matches)
        scene.target_words = allocation
    return plan


def director_inputs(
    plan: LessonPlan, request: LessonRequest, *, classic: bool = False, prior: bool = False
) -> list[dict]:
    """Give every scene its neighbors without waiting for their artwork."""
    scenes = plan.scenes
    shared = plan.model_dump(exclude={"scenes"})
    constraints = quality_contract(request, classic=classic)
    outline = [
        s.model_dump(include={"id", "title", "micro_idea", "handoff_question"}) for s in scenes
    ]
    neighbors = [s.model_dump(exclude={"claims_risk", "target_words"}) for s in scenes]
    sources = {c.id: c.model_dump() for c in request.notes.concepts} if request.notes else {}
    teaching = constraints.get("teaching", {})
    scoped = {}
    if request.notes and (trials := teaching.get("comparisons_in_order")):
        evidence = [
            " ".join(e["quote"] for cid in scene.source_ids for e in sources[cid]["evidence"])
            for scene in (scenes[0], scenes[-1])
        ]
        if order := cited_trials(trials, evidence, prior=prior):
            teaching["comparisons_in_order"] = order
        else:
            del teaching["comparisons_in_order"]
            if not prior:
                # A definition may occupy the first scene. Match later trials
                # using only their own excerpts, independent of scene order.
                for scene in scenes:
                    text = " ".join(
                        e["quote"] for cid in scene.source_ids for e in sources[cid]["evidence"]
                    )
                    length, mass = comparison_variables(text)
                    if length != mass:
                        scoped[scene.id] = trials[int(mass)]
            if not scoped:
                teaching["geometry"] = ""
    jobs = []
    for i, scene in enumerate(scenes):
        first, last = i == 0, i == len(scenes) - 1
        job = {
            "topic": request.topic,
            **({"language": request.language} if request.language != DEFAULT_LANGUAGE else {}),
            "target_seconds": request.seconds,
            "quality_contract": constraints,
            "lesson_plan": {
                **shared,
                "outline": outline[:2] if first and len(scenes) >= 4 else outline,
            },
            "scene_plan": scene.model_dump(),
            "target_words": scene.target_words,
            "previous_scene": None if first else neighbors[i - 1],
            "next_scene": None if last else neighbors[i + 1],
            "is_opening": first,
            "is_finale": last,
        }
        if scene.id in scoped:
            job["quality_contract"] = {
                **constraints,
                "teaching": {**teaching, "cited_comparison": scoped[scene.id]},
            }
        if request.notes:
            # Do not send the complete document to every scene director.
            job["notes"] = {
                "mode": request.notes.mode,
                "concepts": [sources[cid] for cid in scene.source_ids],
            }
        if (first or last) and len(scenes) > 2:
            other = scenes[-1] if first else scenes[0]
            job["callback_board"] = other.model_dump(
                include={"id", "opens_on", "micro_idea", "visual_topology"}
            )
        jobs.append(job)
    return jobs
