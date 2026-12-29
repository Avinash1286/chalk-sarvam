"""Scene authoring wire format. The validated board and artist inputs stay full fidelity."""

import re
import unicodedata
from copy import deepcopy

from ..brief import mechanism_reference
from .core import SCRIPT_WORD, phrase_matches, script_tokens
from .direction_turn import visual_direction

SYSTEM = """Direct ONE scene of a continuous, hand-drawn whiteboard lesson. Write the
actual teacher's narration first, then choreograph a single finished 16:9 image for it.
The source of truth is the learner's question, assigned step and factual evidence.
Resolve conflicts in the planned picture in favor of the real mechanism.

Teach through a concrete case. At the opening, identify the subject in plain words and
give the learner something specific to notice or predict. Answer the previous question
immediately on later boards. Follow the same example, preserving names, quantities,
orientation and identity colors. Each step changes ONE thing and explains why it matters.
Tell the listener where to look in natural speech. At a change of scale, name the same
part as we move closer. Use a short causal bridge rather than restating an earlier point.
Spend words on how and why, never an intro, empty drama, unexplained jargon or a list.
The final board must answer the original question through the example and its consequence.

SAY IT, PAINT IT. Write one flowing spoken paragraph. Start with an observation or
the previous outcome. Explain the physical or logical step the beginner is missing.
State the consequence. If this is an intermediate board, leave the NEXT step for later.
Never answer your closing question before asking it. End
with the exact handoff_question if assigned. Only then pick the numbered moments.
Each trigger is just 2–4 words copied exactly from narration. Choose the start of a
new idea at the first mention. Each reveal names the NEW evidence in a few words.
b1 begins on word one and introduces the main subject. Spread the remaining moments
in order through the speech. Give each its own new graphic, connector or label with
matching beat_id. A short spoken handoff may hold on the last image. Never speak a color
from the palette, drawing note or camera instruction. Speak about the actual subject.
Use hold_beat_id only for a real hold, otherwise "".
Do not echo staging or geometry in speech. Never use title as a numbered beat.

TEXTBOOK STRUCTURE. Make the thing recognizable by how it is built and connected.
For each graphic, describe the actual silhouette, joined parts, orientation, characteristic
inner features, relative size and working surface in concise, precise English. Use
internal_details for necessary local features. One intact object includes all its joined
parts, including fine details. Show physical change where it happens. No substitute icon,
generic blobs, decorative mascots, 3D, metaphor alone or photorealism. For abstract ideas
use an inspectable example with true values, aligned comparisons or a trace of decisions.
Write the key factual constraint and concrete acceptance_checks a reviewer can see.
Exclude likely subject-specific mistakes. Choose the composition that proves this idea.

One composition on pure white, lively black marker contours, restrained flat accent fills,
ample breathing room. Use one large focal relationship. Keep every significant part legible.
Use unique short lowercase IDs. Bounds give top-left x,y,width,height on independent
0..1000 axes. Stay inside x=48..952 and y=185..910 below the reserved heading.
Plan disjoint rectangles for distinct cues. Never put a later cue inside a
previous drawing. Keep joined anatomy intact in one drawing. Use a separate detail view
for a new internal step. Use distinct fill_color hex values consistent with the plan.
Give each short essential word, symbol or number its own labels entry in clear white space
near its referent. embedded_in is "" unless it is inside a graphic on the SAME cue.
No words inside graphic descriptions for the artist to paint. The app supplies the planned
title, stroke and outline. Never include the title among labels. Use connectors only where
a real direction or reference needs one. Each has two existing endpoint IDs and a clear
route through white space. Arrows appear AFTER both objects. Maximum 12 graphics including
connectors, 4 per beat, 11 labels. Use [] for absent lists of connectors or labels.
Spend detail on what the learner must see. Do not repeat descriptions between fields."""


def score(task: dict) -> list[tuple[str, str]]:
    """Bind each spoken step to a unique word onset or let the director refine the draft."""
    plan = task["scene_plan"]
    lines = plan.get("spoken_steps")
    feedback = task.get("validation_feedback", "")
    layout_only = feedback.startswith(
        ("Graphic '", "Differently cued ", "Image elements need unique IDs", "Too many objects")
    )
    if not lines or len(lines) < 3 or (feedback and not layout_only):
        return []
    speech = " ".join(lines)
    target = plan["target_words"]
    if abs(len(script_tokens(speech)) - target) > max(8, round(target * 0.2)):
        return []
    question = plan.get("handoff_question")
    if question and not speech.endswith(question):
        return []
    result = []
    for line in lines:
        spans = list(SCRIPT_WORD.finditer(line))
        for last in spans[1:5]:
            phrase = line[: last.end()]
            if len(phrase_matches(speech, phrase)) == 1:
                result.append((line, phrase))
                break
        else:
            return []
    return result


# Exact text for replay of paid scene requests and unbound speech.
INITIAL_CUES = (
    "One short clause per moment. Introduce a visible fact in the last third as well. "
    "Draw the subject first. Put each short name on its first spoken mention. "
    "Show the cause before the outcome. Preserve the stated direction of every transfer. "
    "Aim for 3-5 essential short labels. No recap tags, layout names or process notes. "
    "Keep a large subject on one side and show late internal changes in a separate "
    "view on the other. A single directional transfer has ONE head at its destination. "
    "Use one to three specific accuracy_constraints. Use IDs g1, g2 for drawings, "
    "l1, l2 for labels, a1, a2 for arrows. Never use the label itself as its ID."
)


def teaching_task(job: dict, *, previous: bool = False) -> dict:
    """Keep unbound planner drafts from competing with the actual word budget."""
    plan = job["scene_plan"]
    if not plan.get("spoken_steps"):
        return job
    task = dict(job)
    bound = score(job)
    if not bound:
        task["scene_plan"] = {k: v for k, v in plan.items() if k != "spoken_steps"}
    if previous or not bound:
        task["cue_contract"] = INITIAL_CUES
        return task

    # A list of planned reveals is insufficient if all the actual ink carries
    # b1 and b2. Ask for coverage in the arrays the renderer consumes.
    # The handoff can share the completed picture. It must never force an
    # invented extra label, answer or spoiler just to consume a beat.
    last = len(bound) - int(bool(plan.get("handoff_question")))
    ids = ", ".join(f"b{i}" for i in range(1, last + 1))
    task["cue_contract"] = (
        f"Allocate a new mark to each beat_id in order ({ids}). Use every listed ID in "
        "the design arrays. Name that mark in its reveal. A new term can be a short "
        "label when first spoken. Save the result for the last new idea. A closing question "
        "may hold. Put lettering only in labels (l1...), arrows only in connectors (a1...), "
        "objects only in graphics (g1...). Never duplicate across arrays. Draw the subject "
        "first, late details in a separate view. Show cause before effect. Keep one arrowhead "
        "at the destination. No recap tags or layout notes in art. Give 1–3 accuracy_constraints."
    )
    return task


def _count(plan: dict) -> int:
    # A teaching beat spans around four seconds. This divides the existing time
    # budget, without reducing detail or placing a generation token limit.
    return max(3, min(8, round((plan.get("target_words") or 44) / 9)))


def guide(plan: dict, language: str) -> dict:
    count = _count(plan)
    words = plan.get("target_words") or 44
    return {
        "teaching_time": (
            f"Write a full {words}-word spoken explanation, about {count} short sentences. "
            "Teach one novice. Name the real subject. Explain the first unfamiliar term "
            "by its function. Give the reason behind what happens and what to expect next. "
            "Describe the mechanism so it works even with eyes closed. Colors and layout "
            "from the picture are silent, unless the topic itself requires them."
        ),
        "this_step": visual_direction(plan)
        .replace("only to texts", "only to labels")
        .replace("its own graphic", "one entry in connectors")
        .replace("master_prompt or ", ""),
        "paint_budget": (
            "Usually 2–4 intact illustrations and 1–3 short labels. Aim for ONE new graphic "
            "or label per moment. Keep repeated dots, particles, divisions or parts of the same "
            "object in one graphic. Specify positions. Count only when the lesson requires it. "
            "One connected mechanism is one illustration. Name internal parts with labels on later cues. "
            "A label needs only a labels entry. Never draw a second graphic for the word. "
            "Leave connectors empty unless essential. For two states, draw each intact state separately."
        ),
        "timing": (
            "Put the last new consequence on its own late cue. Reserve the evidence for that "
            "moment, even when the earlier picture already has a related part. Avoid ending "
            "a long explanation with nothing to draw. Never label a different moment's drawing. "
            "Put a short part name beside the drawing in open white space, not inside it. "
            "One label per named part. No combined list, captions about drawing or extra prose. "
            "Prefer the simplest familiar spelling in the lesson language."
        ),
        "spoken_cues": (
            f"Pick {count} short trigger phrases, e.g. the first 3 words every {round(words / count)} "
            "words. Never copy whole sentences. Give each reveal its own art or "
            "a label in white space by the part it names. Avoid nested delayed graphics. "
            "Include a specific error to avoid in scene_exclusions."
        ),
        "sole_title": plan.get("title", ""),
        "first_drawing": "Start with the concrete subject of this step on the first spoken words.",
        "listener": "A beginner. Give a plain meaning before a new technical name.",
        "visual_proof": (
            "Show both sides before the verdict, a cause before its effect, "
            "the data before the inference. Preserve any conditions that change the answer."
        ),
        "spoken_story": (
            f"Speak natural {language}. Aim closely at {plan.get('target_words', 'the planned')} "
            "words TOTAL including the exact closing handoff if present. Explain the mechanism "
            "using familiar words. Give a reason for each change."
        ),
    }


def teaching_guide(job: dict, language: str) -> dict:
    """Keep the spatial choices on the teacher's side of the speech boundary."""
    plan = job["scene_plan"]
    instructions = guide(plan, language)
    size = plan.get("target_words") or 44
    prior = (job.get("previous_scene") or {}).get("handoff_question", "")
    start = (
        "Answer the preceding question directly in the opening words. Do not repeat it."
        if prior
        else "Open on the real subject and what the learner can observe."
    )
    instructions["teaching_time"] = (
        f"About {size} spoken words in {language}, including the closing question. {start} "
        "Give a new term's everyday meaning with its first use. Use the takeaway as the "
        "factual backbone. Explain what causes the change. Check against running_example "
        "and keep named quantities, reference point and scale consistent across cuts."
    )
    instructions["paint_budget"] = (
        "Use 2 or 3 distinct main drawings. Each graphic describes ONE coherent subject or "
        "group inside its own rectangle, with ALL touching parts as internal_details on that "
        "same beat. A later part needs a label in the white margin or a separate close-up. "
        "Never wrap a graphic around other IDs. A transfer needs both endpoints before the "
        "transfer. Show what stays on each side and ONLY what crosses. Preserve orientation."
    )
    instructions["timing"] = (
        "Draw the first subject at b1. Add each part name exactly when first spoken. "
        "Leave open white space outside the object for a short label. Name each only once. "
        "Do not stack label boxes. Save one visible consequence for the last new idea. "
        "For connectors leave a blank lane between rectangles wide enough for the entire "
        "shaft and head. One arrow for one direction. No arrow if position alone explains it."
    )
    instructions["spoken_story"] = (
        f"Speak natural {language}. Avoid references to arrows, ink, captions, colors chosen to "
        "track subjects, or the camera. A mark is evidence only if the underlying reason is "
        "explained. No extra question. Use digits on the drawing and words in speech. Copy "
        "triggers from that exact speech, including the spelling of numbers."
    )
    if score(job):
        instructions["teaching_time"] = (
            f"The actual {language} script is scene_plan.spoken_steps. Each numbered moment "
            "is assigned to the corresponding spoken item, in order. Direct the art only."
        )
        instructions["spoken_cues"] = (
            "Each item gets at least one visible change. b1 for the first item, b2 for the "
            "second, etc. Each graphic or label belongs to ONE moment. A single illustration "
            "may get later labels in free space. Keep later evidence hidden until its step."
        )
        instructions.pop("spoken_story")
    if not job.get("notes") and (reference := mechanism_reference(job.get("topic", ""))):
        instructions["physical_reference"] = reference
    return instructions


def _omit(node: dict, *names: str) -> None:
    for key in names:
        del node["properties"][key]
    node["required"] = [k for k in node["required"] if k not in names]


def project(schema: dict, plan: dict, *, spoken_count: int = 0) -> None:
    """Specialize a fresh copy of the canonical schema, never the cached projection."""
    scene = schema["properties"]["scene"]
    _omit(scene, "visual_explanation", "beats")
    line = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "reveal": {"type": "string", "description": "Name just the new evidence in 3–6 words."},
            "trigger": {
                "type": "string",
                "description": "Only 2–4 consecutive words of speech, at the start of this change.",
            },
        },
        "required": ["reveal", "trigger"],
    }
    steps = {f"b{i + 1}": line for i in range(spoken_count or _count(plan))}
    scene["properties"]["narration"]["description"] = (
        f"Speak {plan.get('target_words', 44)} words, including any closing question. "
        "Everyday language. Use the subject's actual name and explain why this step happens."
    )
    scene["properties"]["moments"] = {
        "type": "object",
        "additionalProperties": False,
        "properties": steps,
        "required": list(steps),
    }
    scene["required"].append("moments")
    if spoken_count:
        _omit(scene, "narration")
        _omit(line, "trigger")
        # Prevent an out-of-range beat reference in the drawing inventory.
        fields = schema["properties"]["design"]["properties"]
        for field in ("graphics", "texts"):
            fields[field]["items"]["properties"]["beat_id"]["enum"] = list(steps)

    board = schema["properties"]["design"]
    fields = board["properties"]
    fields["scene_exclusions"]["description"] = "Name 1–10 specific errors the artist must avoid."
    _omit(board, "master_prompt", "reading_path", "layout_constraints")
    graphics = fields["graphics"]
    graphics["description"] = (
        "Typically 2 to 4 intact drawings. Group related marks drawn together. Use 12 or fewer "
        "including connectors. No text as graphics."
    )
    connectors = deepcopy(graphics)
    connectors["description"] = "Only necessary arrows or leaders, otherwise []."
    connectors["items"]["properties"]["kind"]["enum"] = ["arrow", "leader_line"]
    _omit(connectors["items"], "internal_details")
    _omit(graphics["items"], "kind", "source_id", "destination_id", "arrow_route")
    labels = fields.pop("texts")
    _omit(labels["items"], "alignment")
    labels["description"] = (
        "Short, exact lettering in separate clear spaces. Never include the heading."
    )
    labels["items"]["properties"]["embedded_in"]["description"] = (
        'Use "" for every standalone label, even when it points at a part. An ID is only for text '
        "physically inside a graphic on precisely the same beat."
    )
    labels["items"]["properties"]["relative_size"]["enum"] = ["label", "symbol"]
    fields.update(labels=labels, connectors=connectors)
    board["required"] = list(fields)


def _heading(payload: dict) -> dict:
    placement = payload.get("lesson_plan", {}).get("heading_placement", {})
    alignment = placement.get("alignment", "center")
    return {
        "id": "board_title",
        "text": payload["scene_plan"]["title"],
        "beat_id": "title",
        "bounds": {
            "x": {"left": 55, "right": 225}.get(alignment, 140),
            "y": 50,
            "width": 720,
            "height": 78,
        },
        "alignment": alignment,
        "relative_size": "title",
        "embedded_in": "",
    }


def _article_span(trigger: str, speech: str) -> str:
    """Restore a single omitted internal article, never a number, negation or content word."""
    wanted = script_tokens(trigger)
    if len(wanted) < 2 or len(wanted) > 10:
        return trigger
    words = script_tokens(speech)
    candidates = []
    for start in range(len(words) - len(wanted)):
        if words[start] != wanted[0]:
            continue
        end = start + len(wanted) + 1
        chunk = words[start:end]
        for pos in range(1, len(chunk) - 1):
            if chunk[pos] in {"a", "an", "the"} and chunk[:pos] + chunk[pos + 1 :] == wanted:
                candidates.append((start, end))
                break
    if len(candidates) != 1:
        return trigger
    spans = list(SCRIPT_WORD.finditer(speech.replace("’", "'")))
    if len(spans) != len(words):
        return trigger
    start, end = candidates[0]
    exact = speech[spans[start].start() : spans[end - 1].end()]
    return exact if phrase_matches(speech, exact) == candidates else trigger


def _cue(trigger: str, speech: str) -> str:
    """Shorten a quoted sentence only when its original onset is provably unique."""
    if not isinstance(speech, str):
        return trigger
    matches = phrase_matches(speech, trigger)
    if not matches:
        return _article_span(trigger, speech)
    if len(matches) != 1:
        return trigger
    spans = list(SCRIPT_WORD.finditer(trigger))
    if len(spans) > 5:
        for end in spans[2:]:
            text = trigger[: end.end()]
            if len(phrase_matches(speech, text)) == 1:
                return text
    return trigger


_LABEL_ONLY = re.compile(
    r"^(?:a |an |the )?(?:(?:short|black|handwritten|small|text) )*(?:label|caption)\b",
    re.I,
)


def _duplicate_label(graphic: dict, labels: list, referenced: set[str]) -> bool:
    """A separately inventoried piece of lettering must appear instantly, exactly once."""
    text = graphic["description"]
    if (
        not _LABEL_ONLY.match(text)
        or graphic.get("internal_details")
        or str(graphic.get("id")) in referenced
        or re.search(r"\b(?:arrow|line|pointer|border|box|badge|bracket|frame)\b", text, re.I)
    ):
        return False
    matches = [
        label
        for label in labels
        if label.get("beat_id") == graphic.get("beat_id")
        and label["text"].strip()
        and re.search(r"(?<!\w)" + re.escape(label["text"].strip()) + r"(?!\w)", text, re.I)
    ]
    return len(matches) == 1


def _legacy_bundle_checks(checks):
    """Rebuild the original row grouping only for previously submitted requests."""
    if not (
        isinstance(checks, list)
        and len(checks) > 8
        and all(isinstance(c, str) and 3 <= len(c) <= 400 for c in checks)
    ):
        return checks
    rows = list(checks)
    while len(rows) > 8:
        idx = min(range(len(rows) - 1), key=lambda i: len(rows[i]) + len(rows[i + 1]))
        pair = " ".join(rows[idx : idx + 2])
        if len(pair) > 400:
            break
        rows[idx : idx + 2] = [pair]
    return rows


def _canonical_ids(graphics, labels, connectors):
    """Rename only unambiguous malformed identifiers and their explicit references."""
    items = graphics + labels + connectors
    keys = [item.get("id") for item in items]
    if not all(isinstance(key, str) and key.strip() for key in keys) or len(keys) != len(set(keys)):
        return
    used = {*keys, "board_title"}
    replacements = {}
    for index, item in enumerate(items, 1):
        key = item["id"]
        if key != "board_title" and re.fullmatch("[a-z][a-z0-9_]{0,39}", key):
            continue
        new = f"mark_{index}"
        while new in used:
            index += 1
            new = f"mark_{index}"
        replacements[key] = new
        used.add(new)
        item["id"] = new
    for item in labels + connectors:
        for field in ("embedded_in", "source_id", "destination_id"):
            key = item.get(field)
            if isinstance(key, str) and key in replacements:
                item[field] = replacements[key]


def _heading_key(text: str) -> str:
    """Compare prose headings without changing the exact lettering sent to the artist."""
    text = " ".join(unicodedata.normalize("NFC", text).split())
    # Initial capitals in ordinary phrases are cosmetic. Never case-fold symbols,
    # abbreviations, units, mixed-case names or formulas such as CO, Co and pH.
    if " " not in text or not re.fullmatch(r"[a-zA-Z ,.?!'’]+", text):
        return text
    text = re.sub(r"(?<=[A-Za-z])’(?=[A-Za-z])", "'", text)
    return re.sub(
        r"^An?(?= [A-Za-z][a-z]{2,} )|\b[A-Z][a-z]{2,}\b",
        lambda match: match[0].lower(),
        text,
    )


def _clean_marks(items: list[dict], beat_ids: set[str]) -> list[dict]:
    """Keep distinct objects and their references, collapsing only identical repeated rows."""
    seen = {}
    kept = []
    for item in items:
        cue = item.get("beat_id")
        if isinstance(cue, str) and cue not in beat_ids:
            key = cue.strip().lower()
            if key in beat_ids and re.fullmatch(r"b[1-9]\d*", key):
                item["beat_id"] = key
        identifier = item.get("id")
        if isinstance(identifier, str) and identifier:
            if seen.get(identifier) == item:
                continue
            seen[identifier] = item
        kept.append(item)
    return kept


def _connector_echo(graphic: dict, connectors: list[dict]) -> bool:
    """Prefer the routed record when an arrow was also listed as a plain drawing."""
    if graphic.get("internal_details") or not re.search(
        r"\b(?:arrow|leader line)\b", graphic["description"], re.I
    ):
        return False
    fields = ("id", "beat_id", "bounds", "fill_color")
    return any(
        c.get("kind") in {"arrow", "leader_line"}
        and c.get("source_id")
        and c.get("destination_id")
        and c.get("arrow_route")
        and all(c.get(k) and c[k] == graphic.get(k) for k in fields)
        for c in connectors
    )


def expand(
    scene: dict,
    board: dict,
    payload: dict,
    *,
    legacy_limits: bool = False,
    normalize_inventory: bool = True,
) -> None:
    """Restore deterministic artist metadata from the actual per-cue instructions."""
    if "moments" in scene:
        steps = scene["moments"]
        locked = score(payload)
        count = len(locked) or _count(payload["scene_plan"])
        ids = [f"b{i + 1}" for i in range(count)]
        if locked and isinstance(steps, dict) and set(steps) == set(ids):
            if "narration" in scene or any(
                not isinstance(step, dict) or set(step) != {"reveal"} for step in steps.values()
            ):
                raise ValueError("Return only the visual reveal assigned to each spoken step.")
            scene["narration"] = " ".join(line for line, _ in locked)
            for key, (_, trigger) in zip(ids, locked, strict=True):
                steps[key]["trigger"] = trigger
        if (
            not isinstance(steps, dict)
            or set(steps) != set(ids)
            or any(
                not isinstance(step, dict)
                or not isinstance(step.get("trigger"), str)
                or not isinstance(step.get("reveal"), str)
                for step in steps.values()
            )
        ):
            return
        scene["beats"] = [
            {
                "id": key,
                "phrase": _cue(steps[key]["trigger"], scene.get("narration")),
                "illustration": steps[key]["reveal"],
            }
            for key in ids
        ]
        del scene["moments"]
    beats = scene.get("beats")
    graphics, labels, connectors = (board.get(k) for k in ("graphics", "labels", "connectors"))
    for group in (beats, graphics, labels, connectors):
        if not isinstance(group, list) or not all(isinstance(item, dict) for item in group):
            return
    composition = board.get("composition")
    if not isinstance(composition, str) or not all(isinstance(b.get("id"), str) for b in beats):
        return
    if any(not isinstance(g.get("description"), str) for g in graphics + connectors):
        return
    if any(not isinstance(t.get("text"), str) for t in labels):
        return
    if normalize_inventory:
        beat_ids = {beat["id"] for beat in beats}
        graphics = _clean_marks(graphics, beat_ids)
        labels = _clean_marks(labels, beat_ids)
        connectors = _clean_marks(connectors, beat_ids)
        graphics = [g for g in graphics if not _connector_echo(g, connectors)]
    referenced = {str(c.get(name)) for c in connectors for name in ("source_id", "destination_id")}
    referenced.update(str(label.get("embedded_in")) for label in labels)
    # The opening heading is inserted from the plan, even when a model tries
    # to repeat it as a standalone closing caption. Preserve referenced items.
    heading = _heading(payload)

    def keep_label(label: dict) -> bool:
        if label.get("embedded_in") or str(label.get("id")) in referenced:
            return True
        if normalize_inventory and label.get("relative_size") == "label":
            return _heading_key(label["text"]) != _heading_key(heading["text"])
        return label["text"].strip() != heading["text"].strip()

    labels = [label for label in labels if keep_label(label)]
    unique = [g for g in graphics if not _duplicate_label(g, labels, referenced)]
    if unique:
        graphics = unique
    if legacy_limits and "acceptance_checks" in board:
        board["acceptance_checks"] = _legacy_bundle_checks(board["acceptance_checks"])
    if payload.get("cue_contract"):
        _canonical_ids(graphics, labels, connectors)
        if legacy_limits and "accuracy_constraints" in scene:
            scene["accuracy_constraints"] = _legacy_bundle_checks(scene["accuracy_constraints"])
    texts = [heading, *({"alignment": "center", **label} for label in labels)]
    art = [
        {"kind": "illustration", "source_id": "", "destination_id": "", "arrow_route": "", **item}
        for item in graphics
    ] + [{"internal_details": [], **item} for item in connectors]
    rank = {beat["id"]: i for i, beat in enumerate(beats)}
    art.sort(key=lambda g: rank.get(str(g.get("beat_id")), len(rank)))
    # Every element description, bound, detail and check remains in the canonical arrays.
    # Build the reading order directly from spoken ownership, including text-only cues.
    steps = []
    for beat in beats:
        marks = [g["description"] for g in art if g.get("beat_id") == beat["id"]]
        marks.extend(f"Label “{t['text']}”" for t in labels if t.get("beat_id") == beat["id"])
        if marks:
            evidence = " ".join(marks)
            beat.setdefault(
                "illustration", "Reveal " + (evidence[:990] if legacy_limits else evidence)
            )
            steps.append(
                ", ".join(str(i.get("id")) for i in art + labels if i.get("beat_id") == beat["id"])
            )
    path = "Follow the explanation through " + " → ".join(steps)
    scene.setdefault("visual_explanation", composition)
    board.pop("labels")
    board.pop("connectors")
    board.update(
        graphics=art,
        texts=texts,
        reading_path=path[:800] if legacy_limits else path,
        layout_constraints=[
            f"Keep the {heading['alignment']} heading above the drawing.",
            "Preserve the specified object bounds, contact points and separate cue silhouettes.",
        ],
        master_prompt=(
            f"Draw one continuous whiteboard scene. {composition}\n"
            f"Paint only these exact strings: {', '.join(t['text'] for t in texts)}.\n"
            f"{path}.\n" + "\n".join(f"{g.get('id')}: {g['description']}" for g in art)
        ),
    )
    if legacy_limits:
        board["master_prompt"] = board["master_prompt"][:4500]
