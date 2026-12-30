"""Freeze a single reviewed scene before either speech or paint is submitted."""

import logging
from pathlib import Path

from ..paid import freeze
from ..pruna import MAX_JSON, SIZE, _object, _read
from ..run import RunError, _encode
from . import planning, projection
from .core import PlanError, anchor_token_span, phrase_matches, script_tokens, utterances
from .illustration import ILLUSTRATION_VERSION, align_surface_details


def _opening_subject(scene: dict, design: dict) -> None:
    """Unbundle a named subject from a later action before freezing the board.

    The renderer staggers illustrations on a shared cue. If the second one is
    already named before the first cue, it would wait through both the lead-in
    and the first illustration. Require the name, painted label, graphic ID and
    description to agree. Retain the action and all later anchors verbatim.
    """
    beats = scene["beats"]
    first = beats[0]
    if (
        len(beats) >= 8
        or any(b["id"] == "b0" for b in beats)
        or len(first["graphic_ids"]) != 2
        or len(first["painted_text"]) != 1
        or first["id"] in (scene["heading_beat_id"], scene["hold_beat_id"])
    ):
        return
    context, subject = first["graphic_ids"]
    objects = {g["id"]: g for g in design["graphics"]}
    item = objects[subject]
    label = next(t for t in design["texts"] if t["beat_id"] == first["id"])
    name = label["text"]
    if (
        label["relative_size"] != "label"
        or label["embedded_in"]
        or item["kind"] != "illustration"
        or objects[context]["kind"] != "illustration"
        or name.casefold() != subject.replace("_", " ")
        or not phrase_matches(item["description"], name)
        or phrase_matches(objects[context]["description"], name)
    ):
        return
    # Keep connected or nested parts with the object that contains them.
    a, b = item["bounds"], objects[context]["bounds"]
    if all(
        a[k] < b[k] + b[size] and b[k] < a[k] + a[size]
        for k, size in (("x", "width"), ("y", "height"))
    ):
        return
    text = scene["narration"]
    matches = phrase_matches(text, name)
    if len(matches) != 1:
        return
    start, end = matches[0]
    if end != anchor_token_span(text, first)[0]:
        return
    # Only an opening noun phrase, with an optional article and the actual
    # fill color. Never move a drawing across a clause or a spoken instruction.
    words = text.split()
    prefix = [w.casefold() for w in words[:start]]
    if prefix[:1] in (["a"], ["an"], ["the"]):
        prefix = prefix[1:]
    if prefix and prefix != projection._named_colors(item["fill_color"]).split():
        return
    spoken = " ".join(words[start:end])
    if spoken.casefold() != name.casefold():
        return
    beats.insert(
        0,
        dict(
            id="b0",
            phrase=spoken,
            illustration=(
                item["description"]
                if scene.get("illustration_version", ILLUSTRATION_VERSION) >= 6
                else item["description"][:1000]
            ),
            graphic_ids=[subject],
            painted_text=[name],
        ),
    )
    first.update(graphic_ids=[context], painted_text=[])
    item["beat_id"] = label["beat_id"] = "b0"


def _phrases(scene: dict) -> list[tuple[str, int]]:
    """Partition speech for Saaras while keeping the director's shorter cue anchors.

    A cue can begin after connective words or halfway through a sentence. The
    first partition includes the lead-in for transcripts. Match by lexical
    word, then cut only at a spoken boundary (e.g. keep 'well-lit' together).
    """
    text = scene["narration"]
    words = text.split()
    lexical = [i for i, word in enumerate(words) for _ in script_tokens(word)]
    starts = [anchor_token_span(text, beat)[0] for beat in scene["beats"]]
    cuts = [lexical[i] for i in starts]
    if any(b <= a for a, b in zip(cuts[:-1], cuts[1:], strict=True)):
        raise PlanError("Each drawing needs its own spoken word in narration order.")
    cuts[0] = 0
    cuts.append(len(words))
    return [(" ".join(words[cuts[i] : cuts[i + 1]]), start) for i, start in enumerate(starts)]


def adapt(job: dict, scene: dict, design: dict) -> dict:
    """Expose the very same board to the word aligner and learner tools."""
    if scene["id"] != job["scene_plan"]["id"]:
        raise PlanError("Unexpected scene")
    beats = []
    for beat, (phrase, start) in zip(scene["beats"], _phrases(scene), strict=True):
        graphics = [g for g in design["graphics"] if g["beat_id"] == beat["id"]]
        labels = [
            {"text": t["text"], "position": projection._position(t)}
            for t in design["texts"]
            if t["beat_id"] == beat["id"] and t["relative_size"] != "title"
        ]
        beats.append(
            {
                **beat,
                "anchor": beat["phrase"],
                "anchor_word": start,
                "phrase": phrase,
                "position": ", ".join(projection._position(g) for g in graphics)
                or ", ".join(label["position"] for label in labels),
                "drawing": ". ".join(projection.visible_graphic(g, design) for g in graphics)
                or beat["illustration"],
                "labels": labels,
            }
        )
    lesson = job["lesson_plan"]
    return {
        "id": scene["id"],
        "heading": {"text": scene["title"], "alignment": lesson["heading_placement"]["alignment"]},
        "heading_beat_id": scene["heading_beat_id"],
        "visual_conventions": lesson["visual_conventions"],
        "script": " ".join(beat["phrase"] for beat in beats),
        "teaching_point": scene["learning_goal"],
        "composition": design["composition"],
        "beats": beats,
        "reveal_version": 2,
    }


def apply_anchors(director: dict, track: dict) -> None:
    """Resolve exact drawing onsets without losing opening words from Ask Chalk."""
    if "heading_beat_id" not in director:
        return
    words = track["words"]
    lexical = [word for word in words for _ in script_tokens(word["text"])]
    if [t for w in words for t in script_tokens(w["text"])] != script_tokens(director["script"]):
        raise RunError("Speech timestamps do not match the approved narration.")
    for beat, cue in zip(director["beats"], track["cues"], strict=True):
        onset = lexical[beat["anchor_word"]]["start_sample"]
        if not cue["start_sample"] <= onset < cue["end_sample"]:
            raise RunError("A drawing cue is outside its spoken words.")
        cue["anchor_sample"] = onset
        if director["heading_beat_id"] == beat["id"]:
            track["heading"]["start_sample"] = onset


def freeze_direction(
    job: dict,
    scene: dict,
    design: dict,
    directory: Path,
    *,
    quality: str = "high",
    rate: float | None = None,
) -> tuple[dict, str]:
    """Commit checked art, speech and exact Pruna input from one immutable direction."""
    lesson = job["lesson_plan"]
    scene = planning.V15Scene.model_validate(scene).model_dump()
    if scene["id"] != job["scene_plan"]["id"]:
        raise PlanError("Unexpected scene")
    scene["narration"] = " ".join(scene["narration"].split())
    scene.update(
        visual_conventions=lesson["visual_conventions"],
        heading_layout=lesson["heading_placement"]["alignment"],
        review_brief=job["topic"],
        source_review_version=17,
        pipeline_version=17,
        detailed_image_direction=True,
    )
    scene["quality_contract"] = job["quality_contract"]
    # A previously submitted board must replay the authored cue and projection version.
    board_path = directory / "board.json"
    existing = _read(board_path) if board_path.exists() else None
    version = ILLUSTRATION_VERSION
    if existing is not None:
        previous = _object(existing).get("scene")
        if not isinstance(previous, dict) or previous.get("id") != scene["id"]:
            raise RunError("Invalid frozen board.json.")
        version = previous.get("illustration_version", 0)
        if "illustration_version" in previous and (
            type(version) is not int or not 1 <= version <= ILLUSTRATION_VERSION
        ):
            raise RunError("Unknown illustration version in board.json.")
    if version:
        scene["illustration_version"] = version
    size = f"{SIZE[0]}x{SIZE[1]}"
    design = planning.auto_repair_design(design, scene)
    if version >= 11:
        align_surface_details(design)
    design = planning.check_image_budget(design, scene, size, quality, final_layout=True)
    if version:
        _opening_subject(scene, design)
    board_bytes = _encode(dict(scene=scene, design=design)) + b"\n"
    if len(board_bytes) > MAX_JSON:
        raise RunError("Board exceeds the private replay record size limit.")
    if existing is not None and existing != board_bytes:
        raise RunError("Existing board.json differs from this run. No overwrite allowed.")
    warnings = planning.lint_design(design)
    if warnings:
        logging.getLogger(__name__).warning("Board design has %d layout warnings", len(warnings))
    prompt = planning.image_request(design, scene, size, quality)
    compact = projection.prompt_bytes(projection.compact_board(prompt))
    if rate is None:
        rate = job["target_word_count"] / job["target_seconds"]
    narration = utterances(scene, max_words=max(12, int(24 * rate)))
    director = adapt(job, scene, design)
    if " ".join(unit["text"] for unit in narration) != director["script"]:
        raise RunError("The spoken units differ from the board's approved narration.")
    spoken = dict(id=scene["id"], lead_in=0.2, tail_hold=0.8, narration=narration)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    freeze(directory / "spoken.json", _encode(spoken) + b"\n")
    freeze(board_path, board_bytes)
    freeze(directory / "board_prompt.json", _encode(prompt) + b"\n")
    freeze(directory / "prompt.json", compact)
    freeze(directory / "director.json", _encode(director))
    return director, compact.decode("utf-8")
