from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

from pydantic import Field

from ..languages import DEFAULT_LANGUAGE, LANGUAGES
from .core import Box, StrictModel, script_tokens

_TEACHING_MOVES = {
    "hook": "Show the familiar object, then a surprising outcome. Explain the first reason it happens.",
    "analogy": "Pair each familiar part with its real counterpart. Keep their roles distinct.",
    "mechanism": "Reveal the cause, its effect and the evidence connecting them in that order.",
    "worked_example": "Follow one case from input to result. Show the evidence before the answer.",
    "correction": "Show the mistake with its coral X together. Reveal the correct case separately.",
    "problem": "Show where the familiar process breaks and what that prevents.",
    "fix": "Return to the failed state. Change one feature and show what now succeeds.",
    "comparison": "Align matching views at the same scale. Isolate the one difference that matters.",
    "result": "Reveal the evidence, then the result. Show how it answers the preceding question.",
    "recap": "Resolve the opening puzzle by returning to the original subject and showing what changed.",
    "limits": "Keep a working case visible beside a case where the explanation breaks down.",
}


def teaching_move(plan: dict) -> str:
    return _TEACHING_MOVES.get(
        plan.get("story_role"), "Illustrate the single change that explains the idea."
    )


def visual_direction(plan: dict) -> str:
    """Shared by a first direction and any later design of the same narration."""
    return (
        teaching_move(plan)
        + " The artist sees one finished board. In composition describe the visible relationship "
        "in reading order without quoting labels. In each graphic description repeat the recurring "
        "object's literal name, silhouette, fill and any defining feature from visual_conventions, then "
        "state its current condition. Make it recognizable with the caption covered. Describe the "
        "viewpoint, defining parts, proportions and which parts meet in the drawing. Simplify texture. "
        "Keep the real joints, openings, paths and boundaries. For a model or chart keep its normal "
        "notation, scale and relationships. Never refer to an earlier board. One graphic owns its whole "
        "outline, fill and simultaneous details. Never repeat a part in another graphic. "
        "Assign lettering only to texts. Keep the actual words out of graphic descriptions, "
        "internal_details and composition. Never describe a caption or equation as another graphic. "
        "Use acceptance_checks for visible evidence. Require exact counts or ratios only when the "
        "lesson depends on them. Otherwise show a clear qualitative contrast. Never prescribe "
        "counts of decorative details anywhere. Skip filler marks, empty cards and inactive tiles. "
        "Give the main subject room for its defining structure. A label spoken with a drawing sits "
        "below it on white with the same beat_id and horizontal center. For a part named later, "
        "give the viewer a separate, magnified view of that part when named. Put its caption "
        "on that same beat under that view. Avoid unanchored part labels between neighboring "
        "drawings. Use a connector only if "
        "position and shape cannot show the relationship. "
        "List that connector once as its own graphic. Keep unrelated gaps blank. "
        "The painter receives graphics and composition. Put every necessary structure there. "
        "A fact only in master_prompt or acceptance_checks will disappear."
    )


def scene_preflight(plan: dict) -> dict:
    """Send these constraints with the worked example, before the first drawing."""
    instructions = {
        "sole_title": str(plan.get("title", "")).strip(),
        "first_drawing": "Name and show the concrete subject in the first three words. "
        "Copy the first distinctive words verbatim as beat one's unique phrase. "
        "Show what changes as the learner hears the cause. Do not open by reading the heading.",
        "connector_example": "If the source ends at x=300 and the target starts at x=490, "
        "place the whole right arrow, INCLUDING its head, inside x=340..450. "
        "Measure to the outside of the entire target group, not to a detail inside. "
        "Use the same coordinates in bounds, route and master_prompt. "
        "Do this on both axes for all leaders. Keep labels out of those lanes.",
        "meaning": "Make the same object recognizable across beats. If relative amounts, levels, "
        "or force directions explain the result, specify their actual relation in the artwork. "
        "Place a red cross directly on the misconception, never beside the correct explanation.",
        "closing": "Only the heading is title size. A bottom takeaway is a label on its own late beat.",
    }
    if "target_words" in plan:
        target = plan["target_words"]
        closing = len(script_tokens(plan.get("handoff_question", "")))
        if 0 < closing < target:
            budget = (
                f"The closing question uses {closing} of those words. Aim for {target - closing} "
                "words before it. Ask it once."
            )
        elif closing:
            budget = "Include the ending in that total."
        else:
            budget = "Include the ending in that total. Let the consequence land without adding a question."
        instructions["teaching_move"] = visual_direction(plan)
        instructions["composition"] = (
            "Commit to one explanation. Each reveal adds evidence or answers a question. "
            "In one silent pass check the board after each cue. Can the learner follow the cause "
            "without seeing future marks? Space reveals through the explanation, including its "
            "opening definition. Never leave the board waiting through multiple sentences. "
            "Aim for a meaningful visual change every short clause (roughly 2–4 seconds), from "
            "the first subject through the final consequence. Do not reveal the entire answer "
            "with the opening drawing. Start with the structure. At each new verb, draw the "
            "evidence of that action on unused paper: the next component, a group of particles, "
            "a matched detail view or the result. Keep the cause visible while adding the effect. "
            "When combining an overview with detail views, show the starting state only in "
            "the overview. Depict each changed state only in its own detail. Never duplicate "
            "the final effect in the background or an earlier illustration. Describe this "
            "division explicitly in composition. A large host must not enclose multiple "
            "independently timed drawings. When several details share its footprint, keep "
            "the simultaneous details in that one drawing. Put later steps in adjacent "
            "views on clear paper. Name a part beside the actual part. Avoid "
            "centering a part name beneath the entire object. "
            "Use a brief reading pause after the key insight. Avoid long runs of labels alone. "
            "Resolve gaps in wording, drawing or timing before emitting JSON. "
            "Match each beat_id to a new mark in graphics or texts. A second mention of the "
            "same drawing stays in narration without a second beat. If b1 shows a photo and "
            "b2 reveals its detail, name the photo at b1 and that detail at b2. Never assign "
            "the photo to a generic introduction then give its name an empty beat."
        )
        instructions["continuity"] = (
            "Start b1 with an actual illustration on the opening words. Continue the state in "
            "opens_on. The previous handoff has already been spoken. Begin your answer directly "
            "with the first pictured action. Omit the question, even in shortened form. "
            "Keep names, physical features, color meanings and comparison sides fixed. Change a "
            "previous outcome only after showing what caused the change. Save the next discovery for "
            "its own board. Match the opening object across the puzzle and its resolution using "
            "hook_object and callback_board when present."
        )
        instructions["object_names"] = (
            "Use literal names consistently, e.g. 'human hand facing up' instead of 'palm'. "
            "Draw each planned object and caption once. A later mention needs no duplicate. "
            "Give distinct states distinct captions when needed."
        )
        instructions["visual_proof"] = (
            "Choose one relationship the drawing itself can prove. For a comparison keep the "
            "same size and viewpoint, draw the evidence on both sides before the verdict. For "
            "branching keep one anchor in view and add one destination per phrase. For feedback "
            "close the path back to the actual earlier step. For a mechanism show the working "
            "surface and the change at that surface. Never substitute an icon or a caption. "
            "Give every visible participant a graphic, including the receiving side. Make an "
            "unbroken joint or a point of contact one complete illustration with the interacting "
            "parts in the same description on the action cue. Show a later change in a new "
            "detail view. Avoid splitting a continuous body across beats. Inside a drawing, "
            "respect natural contact and scale. Keep white gutters between independent views."
        )
        instructions["spacing"] = (
            "Detach labels from outlines on blank white below or beside their drawings. Use arrows "
            "only for meaningful direction. Give each a separate ID on a later beat than both graphic endpoints. "
            "Keep the shaft and tip clear of ink. Route feedback through an empty outer lane."
        )
        instructions["separate_cues"] = (
            "Reserve the whole rectangle of each drawing including hollow interiors. Keep drawings on "
            "different beats in separate rectangles with at least 40 units of white between them. "
            "This spacing applies between independent drawings, never inside an intact structure. "
            "Paint simultaneous contents with their container. For a change draw a second view beside it, "
            "e.g. a filled glass beside an empty glass. Marks stay visible. No previews, recoloring "
            "or overwriting. Match bounds and master_prompt to this final arrangement."
        )
        language = LANGUAGES[plan.get("language", DEFAULT_LANGUAGE)].name
        instructions["spoken_story"] = (
            f"Write about {target} spoken words first. {budget} "
            f"Use complete, conversational {language}. Give each sentence a clear subject and verb. "
            "Write for a listener with the screen off. Use the everyday or scientific name of "
            "each object. Keep private visual nicknames, camera directions and palette words out "
            "of speech. Say what physically happens, e.g. 'The piston pushes the rod.' "
            "Explain why the action produces this result. The audio alone must teach the idea. "
            "Assume no prior vocabulary. Give the familiar job first, then its name if useful. "
            "At a change of scale say which familiar part we are following. On the final board "
            "connect the evidence to the original question in plain words. "
            "Avoid lists of labels, fragments and unexplained jumps. Do not narrate colors, lettering, "
            "drawing instructions or symbols. Speak naturally in sentence case, including when "
            "the artwork uses capitals. Say each name in full, even on a small label. "
            "No single-letter nicknames, invented jargon or pause tags. Count spelled-out "
            "numbers. Trim repetition before choosing cues. Include arrows and badges in the 12 "
            "graphics and the title in the 12 texts."
        )
        if plan.get("id") == "s01":
            instructions["spoken_story"] += (
                " Start with the lesson's own example object in action. Use the learner's topic. Within the opening sentences, name the requested "
                "concept and explain what it does through that example. Make the next visible change "
                "the subject of the second clause or sentence, ideally within ten words. Tie each "
                "part of the definition to its own visible evidence as you say it. Skip introductions "
                "about the paper, the photo frame, or where an object sits."
            )
        instructions["spoken_cues"] = (
            "Use sentence case in narration, uppercase emphasis for painted labels. Keep acronyms "
            "and proper names. Copy 2–5 consecutive words where the idea first occurs, in order. "
            "Begin each cue with a clearly spoken full word, never an isolated letter or symbol. "
            "Each phrase must be unique. Prefer a distinctive first word used only once in the entire narration, "
            "ignoring case. Check each phrase against the finished narration. If ‘After practice’ occurs "
            "twice, cue the distinctive action that follows, such as ‘the guess improves’. "
            "For later beats in ‘As the sun sinks, the shadow stretches’, cue "
            "‘sun sinks’ at the cause and ‘shadow stretches’ at the effect. Avoid leading a cue with a short "
            "connector such as ‘and’ or ‘the’. Keep the sentence fluent. Match each label and "
            "counted item to the words naming it. Keep a negation, sign or unit attached to "
            "its claim so no partial reveal reverses the meaning. Never group items introduced by different "
            "phrases on one beat. Compare each phrase with its actual graphic. A new actor first "
            "appears on the phrase that names or introduces that actor. If the narration introduces "
            "a cause, then a response, reserve a drawing for that response even at the very end. "
            "For a pivotal drawing set hold_beat_id "
            "to its beat and let a short clause explain it before the next cue or cut."
        )
        instructions["listener"] = (
            "Check the finished narration as a curious beginner. A technical name alone teaches "
            "nothing. Replace unexplained terms with what the learner can see happening. Give "
            "the name after the job if needed. Explain why the last event caused this one. "
            "Omit staging language such as zoom into, the scene shows or the colored dots. "
            "Each sentence should answer what the previous sentence made the learner wonder. "
            "Keep a necessary caveat in the sentence it qualifies. Use only beat IDs present "
            "in the scene. Give each drawing and caption one of these IDs. The sole title "
            "must never reappear as a label. A handoff question can be spoken over a held "
            "drawing, without a new caption or drawing."
        )
    return instructions


class ConnectorRoute(StrictModel):
    id: str
    bounds: Box
    arrow_route: str = Field(min_length=3)
    description: str = Field(min_length=3)
    internal_details: list[str]
    master_prompt: str = Field(min_length=1)
    layout_constraints: list[str]
    acceptance_checks: list[str]


class OpeningCue(StrictModel):
    narration: str
    phrases: list[str]


@dataclass
class DirectionCorrection:
    original: dict
    connector: str | None

    @property
    def schema(self):
        return ConnectorRoute if self.connector else OpeningCue

    def task(self, feedback: str) -> dict:
        if self.connector:
            return {
                "error": feedback,
                "correct_only": self.connector,
                "original_design": self.original["design"],
                "instructions": "Fix this connector's geometry in its reserved white lane. Keep the same "
                "ID, endpoints, beat and meaning. Synchronize its exact route in the full "
                "master_prompt, layout_constraints and acceptance_checks. Keep all other "
                "drawing details, wording, placement, and colors intact.",
            }
        if feedback.startswith("Teaching phrases must be unique"):
            return {
                "error": feedback,
                "original_script": self.original["scene"],
                "instructions": "Repair spoken cues only. Keep the narration verbatim if possible. "
                "For every beat in original order copy 2–5 consecutive words spoken as its "
                "drawing first matters. Each phrase must occur exactly once, ignoring case "
                "and punctuation. Extend a repeated phrase with its distinctive next word. "
                "If necessary reword only the ambiguous clause. Preserve every claim, visual, "
                "handoff and the original length. Keep the first drawing at the opening words.",
            }
        return {
            "error": feedback,
            "original_script": self.original["scene"],
            "instructions": "Rewrite the opening sentence so it starts with the subject of the first drawing. "
            "Use opens_on to continue the example directly, without repeating the prior question or "
            "adding a transition phrase. Move the first idea to the beginning. Copy the first 2–5 words "
            "of that new sentence exactly into phrases[0]. Keep every claim, teaching beat, image and "
            "handoff intact. Return corrected narration of the same length and one unique verbatim "
            "phrase per beat in original order.",
        }

    def apply(self, submitted: dict) -> dict:
        """Expand before normal full-schema, story, layout, and timing checks."""
        patch = self.schema.model_validate(submitted).model_dump()
        result = deepcopy(self.original)
        if self.connector:
            if patch.pop("id") != self.connector:
                raise ValueError("The corrected connector ID changed")
            design = result["design"]
            for key in ("master_prompt", "layout_constraints", "acceptance_checks"):
                design[key] = patch.pop(key)
            connector = next(g for g in design["graphics"] if g["id"] == self.connector)
            connector.update(patch)
        else:
            scene = result["scene"]
            scene["narration"] = patch["narration"]
            for beat, phrase in zip(scene["beats"], patch["phrases"], strict=True):
                beat["phrase"] = phrase
        return result
