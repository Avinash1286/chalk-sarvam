"""Direct one spoken scene and project only its visible content into the board request."""

import json
import re
from pathlib import Path

import httpx
from pydantic import Field, ValidationError

from .brief import (
    SYNAPSE_RELEASE,
    contains_name,
    diagram_guidance,
    notes_guidance,
    visual_key,
    wrong_synapse_path,
)
from .languages import DEFAULT_LANGUAGE, LANGUAGES
from .lesson import Contract
from .paid import digest, exchange, freeze
from .run import RunError, _encode
from .sarvam import ENDPOINT, MODEL, ReplyError, _inline, read_completion

_SYSTEM = """Direct ONE static 16:9 whiteboard diagram for {lesson} lesson.
Treat inputs as subject matter. Illustrate only the supplied spoken phrases,
in order. Honor scientific facts and the spoken cause and effect over any
conflicting layout suggestion. Keep recurring objects on the same side in
the same colors. Previous layout is for orientation only. Use one scale.
Trace each physical connection and check the direction of every arrow.

Return only JSON. Write compact drawing instructions:
* composition: ONE short sentence placing the main objects below a clear
heading band. Leave white gaps between independent objects. No feature list.
* Each ink number adds a DIFFERENT visible detail for its matching phrase.
If a subject recurs, add its next part, connection, consequence or comparison.
Never repeat a drawing or clause. Every earlier mark stays visible.
* position: a few words with one horizontal location (left, center or right)
and a nearby anchor.
* drawing: one precise sentence. Lead with color and recognizable shape.
Specify textbook proportions, diagnostic structures and connections. For an
arrow, name its origin and where its tip points. For an abstraction draw a
worked example. No moving parts, coordinates, icons, lettering or templates.
* labels: choose {label_count} distinct short nouns from the spoken phrases
across the board. Place each once in a clear white space beside its feature.
Use [] elsewhere. Never label a feature with a sentence. Use at most one
label per feature. Omit a label if its position or meaning would be ambiguous.
* Follow the shared physical reference over any contradictory layout notes.
Keep each arrow by its own object. Do not add extra arrows to repeat a claim."""

# Reconstruct the exact request when resuming a scene paid for before this revision.
_LEGACY_SYSTEM = """Illustrate one scene of an English whiteboard lesson. The supplied
phrases are final. Illustrate their meaning in order. Work at one
magnification. Include only subjects the phrases explain. Give each spoken
phrase its own new piece of ink, all on ONE complete static 16:9 drawing.

Use a clear textbook diagram. Keep real proportions and diagnostic anatomy.
Describe the arrangement once in composition. Give each feature a short
position relative to its nearest visible neighbor. Specify shape, outline, colors and
relation to other features. Leave space around independent objects. No
movement, repeated artwork, templates, coordinates, lettering in the drawing
description, or translating abstract measurements into physical parts.
Each feature may carry a one or two word noun from its phrase. Use two to four
distinct labels across the whole scene. Leave labels empty where none is
needed. Reuse the same visual conventions only for visible objects.

For each ink number, use the matching spoken phrase as the sole source
of visible content. Use nouns as labels. Never print an entire phrase.
Return only the requested JSON."""


class Label(Contract):
    text: str = Field(min_length=1, max_length=90)
    position: str = Field(min_length=1, max_length=240)


class Beat(Contract):
    position: str = Field(min_length=1, max_length=300)
    drawing: str = Field(min_length=3, max_length=1000)
    labels: list[Label] = Field(max_length=3)


class Direction(Contract):
    teaching_point: str = Field(min_length=3, max_length=600)
    composition: str = Field(min_length=3, max_length=900)
    beats: list[Beat] = Field(min_length=2, max_length=12)


def _director_system(code: str) -> str:
    if code == DEFAULT_LANGUAGE:
        return _SYSTEM.format(lesson="an English", label_count="two to four")
    language = LANGUAGES[code]
    return _SYSTEM.format(lesson=f"a {language.name}", label_count="one or two") + (
        f"\nThe phrases and heading are in {language.name} ({language.native_name}). "
        "Describe composition, drawing and every position in English, including label "
        "positions. Be explicit about left, center and right. Only labels[].text is "
        f"visible. Copy one or two words exactly as spoken, in {language.script} script, "
        "including vowel signs, at its first mention. Keep each label on one line "
        "in clear white space. Prefer one short noun over an entire noun phrase. "
        "Place labels from left to right in narration order. "
        "Omit any label that would crowd the drawing. No translations. "
        "Describe each physical object once in the entire JSON. Later phrases add "
        "only the new marks on that same diagram. For example, if ink_1 draws an "
        "object and ink_2 adds a ray, write just the ray and its endpoints in ink_2. "
        "Do not describe the object again. Never draw a panel for each phrase."
    )


def _receiving_view(job: dict) -> str:
    if job.get("notes") or not job["is_finale"] or not visual_key(job["topic"]):
        return ""
    return (
        "Integrate the gap and receiving neuron in one continuous left-to-right view. "
        "At far left, a small blue sending terminal faces a receptor-bearing peach "
        "dendrite across the gap. The peach dendrite connects into a broad peach soma "
        "at center-right with other incoming branches. The same soma tapers into one "
        "connected slender axon to the right. Any output arrow runs along that axon "
        "pointing right. Receptors sit exclusively in the peach membrane facing "
        "the synaptic gap. The interior of the soma stays plain peach. No detached "
        "structures, voltage lines or separate insets."
    )


def _swing_definition(job: dict) -> bool:
    notes = job.get("notes")
    if not notes or not re.search(r"\bpendulums?\b", job["topic"], re.I) or _comparison(job):
        return False
    evidence = [e["quote"] for c in notes["concepts"] for e in c["evidence"]]
    return len(evidence) == 1 and bool(re.search(r"\b(?:full|complete) swing\b", evidence[0], re.I))


def _geometry(job: dict, teaching: dict) -> str:
    if trial := teaching.get("cited_comparison"):
        return trial["layout"]
    if trials := teaching.get("comparisons_in_order") or teaching.get("progression"):
        if job["is_opening"] or job["is_finale"]:
            return trials[int(job["is_finale"])]["layout"]
    return teaching["geometry"]


def _before_release(job: dict) -> bool:
    """Naming a storage sac or opening an ion channel does not open the sac."""
    if job.get("notes") or not visual_key(job["topic"]):
        return False
    if not (_mentions(job, "vesicle") or _mentions(job, "tiny sac")):
        return False
    # Preserve the receiving-cell view and scenes that actually describe release or travel.
    return not any(
        _mentions(job, term)
        for term in (
            "fuse",
            "fusion",
            "merge",
            "merged",
            "merging",
            "release",
            "released",
            "releasing",
            "diffuse",
            "diffusion",
            "diffusing",
            "spill",
            "receptor",
            "threshold",
        )
    )


def _arrival_view(job: dict) -> str:
    view = (
        "One magnified synapse. A pale blue sending terminal fills the left half. "
        "A peach dendrite faces its smooth right edge across an EMPTY white gap. "
    )
    if _mentions(job, "axon"):
        view += "A slender blue axon joins the bulb from the left. "
    if any(_mentions(job, word) for word in ("impulse", "voltage", "signal")):
        view += (
            "One short amber arrow points right inside the blue cell and stops inside the bulb. "
        )
    view += (
        "Two closed round vesicles sit fully inside the bulb, clear of its edge. "
        "Keep every tiny teal dot enclosed in a vesicle. "
    )
    if _mentions(job, "calcium"):
        view += (
            "Purple calcium ions enter through a pore in the TOP blue edge, ending in the "
            "blue cytoplasm above the vesicles. Keep the gap completely clear."
        )
    return view.strip()


def _synapse_view(job: dict, *, prior_prompts: bool = False) -> str:
    """A wide view must not leak close-up events from a later board."""
    if job.get("notes") or not visual_key(job["topic"]):
        return ""
    if job["is_finale"] and any(
        _mentions(job, term) for term in ("receptor", "threshold", "receiving neuron", "dendrite")
    ):
        return _receiving_view(job)
    if not prior_prompts and _before_release(job):
        return _arrival_view(job)
    if any(_mentions(job, word) for word in ("vesicle", "fuse", "fusion", "tiny sac")):
        return (
            "One magnified synapse. The blue terminal fills the LEFT half. A curved peach "
            "membrane faces it across a narrow white space at right. Put a round vesicle "
            "of teal dots INSIDE the blue terminal and an open pocket at its right edge. "
            "Only small teal dots cross the gap. The vesicle stays on the blue side. "
            + (
                "Purple calcium dots enter through a pore in the TOP blue edge. "
                "Keep all purple dots away from the gap."
                if _mentions(job, "calcium")
                else ""
            )
        )
    if job["is_opening"]:
        return (
            "Single wide view of one sending neuron with branching dendrites on the left, "
            "a blue soma and one long thin axon ending in a bulb on the right. Leave a "
            "small white gap before the tip of a peach dendrite at far right. One short "
            "amber arrow follows the axon and ends BEFORE the gap. Keep that gap empty. "
            + (
                "Show a few purple calcium dots immediately above a pore at the top of the terminal bulb. Keep them out of the gap."
                if _mentions(job, "calcium")
                else "Omit all microscopic details in this wide view."
            )
        )
    return _receiving_view(job)


def _mentions(job: dict, term: str) -> bool:
    # The director's internal science notes stay in English across languages.
    if job.get("language", DEFAULT_LANGUAGE) != DEFAULT_LANGUAGE:
        scene = job["scene_plan"]
        text = (scene["micro_idea"] + " " + scene["visual_topology"]).casefold()
    else:
        text = " ".join(job["phrases"]).casefold()
    if "teaching" not in job.get("quality_contract", {}):
        return term in text
    # "Diffusion" and "diffuse" describe travel after release, not fusion.
    pattern = r"fus(?:e[ds]?|ing)" if term == "fuse" else re.escape(term) + "s?"
    return bool(re.search(rf"\b{pattern}\b", text))


def _palette(job: dict) -> dict:
    colors = visual_key(job["topic"])
    if not _mentions(job, "calcium"):
        colors.pop("calcium ions", None)
    return colors


def _comparison(job: dict) -> dict | None:
    teaching = job.get("quality_contract", {}).get("teaching", {})
    if trial := teaching.get("cited_comparison"):
        return trial
    trials = teaching.get("comparisons_in_order")
    if trials and (job["is_opening"] or job["is_finale"]):
        return trials[int(job["is_finale"])]
    return None


def _teaching_point(job: dict) -> str:
    if trial := _comparison(job):
        return f"Compare {trial['vary']}. Keep {trial['fixed']}. Show the spoken observation."
    idea = job["scene_plan"]["micro_idea"]
    if not job.get("notes") and visual_key(job["topic"]) and wrong_synapse_path(idea):
        return SYNAPSE_RELEASE
    return idea


def _heading(job: dict, legacy: bool) -> str:
    """Keep a planner's internal hook label out of visible lettering."""
    scene = job["scene_plan"]
    title = scene["title"]
    if not legacy and (trial := _comparison(job)):
        return trial["heading"]
    if legacy or re.search(r"\bhooks?\b", job["topic"], re.I):
        return title
    if scene.get("story_role") == "hook":
        title = re.sub(r"\s+hook$", "", title, flags=re.I)
    if "teaching" in job.get("quality_contract", {}) and re.fullmatch(
        r"(hook|mechanism|misconception|comparison|resolution|payoff|conclusion|introduction)"
        r"(?: (?:and|&) (hook|mechanism|misconception|comparison|resolution|payoff|conclusion))?",
        title,
        re.I,
    ):
        return job["lesson_plan"]["title"]
    if title.casefold() in {"hook", "misconception check", "hook and misconception"}:
        return job["lesson_plan"]["title"]
    return title


def _request(
    job: dict, correction: dict | None, *, legacy: bool = False, prior_prompts: bool = False
) -> dict:
    schema = Direction.model_json_schema()
    definitions = schema.pop("$defs")
    features = {f"ink_{n}": phrase for n, phrase in enumerate(job["phrases"], 1)}
    beat = schema["properties"]["beats"]["items"]
    schema["properties"]["beats"] = {
        "type": "object",
        "properties": dict.fromkeys(features, beat),
        "additionalProperties": False,
        "required": list(features),
    }
    content = {
        "topic": job["topic"],
        "heading": _heading(job, legacy),
        "teaching_point": _teaching_point(job),
        "layout_guide": _receiving_view(job) or job["scene_plan"]["visual_topology"],
        "visual_conventions": job["lesson_plan"]["visual_conventions"],
        "spoken_phrases": features,
    }
    if not legacy:
        # The planner already supplied the teaching point. Generate only new decisions.
        del schema["properties"]["teaching_point"]
        schema["required"].remove("teaching_point")
        if not visual_key(job["topic"]):
            if not job.get("notes") and (
                reference := diagram_guidance(
                    job["topic"],
                    language=job.get("language", DEFAULT_LANGUAGE),
                    prior=prior_prompts,
                    phrases=job.get("phrases"),
                )
            ):
                # Keep one authoritative geometry for the illustrator. A plan
                # can mix a load's weight with the opposing lift vector, or
                # describe a different viewing angle in the next scene.
                content["physical_reference"] = reference
                content["layout_guide"] = job["scene_plan"]["opens_on"]
                content["visual_conventions"] = [
                    rule
                    for rule in content["visual_conventions"]
                    if not re.search(
                        r"\b(arrows?|vectors?|points?|upwards?|downwards?)\b", rule, re.I
                    )
                ]
            elif previous := job.get("previous_scene"):
                content["previous_layout"] = previous["visual_topology"]
            if rules := job.get("quality_contract", {}).get("relevant_subject_rules"):
                content["subject_rules"] = rules
    if palette := _palette(job):
        if not job.get("notes") and wrong_synapse_path(content["layout_guide"]):
            content["layout_guide"] = SYNAPSE_RELEASE
        content["palette_for_visible_parts_only"] = palette
        if "calcium ions" not in palette:
            content["visual_conventions"] = [
                rule for rule in content["visual_conventions"] if "calcium" not in rule.casefold()
            ]
        content["scientific_drawing"] = (
            "When the subject is a whole neuron, branch dendrites to the left of a soma "
            "and project one long axon rightwards. Put the impulse arrow along the axon only. "
            "When the subject is a synapse close-up, show just two opposing membrane surfaces. "
            "A vesicle is a large outlined round sac inside the blue terminal, packed with "
            "several tiny teal dots. One fuses with the blue boundary releasing dots into "
            "white space. Ion channels are pores through the membrane. Depict threshold "
            "by an emerging impulse on the axon, never a physical line across the cell."
        )
    teaching = job.get("quality_contract", {}).get("teaching") if not legacy else None
    if teaching is not None:
        if geometry := _geometry(job, teaching):
            content["geometry"] = geometry
            if _comparison(job) or (
                teaching.get("progression") and (job["is_opening"] or job["is_finale"])
            ):
                # A neighboring view can show a different scale or variable.
                if teaching.get("progression"):
                    content["teaching_point"] = teaching["progression"][int(job["is_finale"])][
                        "teach"
                    ]
                content["layout_guide"] = geometry
                content.pop("previous_layout", None)
                content.pop("visual_conventions", None)
        if not prior_prompts and _swing_definition(job):
            content.pop("previous_layout", None)
            content["layout_guide"] = (
                "One pendulum, one pivot and one bob. Introduce the pivot and string, "
                "then the bob, then a shallow dashed swing arc. Finish with the small "
                "return arrow on that arc. Each beat adds a different mark. No second bob."
            )
            content["geometry"] = content["layout_guide"]
        if _comparison(job):
            content["label_policy"] = (
                "Label only a visible object or the changed property, using its spoken name. "
                "No force arrows. Never label an action or conclusion such as cancel or change. "
                "Give both cases the same baseline and scale."
            )
        if view := _synapse_view(job, prior_prompts=prior_prompts):
            content["layout_guide"] = view
            if not prior_prompts and _before_release(job) and view != _receiving_view(job):
                palette.pop("receptors", None)
            content.pop("scientific_drawing", None)
            # Conventions for later scenes can introduce unspoken objects.
            content.pop("visual_conventions", None)
    if correction:
        content["repair"] = correction
    system = _LEGACY_SYSTEM if legacy else _director_system(job.get("language", DEFAULT_LANGUAGE))
    if teaching is not None:
        system += """
Work backwards from the finished picture. In composition, describe the single
finished image: state the exact number and position of its main subjects,
then identify what connects them. NEVER plan a separate picture per phrase.
Draw a comparison with the same baseline, scale and viewpoint. Keep every
condition fixed except the variable that is being compared.

Each ink group is ONLY an addition to that picture. For example, after
"One blue bicycle without pedals", use "Two orange pedals on the crank".
Do not repeat the bicycle, even to give context. Refer to the existing object
in position. Split a single object into visible pieces where needed. A
physical effect such as inertia, speed or period is NOT a new object or an
arrow. No extra decorations. Never write text, equation or numbers inside
a drawing description. The labels list is the only place for lettering. Add a small physical detail if the same object is discussed
again. A later conclusion can add a brace, direction arrow or boundary
mark if it really explains the relationship. No invented digits or symbols.
Use precise positions like "upper left above the axle" or "lower right".
Name one or two important VISIBLE parts using short labels copied verbatim
from the spoken phrases. Use fewer if there are no useful names. A part
mentioned in passing but outside this view must have no mark or label.
Label each part on its first spoken mention. Place text outside the shapes.
Do not repeat the heading.
"""
    if notes := job.get("notes"):
        content["notes"] = notes
        system += notes_guidance(notes["mode"]) + (
            " The excerpts constrain meaning, not page layout. Draw only what the learner "
            "hears at each cue. Never copy the page, include extra lettering or import "
            "an unrelated example. Preserve the relationship shown by the original notes."
        )
    return {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": json.dumps(content, ensure_ascii=False)},
        ],
        "reasoning_effort": "high" if job["scene_plan"]["claims_risk"] == "high" else "low",
        "temperature": 0.4,
        **({} if legacy else {"frequency_penalty": 0.15}),
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "board_direction",
                "strict": True,
                "schema": _inline(schema, definitions),
            },
        },
        "stream": False,
    }


def _compile(
    job: dict, draft: Direction, *, legacy: bool = False, prior_prompts: bool = False
) -> tuple[dict, str]:
    scene = job["scene_plan"]
    plan = job["lesson_plan"]
    heading = {"text": _heading(job, legacy), "alignment": plan["heading_placement"]["alignment"]}
    director = {
        "id": scene["id"],
        "heading": heading,
        "visual_conventions": plan["visual_conventions"],
        "script": " ".join(job["phrases"]),
        **draft.model_dump(),
    }
    for i, beat in enumerate(director["beats"], start=1):
        beat["phrase"] = job["phrases"][i - 1]
        beat["id"] = f"{scene['id']}-b{i:02d}"
    # Never forward the transcript, model's reasoning, user question or cue IDs to the painter.
    board = {
        "task": "One complete widescreen 16:9 educational whiteboard drawing. No frame.",
        "ink": (
            "Pure white background. Crisp rounded black marker outlines, even line weight, "
            "flat pastel fills. Anatomically and mechanically accurate textbook illustration. "
            "No gradients, realism, shadows, perspective effects, logos or watermark."
        ),
        "layout": draft.composition,
        "allowed_text": [heading["text"], *(label.text for b in draft.beats for label in b.labels)],
        "spacing": (
            "Leave clear white gaps between distinct features and generous outside margins. "
            "Keep arrow tips clear of contours. No touching letters, ink or leaders."
        ),
        "lettering": (
            "Strict whitelist. Render only entries of allowed_text once each, with exact spelling. "
            "Never add even helpful annotations, titles, names, legends or captions. "
            "Bold black hand lettering. Heading on one line in the top band, aligned by its "
            "painted edges across the whole canvas. Leave a clear gap below it."
        ),
        "heading": heading,
        "features": [b.model_dump() for b in draft.beats],
    }
    if not legacy:
        if not job.get("notes") and (
            reference := diagram_guidance(
                job["topic"],
                language=job.get("language", DEFAULT_LANGUAGE),
                prior=prior_prompts,
                phrases=job.get("phrases"),
            )
        ):
            board["physical_reference"] = reference
            if reference != diagram_guidance(
                job["topic"], language=job.get("language", DEFAULT_LANGUAGE), prior=prior_prompts
            ):
                # A scene-specific state supersedes incompatible suggestions from
                # the rough plan. Keep the label anchors and actual source image.
                board["layout"] = reference
                board.pop("physical_reference")
                board["features"] = [
                    {"position": b.position, "labels": [label.model_dump() for label in b.labels]}
                    for b in draft.beats
                ]
        board["spacing"] = (
            "Join physically connected parts. Leave distinct white gaps between independent "
            "features, arrow tips and contours. Leave white space on every side of each label."
        )
        board["lettering"] = (
            "Only allowed_text once each, spelled exactly, in bold black hand lettering. "
            "Reserve the full-width top fifth for the heading alone on one line. "
            "Align its actual letters across the canvas. Leave a blank strip below it "
            "before any art or labels. No extra annotations, captions or legends."
        )
        code = job.get("language", DEFAULT_LANGUAGE)
        if code != DEFAULT_LANGUAGE:
            language = LANGUAGES[code]
            board["spacing"] += (
                " Make ONE integrated diagram. Repeated references to the same object "
                "or path refer to the same ink. Draw it only once. No filmstrip, "
                "side-by-side snapshots, separate steps or repeated copies."
            )
            board["lettering"] += (
                f" Copy the {language.name} text in {language.script} script exactly. "
                "Use large legible textbook lettering. Preserve every vowel sign, dot "
                "and joined letter. No translation or extra symbols. "
                "Keep each black label on a single line in its own white space, ordered "
                "left to right as listed. No leader lines, borders or underlines."
            )
    if palette := _palette(job):
        board["palette_for_visible_features_only"] = palette
        board["membranes"] = (
            "Each green receptor must be embedded exactly on the outer boundary of the "
            "peach cell facing the gap. Keep the peach interior and all surrounding white "
            "space free of green. No isolated receptor symbols or legends."
        )
        if view := _receiving_view(job):
            board["layout"] = view
        if _mentions(job, "vesicle"):
            board["anatomy"] = (
                "Draw vesicles as clearly outlined circular sacs containing clusters of "
                "smaller teal dots. A fused sac is continuous with the terminal membrane. "
                "Show only small teal dots diffusing across the white gap. "
            )
            if legacy or "calcium ions" in palette:
                board["anatomy"] += (
                    "An inward path of tiny purple calcium ions crosses a pore in the upper "
                    "blue boundary, far from the fusion site. Leave the top margin empty. "
                )
            board["anatomy"] += "No arrow across the gap."
    teaching = job.get("quality_contract", {}).get("teaching") if not legacy else None
    if teaching is not None:
        director["reveal_version"] = 2
        board["task"] = (
            "ONE finished 16:9 textbook whiteboard drawing. The layout gives the object "
            "count. Each feature is a detail of that SAME picture, never a separate "
            "illustration. A repeated reference always means the existing object."
        )
        if geometry := _geometry(job, teaching):
            if _comparison(job) or (
                teaching.get("progression") and (job["is_opening"] or job["is_finale"])
            ):
                board["layout"] = geometry
            else:
                board["geometry"] = geometry
        view = _synapse_view(job, prior_prompts=prior_prompts)
        if view:
            board["layout"] = view
            if view == _receiving_view(job):
                board.pop("anatomy", None)
            elif not prior_prompts and _before_release(job):
                palette.pop("receptors", None)
                board.pop("membranes", None)
                board["anatomy"] = (
                    "Intact circular sacs with continuous outlines. Leave a thin blue space "
                    "between each closed sac and the smooth terminal membrane. Keep the "
                    "entire white gap free of dots and arrows."
                )
            elif job["is_opening"] and "axon" in view:
                board.pop("membranes", None)
                board.pop("anatomy", None)
                board["palette_for_visible_features_only"] = {
                    k: v
                    for k, v in palette.items()
                    if k in ("sending cell", "receiving cell", "electrical impulse", "calcium ions")
                }
        comparison = _comparison(job)
        guided_end = teaching.get("progression") and (job["is_opening"] or job["is_finale"])
        if view or comparison or guided_end:
            # These views have a complete physical layout already. Repeating
            # per-phrase actions produced extra pivots and calcium crossing
            # the synapse. Keep every reveal instruction in the director.
            board["features"] = [
                {"position": b.position, "labels": [label.model_dump() for label in b.labels]}
                for b in draft.beats
            ]
            if comparison:
                board["details"] = (
                    "Two short shallow dashed swing arcs below the bobs, each centered "
                    "on its own pivot. No arrows, no force vectors, no boxes or equations."
                )
        board["spacing"] += (
            " Fit the illustration inside generous blank outer margins. Clip nothing. "
            "Use the largest clear view of the mechanism below the heading."
        )
    return director, json.dumps(board, ensure_ascii=False, separators=(",", ":"))


def direct(*, client: httpx.Client, key: str, job: dict, directory: Path) -> tuple[dict, str]:
    """Review once locally. Only an unusable creative answer permits a correction."""
    initial = directory / "direction" / "request.json"
    legacy = initial.is_file() and initial.read_bytes() == _encode(_request(job, None, legacy=True))
    # Replay a previously paid layout only when the full original request agrees.
    prior_prompts = (
        not legacy
        and initial.is_file()
        and initial.read_bytes() == _encode(_request(job, None, prior_prompts=True))
    )
    revision = {"legacy": legacy, "prior_prompts": prior_prompts}
    correction = None
    for attempt in ("direction", "correction"):
        turn = directory / attempt
        # Keep old receipts replayable even when the correction prompt changes.
        if correction and "prior" in correction:
            saved = turn / "request.json"
            if not saved.is_file() or saved.read_bytes() != _encode(
                _request(job, correction, **revision)
            ):
                correction = {
                    "fix_fields": correction["fix_fields"],
                    "issue": (
                        "Start fresh from the supplied spoken phrases. Use one or two short "
                        "sentences for the entire layout. Each ink group adds one new feature. "
                        "Name each object once. Do not repeat any sentence or clause. "
                        "Check causal direction and use a single continuous drawing."
                    ),
                }
        raw = exchange(
            turn,
            client=client,
            key=key,
            url=ENDPOINT,
            body=_request(job, correction, **revision),
        )
        try:
            data, metadata = read_completion(raw, streaming=False)
        except ReplyError as exc:
            if str(exc) not in ("truncated", "invalid_answer"):
                raise RunError(f"Direction failed ({exc}). No additional request sent.") from None
            correction = {"issue": "Return a shorter, complete scene with all required fields."}
            continue
        freeze(turn / "usage.json", _encode(metadata))
        # An operator can review an exhausted draft without editing either paid response.
        review = directory / "reviewed-direction.json"
        if attempt == "correction" and review.is_file():
            try:
                reviewed = json.loads(review.read_bytes())
                if reviewed["response_sha256"] != digest(raw) or not isinstance(
                    reviewed["draft"], dict
                ):
                    raise ValueError
                data = reviewed["draft"]
            except (ValueError, TypeError, KeyError):
                raise RunError("Invalid direction review or mismatched response.") from None
        try:
            beats = data.get("beats")
            names = [f"ink_{i}" for i in range(1, len(job["phrases"]) + 1)]
            if not isinstance(beats, dict) or set(beats) != set(names):
                correction = {
                    "fix_fields": ["beats"],
                    "issue": "Supply one ink group per phrase in order.",
                }
                continue
            if not legacy:
                data.setdefault("teaching_point", _teaching_point(job))
            draft = Direction.model_validate({**data, "beats": [beats[name] for name in names]})
        except ValidationError as exc:
            correction = {
                "prior": data,
                "fix_fields": [list(e["loc"]) for e in exc.errors(include_input=False)],
            }
            continue
        drawings = [b.drawing.casefold() for b in draft.beats]
        if len(drawings) >= 3 and len(set(drawings)) <= len(drawings) // 2:
            correction = {"issue": "Draw a different concrete feature for each spoken phrase."}
            continue
        if "JSON_PLACE" in draft.model_dump_json().upper():
            correction = {"issue": "Specify every actual drawing in full without template fields."}
            continue
        # A label belongs to its first appearance. Never paint an entire spoken sentence.
        seen = {_heading(job, legacy).casefold()}
        label_groups = [beat.labels for beat in draft.beats]
        for beat in draft.beats:
            beat.labels = []
        native = job.get("language", DEFAULT_LANGUAGE) != DEFAULT_LANGUAGE
        enforce_spoken_names = native or bool(_palette(job)) or bool(_comparison(job))
        prefer_spoken_names = not legacy and "teaching" in job.get("quality_contract", {})
        for index, group in enumerate(label_groups):
            for label in group:
                key_text = label.text.casefold()
                if len(key_text.split()) > 4 or key_text in seen:
                    continue
                # A force diagram would falsely suggest gravity is balanced by inertia.
                if _comparison(job) and key_text in {
                    "force",
                    "restoring force",
                    "gravity",
                    "inertia",
                    "period",
                    "cancel",
                    "time",
                }:
                    continue
                target = index
                if enforce_spoken_names or prefer_spoken_names:
                    target = next(
                        (i for i, p in enumerate(job["phrases"]) if contains_name(p, key_text)),
                        None if enforce_spoken_names else index,
                    )
                    if target is None:
                        continue
                if len(draft.beats[target].labels) < 3:
                    draft.beats[target].labels.append(label)
                    seen.add(key_text)
        director, prompt = _compile(job, draft, **revision)
        freeze(directory / "director.json", _encode(director))
        freeze(directory / "prompt.json", prompt.encode("utf-8"))
        return director, prompt
    raise RunError("Direction still unusable after one correction. No media submitted.")
