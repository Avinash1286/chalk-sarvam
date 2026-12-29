"""Structured schema and Pruna scene projections."""

import json
import re

from .illustration import view_of


def _strict_schema(node: dict) -> dict:
    """Project Pydantic schemas onto the strict decoding subset.

    Preserve optional fields, references, enums and numeric bounds. String and array
    constraints still guide the model and are enforced by the application after decoding.
    """
    result = node.copy()
    result.pop("default", None)
    hints = [
        f"{key}={result.pop(key)}"
        for key in ("pattern", "format", "minLength", "maxLength", "minItems", "maxItems")
        if key in result
    ]
    if hints:
        result["description"] = " ".join([result.get("description", ""), *hints]).strip()
    for key in ("properties", "$defs"):
        if key in node:
            result[key] = {name: _strict_schema(child) for name, child in node[key].items()}
    if node.get("type") == "object":
        result["additionalProperties"] = False
    if "items" in node:
        result["items"] = _strict_schema(node["items"])
    if "anyOf" in node:
        result["anyOf"] = [_strict_schema(child) for child in node["anyOf"]]
    return result


def prompt_bytes(prompt: dict) -> bytes:
    return json.dumps(prompt, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


# Direction plans use a normalized canvas. Short layout tokens (especially
# capitalized directions) can otherwise turn into lettering in P-Image-2.
_NUMBER = r"\d+(?:\.\d+)?"
_AXIS = rf"\b[xy]\s*=?\s*{_NUMBER}(?:\s*(?:\.\.|[-–])\s*{_NUMBER})?"
_PAIR = rf"\(\s*(?:x\s*=?\s*)?{_NUMBER}\s*,\s*(?:y\s*=?\s*)?{_NUMBER}\s*\)"
_POSITION = re.compile(
    rf"(?:\b(?:centered\s+)?at\s+)?(?:{_PAIR}|{_AXIS}(?:\s+and\s+{_NUMBER})?"
    rf"(?:\s+(?:and|on)\s+{_AXIS})?)",
    re.I,
)
_MEASURE = re.compile(
    rf"(?:only\s+)?(?:>=|≥|~)?{_NUMBER}(?:\s*(?:to|[-–])\s*{_NUMBER})?[- ]*(?:u|units?|px)\b"
    r"(?:\s+(?:long|tall|wide|thick))?",
    re.I,
)
_DIRECTION = (
    r"(?:left-to-right|right-to-left|(?:up|down)-(?:left|right)|(?:up|down|left|right)(?:wards?)?)"
)
_HEX = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
# Use the director's standard swatches as anchors. P-Image-2 can paint a
# literal hex token on the subject when its internal prompt enhancer runs.
_COLORS = {
    "080808": "black",
    "424750": "charcoal",
    "808080": "gray",
    "D6DBE2": "light gray",
    "FFFFFF": "white",
    "B08968": "warm brown",
    "7A4728": "brown",
    "D9B26B": "golden tan",
    "EBC99A": "tan",
    "FFD1B3": "peach",
    "F7C948": "amber",
    "FFEE88": "pale yellow",
    "FFDD00": "yellow",
    "FF841B": "orange",
    "FF0000": "red",
    "F68E8E": "coral",
    "F27474": "coral",
    "F5A0B4": "pink",
    "FF43AF": "hot pink",
    "FF00FF": "magenta",
    "CBB5FF": "lavender",
    "C38AEF": "lilac",
    "9221D4": "purple",
    "341767": "deep violet",
    "9ED2FF": "sky blue",
    "48BDF4": "bright blue",
    "0079D9": "blue",
    "153C72": "navy",
    "0000FF": "blue",
    "00FFFF": "cyan",
    "8BE0C8": "pastel teal",
    "008786": "teal",
    "8CE09C": "light green",
    "00FF00": "bright green",
    "27894B": "green",
    "B4D95B": "lime green",
    "6E873C": "olive green",
}
_SWATCHES = {bytes.fromhex(code): name for code, name in _COLORS.items()}


def _named_colors(value: str) -> str:
    def nearest(match):
        code = match[1]
        rgb = bytes.fromhex(code if len(code) == 6 else "".join(c * 2 for c in code))
        swatch = min(
            _SWATCHES, key=lambda p: sum((x - y) ** 2 for x, y in zip(p, rgb, strict=True))
        )
        return _SWATCHES[swatch]

    return _HEX.sub(nearest, value)


def _arrow_tip(item: dict, design: dict) -> str:
    """Prefer explicit motion. An object's 'left edge' is not an arrow direction."""
    route = item["arrow_route"].lower()
    instruction = route + " " + item["description"].lower()
    if re.search(
        r"\b(?:no arrowhead|headless|double[- ]headed|two[- ]headed|bidirectional|both ends|two arrowheads)\b",
        instruction,
    ):
        return ""
    if item["kind"] != "arrow" and not re.search(r"\b(?:arrow|arrowhead)\b", instruction):
        return ""
    motion = re.search(
        rf"\b(?:pointing|points|straight|diagonally)\s+({_DIRECTION})\b", instruction
    )
    motion = motion or re.search(
        r"\b(left-to-right|right-to-left|(?:up|down)-(?:left|right))\b", route
    )
    if motion:
        return re.sub(r"wards?$", "", motion[1].split("-to-")[-1])
    if "freestanding" in route:
        return ""
    boxes = {obj["id"]: obj["bounds"] for obj in design["graphics"] + design["texts"]}
    start, end = boxes.get(item.get("source_id")), boxes.get(item.get("destination_id"))
    if not start or not end:
        return ""
    # Infer an end only when the complete boxes are separated on that axis.
    sides = []
    for axis, size, forward, back in (
        ("y", "height", "down", "up"),
        ("x", "width", "right", "left"),
    ):
        if start[axis] + start[size] <= end[axis]:
            sides.append(forward)
        elif end[axis] + end[size] <= start[axis]:
            sides.append(back)
    return "-".join(sides)


def _connector_detail(
    description: str,
    route: str,
    source: str,
    destination: str,
    kind: str,
    *,
    tip: str | None = None,
) -> str:
    """Describe a single connector. Never append the tail/tip drafting instructions."""
    if not route or kind == "illustration":
        return description
    route = route.lower()
    details = []
    # Prefer an explicit direction of motion over the position of the tail.
    direction = re.search(
        rf"\b(?:pointing|tip|end)\s+(?:on the )?({_DIRECTION})\b", route
    ) or re.search(rf"\b({_DIRECTION})\b", route.partition("tail")[0])
    if (
        tip is None
        and direction
        and not re.search(rf"\b{direction[1]}(?:wards?)?\b", description, re.I)
    ):
        details.append({"up": "upward", "down": "downward"}.get(direction[1], direction[1]))
    if (
        source
        and destination
        and source != destination
        and "freestanding" not in route
        and not re.search(
            r"\b(?:from|towards?|into|between|linking|connecting)\b", description, re.I
        )
    ):
        details.append(f"from {source} toward {destination}")
    if "no arrowhead" in route and "no arrowhead" not in description.lower():
        details.append("no arrowhead")
    elif tip:
        end = tip.replace("up", "upper").replace("down", "lower")
        details.append(f"single arrowhead at the {end} end")
    elif (
        tip is None
        and kind == "arrow"
        and "no arrowhead" not in route
        and "arrowhead" not in description.lower()
    ):
        for motion, tip in (("left-to-right", "right"), ("right-to-left", "left")):
            if motion in description.lower() or motion in route:
                details.append(f"single arrowhead at the {tip} end")
                break
    if details:
        description += ", " + ", ".join(details)
    return description


def _position(item):
    box = item["bounds"]
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    column = ("left", "mid-left", "center", "mid-right", "right")[min(4, int(x / 200))]
    return ("upper " if y < 390 else "lower " if y > 610 else "") + column


def caption_anchor(
    label: dict, graphics: list[dict], *, aligned_columns: bool = False
) -> tuple[dict | None, str]:
    """Resolve only same-cue captions, using an unambiguous row or column of ink."""
    if label.get("relative_size") == "title" or not label.get("beat_id"):
        return None, ""
    peers = [item for item in graphics if item.get("beat_id") == label["beat_id"]]
    box = label["bounds"]
    left, top = box["x"], box["y"]
    right, bottom = left + box["width"], top + box["height"]
    targets = []
    for item in peers:
        host = item["bounds"]
        x, y = host["x"], host["y"]
        end_x, end_y = x + host["width"], y + host["height"]
        if left < end_x and right > x and (top >= end_y or bottom <= y):
            targets.append((item, "below" if top >= end_y else "above"))
        elif top < end_y and bottom > y and (left >= end_x or right <= x):
            targets.append((item, "to the right of" if left >= end_x else "to the left of"))
    if len(targets) == 1:
        return targets[0]
    if aligned_columns and len(targets) > 1:
        # A panorama above a row of details intersects every column. Bind a
        # caption only when both centers agree on one drawing on its own cue.
        aligned = []
        for obj, relation in targets:
            frame = obj["bounds"]
            if (
                relation in {"above", "below"}
                and obj.get("kind") == "illustration"
                and left < frame["x"] + frame["width"] / 2 < right
                and frame["x"] < (left + right) / 2 < frame["x"] + frame["width"]
            ):
                aligned.append((obj, relation))
        if len(aligned) == 1:
            return aligned[0]
    return (peers[0] if len(peers) == 1 else None), ""


_TIMING_REFERENCE = re.compile(
    r"\b(?:(?:on|at|from|during)\s+)?(?:the\s+)?(?:first\s+reveal|"
    r"(?:fully\s+)?revealed(?:\s+at the same bounds)?|"
    r"(?:scene|cue|beat)\s*[bs]?\d+|(?-i:[bs]\d{1,2})(?:\s+hook)?)\b",
    re.I,
)


def _clean(value, names):
    value = _named_colors(value)
    for name in sorted(names, key=len, reverse=True):
        if "_" in name or any(c.isdigit() for c in name):
            value = re.sub(r"\b" + re.escape(name) + r"\b", names[name], value)
    value = _TIMING_REFERENCE.sub("", value)
    value = _POSITION.sub("", value)
    value = _MEASURE.sub("", value)
    value = re.sub(r"\(\s*\)", "", value)
    value = re.sub(r"\(\s*,\s*", "(", value)
    value = re.sub(r"\s+([.,:;])", r"\1", value)
    value = re.sub(
        rf"\b(?:{_DIRECTION}|top|bottom|upper|lower)\b", lambda m: m[0].lower(), value, flags=re.I
    )
    return " ".join(value.split()).strip(" .,")


# Only the typography inventory may supply literal lettering. Details are
# drawing instructions, sometimes interspersed with private drafting notes.
_DRAFT = re.compile(
    r"""["“”‘\x60\[\]{}_]|(?<!\w)'[^']+'|\b(?:(?-i:[bs]\d+)|ids?|beats?|cues?|scenes?|narration|spoken|"""
    r"reveal\w*|timing|animation|renderer|selectors?|masks?|"
    r"coordinates?(?!\s+(?:axes|axis|plane|system|grid)\b)|bounds|"
    r"checklist|verify|ensure|check that|prompt|labels?|captions?|text|"
    r"lettering|print\w*|write|reads?|spelling|words?)\b|\b\d+\s*pixels?\s+(?:wide|high|tall|thick)\b|"
    r"\b\d+\s*[×x]\s*\d+\b(?!\s+(?:grid|array|matrix)\b)",
    re.I,
)
_QUOTED_NOTE = re.compile(r""""[^"]*"|“[^”]*”|‘[^’]*’|(?<!\w)'[^']+'|\[[^\]]*\]|\{[^}]*\}""")


def _visual_phrases(value, names, lettering, *, layout=False):
    """Retain shapes and relationships independently of adjacent production notes."""
    value = re.sub(rf"\bfrom\s+{_AXIS}\s+to\s+{_AXIS}", "", value, flags=re.I)
    value = re.sub(r"\b\d+(?:\.\d+)?[- ](?:px|units?)\b", "", value, flags=re.I)
    # Mark a quoted inscription or drafting array as a single excluded
    # clause before splitting. Its punctuation must not expose extra text
    # or cause an adjacent description of the subject to disappear.
    value = _QUOTED_NOTE.sub("_", value)
    for sentence in re.split(r"[;\n]+|\.(?=\s)", value):
        # A final caption note should not discard a whole comparison. Strip coordinates
        # before separating clauses so the comma in a point cannot expose a number.
        sentence = _clean(sentence, names)
        if re.search(r"""["“”\[\]{}]|(?<!\w)'[^']+'""", sentence):
            continue
        parts = []
        for clause in re.split(r",\s+", sentence):
            if not clause or _DRAFT.search(clause):
                continue
            if layout and re.search(
                r"\b(?:arrows?|connectors?|leader lines?|arrowheads?)\b", clause, re.I
            ):
                continue
            if any(re.search(rf"(?<!\w){re.escape(label)}(?!\w)", clause) for label in lettering):
                continue
            parts.append(clause)
        if parts:
            yield ", ".join(parts)


def _illustration_prose(value, lettering):
    """Let the exact text inventory, not a description, supply each inscription."""
    for label in sorted(lettering, key=len, reverse=True):
        literal = re.escape(label)
        # Director prose can start with an inventory heading ("WET TOWEL: ...").
        # A repeated all-caps noun elsewhere should describe the object in prose.
        value = re.sub(rf"^\s*{literal}\s*:\s*(?=\S)", "", value)
        value = re.sub(rf"""["“']{literal}["”']""", "the caption", value)
        value = re.sub(
            rf"""\b(?i:label(?:ed|led)?|caption(?:ed)?|reads?|says?|text)\s*[:=]?\s+{literal}(?!\w)""",
            "the caption",
            value,
        )
        if re.fullmatch(r"[A-Z]{2,}(?:[ -][A-Z]+)*", label):
            value = re.sub(rf"(?<!\w){literal}(?!\w)", label.lower(), value)
    if any("?" in label for label in lettering):
        # A "question bubble" may be enhanced into a second punctuation
        # symbol beside the already complete question. Describe its shape.
        value = re.sub(
            r"\bquestion(?:[ -]mark)?\s+(bubble|balloon)\b", r"thought \1", value, flags=re.I
        )
        value = re.sub(
            r"\s+(?:with|containing)\s+(?:a |one )?(?:question[ -]mark\b|\?)", "", value, flags=re.I
        )
        value = re.sub(r"\bquestion[ -]marks?\b|\?+", "punctuation", value, flags=re.I)
    return value


def punctuation_guidance(design):
    """Apply the same punctuation rule to initial and restored captions."""
    questions = [item["text"] for item in design["texts"] if "?" in item["text"]]
    if not questions:
        return ""
    if any(text.strip() == "?" for text in questions):
        return " Paint punctuation only at its listed positions, once at each position."
    return " Keep final punctuation attached to its phrase. Leave the surrounding white space unmarked."


def visible_graphic(item: dict, design: dict, *, anchor: bool = False, version: int = 0) -> str:
    """Describe one visible object identically for generation and targeted restoration."""
    names = {obj["id"]: _position(obj) for obj in design["graphics"] + design["texts"]}
    lettering = [t["text"] for t in design["texts"]]
    description = _illustration_prose(item["description"], lettering)
    if anchor:
        return re.sub(r"^(?:a|an|the)\s+", "", _clean(description, names), flags=re.I)
    text = _connector_detail(
        _clean(description, names),
        item.get("arrow_route", ""),
        names.get(item.get("source_id"), ""),
        names.get(item.get("destination_id"), ""),
        item["kind"],
        tip=_arrow_tip(item, design) if version >= 9 and item.get("arrow_route") else None,
    )
    if version >= 10 and item["kind"] == "arrow" and item.get("arrow_route"):
        # Keep named endpoints from the route even when the description only
        # said "toward". Project no internal IDs, coordinates or layout tokens.
        endpoint = re.search(
            r"\barrowhead at (?:the )?([a-z]+(?: [a-z]+){0,2}['’]s (?:left|right|upper|lower) (?:edge|side))\b",
            item["arrow_route"].lower(),
        )
        if endpoint and "single arrowhead" in text and endpoint[1] not in text.lower():
            text += f". Stop just short of the {endpoint[1]}, leaving a sliver of white"
    color = _named_colors(item["fill_color"])
    if not re.search(r"\b" + re.escape(color) + r"\b", text.replace("-", " "), re.I):
        text += f", {color} fill"
    for detail in item.get("internal_details", []):
        detail = _illustration_prose(detail, lettering)
        for phrase in _visual_phrases(detail, names, lettering):
            if "punctuation" in phrase.casefold() and any("?" in label for label in lettering):
                continue
            if phrase.casefold() not in text.casefold():
                text += ". " + phrase
    return text


_TEXTBOOK = (
    "Use textbook illustrations. Draw the physical subject itself, recognizable by its silhouette, "
    "proportions, orientation and defining internal features. Keep connected parts continuous at "
    "their true attachment points. Preserve specified openings, boundaries and layers. For abstract "
    "diagrams follow the stated conventions, symbols, counts and relationships exactly."
)


# A director can describe writing as a shape and then supply its exact words
# separately. Giving both instructions to the artist creates a second copy.
_INSCRIPTION = re.compile(
    r"\b(?:lines? of (?:handwriting|text|lettering)|(?:text|handwritten) lines?|"
    r"words? (?:inside|printed inside|written inside)|"
    r"sentence(?: line)? (?:on white|written|printed)|row of words)\b",
    re.I,
)
_PLACEHOLDER = re.compile(
    r"^(?:one |two |three |a |short |horizontal |stacked )*(?:sentence lines?|"
    r"(?:handwritten |text )?lines? of (?:handwriting|text|lettering))\b",
    re.I,
)


def lettering_hosts(elements, labels):
    """Bind a single inscription to one explicit text carrier on the same reveal."""
    hosts = {}
    for graphic in elements:
        if graphic.get("kind") != "illustration" or not _INSCRIPTION.search(
            graphic.get("description", "")
        ):
            continue
        beat = graphic.get("beat_id")
        if not beat:
            continue
        same = [t for t in labels if t.get("beat_id") == beat]
        if len(same) != 1 or same[0].get("embedded_in"):
            continue
        label = same[0]
        # A road sign may say one thing and have an explanatory caption
        # outside it. Never repurpose a different inscription or blank prop.
        description = graphic["description"]
        if re.search(
            r"\b(?:no|without|blank|unlettered)\b[^.;]{0,18}(?:lines?|words?|text)\b",
            description,
            re.I,
        ):
            continue
        if any(
            q[1:-1].strip(" .").casefold() not in label["text"].casefold()
            for q in _QUOTED_NOTE.findall(description)
        ):
            continue
        peers = [
            el for el in elements if el.get("beat_id") == beat and el["kind"] == "illustration"
        ]
        if caption_anchor(label, peers)[0] is graphic:
            hosts[label["id"]] = graphic["id"]
    return hosts


def _blank_rules(item, labels):
    """Unspecified lines of writing are schematic strokes. Never invent an example."""
    description = item["description"]
    if not (
        item["kind"] == "illustration"
        and _PLACEHOLDER.match(description)
        and _INSCRIPTION.search(description)
        and not _QUOTED_NOTE.search(description)
        and not any(
            label.get("beat_id") == item.get("beat_id") or label.get("embedded_in") == item["id"]
            for label in labels
        )
    ):
        return item
    # Keep the director's number, orientation, gaps and relative lengths.
    shape = re.sub(
        r"\b(?:sentence lines?|(?:handwritten |text )?lines? of (?:handwriting|text|lettering))\b",
        lambda match: (
            "plain black strokes" if "lines" in match[0].lower() else "plain black stroke"
        ),
        description,
        flags=re.I,
    )
    shape = re.sub(r"\b(?:written|printed)\b", "drawn", shape, flags=re.I)
    shape = re.sub(
        r"\b(?:where|for) (?:a )?(?:linking )?word (?:would sit|goes)\b", "", shape, flags=re.I
    )
    return dict(item, description=shape + " Leave these strokes unlettered.")


def compact_board(prompt: dict) -> dict:
    """Project the director's complete board onto P-Image-2's shorter text input.

    Keep typed labels and positional artwork. Exclude internal beat IDs,
    redundant inventories, renderer instructions and editorial checklists.
    """
    if "elements" not in prompt or "typography" not in prompt:
        return prompt
    typography = prompt["typography"]
    heading = typography["main_heading"]

    # Identifiers in a graphic array were being painted as a second row of
    # captions. Keep the numeric plan on disk and describe each item once.
    elements = prompt["elements"]
    labels = [t for t in typography["painted_text"] if t["id"] != heading["element_id"]]

    design = {"graphics": elements, "texts": typography["painted_text"]}
    names = {item["id"]: _position(item) for item in elements + design["texts"]}

    # Place a caption with its drawing when the director made that relationship
    # unambiguous. A shared cue can contain several drawings and a separate
    # takeaway, so do not infer a host solely from the closest coordinates.
    version = prompt.get("visual_style", {}).get("illustration_version", 0)
    literal = version >= 5
    inscriptions = lettering_hosts(elements, labels) if literal else {}
    if literal:
        elements = [_blank_rules(item, labels) for item in elements]
    grouped = {item["id"]: [] for item in elements}
    standalone = []
    for item in labels:
        host = item.get("embedded_in")
        caption = f"{_position(item)} caption “{item['text']}”."
        if host in grouped:
            grouped[host].append(
                f"Inside this drawing print “{item['text']}” at {_position(item)} on the flat fill, "
                "clear of the outline."
            )
            continue
        if item["id"] in inscriptions:
            grouped[inscriptions[item["id"]]].append(
                f"The writing just described is exactly “{item['text']}” once. "
                "Keep the surrounding space blank."
            )
            continue
        owner, relation = caption_anchor(item, elements, aligned_columns=version >= 10)
        if owner and relation:
            caption = f"At {_position(item)}, {relation} this drawing on white, print “{item['text']}” once."
            if version >= 10:
                caption = f"Only {relation} this drawing, on white, print “{item['text']}” once."
        if owner:
            grouped[owner["id"]].append(caption)
        else:
            standalone.append(caption)

    # Prompt enhancement can invent links if we mention connectors on a board
    # that contains none. State the actual negative space in that case.
    connectors = [e for e in elements if e["kind"] in {"arrow", "leader_line"}]
    spacing = "Draw only the listed items. Separate independent illustrations with white space."
    if connectors:
        spacing += (
            " Draw each listed connection once. Leave clear white gaps at both ends of each "
            "connector. Leave every other gap empty."
        )
    else:
        spacing += " Leave the gaps completely blank and white."
    separate = {e["beat_id"] for e in elements if e.get("beat_id")}
    if len(separate) > 1:
        spacing += (
            " Fit each separately listed detail in its own open space within or beside its "
            "subject. Preserve the main outline. Leave a continuous strip of white between "
            "neighboring drawings."
        )
    # Older frozen boards must project to the same bytes on a resumed run.
    structure = prompt.get("visual_style", {}).get("structure")
    if version >= 9:
        spacing = (
            "Draw only listed items. Leave an unbroken band of white between independent "
            "silhouettes. Preserve true gaps and physical contact within each subject."
        )
        if connectors:
            spacing += (
                " Route each listed connector once through clear white space, away from lettering."
            )
    elif structure:
        spacing = "Draw only the listed items. " + prompt["composition"]["spacing"]
        if connectors:
            spacing += " Draw each listed connector once, leaving its ends clear of outlines."
    if any(not t.get("embedded_in") for t in labels):
        if version >= 10:
            spacing += (
                " Give each standalone caption its own clear white space. Keep letters large and legible. "
                "Use one line per caption, with white between rows. A second view of an object "
                "never inherits its caption. Leave unlabeled views blank of text."
            )
        elif version >= 9:
            spacing += (
                " Give each standalone caption its own clear white space at its stated position. "
                "Keep letters large and legible, one line per caption with white between rows. "
                "Include even similar captions."
            )
        elif version >= 8:
            spacing += (
                " Give each standalone caption its own clear white space. Keep letters large "
                "and legible, separate from all lines. Include even similar captions."
            )
        else:
            spacing += " Set standalone captions on white with a clear gap from the drawing."
    # Repeat only the subject of a new view. A detail drawn inside "the
    # same" object must not trigger a second complete drawing of its host.
    illustrations = [e for e in elements if e["kind"] == "illustration"]
    if len(illustrations) > 1 and any(
        re.search(
            r"^\s*(?:the same|another|a second)\b|\b(?:shown|drawn|appears?) again\b",
            e["description"],
            re.I,
        )
        for e in illustrations
    ):
        spacing += (
            " Only for separately listed whole views of the same object, draw a complete copy "
            "at each position. Show those states together, separated by white space."
        )
        spacing += (
            " Match the object's silhouette, colors and identifying marks across those "
            "views except for the stated change."
        )
    lettering = [t["text"] for t in design["texts"]]
    lettering_rule = (
        "Letter each quoted phrase once at its stated position in bold black handwriting. "
        "Preserve spelling, case and symbols." + punctuation_guidance(design)
    )
    if version >= 10:
        lettering_rule += f" Exactly {len(lettering)} text placements in total including the title."
    # Project the focal relationship, excluding inscriptions and private metadata.
    if structure and version >= 4:
        _, evidence = view_of(prompt["composition"].get("visual_hierarchy", ""))
        if evidence and (version >= 6 or len(evidence) <= 360):
            focus = ". ".join(
                _visual_phrases(
                    _illustration_prose(evidence, lettering), names, lettering, layout=True
                )
            )
            if focus and "|" not in focus:
                structure = f"{structure} Focal relationship: {focus.rstrip('.')}."
    finish = "No shadows, frames or watermark."
    if version >= 7:
        finish = "No decorative drop shadows, frames or watermark."
        if any(re.search(r"\bshadows?\b", g["description"], re.I) for g in illustrations):
            finish += (
                " Draw each specified cast shadow as the object's projected silhouette "
                "on the receiving surface, consistent with the light source."
            )
            if version >= 8:
                finish += " Match its distinctive contours and gaps at the projected scale."
                if any(re.search(r"\brays?\b", g["description"], re.I) for g in elements):
                    finish += (
                        " Stop blocked rays at first contact with the opaque object. "
                        "Grazing rays continue straight to the matching shadow edges."
                    )
        if len(illustrations) > 1:
            spacing += (
                " In paired views keep shared landmarks and scale fixed. Show motion by "
                "placing the changing object at its specified distinct positions."
            )
    lines = [
        "One flat 2D landscape whiteboard, pure white, thick rounded black marker lines, pastel fills. "
        f"{_named_colors(structure) if structure else _TEXTBOOK} {spacing} {finish} "
        f"{lettering_rule} "
        "Omit quotation marks and all other words.",
        f"Large title at {_named_colors(heading['position'])} “{heading['text']}”.",
    ]
    if heading.get("alignment") == "center":
        lines.append(
            "Center the title on the full canvas. Leave equal white margins from the first "
            "and last painted letters to the left and right edges, independent of the drawings below."
        )
    # The composition supplies the director's visual idea (e.g. mirrored
    # comparison or cycle) beyond the individual objects' coarse positions.
    layout = prompt.get("composition", {})
    layout = layout.get("description", "") if isinstance(layout, dict) else ""
    layout = re.sub(r"\b\d+-beat\s+", "", layout, flags=re.I)
    # Reading order and draft layout often use arrows as shorthand. The
    # individual connector inventory already carries every approved route.
    layout = re.sub(r"(?:-+>|<-+|=>|[→←↔⇒])", ", ", layout)
    layout = ". ".join(
        _visual_phrases(_illustration_prose(layout, lettering), names, lettering, layout=True)
    )
    if layout:
        lines.append(f"Layout: {layout}.")
    for item in elements:
        text = visible_graphic(item, design, version=version)
        lines.append(f"{_position(item)} {text}.")
        lines.extend(grouped[item["id"]])
    return {"composition": " ".join([*lines, *standalone])}
