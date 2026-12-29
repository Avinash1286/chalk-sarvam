"""Construct immutable, single-turn model inputs before the host records intent."""

import base64
import json
from copy import deepcopy
from functools import cache
from importlib.resources import files

from ..brief import neuron_pair, notes_guidance, spoken_words
from ..languages import DEFAULT_LANGUAGE, LANGUAGES
from . import compact, synapse
from .core import CuedAnnotation
from .direction_turn import ConnectorRoute, OpeningCue, scene_preflight, teaching_move
from .illustration import view_instruction
from .lessons import quality_contract
from .planning import MAX_PAINTED_WORDS, LessonPlan, SceneDirection, V15SceneDesign
from .projection import _strict_schema, compact_board, prompt_bytes
from .script_review import FastScriptReview, RevisedV15Scenes

__all__ = ["sarvam_body", "plan_brief", "copied_example", "compact_board", "prompt_bytes"]
VISION_MODEL = "gemma4"

_SYSTEMS = json.loads(files(__package__).joinpath("systems.json").read_bytes())
_EXAMPLE = json.loads(files(__package__).joinpath("example.json").read_bytes())
_MODELS = {
    "LessonPlan": LessonPlan,
    "SceneDirection": SceneDirection,
    "SceneDesign": V15SceneDesign,
    "FastScriptReview": FastScriptReview,
    "RevisedCuedScenes": RevisedV15Scenes,
    "Annotation": CuedAnnotation,
    "ConnectorRoute": ConnectorRoute,
    "OpeningCue": OpeningCue,
}
_PATCHES = {"ConnectorRoute", "OpeningCue"}
_MAX_BODY = 10 * 1024 * 1024
SELECTOR_FIELDS = ("boxes", "polygons", "pixel_mode")


def _reasoning_effort(stage: str, task: dict, correction: bool) -> str:
    """A fresh operation can still be reviewing a corrected board or script."""
    if stage == "SelectorPatch":
        return "low"
    if correction:
        return "high"
    if stage == "LessonPlan":
        return "low"
    if stage == "Annotation":
        return "high" if task.get("restored_ids") or task.get("previous_annotation") else "low"
    if stage in {"SceneDirection", "SceneDesign"}:
        return "high" if task.get("validation_feedback") else "medium"
    # Factual review, script fixes and narrow fixes are separate operations.
    return "high"


# Compact scene profile. The full model and worked example
# remain canonical for validation, SceneDesign and the image compiler.
_SCENE_CONTRACT = """
Scene contract: keep the full teaching, accuracy and design requirements above.
Use exactly the planned title for the single title text with beat_id "title". The app
copies the plan ID, title, learning goal, handoff and black outlines automatically.
Use b1, b2, ... in order. Each graphic and every non-title text must name its beat_id.
The app derives beat inventories from these links. Every beat adds a visible item.
Use short unique phrases copied exactly from narration, the first at the opening words.
Keep labels short and separated. Describe each object's appearance in its own description.
Use one continuous example, avoid recapping the last scene, and keep each takeaway distinct.
Always supply at least one scene.accuracy_constraints entry. State a specific fact this
drawing must prove. Recompute it from visible evidence before returning the scene.
Do not repeat long lists in prose. Keep all exact connectors, colors, placements and checks."""
# Retain the worked spatial and cue relationships without seeding an unrelated
# subject, vocabulary, palette or artwork into the lesson.
_SCENE_EXAMPLE = {
    "graphics": [
        {k: item[k] for k in ("beat_id", "kind", "bounds", "stroke_width_px")}
        for item in _EXAMPLE["graphics"][:3]
    ],
    "texts": [
        {k: item[k] for k in ("beat_id", "bounds", "alignment", "relative_size")}
        for item in _EXAMPLE["texts"][:3]
    ],
}
_EVIDENCE = """
Teach what makes the answer true. Choose the simplest concrete case that actually proves
it. Separate what stays fixed from what changes. Check the drawing without its labels.
For a quantity, count the whole and selected units, compute the result and cross-check
every label. Compare amounts on identical wholes at the same scale. Do not take away
units or switch examples unless that operation is the lesson. For equivalent partitions,
keep the same colored region in the same position on both copies. Change only the
subdivision lines. Prefer parallel full-height or full-width cuts. In graphic details
identify the occupied side, exact percentage of the whole and which sections stay white.
Give the whole a plain unfilled outline. Specify a single fill touching the exact
boundaries of each selected region. Do not name conflicting base colors and fills
for the same surface. Keep all unselected regions white. Use a plain name for the
selected set in speech. Never change shape and partitioning at the same time. For a procedure, trace
one small input by hand through each decision until it reaches the actual output.
Show the remaining values after each step. Pick a case simple enough to finish without
skipping steps. Never claim something is the only option until the alternatives are gone.
For events and human systems, anchor the story in real places, time and evidence.
Never invent a previous state, single cause or solved problem just to stage a reveal.
Say when a case is imagined. A map may show simultaneous alternatives. Avoid turning
them into a before/after sequence. For a model, specify the chosen rule or threshold,
demonstrate what it changes and distinguish this example from general behavior.
For a physical mechanism trace the contact, path and effect. Keep different physical
quantities distinct. Explain a change with its cause. Apply only what fits.
The opening puzzle can be the viewer's question. The payoff can be a better understanding
of the original picture. Neither requires inventing an event or changing the subject.
Use adjacent fixed views for changes. Never rely on repainting, erasing, sliding,
shrinking or recoloring existing ink. Preserve case in notation, units, code and names."""
_BOARD_CONVENTIONS = (
    "Start opens_on with a familiar object doing something observable or with the subject's "
    "own surprising behavior. For a question about a mechanism, the mechanism itself can be "
    "the hook. Stay with it across changes of scale. Use the first board "
    "to name the subject and show its simplest mechanism. Avoid opening with a definition, an abstract "
    "diagram or a tour of terms. Use everyday names in full, without abbreviations or question "
    "marks on objects. When comparing states, draw each separately. Prefer clearly ordered "
    "drawings over unnecessary arrows. Let a small number of "
    "distinct pictures do real explanatory work. Put each separately timed object and its "
    "short caption on clear paper. Never attach a later verdict or clue to earlier artwork. "
    "Use separate labeled outcomes for a choice. Reserve scaled charts for lessons that teach "
    "quantity. Show what changes the result and why before introducing technical names. "
    "Plan one unfolding example at the learner's level. Start with something they can see, "
    "let them predict what happens, then explain the cause and give it a name. Each micro_idea "
    "adds one inference the previous board made possible. Identify what changes, why it changes "
    "and how the learner can tell. Use an analogy only if its parts map "
    "to the mechanism. Return to those same parts to show where the analogy breaks down. "
    "Choose the view a teacher would draw to answer this question. In visual_conventions give each "
    "recurring subject its literal name, silhouette, fill, proportions and two or three identifying "
    "features with their physical connections. For anatomy trace the real pathway, for a machine "
    "show how its parts engage, for geography use the relevant landforms or map, and for abstract "
    "topics use the appropriate model, worked example, plot or notation. Apply only the relevant "
    "convention. A symbol may explain an abstraction or contrast. Show the thing itself when its "
    "shape or structure matters. "
    "Identify hook_object by a distinctive visible feature it naturally has. Keep artist-only "
    "details such as color names and identifying marks in visual_conventions. In micro_idea and "
    "opens_on use plain spoken names. Repeat this exact identity in every relevant visual_topology, "
    "even when the object's state changes. "
    "Let contour and fill identify it. Omit decorative dots, stripes, empty tiles, badges and spare "
    "answer cards. Specify quantities only when needed to understand the concept. For a mechanism, "
    "establish the whole, follow one landmark into a close-up or cutaway, show what changes, and "
    "return to the observable effect. Keep its orientation and identifying colors across views. "
    "In each visual_topology name what the viewer sees first, what the next spoken action adds, "
    "and what the last reveal proves. Leave the outcome for its spoken moment. Use a sequence of "
    "matched views only when comparing stages. Keep captions on white beside or below their subjects. "
    "Keep comparison sides and color roles consistent. In visual_topology name "
    "the layout and the visible result. In the next opens_on pick up that exact object and state "
    "and describe the new action that answers the handoff. Vary the transitions. Prefer an empty "
    "handoff_question for a continuous demonstration. Carry the next action forward visually. "
    "Use a question only when the next drawing answers it immediately. Never use punctuation "
    "as the final reveal. An input combining "
    "with another needs a visible combination, a threshold needs a visible crossing. Avoid empty "
    "verdict badges. Read adjacent scenes together before returning. "
    "Keep the same input, answer and outcome across each cut. A different outcome requires a "
    "visible cause first. Never show a success and then say the very same attempt failed. "
    "Resolve the opening puzzle visually. Take the perspective of a first-time learner. "
    "Begin with a puzzle they can point to. Before naming an unfamiliar part show the job it "
    "does. Let one specific case run from question to evidence to answer. Use the previous "
    "result as the next input. On a zoom, identify a visible landmark in the wide view and "
    "enlarge it with the same neighbors and orientation. Reserve a final look at the original "
    "case so the learner can explain it now. Use a second example only to test a boundary. "
    "No parade of icons. For a real subject, specify the correct specimen, view and anatomy "
    "that distinguish it from an icon. For abstract processes choose an input the learner can "
    "recognize again in the output and show how it changes. "
    "Choose layout by meaning. Use a horizontal sequence for steps, parallel views for change, "
    "a stack for levels, branches for alternatives, convergence for combined causes and a return "
    "path for feedback. Count visible examples before revealing a ratio. Give complex comparisons "
    "room to land within the spoken budget. A roughly 19-second board is a pacing guide. "
    "Plan each scene as one finished whiteboard. Each mark appears once on its spoken cue and "
    "keeps its color and position. Future items start as blank white space. Reserve muted gray "
    "for items that stay inactive. Show a change with separate before and after views side by side "
    "when the comparison teaches the idea. Apply this to visual_conventions, opens_on and visual_topology."
)
_TEACHING_CHECKS = (
    "\nDuring the same measurement verify the teaching checks and connector directions. "
    "Use artwork_ok false for confirmed mistakes. For absent items write ARTWORK: missing "
    "then the exact ID, leave boxes and polygons empty. For incorrect words report ARTWORK: "
    "then the exact ID, actual words and intended words. Transcribe literally. "
    "For an unmistakably reversed connection or factual drawing error write ARTWORK: "
    "wrong relationship followed by the graphic ID and the specific required correction. "
    "Inspect the teaching action itself. Check the depicted attachment, open path, "
    "contact or separation against the requested anatomy or mechanism. A caption is not "
    "evidence that the action is drawn. Report only a clear visible contradiction. "
    "Where numerical values carry the answer, check actual partitions, relative lengths "
    "and marked units against those values. For a worked example check the visible input "
    "and result. Report only contradictions you can identify in the supplied image. "
    "Cosmetic differences are fine. Do not flag palette or relative placement alone."
)
_RESTORED_CHECKS = (
    "\nThis is the final edited PNG. Measure all regions, including restored_ids. "
    "If any required item is absent, leave its boxes, polygons and observed_text empty, set "
    "artwork_ok false and write ARTWORK: missing followed by its ID. "
    "Report every extra mark. Only if a redundant direction word or arrow clearly repeats "
    "the same meaning on the same cue, include its separate box with that cue's corresponding "
    "text or arrow. Record the extra words verbatim in artwork_issues. Never assign words to "
    "a graphic, change the inventory, or guess at ownership."
)


def plan_brief(request: dict, policy: dict) -> dict:
    """Use the frozen calibration even on a resumed lesson."""
    subject = quality_contract(request["topic"])
    subject["relevant_subject_rules"] = subject["relevant_subject_rules"][:3]
    return {
        "topic": request["topic"],
        "target_seconds": request["duration_seconds"],
        "scene_count": policy["scene_count"],
        "target_word_count": policy["target_word_count"],
        "quality_contract": subject,
        "duration_direction": (
            "The target word count reflects this voice and speed. Aim within ~5-8% of it "
            "across all scenes. Distribute the remaining words across the teaching points, "
            "using concrete explanation throughout."
        ),
    }


def _project_schema(schema: dict) -> dict:
    from ..sarvam import _inline

    projected = _strict_schema(schema)
    definitions = projected.pop("$defs", {})
    return _inline(projected, definitions)


def _legacy_content_hints(schema: dict) -> None:
    """Reproduce prior model instructions solely for byte-checked paid requests."""
    for node in (schema, *schema.get("$defs", {}).values()):
        fields = node["properties"]
        match node["title"]:
            case "CuedBeat":
                fields["phrase"]["maxLength"] = 160
                fields["illustration"]["maxLength"] = 1000
                fields["painted_text"]["items"]["maxLength"] = 100
            case "PaintedText":
                fields["text"]["maxLength"] = 100
            case "Graphic" | "ConnectorRoute":
                fields["description"]["maxLength"] = 2000
                fields["arrow_route"]["maxLength"] = 800
                if node["title"] == "Graphic":
                    fields["internal_details"]["maxItems"] = 10
                    fields["internal_details"]["items"]["maxLength"] = 500
                else:
                    fields["master_prompt"].update(minLength=40, maxLength=4500)
            case "V15Scene":
                fields["learning_goal"]["maxLength"] = 800
                fields["handoff_question"]["maxLength"] = 160
                fields["narration"].update(minLength=30, maxLength=1800)
                fields["visual_explanation"].update(minLength=5, maxLength=2000)
                fields["accuracy_constraints"]["maxItems"] = 8
            case "SceneDesign":
                fields["master_prompt"].update(minLength=40, maxLength=4500)
                fields["composition"]["maxLength"] = 1500
                fields["layout_constraints"]["maxItems"] = 12
                fields["visual_hierarchy"]["maxLength"] = 800
                fields["reading_path"]["maxLength"] = 800
                fields["acceptance_checks"]["maxItems"] = 8
                fields["acceptance_checks"]["items"]["maxLength"] = 400
                fields["scene_exclusions"]["maxItems"] = 10
                fields["scene_exclusions"]["items"]["maxLength"] = 300
            case "FastScriptReview":
                fields["issues"]["maxItems"] = 16
            case "FlaggedScriptIssue":
                fields["quote"]["maxLength"] = 1200
                fields["reasoning"].update(minLength=15, maxLength=700)
                fields["suggested_correction"]["maxLength"] = 1000


@cache
def _project(stage: str, *, legacy_limits: bool = False) -> dict:
    schema = _MODELS[stage].model_json_schema()
    if legacy_limits:
        _legacy_content_hints(schema)
    if stage == "SceneDirection":
        # Only omit deterministic fields reconstructed before local validation.
        for model, fields in (
            ("V15Scene", ("id", "title", "learning_goal", "handoff_question", "heading_beat_id")),
            ("CuedBeat", ("graphic_ids", "painted_text")),
            ("Graphic", ("stroke_width_px", "outline_color")),
        ):
            node = schema["$defs"][model]
            for field in fields:
                del node["properties"][field]
            node["required"] = [name for name in node["required"] if name not in fields]
        schema["$defs"]["V15Scene"]["properties"]["accuracy_constraints"]["description"] = (
            "Required nonempty list. State one or more specific true relationships the "
            "illustrations and speech must preserve, including computed values where relevant."
        )
        schema["$defs"]["V15SceneDesign"]["properties"]["visual_hierarchy"]["description"] = (
            "Name the explanatory relationship before |. Choose by what the learner needs "
            "to see, such as quantity for equal parts, decision for branches, map for routes. "
            "After | say what visible evidence proves it."
        )
    return _project_schema(schema)


def _compact(value: dict) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _keyed_schema(design: dict) -> dict:
    """Bind each measurement to a known item and transmit only new observations."""
    schema = CuedAnnotation.model_json_schema()
    fields = schema["$defs"]["Region"]["properties"]
    coordinate = schema["$defs"]["Box"]["properties"]["x"]
    geometry = {
        "boxes": {
            **fields["boxes"],
            "items": {"type": "array", "items": coordinate, "minItems": 4, "maxItems": 4},
        },
        "polygons": fields["polygons"],
    }
    labels = {
        **geometry,
        "pixel_mode": fields["pixel_mode"],
        "observed_text": fields["observed_text"],
    }
    items = {}
    for group, props in (("graphics", geometry), ("texts", labels)):
        for item in design[group]:
            items[item["id"]] = {"type": "object", "properties": props, "required": list(props)}
    schema["properties"]["regions"] = {
        "type": "object",
        "properties": items,
        "required": list(items),
    }
    return _project_schema(schema)


def _keyed_system() -> str:
    # Reuse every inspection rule and the same worked measurements. Show only
    # one output format so that the model never has to translate the example.
    rules, _ = _SYSTEMS["Annotation"].split('{"artwork_ok":', 1)
    return rules.replace(
        "Graphics have empty observed_text.",
        "Graphics implicitly own all colors. Only text entries have pixel_mode and observed_text.",
    ) + (
        "Return one line of minified JSON. Key regions by the exact supplied IDs. "
        "Each box is [x,y,width,height], not opposite corners. Use [] for unused geometry. "
        "Keep polygon coordinate pairs flat. Never guess an unreadable inscription.\n"
        '{"artwork_ok":true,"artwork_issues":[],"regions":{'
        '"tile":{"boxes":[[190,240,220,270]],"polygons":[]},'
        '"direction":{"boxes":[[450,300,260,150]],"polygons":[]},'
        '"letter":{"boxes":[[260,290,80,160]],"polygons":[],"pixel_mode":"dark","observed_text":"T"}}}'
    )


def _selector_patch_schema(ids: list[str]) -> dict:
    # Derive geometry and review fields from the same contract as the final
    # annotation. Fixed property names make omissions and extra IDs invalid.
    schema = CuedAnnotation.model_json_schema()
    schema["title"] = "SelectorPatch"
    geometry = schema["$defs"]["Region"]
    geometry["title"] = "SelectorGeometry"
    geometry["properties"] = {key: geometry["properties"][key] for key in SELECTOR_FIELDS}
    geometry["required"] = list(SELECTOR_FIELDS)
    schema["properties"]["regions"] = {
        "type": "object",
        "properties": {key: {"$ref": "#/$defs/Region"} for key in ids},
        "required": list(ids),
    }
    return _project_schema(schema)


def _selector_patch_system() -> str:
    # Retain the full measurement rules and worked example. The correction
    # projects only the affected selectors onto a keyed geometry object.
    original = _SYSTEMS["Annotation"].replace(
        "Return one region for each inventory ID and kind.",
        "Inspect every inventory item. Remeasure only the correction_ids.",
    )
    return (
        original
        + _SYSTEMS["selector_correction_suffix"]
        + (
            "\nThe full annotation above illustrates the measurements. For this correction return "
            "artwork_ok, artwork_issues and a regions OBJECT keyed by exactly the correction_ids. "
            "For each key return the complete boxes, polygons and pixel_mode. All other selectors, "
            "IDs, kinds and literal transcriptions stay fixed. Check your cuts against those neighbors. "
            "Use ownership_diagnostics bounds as left,top,right,bottom on the 0..1000 scale. "
            "Return boxes as x,y,width,height. Include the complete ink of each target once. "
            "At a shared contour cut both sides on the same seam. Use all for graphics and standalone "
            "words, dark only for embedded lettering. If a cut is ambiguous or would require changing "
            "a fixed neighbor, set artwork_ok false and report OWNERSHIP: with the location. "
            "Report any actual artwork defect as ARTWORK: with its ID and evidence."
        )
    )


def _measurement_guidance(task: dict) -> str:
    design = task["design"]
    count = len(design["graphics"]) + len(design["texts"])
    landmarks = ""
    if task.get("interior_landmarks") and not task.get("previous_annotation"):
        landmarks = (
            "Where one contour spans several cues, compare cue_groups with interior_landmarks. "
            "Use normalized x,y,width,height of fills (with RGB) and strokes to locate each "
            "interior mark and assign it to its own cue, never to the underlying object. "
        )
        if task.get("caption_landmarks", {}).get("unmatched_lines"):
            landmarks += (
                "Inspect unmatched_lines on the actual PNG letter by letter and transcribe any "
                "misspelling literally, even when OCR suggests the intended words. "
            )
    lettering = (
        "Check caption_landmarks first. Measured lines give possible matches in x,y,width,height "
        "on the 0..1000 scale. Leave a small white margin around whole glyphs. For verify_visually "
        "search the entire PNG, including wrapped words. OCR can miss real text. If absent, set "
        "artwork_ok false, report ARTWORK: missing with the exact ID, use empty boxes, polygons "
        "and observed_text. Do not borrow text from another label or invent placeholder coordinates. "
        if task.get("caption_landmarks")
        else ""
    )
    correction = (
        "Start with prior regions. Repair every reported pair and uncovered area together. "
        "Use ownership_diagnostics if present. Overlaps, unowned islands and empty selectors use "
        "normalized [left,top,right,bottom] bounds. Remeasure both sides. Check nested graphics "
        "and words inside illustrations against actual painted ink even if the text is correct. "
        if task.get("previous_annotation", {}).get("regions")
        else ""
    )
    extras = (
        "For a confirmed extra drawing or repeated inscription leave the additional ink "
        "unassigned. Set artwork_ok false and locate it precisely in artwork_issues, e.g. "
        "ARTWORK: extra visible text 'CAT' below the green card has no inventory ID, left unassigned. "
        "Or ARTWORK: extra black arrows between the cards have no inventory ID, left unmapped. "
        "Describe only observed extras. Use OWNERSHIP: for uncertain boundaries. "
        if not task.get("restored_ids")
        else ""
    )
    keyed = task.get("geometry_format") == "keyed-v1"
    if task.get("check_placement"):
        lines = task.get("caption_landmarks", {}).get("measured_lines", [])
        candidates = [line.get("candidate") for line in lines]
        duplicate_ids = [t["id"] for t in design["texts"] if candidates.count(t["id"]) > 1]
        if duplicate_ids:
            lettering += (
                f"Several line locations match {', '.join(duplicate_ids)}. Inspect each location. "
                "Distinguish wrapped text from a complete repeated phrase. If a duplicate is real, "
                "keep the intended instance and report the extra inscription as described below. "
            )
        if any(g.get("arrow_route") for g in design["graphics"]):
            lettering += (
                "Trace each arrow from tail to the visible tip. Check where the tip actually ends "
                "against the named destination. Include the full shaft using separate boxes for bends. "
            )
        if task.get("previous_annotation"):
            correction += (
                "Recheck disputed edges on the PNG. Do not copy a box that clipped ink. "
                "Use a separate box per visible group when a single box crosses other labels. "
            )
    graphics = (
        "Graphic IDs require boxes and polygons only. "
        if keyed
        else "Each graphic owns its ink once, pixel_mode=all with empty observed_text. "
    )
    ending = "Return one compact JSON line." if keyed else "Keep descriptions to identifying words."
    return (
        f"{correction}Return exactly {count} regions in inventory order. Match the PNG by shape, "
        "color and literal text to normalized component landmarks. Both axes run from 0 to 1000. "
        f"{lettering}Use the actual ink extent, never raw pixel coordinates or placeholder boxes. "
        "For a required count mismatch write ARTWORK: wrong relationship followed by the graphic ID, "
        "observed count and required count. Copy measured edges where possible. "
        "Use one box per outer object in white space. At a shared contour cut both objects on the "
        "same seam. Select visible contents separately from the rim. Locate each actual stroke. "
        "Read each painted word letter by letter before comparing with the inventory. "
        "Transcribe a misspelling exactly, without silently correcting it. "
        f"{graphics}Separate each "
        "caption from its drawing, including when both share a cue. Never absorb a neighboring "
        "symbol or duplicated word into its box. "
        f"{extras}Use dark for "
        "embedded lettering only. Report missing or incorrect artwork, teaching errors or ambiguous "
        f"ownership. {ending} No layout redesign." + (" " + landmarks.rstrip() if landmarks else "")
    )


_TITLE_OWNER = (
    "\nThe separate heading is already typeset by the board compiler. Its title, even in "
    "lowercase, is never a label or a reveal. Use the first cue for the actual subject."
)

_ROUTE_OWNER = (
    "\nGive strokes tracing the same route on one cue ONE graphic owner. A bundle of "
    "rays or paths must never wrap around objects from earlier cues. Leave separate clear "
    "lanes between their silhouettes, or draw a separate close-up. Reveal a later change "
    "with its own view or short label, never overlapping fans of lines. Describe the "
    "actual evidence in composition. The compiler already supplies the marker style."
)

_STROKE_OWNER = (
    "\nFor a line diagram, give the strokes one distinct saturated ink color. Leave the "
    "space between strokes white. Keep a clear gap around other marks except at an "
    "intended point of contact. An embedded label and its parent MUST have the same "
    "beat_id. For a later caption reserve separate white space outside the drawing."
)

_CAPTION_GUIDE = (
    "\nUse 1–4 words per label. A takeaway may use up to "
    f"{MAX_PAINTED_WORDS} words. Speak the explanation instead of lettering a sentence. "
    "Keep the example distinct from the general rule. For each path state its origin, "
    "the single endpoint it reaches and what stops it. Opposite transfers need separate "
    "lanes with each arrowhead pointing at its receiver."
)

_BOARD_PASS = (
    "Direct one finished 16:9 whiteboard image. The approved scene_plan.spoken_steps "
    "already fix the script and timing. Pair b1 with line 1, b2 with line 2, etc. "
    "Use neighboring boards for continuity only. Keep the same example, orientation, "
    "scale, parts, quantities and identifying colors. Do not draw adjacent scenes.\n"
    "Choose one arrangement that proves the point. Work in reading order. For two "
    "independent views try x=60..440 and 560..940, with room for captions below. "
    "Adapt to the subject. Keep each view's outline and touching details together. "
    "Put later internal changes in a separate detail view. Route paths through open "
    "lanes between endpoints, never across another cue. Check cause, geometry and "
    "cue coverage, then return the first complete valid solution.\n"
    "State each detail once in its proper field. Composition gives the spatial "
    "relationship. Each description gives silhouette, identifying color, proportions "
    "and current state. Internal details give the additional structures and contacts. "
    "Write concise factual checks a viewer can verify. Omit restatements and drafts.\n\n"
)


def _board_task(task: dict) -> dict:
    """Reference matching outline facts once. Never trim a distinct fact or source."""
    lesson = task["lesson_plan"]
    boards = {
        row["id"]: row
        for key in ("callback_board", "previous_scene", "next_scene", "scene_plan")
        if (row := task.get(key)) and "id" in row
    }
    outline = []
    for item in lesson.get("outline", []):
        local = boards.get(item["id"], {})
        outline.append(
            {k: v for k, v in item.items() if k == "id" or k not in local or v != local[k]}
        )
    return {**task, "lesson_plan": {**lesson, "outline": outline}}


def _board_schema(schema: dict) -> None:
    """A locked script already defines holds. Reuse identical geometry and cue schemas."""
    scene = schema["properties"]["scene"]
    del scene["properties"]["hold_beat_id"]
    moments = scene["properties"]["moments"]["properties"]
    fields = schema["properties"]["design"]["properties"]
    definitions = schema.setdefault("$defs", {})
    definitions["Moment"] = moments["b1"]
    for key in moments:
        moments[key] = {"$ref": "#/$defs/Moment"}
    definitions["Bounds"] = fields["graphics"]["items"]["properties"]["bounds"]
    for key in ("graphics", "labels", "connectors"):
        fields[key]["items"]["properties"]["bounds"] = {"$ref": "#/$defs/Bounds"}


def sarvam_body(
    stage: str,
    task: dict,
    *,
    correction: bool = False,
    language: str = DEFAULT_LANGUAGE,
    plan_schema: dict | None = None,
    png: bytes | None = None,
    plan_instructions: str | None = None,
    classic: bool = False,
    prior_compact: bool = False,
    legacy_limits: bool = False,
    inventory_model: str | None = None,
    prior_inventory: bool = False,
    stroke_layout: bool = False,
    caption_guide: bool = False,
) -> dict:
    """Construct a strict text or inline PNG turn after the caller verifies source media."""
    from ..sarvam import MODEL

    if plan_schema is not None and stage != "LessonPlan":
        raise ValueError("Only LessonPlan can take the source-aware plan schema")
    targeted = stage == "SelectorPatch"
    if stage not in _MODELS and not targeted:
        raise ValueError("Unknown model stage")
    if (stage in {"Annotation", "SelectorPatch"}) != (png is not None):
        raise ValueError("Annotation and SelectorPatch alone require source images")
    if targeted:
        if not correction or not task.get("correction_ids"):
            raise ValueError("Missing selector correction scope")
        system = _selector_patch_system()
        schema = _selector_patch_schema(task["correction_ids"])
    else:
        system = _SYSTEMS["direction_patch" if stage in _PATCHES else stage]
        schema = deepcopy(
            plan_schema if plan_schema is not None else _project(stage, legacy_limits=legacy_limits)
        )
    envelope = {"stage": stage}
    board_pass = False
    if stage == "LessonPlan":
        system += "\n" + _BOARD_CONVENTIONS
        if not task.get("notes") and neuron_pair(task.get("topic", "")):
            system += synapse.PLAN
    elif stage == "SceneDirection":
        if classic:
            system += _SCENE_CONTRACT + _EXAMPLE_BOUNDARY
        else:
            system = compact.SYSTEM + _EXAMPLE_BOUNDARY
            spoken = compact.score(task)
            if spoken:
                system = (
                    "Direct ONE complete 16:9 hand-drawn whiteboard image. The teacher has "
                    "already written the words in scene_plan.spoken_steps. Treat that script "
                    "as the timeline, with b1 on item 1, b2 on item 2 and so on. Give each "
                    "its own visible addition. Fill in hold_beat_id as an empty string. "
                    "Never illustrate a previous or later board.\n\n"
                    + compact.SYSTEM[compact.SYSTEM.index("TEXTBOOK STRUCTURE.") :]
                    + _EXAMPLE_BOUNDARY
                )
            compact.project(schema, task["scene_plan"], spoken_count=len(spoken))
            if inventory_model == "inkling-2-small" and spoken:
                board_pass = True
                task = _board_task(task)
                _board_schema(schema)
                system = (
                    _BOARD_PASS
                    + compact.SYSTEM[compact.SYSTEM.index("TEXTBOOK STRUCTURE.") :]
                    + _EXAMPLE_BOUNDARY
                )
            if inventory_model:
                system += _TITLE_OWNER
                if not prior_inventory:
                    system += _ROUTE_OWNER
                    if stroke_layout:
                        system += _STROKE_OWNER
                        if caption_guide:
                            system += _CAPTION_GUIDE
        if not task.get("notes") and neuron_pair(task.get("topic", "")):
            system += synapse.HANDOFF
        envelope["static_worked_example"] = _SCENE_EXAMPLE
    elif stage == "SceneDesign":
        system += _EXAMPLE_BOUNDARY
        envelope["static_worked_example"] = _SCENE_EXAMPLE
    elif stage == "Annotation":
        if task.get("geometry_format") == "keyed-v1":
            system = _keyed_system()
            schema = _keyed_schema(task["design"])
        if correction:
            system += _SYSTEMS["selector_correction_suffix"]
        elif task.get("restored_ids"):
            system += _RESTORED_CHECKS
        elif "teaching_checks" in task:
            system += _TEACHING_CHECKS
        if "source_ink_geometry" in task:
            task = dict(task, measurement_guidance=_measurement_guidance(task))
    if stage in {"LessonPlan", "SceneDirection", "SceneDesign"}:
        system += _EVIDENCE
    if stage in {"SceneDirection", "SceneDesign"}:
        system += "\n" + view_instruction()
    if stage == "SceneDirection" and task.get("chapter_objective"):
        system += (
            "\nTeach the part of chapter_objective assigned to this board. Keep the "
            "subject rules for accuracy. Skip unrelated examples or later skills. "
            "As each key term is spoken, show the matching part or step and put its "
            "short label beside it on the same beat."
        )
        if not task["scene_plan"].get("spoken_steps"):
            system += (
                " Say the term in the lesson language and explain what it does in the "
                "example. A visible label alone cannot teach its meaning."
            )
    if "validation_feedback" in task:
        limit = 1800 if stage in {"Annotation", "SelectorPatch"} else 2000
        task = {**task, "validation_feedback": task["validation_feedback"][:limit]}
    envelope["task"] = task
    if stage == "SceneDirection":
        plan = task["scene_plan"]
        if classic:
            preflight = scene_preflight({**plan, "language": language})
        elif prior_compact:
            preflight = compact.guide(plan, LANGUAGES[language].name)
        else:
            preflight = compact.teaching_guide(task, LANGUAGES[language].name)
        if board_pass:
            # The system already gives the geometry rules and speech is immutable.
            preflight["this_step"] = teaching_move(plan)
            preflight["timing"] = (
                "At b1 draw the subject. Center each short caption beneath its subject on "
                "white when first named. Leave lettering out of drawing descriptions. "
                "Preserve case, units and mathematical notation. A new label can be a cue. "
                "Save a visible consequence for the last new idea."
            )
            preflight.pop("spoken_cues")
            preflight.pop("first_drawing")
            preflight.pop("sole_title")
        if not task.get("notes") and neuron_pair(task.get("topic", "")):
            preflight.update(synapse.preflight(task))
        envelope["scene_preflight"] = preflight
        if classic and plan.get("target_words"):
            envelope["narration_goal"] = {
                "language": LANGUAGES[language].name,
                "words_including_handoff": plan["target_words"],
                "explain": plan.get("micro_idea", ""),
                "close_with": plan.get("handoff_question", ""),
                "instruction": (
                    "Write this spoken answer first. Use plain names, actions and reasons. "
                    "Supply at least one accuracy_constraints entry stating what must be true "
                    "on this board. Resolve any mismatch between the planned drawing and the "
                    "facts in favor of the lesson's correct explanation. "
                    "If pacing_revision is present, revise its spoken draft. Treat opens_on "
                    "and visual_topology as silent art direction. A zoom changes the view, "
                    "never the physical size of the subject. Only then supply artwork for those words. The teacher cannot read "
                    "design notes aloud. Check cue phrases against that final spoken answer."
                ),
            }
        if task.get("validation_feedback"):
            envelope["fix_before_returning"] = task["validation_feedback"]
    if png is None:
        if stage != "LessonPlan" and (notes := task.get("notes")):
            system += notes_guidance(notes["mode"])
        system = _localize(system, stage, language)
    elif language != DEFAULT_LANGUAGE:
        profile = LANGUAGES[language]
        system += (
            f"\nThe board uses {profile.name} ({profile.script} script). Keep all vowel marks, "
            "conjuncts, headline strokes and detached dots with the letter they belong to. "
            "Never translate or transliterate painted words. Follow the requested schema exactly."
        )
    if stage == "SceneDirection" and not classic and language != DEFAULT_LANGUAGE:
        system += (
            "\nAllow ample width for the entire word and every diacritic. Use only a few "
            "essential large native words. Avoid strings of names and long explanations in ink. "
            "Identify the real subjects, never the chosen palette, in speech."
        )
    if plan_instructions is not None:
        if stage != "LessonPlan" or not plan_instructions.strip():
            raise ValueError("Only LessonPlan accepts custom planning instructions")
        system = plan_instructions
    # Studio verifies the frozen user brief directly against the planner receipt.
    content = _compact(task if stage == "LessonPlan" else envelope)
    if png is not None:
        if len(png) > _MAX_BODY * 3 // 4 or not png.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Invalid selector PNG")
        uri = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
        content = [
            {"type": "text", "text": content},
            {"type": "image_url", "image_url": {"url": uri}},
        ]
    payload = {
        "model": VISION_MODEL if png is not None else MODEL,
        "stream": stage == "LessonPlan",
        "reasoning_effort": _reasoning_effort(stage, task, correction),
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": content},
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "lesson_plan" if stage == "LessonPlan" else stage,
                "strict": True,
                "schema": schema,
            },
        },
    }
    if stage == "LessonPlan":
        payload["stream_options"] = {"include_usage": True}
    if len(_compact(payload).encode("utf-8")) > _MAX_BODY:
        raise ValueError("Request exceeds Sarvam body budget")
    return payload


# The example remains a layout reference only. Sarvam can otherwise continue
# the worked lesson instead of the one in the learner's brief.
_EXAMPLE_BOUNDARY = """
Use static_worked_example only for precision in spacing and how beat IDs link to drawings.
It omits content. Choose your own layout, number of items and colors for the question.
Use task as the sole source of the subject, facts, illustrations and words. Each
spoken sentence must explain that scene's concept to a new learner. Never read a
prompt, an example, a layout instruction, an ID or a drawing direction aloud.
Write the narration and its board as a single explanation. Before responding check
that every cue is heard verbatim and reveals something the speaker is explaining.
Introduce a new technical name through its everyday function in the same breath.
Use the smallest truthful claim the example supports. Keep conditions and exceptions
that change the answer. Never extend one example into an unconditional rule.
Show the action itself: contact surfaces touch at the working point, and a small
change stays visible at that point. Do not use a remote label as proof of contact."""


def _localize(system: str, stage: str, language: str) -> str:
    profile = LANGUAGES[language]
    if language == DEFAULT_LANGUAGE:
        return system
    system = system.replace("plain-English", "plain-language")
    return system + (
        f"\nThe learner's language is {profile.name} ({profile.native_name}). "
        f"Use {profile.script} script for the spoken narration, handoff questions, "
        "exact cue phrases, headings, painted words, and any corrections to them. "
        "Keep all vowel marks and spelling identical between a phrase and the narration. "
        "Use everyday terms that express the scientific meaning, not a literal translation of "
        "an English idiom. Choose the local verb for the actual process in this subject. "
        "Describe the process in natural classroom speech before naming a technical part. "
        "Read it back as a native teacher would. Check noun case, natural word order, "
        "agreement and idioms. Express spatial and causal relationships unambiguously. "
        "Use ordinary classroom vocabulary. No transliteration, translation in parentheses, "
        "or capital letters in an uncased script. The spoken word budget is in that language. "
        "Write the internal drawing instructions and geometry in English. "
        "Keep identifiers, colors, JSON keys and enum values unchanged."
        + (
            " Keep the lesson title and each scene title in the learner's language, "
            "with two or three short words per heading. Preserve any user_quote verbatim."
            if stage == "LessonPlan"
            else ""
        )
    )


def _words(text: str) -> str:
    return " ".join(spoken_words(text))


# Match multiword quotes only. Subject nouns such as "ions" and shared style
# terms like "black outline" should not disqualify a legitimate new lesson.
_INSTRUCTIONS = _words(
    " ".join(
        (
            compact.SYSTEM,
            _SYSTEMS["SceneDirection"],
            _SCENE_CONTRACT,
            _EXAMPLE_BOUNDARY,
            _BOARD_PASS,
            _TITLE_OWNER,
        )
    )
)
_REFERENCE = _words(_compact(_EXAMPLE))
_EXAMPLE_LABELS = {_words(item["text"]) for item in _EXAMPLE["texts"]}


def _echo(text: str, reference: str, source: str, *, composition: bool = False) -> bool:
    tokens = _words(text).split()
    for i in range(len(tokens) - 7):
        quote = " ".join(tokens[i : i + 8])
        if quote in reference and quote not in source:
            # This one style phrase can legitimately occur in a board description.
            # Check every other window, including longer verbatim passages.
            if (
                composition
                and len(tokens) > 8
                and quote == "lively black marker contours restrained flat accent fills"
            ):
                continue
            return True
    return False


def copied_example(direction: dict, job: dict, *, route_profile: bool = False) -> bool:
    """Reject pasted references and staging instructions before ordering any media."""
    scene = direction.get("scene") or {}
    design = direction.get("design") or {}
    source = _words(
        _compact({k: job.get(k) for k in ("topic", "lesson_plan", "scene_plan", "notes")})
    )
    preflight = scene_preflight(
        {**job.get("scene_plan", {}), "language": job.get("language", DEFAULT_LANGUAGE)}
    )
    compact_guide = compact.guide(
        job.get("scene_plan", {}), LANGUAGES[job.get("language", DEFAULT_LANGUAGE)].name
    )
    updated = compact.teaching_guide(
        {**job, "scene_plan": job.get("scene_plan", {})},
        LANGUAGES[job.get("language", DEFAULT_LANGUAGE)].name,
    )
    # Domain facts may appear verbatim. Only protect the private production instructions.
    updated.pop("physical_reference", None)
    instructions = (
        _INSTRUCTIONS
        + " "
        + _words(" ".join([*preflight.values(), *compact_guide.values(), *updated.values()]))
    )
    if route_profile:
        instructions += " " + _words(_ROUTE_OWNER)
    if _echo(scene.get("narration", ""), instructions + " " + _REFERENCE, source):
        return True
    if not design:
        return False
    if design == _SCENE_EXAMPLE:
        return True
    # Comparing the painter's full prompt would wrongly penalize correct
    # whiteboard styling. These fields must describe the scene's actual objects.
    if _echo(
        design.get("composition", ""),
        instructions,
        source,
        composition=route_profile and bool(design.get("graphics")),
    ):
        return True
    details = [design.get(field, "") for field in ("visual_hierarchy", "reading_path")]
    details.extend(graphic["description"] for graphic in design.get("graphics", []))
    if any(_echo(value, instructions, source) for value in details):
        return True
    # A single similar label may be scientifically relevant. Two unrelated
    # labels or a copied subject-specific composition identify a pasted board.
    labels = {_words(item["text"]) for item in design.get("texts", [])}
    if sum(label not in source for label in labels & _EXAMPLE_LABELS) >= 2:
        return True
    return any(
        _words(design.get(field, "")) == _words(_EXAMPLE[field])
        for field in ("composition", "visual_hierarchy", "reading_path")
    )
