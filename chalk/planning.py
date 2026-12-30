"""Turn relative scene weights and narrative choices into a reproducible lesson."""

import re
import unicodedata
from typing import get_args

from .brief import cited_trials, comparison_variables, lesson_brief
from .languages import DEFAULT_LANGUAGE, LANGUAGES
from .lesson import Heading, LessonPlan, LessonRequest, Role
from .storyboard import inkling
from .storyboard.planning import check_lesson_plan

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


def _display_title(text: str, width: int) -> str:
    """Use a complete short clause for the painted heading when one is available."""
    title = text.strip()
    if len(title) <= width:
        return title
    title = " ".join(title.split())
    if len(title) <= width:
        return title
    first = re.split(r"(?<=[?!।。])\s*|[:：]|\s+[–—-]\s+", title, maxsplit=1)[0].strip()
    if 3 <= len(first) <= width:
        return first
    # Only the display copy has a width constraint. Never clip a spoken cue.
    prefix = title[: width - 1]
    if " " in prefix:
        return prefix.rsplit(" ", 1)[0] + "…"
    end = len(prefix)
    while end and (
        unicodedata.category(title[end]).startswith("M")
        or title[end] == "\u200d"
        or title[end - 1] == "\u200d"
        or unicodedata.combining(title[end - 1]) == 9
    ):
        end -= 1
    return title[:end] + "…"


def _without_loop(value: str) -> str:
    """Keep a single copy of a runaway prose loop and every distinct clause.

    A decoder may fill a field with hundreds of copies of a short phrase,
    sometimes ending mid-word. Leave numbers, notation, short refrains and
    fields consisting entirely of a single repeated pattern alone.
    """
    if not isinstance(value, str):
        return value
    words = value.split()
    if len(words) < 27:
        return value
    kept: list[str] = []
    last = len(words)
    cursor = 0
    # Fixed-size search for short cycles keeps work linear in the draft.
    while cursor < last:
        match = False
        for width in range(1, min(24, (last - cursor) // 6) + 1):
            if cursor < 3 or words[cursor] != words[cursor + width]:
                continue
            cycle = words[cursor : cursor + width]
            if (
                words[cursor - 1] == cycle[-1]
                or words[cursor + width : cursor + 6 * width] != cycle * 5
            ):
                continue
            if not all(unicodedata.category(c)[0] in "LM" for word in cycle for c in word):
                continue
            end = cursor + 6 * width
            while end < last and words[end] == words[end - width]:
                end += 1
            if end - cursor < 24:
                continue
            kept.extend(cycle)
            if end == last - 1:
                stem = words[end].rstrip("]。.!?।؟")
                if stem and words[end - width].startswith(stem):
                    kept[-1] += words[end][len(stem) :].replace("]", "")
                    end += 1
            cursor = end
            match = True
            break
        if not match:
            kept.append(words[cursor])
            cursor += 1
    return " ".join(kept) if len(kept) < last else value


def _repair_draft(plan: dict, *, from_notes: bool) -> None:
    """Repair presentation metadata and repeated words before directing scenes."""
    arc = plan.get("lesson_arc")
    if isinstance(arc, dict):
        arc = dict(arc)
        for key in ("aha_sentence", "core_misconception", "running_example", "analogy_map"):
            if not from_notes and key in arc:
                arc[key] = _without_loop(arc[key])
        level = arc.get("learner_level")
        if not isinstance(level, str) or not level.strip() or len(level) > 100:
            match = re.search(r"\b(beginner|intermediate|advanced)\b", str(level), re.I)
            arc["learner_level"] = match[1].lower() if match else "beginner"
        plan["lesson_arc"] = arc
    placement = plan.get("heading_placement")
    if (
        not isinstance(placement, dict)
        or placement.get("alignment") not in ("center", "left", "right")
        or not isinstance(placement.get("user_quote"), str)
        or len(placement["user_quote"]) > 2000
    ):
        plan["heading_placement"] = {"alignment": "center", "user_quote": ""}
    if isinstance(plan.get("visual_conventions"), list):
        plan["visual_conventions"] = [_without_loop(x) for x in plan["visual_conventions"]]
    for scene in plan["scenes"]:
        # Some planners repeat a citation for every clause. Count distinct
        # sources before checking the selection limit, preserving their order.
        sources = scene.get("source_ids")
        if from_notes and isinstance(sources, list) and all(isinstance(s, str) for s in sources):
            scene["source_ids"] = list(dict.fromkeys(s.strip() for s in sources))
        for name in ("visual_topology", "micro_idea", "opens_on", "handoff_question"):
            if name in scene and not from_notes:
                scene[name] = _without_loop(scene[name])
        steps = scene.get("spoken_steps")
        if isinstance(steps, list) and all(isinstance(line, str) for line in steps):
            lines = [line if from_notes else _without_loop(line) for line in steps if line.strip()]
            # Several short clauses may describe one reveal. Fit them to the
            # engine's beat slots without losing or reordering any spoken words.
            if len(lines) > 8:
                edges = [round(i * len(lines) / 8) for i in range(9)]
                lines = [" ".join(lines[a:b]) for a, b in zip(edges, edges[1:], strict=False)]
            scene["spoken_steps"] = lines


def _layout_fields(data: dict, brief: dict) -> dict:
    """Repair display and allocation metadata without rewriting the lesson."""
    plan = dict(data)
    if isinstance(plan.get("title"), str):
        plan["title"] = _display_title(plan["title"], 100)
    scenes = []
    for index, row in enumerate(data["scenes"]):
        if not isinstance(row, dict):
            raise ValueError("Expected a scene object")
        scene = dict(row)
        if isinstance(scene.get("title"), str):
            scene["title"] = _display_title(scene["title"], 75)
        weight = scene.get("target_words")
        if type(weight) is not int or not 10 <= weight <= 600:
            scene["target_words"] = brief["per_scene_word_guide"][index]
        scenes.append(scene)
    plan["scenes"] = scenes
    return plan


def normalize_plan(
    data: object,
    request: LessonRequest,
    *,
    prior: bool = False,
    legacy: bool = False,
    plan_version: int = 2,
) -> LessonPlan:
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
    if (
        any(isinstance(scene, dict) and "source_ids" in scene for scene in data["scenes"])
        and not request.notes
    ):
        raise ValueError("A prompt-only scene cannot cite notes")
    if legacy or prior:
        plan = _archived_plan(data, request)
    else:
        brief = lesson_brief(request)
        data = _layout_fields(data, brief)
        if plan_version >= 2:
            _repair_draft(data, from_notes=request.notes is not None)
        checked = check_lesson_plan(data, {**brief, "topic": request.topic}, warnings=[])
        inkling.allocate_opening_words(checked, brief)
        plan = LessonPlan.model_validate(checked)
        # On the slowest voices a twenty-word floor can overrun a very short
        # lesson. Keep the opening, then rebalance the remaining budget once.
        if sum(s.target_words for s in plan.scenes) != request.target_words:
            words = distribute_words(
                request.target_words, [s["target_words"] for s in data["scenes"]]
            )
            for scene, words_for_scene in zip(plan.scenes, words, strict=True):
                scene.target_words = words_for_scene
    if not selected:
        return plan
    for scene in plan.scenes:
        if not scene.source_ids or not selected.issuperset(scene.source_ids):
            raise ValueError("Missing or unknown source for scene")
        scene.source_ids = list(dict.fromkeys(scene.source_ids))
        matches = citations.get(scene.micro_idea.strip(), set())
        if len(matches) == 1 and len(scene.source_ids) == 1:
            scene.source_ids = list(matches)
    return plan


_GENERIC_TITLE = re.compile(
    r"(?:(?:(?:opening|final|last|first|next)\s+)?"
    r"(?:lesson|scene|slide|board|part|chapter|recap|summary|conclusion|intro(?:duction)?|"
    r"correction|hook|takeaway|misconception|overview|outro)"
    r"(?:\s*(?:#?\d+|one|two|three|four|five|six))?|"
    r"correct (?:the )?mistake|mistake (?:vs\.?|versus) reality|s\d{2}|"
    r"untitled(?: lesson)?|the end)",
    flags=re.IGNORECASE,
)


def restore_titles(plan: LessonPlan, request: LessonRequest) -> None:
    """Replace production labels with short, already supplied subject words before freezing."""
    script = LANGUAGES[request.language].script.upper() + " "

    def usable(title: str, limit: int) -> bool:
        return (
            0 < len(title) <= 75
            and len(title.split()) <= limit
            and not _GENERIC_TITLE.fullmatch(title.strip(" .:!?"))
            and any(unicodedata.name(c, "").startswith(script) for c in title if c.isalpha())
        )

    if _GENERIC_TITLE.fullmatch(plan.title.strip(" .:!?")):
        choices = [scene.title for scene in plan.scenes]
        if not request.notes and re.fullmatch(r"[\w ?'’.-]+", request.topic):
            choices.insert(0, request.topic)
        if title := next((choice for choice in choices if usable(choice, 9)), None):
            plan.title = title
    for scene in plan.scenes:
        if not _GENERIC_TITLE.fullmatch(scene.title.strip(" .:!?")):
            continue
        # Prefer a concise takeaway or an actual question on this board. Never
        # shorten a sentence mid-thought or put English art notes on an Indic board.
        question, _, result = scene.micro_idea.partition("->")
        answers = result.strip().removeprefix("Takeaway:").strip().rstrip(".")
        question = question.strip().removeprefix("Answers:").strip().rstrip(".")
        choices = (answers, question, plan.title)
        if title := next((choice for choice in choices if usable(choice, 6)), None):
            # Preserve case-sensitive notation even when the title came from
            # a takeaway. Ordinary prose keeps the board's uppercase style.
            prose = re.fullmatch(r"[A-Za-z ]+", title) and all(
                (len(word) > 1 or word in {"a", "A", "I"})
                and (word.islower() or word.istitle() or word.isupper())
                for word in title.split()
            )
            scene.title = title.upper() if prose else title


def _archived_plan(data: dict, request: LessonRequest) -> LessonPlan:
    """Reproduce legacy receipts byte-for-byte before reading already paid assets."""
    ordered = []
    for index, proposed in enumerate(data["scenes"], start=1):
        if not isinstance(proposed, dict):
            raise ValueError("Expected a scene object")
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
        scene.target_words = allocation
    return plan


def repeated_idea(job: dict) -> bool:
    """Flag a repeated plan for one fresh demonstration without rewriting paid artifacts."""
    scene = job["scene_plan"]
    idea = scene.get("micro_idea", "").casefold().strip()
    if not idea or job["is_opening"]:
        return False
    for earlier in job["lesson_plan"].get("outline", []):
        if earlier["id"] == scene["id"]:
            break
        if earlier["micro_idea"].casefold().strip() == idea:
            return True
    return False


def director_inputs(
    plan: LessonPlan,
    request: LessonRequest,
    *,
    classic: bool = False,
    prior: bool = False,
    legacy: bool = False,
    unscoped_chapter: bool = False,
    plan_version: int = 2,
) -> list[dict]:
    """Give every scene its neighbors without waiting for their artwork."""
    scenes = plan.scenes
    brief = lesson_brief(
        request, classic=classic, prior=prior, legacy=legacy, unscoped_chapter=unscoped_chapter
    )
    constraints = brief["quality_contract"]
    if legacy or classic or prior:
        jobs = _archived_inputs(plan, request, constraints)
    else:
        lesson = plan.model_dump()
        jobs = [inkling.direction_payload(lesson, i, brief) for i in range(len(scenes))]
        for job in jobs:
            if plan_version >= 2 and brief.get("chapter_context"):
                # Only the current objective goes to directors, never the path outline.
                job["chapter_objective"] = brief["topic"].partition("\n")[2]
            if request.language != DEFAULT_LANGUAGE:
                job["language"] = request.language
            job["target_word_count"] = request.target_words
            if request.model is not None:
                job["model"] = request.model
    if not request.notes:
        return jobs
    sources = {c.id: c.model_dump() for c in request.notes.concepts}
    teaching = constraints.get("teaching", {})
    scoped = {}
    if trials := teaching.get("comparisons_in_order"):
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
    for job, scene in zip(jobs, scenes, strict=True):
        if scene.id in scoped:
            job["quality_contract"] = {
                **constraints,
                "teaching": {**teaching, "cited_comparison": scoped[scene.id]},
            }
        # Only evidence cited on this board belongs in the director's prompt.
        callback = job.pop("callback_board", None)
        job["notes"] = {
            "mode": request.notes.mode,
            "concepts": [sources[cid] for cid in scene.source_ids],
        }
        if callback:
            job["callback_board"] = callback
    return jobs


def _archived_inputs(plan: LessonPlan, request: LessonRequest, constraints: dict) -> list[dict]:
    scenes = plan.scenes
    shared = plan.model_dump(exclude={"scenes"})
    outline = [
        s.model_dump(include={"id", "title", "micro_idea", "handoff_question"}) for s in scenes
    ]
    neighbors = [s.model_dump(exclude={"claims_risk", "target_words"}) for s in scenes]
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
        if (first or last) and len(scenes) > 2:
            other = scenes[-1] if first else scenes[0]
            job["callback_board"] = other.model_dump(
                include={"id", "opens_on", "micro_idea", "visual_topology"}
            )
        jobs.append(job)
    return jobs
