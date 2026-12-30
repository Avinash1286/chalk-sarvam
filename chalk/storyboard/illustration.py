"""Turn the approved view into painter-facing structural directions."""

import re

from ..brief import neuron_pair

ILLUSTRATION_VERSION = 11

_PHYSICAL = (
    "Draw a textbook plate in marker. Preserve natural proportions, characteristic contours, "
    "connected parts and real openings. Simplify texture only. Keep subject and action "
    "recognizable with words covered. Avoid substitute icons."
)
_ABSTRACT = (
    "For abstract diagrams use conventional notation. Preserve scale, values, paths and "
    "relationships. Show the actual example at the stated stage."
)


# The director can choose a different representation at each step of the same lesson.
VIEWS = {
    "structure": "Preserve relative proportions, defining parts, attachment points and orientation in the chosen view.",
    "process": "Follow the same subject from cause to visible result. Keep each intermediate state distinct.",
    "comparison": "Align equivalent features at one scale. Keep the baseline fixed and isolate what differs.",
    "quantity": "Use a common unit and reference whole. Keep counts, partitions, scales and proportions exact.",
    "worked example": "Keep the given values visible. Carry the same example through each operation to the stated result.",
    "decision": "Show the concrete choice, its condition and the consequence on the correct branch.",
    "feedback": "Preserve the state that changes on each pass and return to the precise step that uses it.",
    "map": "Preserve location, orientation, boundaries, connections and the route in its stated direction.",
    "timeline": "Preserve chronological order. Distinguish overlapping events from successive ones without implying false causation.",
    "language": "Keep the speaker, setting and intended meaning clear. Preserve the exact spelling and script of the supplied example.",
    "argument": "Show the claim's concrete evidence and its limits. Keep alternatives and counterexamples distinct.",
}


def view_instruction() -> str:
    return (
        "Choose the representation that makes this particular step understandable. "
        "Select by the evidence, not the object's shape. Use quantity for relative amounts, "
        "worked example for a calculation, decision for a choice, process for changes, "
        "structure only when physical form explains the idea. "
        "In design.visual_hierarchy begin with one of these view names: "
        + ", ".join(VIEWS)
        + ". Follow it with | and one short English sentence describing the focal relationship "
        "a learner must see, using only the listed drawings. Keep the remaining hierarchy "
        "and placement in composition. No artist notes, captions, coordinates or extra objects "
        "in that sentence. The view can change between scenes. Where none fits, use a plain "
        "visual hierarchy and the most faithful drawing for this case."
    )


def view_of(hierarchy: str) -> tuple[str, str]:
    name, separator, evidence = hierarchy.partition("|")
    name = name.strip().casefold()
    if separator and name in VIEWS and evidence.strip():
        return name, evidence.strip()
    return "", ""


def _cell_color(conventions: list[str], role: str) -> str:
    # Emit only a swatch. Never import another view or inscription into this one.
    for line in conventions:
        if re.match(rf"^(?:the )?(?:{role})\b", line, re.I):
            color = re.search(r"#[0-9a-f]{6}\b", line, re.I)
            if color:
                return color[0] + " "
    return ""


def _nerve_cell(art: str, scene: dict) -> list[str]:
    rules = []
    # The artist may say "nerve cells" without mentioning a soma. A beginner still
    # needs a whole view before the first close-up. Keep it out of isolated details.
    version = scene.get("illustration_version", ILLUSTRATION_VERSION)
    current = version >= 2
    whole = (
        current
        and scene.get("id") == "s01"
        and neuron_pair(scene.get("review_brief", ""))
        and not re.search(r"\b(?:close[- ]?up|magnified|enlarged|detail view)\b", art)
    )
    if whole:
        rules.append(
            "Wide view of two COMPLETE textbook neurons, both fully inside the frame. "
            "Show both cell bodies with visible nuclei and elaborate tree-like dendritic arbors. "
            "The sending axon ends beside a dendrite of the receiver. No cropped cells. "
            "At this scale omit microscopic contents."
        )
    if whole and version >= 3:
        rules.append(
            "Asymmetric junction: axon tip to branching dendrite. Orient the two neurons "
            "in series with both axons pointing the same way, never mirror images."
        )
    if (whole or re.search(r"\b(?:multipolar|soma|cell bod(?:y|ies))\b", art)) and not re.search(
        r"\b(?:sensory|unipolar|bipolar|pseudounipolar)\b", art
    ):
        rules.append(
            "Whole multipolar cell: irregular nucleated soma merging into asymmetrical, "
            "repeatedly branching tapered dendrites. One slender axon much longer than the "
            "soma runs continuously into delicate terminal branches with swollen tips."
        )
    junction = re.search(r"\b(?:synaptic|synapse|bouton|axon terminal|sending tip|cleft)\b", art)
    if not junction and not (
        current
        and re.search(r"\b(?:sending terminal|vesicles?|neurotransmitters?|gap|receptors?)\b", art)
    ):
        return rules
    colors = scene.get("visual_conventions", [])
    if current:
        colors = [re.sub(r"^subject:\s*", "", c, flags=re.I) for c in colors]
    sender_view = re.search(r"\b(?:send\w*|presynaptic|axon|bouton)\b", art)
    if version == 2 and re.search(r"\bterminal\b", art):
        sender_view = True
    if (not current or sender_view) and re.search(
        r"\b(?:receiver|receiving|postsynaptic|post-synaptic)\b", art
    ):
        sender = _cell_color(colors, r"sending|sender|presynaptic|pre-synaptic")
        receiver = _cell_color(colors, r"receiving|receiver|postsynaptic|post-synaptic")
        rules.append(
            f"Keep the {sender}sending axon tip continuous with its neck, facing the "
            f"{receiver}receiving membrane across a narrow visible white cleft. Never join the cells."
        )
    if (
        "calcium" in art
        and re.search(r"\b(?:influx|enter\w*|inward)\b", art)
        and (
            version < 3
            or sender_view
            and not re.search(
                r"\b(?:blocked|closed|prevents?|no|cannot|not)\b.{0,40}\b(?:entry|influx|enter\w*)\b",
                art,
            )
        )
    ):
        rules.append(
            "Calcium enters through a channel in the side wall of the terminal from the "
            "extracellular space, never down the axon."
        )
    action = art
    if version >= 3 and not whole:
        # This drawing's own explanation can carry the verb missing in an individual
        # component. Do not project later events from the lesson-wide conventions.
        action += " " + scene.get("visual_explanation", "").casefold()
        if (
            "receptor" in art
            and re.search(
                r"\b(?:ion flow|ions? (?:enter|pass|flow|moving)|open ion channel)", action
            )
            and not re.search(r"\b(?:blocked|closed|unbound|cannot|not|prevent\w*)\b", action)
        ):
            rules.append(
                "A channel is a pore through a protein embedded in a continuous patch of "
                "membrane, even when magnified. Show a passing ion inside the pore, separate "
                "from the messenger at the outer binding site."
            )
    vesicle = "vesicle" in art or (version >= 3 and "tiny sac" in art)
    if (
        vesicle
        and re.search(r"\bfus(?:e\w*|i\w*)\b", action)
        and (
            version < 3
            or not re.search(
                r"\b(?:unable|fail\w*|cannot|not|before|prevent\w*)\b.{0,40}\bfus", action
            )
        )
    ):
        rules.append(
            "The fusing vesicle is an omega-shaped pocket in the sending membrane, "
            "its mouth open toward the cleft. Intact vesicles stay inside."
        )
    # A spoken binding event can otherwise disappear, leaving only free dots.
    if "receptor" in art and re.search(r"neurotransmitter|messenger", art):
        action += " " + scene.get("narration", "").casefold()
        if re.search(
            r"\b(?:bind(?:s|ing)?|bound to|dock(?:s|ed|ing)?|attach(?:es|ed)? to)\b", action
        ) and not re.search(
            r"\b(?:unbound|blocked|empty pocket|cannot|never|not|no|before|fail\w*|prevent\w*)\b.{0,40}\b(?:bind\w*|dock\w*|attach\w*|bound)\b",
            action,
        ):
            rules.append(
                "Show binding at the receiver: a distinct receptor spans its membrane with a "
                "pocket facing the cleft. Seat a matching messenger visibly in that pocket, "
                "touching it and remaining outside the cell."
            )
    return rules


def _surface_ray(design: dict) -> str:
    """Recognize a plane water-to-air view from this board's English drawing evidence."""
    art = " ".join(
        [design["composition"], design.get("visual_hierarchy", "")]
        + [
            part
            for graphic in design["graphics"]
            for part in (
                graphic["description"],
                graphic.get("arrow_route", ""),
                *graphic.get("internal_details", []),
            )
            if part
        ]
    ).casefold()
    # Opening views often explicitly withhold the path until the next scene.
    visible = re.sub(r"\b(?:no|without|omit|hide|exclude) (?:\w+ ){0,3}(?:ray|beam)s?\b", "", art)
    if (
        re.search(r"\b(?:ray|beam)s?\b", visible)
        and re.search(r"\b(?:submerged|underwater|below the water)\b", art)
        and re.search(r"\b(?:waterline|water[ -]surface|surface of the water)\b", art)
        and re.search(r"\b(?:eye|viewer|observer)\b", art)
        and re.search(r"\b(?:above|air|shallower|flatter)\b", art)
        and not re.search(
            r"\b(?:reflec\w*|mirror|curved surface|prism|laser|ripples?|diver)\b", art
        )
        and not re.search(
            r"\b(?:underwater|submerged) (?:eye|observer|viewer)\b|"
            r"\b(?:eye|viewer|observer) (?:is )?(?:underwater|submerged|below|under |in the water)",
            art,
        )
    ):
        return art
    return ""


def align_surface_details(design: dict) -> None:
    """Repair a mirrored outgoing leg in an inset without moving its source or labels."""
    if not _surface_ray(design):
        return
    # A ray entering from lower left cannot emerge at upper left through a
    # horizontal plane interface. The same holds with left and right swapped.
    for graphic in design["graphics"]:
        description = graphic["description"]
        if not re.search(r"\bhorizontal\b", description, re.I):
            continue
        ray = re.search(
            r"\b(?:ray|beam) (?:arrives |enters |rises |comes )?from (?:the )?lower[ -]"
            r"(left|right)\b[^.]*?\b(?:leaves|emerges|continues|exits)\b"
            r"[^.]*?\bupper[ -](\1)\b",
            description,
            re.I,
        )
        if ray:
            side = "right" if ray[1].lower() == "left" else "left"
            graphic["description"] = description[: ray.start(2)] + side + description[ray.end(2) :]


def illustration_direction(scene: dict, design: dict) -> str:
    """Use internal English art descriptions also for lessons narrated in other languages."""
    art = " ".join(
        [design["composition"]]
        + [
            detail
            for g in design["graphics"]
            if g["kind"] == "illustration"
            for detail in (g["description"], *g.get("internal_details", []))
        ]
    ).casefold()
    # Focused questions can carry prose rules instead of a structured
    # introductory contract. Those stay in the director's brief.
    rules = (scene.get("quality_contract") or {}).get("relevant_subject_rules", [])
    subjects = {r.get("id") for r in rules if isinstance(r, dict)}
    view, _ = view_of(design.get("visual_hierarchy", ""))
    form = (
        VIEWS.get(view, "") if scene.get("illustration_version", ILLUSTRATION_VERSION) >= 4 else ""
    )
    neural_art = re.search(
        r"\b(?:neuron\w*|nerve cell|axon\w*|dendrit\w*|synap\w*|bouton\w*)\b", art
    )
    if scene.get("illustration_version", ILLUSTRATION_VERSION) >= 2:
        neural_art = neural_art or re.search(
            r"\b(?:nerve cells|receiving cell|sending terminal|neurotransmitters?|vesicles?|receptors?)\b",
            art,
        )
    extra = " " + form if form else ""
    if "neuron_compartment_topology" in subjects and neural_art:
        return " ".join([_PHYSICAL, *_nerve_cell(art, scene)]) + extra
    if "neural_network_layers_and_learning" in subjects:
        return (
            _ABSTRACT
            + " Align inputs, stages and outputs. Preserve the distinguishing features of the example at each stage."
        ) + extra
    if re.search(
        r"\b(?:charts?|histogram|coordinate axes|number line|fractions?|equations?|bar graph)\b",
        art,
    ):
        return _ABSTRACT + " Keep comparison units and baselines identical." + extra
    if re.search(r"\b(?:circuit|switch)\b", art) and re.search(r"\b(?:wires?|battery|bulb)\b", art):
        return (
            _PHYSICAL
            + " Trace the conductor through the actual contacts. Preserve every specified break. No bypass wire."
        ) + extra
    if scene.get("illustration_version", ILLUSTRATION_VERSION) >= 11 and (
        surface := _surface_ray(design)
    ):
        path = (
            " Trace the actual light in joined straight segments. Start exactly at the "
            "submerged point, well below the waterline. At the surface continue toward "
            "the eye, flatter in air, keeping the same horizontal direction in every view. "
            "Keep any enlargement oriented like the full diagram."
        )
        if re.search(r"\b(?:apparent|phantom|virtual|backward\w*|back[- ]?trac\w*)\b", surface):
            path += (
                " Extend the air segment straight backward from that crossing into the water "
                "as a dashed line without an arrow. Mark the apparent point on it BELOW the "
                "waterline and above the real point. Keep the real object solid and intact."
            )
        return _PHYSICAL + path + extra
    if re.search(r"\b(?:light rays?|incident ray|refracted ray|reflected ray)\b", art):
        return (
            _PHYSICAL
            + " Trace each ray in straight segments within uniform media. Change direction at the stated interface or scattering point."
        ) + extra
    if form:
        if view == "structure":
            return _PHYSICAL + " " + _ABSTRACT + extra
        return (
            "For physical subjects preserve actual proportions, contacts and openings. "
            + _ABSTRACT
            + extra
        )
    return _PHYSICAL + " " + _ABSTRACT
