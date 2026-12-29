"""Anchor a single board edit to the verified pixels and factual findings."""

import hashlib
import re

from .projection import caption_anchor, prompt_bytes, punctuation_guidance, visible_graphic


def edit_prompt(board, feedback, original, *, prior=False):
    if (
        hashlib.sha256(original).hexdigest() != feedback["source_sha256"]
        or not feedback["findings"]
    ):
        raise ValueError("Missing matching artwork evidence")
    design = board["design"]
    graphics = design["graphics"]
    elements = {e["id"]: e for e in design["texts"] + graphics}
    # An extra mark cites the nearest valid element only as a location anchor.
    # Several removals can share that anchor, even alongside a genuine repair.
    findings = sorted(feedback["findings"], key=lambda f: f["element_id"])
    extra_prefix = "Unexpected mark "
    affected = {f["element_id"] for f in findings if not f["observed"].startswith(extra_prefix)}

    def location(key):
        box = elements[key]["bounds"]
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        return ("upper" if y < 335 else "lower" if y > 610 else "middle") + (
            " left" if x < 375 else " right" if x > 625 else " center"
        )

    # A reviewer may refer to a caption by its internal id. A position is a
    # useful anchor for artwork but never a replacement for literal lettering.
    keys = [
        name
        for name in sorted(elements, key=len, reverse=True)
        if "_" in name or any(c.isdigit() for c in name)
    ]
    references = (
        re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, keys)) + r")(?!\w)") if keys else None
    )

    def visible(description):
        if prior:
            for name in keys:
                description = re.sub(
                    rf"(?<!\w){re.escape(name)}(?!\w)", location(name), description
                )
            return description
        if not references:
            return description

        # Substitute once, so a genuine formula like CO2 cannot itself be
        # reinterpreted as another element identifier.
        def resolve(match):
            name = match.group()
            return elements[name].get("text") or location(name)

        return references.sub(resolve, description)

    changes, captions, notes = [], [], []
    for finding in findings:
        key, evidence = finding["element_id"], finding["observed"]
        item, placement = elements[key], location(key)
        observed, *extra = evidence.splitlines()
        notes.extend(extra)
        if observed.startswith(extra_prefix):
            removal = finding["expected"]
            if not removal.startswith("Remove only "):
                raise ValueError("Missing targeted removal instruction")
            detail = observed.removeprefix(extra_prefix)
            if "text" in item:
                # Quote the original only once, where it must remain.
                detail = detail.replace(f"“{item['text']}” ", "")
            changes.append(f"Erase the {visible(detail)} to plain white. {visible(removal)}")
        elif "text" in item:
            anchor, relation = caption_anchor(item, graphics)
            if item.get("embedded_in") in elements:
                host = elements[item["embedded_in"]]
                placement += " inside the flat fill of the " + visible_graphic(
                    host, design, anchor=True
                )
            elif anchor and anchor["id"] not in affected:
                name = visible_graphic(anchor, design, anchor=True)
                if relation:
                    placement += f" on white {relation} the {name} with a clear gap"
                else:
                    placement += " on white with a clear gap from the " + name
            if re.search(
                r"\b(missing|absent|omitted|not (?:drawn|painted|present|visible|shown))\b",
                observed,
                re.I,
            ):
                captions.append({"position": placement, "text": item["text"]})
            else:
                changes.append(
                    f"In the {placement}, replace the incorrect lettering in place with “{item['text']}”."
                )
        elif "area_fraction" in finding:
            changes.append(
                f"In the {placement} change only the colored area inside the existing outline. "
                f"{visible(finding['expected'])} Do not print measurements, instructions or extra labels."
            )
        elif observed.lower().startswith("wrong relationship"):
            correction = re.sub(
                rf"^wrong relationship\s+{re.escape(key)}\b\W*", "", observed, flags=re.I
            )
            changes.append(
                f"In the {placement} correct this existing drawing in place. "
                f"Keep one instance of {visible_graphic(item, design)}. {visible(correction)}"
            )
        else:
            changes.append(
                f"In the {placement} restore this object once. Draw {visible_graphic(item, design)}."
            )
    for note in dict.fromkeys(notes):
        if note.lower().startswith("wrong relationship"):
            changes.append("Correct this drawing error: " + visible(note))
        elif re.search(
            r"\b(extra|additional|duplicate[ds]?|unwanted|stray|spurious)\b", note, re.I
        ):
            detail = re.split(
                r"\s+without (?:corresponding|matching|a matching)\b", note, flags=re.I
            )[0]
            detail = re.sub(r"""["“']?\?+["”']?""", "punctuation", detail)
            detail = re.sub(r'["“](UP|DOWN|LEFT|RIGHT)["”]', lambda m: m[1].lower(), detail)
            changes.append(
                "Erase these unwanted additions completely and leave white space there: "
                + visible(detail).rstrip(".")
                + "."
            )
    prompt = {
        "edit": "Make these precise corrections to the supplied 16:9 whiteboard. Return one complete image. "
        "Keep all other artwork, lettering, spacing, title and positions exactly as in the reference. "
        "Match the original silhouettes, flat colors and black marker outlines. Keep clear white "
        "gaps between separate objects and around standalone lettering. Do not print quotation marks."
        + punctuation_guidance(design),
    }
    if any(g["kind"] in {"arrow", "leader_line"} for g in graphics):
        prompt["edit"] += " Preserve unaffected connectors and the clear space at their ends."
    if captions:
        prompt["edit"] += (
            " Add each missing caption once, hand-lettering only its text value in black."
        )
        prompt["missing_captions"] = captions
    if not prior and any("wrong relationship" in f["observed"].lower() for f in findings):
        prompt["edit"] += (
            " Only allowed_text entries may be painted as lettering. Preserve each once. "
            "Positions, colors and instructions are never labels."
        )
        prompt["allowed_text"] = [t["text"] for t in design["texts"]]
    if changes:
        prompt["changes"] = " ".join(dict.fromkeys(changes))
    return prompt_bytes(prompt)
