"""Compact provider replies for the same joint director used by the real worker."""

import json


def direction(plan, phrases, drawings, *, caption=None):
    """Supply the two cues and leave all derived IDs to the real direction expander."""
    assert len(phrases) == len(drawings) == 2
    heading = plan["title"].upper()
    graphics, beats = [], []
    for n, (line, (description, color, bounds)) in enumerate(
        zip(phrases, drawings, strict=True), 1
    ):
        beat = f"b{n}"
        beats.append(
            {
                "id": beat,
                "phrase": " ".join(line.split()[:4]),
                "illustration": description,
            }
        )
        graphics.append(
            {
                "id": f"part{n}",
                "beat_id": beat,
                "kind": "illustration",
                "bounds": dict(zip(("x", "y", "width", "height"), bounds, strict=True)),
                "description": description,
                "fill_color": color,
                "internal_details": ["Flat interior with a distinct dark outline."],
                "source_id": "",
                "destination_id": "",
                "arrow_route": "",
            }
        )
    texts = [
        {
            "id": "heading",
            "text": heading,
            "beat_id": "title",
            "bounds": {"x": 140, "y": 45, "width": 720, "height": 90},
            "alignment": "center",
            "relative_size": "title",
            "embedded_in": "",
        }
    ]
    if caption:
        texts.append(
            {
                "id": "conclusion",
                "text": caption,
                "beat_id": "b2",
                "bounds": {"x": 685, "y": 700, "width": 225, "height": 85},
                "alignment": "center",
                "relative_size": "label",
                "embedded_in": "",
            }
        )
    return {
        "scene": {
            "narration": " ".join(phrases),
            "visual_explanation": plan["visual_topology"],
            "accuracy_constraints": [plan["micro_idea"]],
            "hold_beat_id": "b2",
            "beats": beats,
            "claims_risk": plan["claims_risk"],
        },
        "design": {
            "master_prompt": f"On a white board put the heading {heading} above the drawings. "
            + " ".join(g["description"] for g in graphics),
            "composition": plan["visual_topology"],
            "graphics": graphics,
            "texts": texts,
            "layout_constraints": ["Separate the drawings by a white gutter."],
            "visual_hierarchy": "Large heading over the two illustrations.",
            "reading_path": "From left to right.",
            "acceptance_checks": ["Keep the title centered above both drawings."],
            "scene_exclusions": ["Panel borders", "Unrelated captions"],
        },
    }


def selectors(body):
    """Report geometry for the generated test image, including any requested patch."""
    content = body["messages"][1]["content"]
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    envelope = json.loads(content[0]["text"])
    task = envelope["task"]
    design = task["design"]
    regions = []
    geometry = {}
    for item in design["graphics"] + design["texts"]:
        boxes = [item["bounds"]]
        if item["id"] == "part2" and "grid" in item["description"]:
            # Include any second-row tile underneath the opening cell.
            first = design["graphics"][0]["bounds"]
            box = item["bounds"]
            if box["height"] > first["height"]:
                boxes.append(dict(first, y=first["y"] + 324))
        geometry[item["id"]] = {
            "boxes": boxes,
            "polygons": [],
            "pixel_mode": "dark" if "text" in item else "all",
        }
        regions.append(
            {
                "id": item["id"],
                "kind": "text" if "text" in item else "graphic",
                "observed_text": item.get("text", ""),
                "description": item.get("description", "Painted lettering"),
                **geometry[item["id"]],
            }
        )
    if envelope["stage"] == "SelectorPatch":
        regions = {key: geometry[key] for key in task["correction_ids"]}
    elif task.get("geometry_format") == "keyed-v1":
        regions = {
            r["id"]: {
                "boxes": [[b[k] for k in ("x", "y", "width", "height")] for b in r["boxes"]],
                "polygons": r["polygons"],
                **(
                    {"pixel_mode": r["pixel_mode"], "observed_text": r["observed_text"]}
                    if r["kind"] == "text"
                    else {}
                ),
            }
            for r in regions
        }
    return {"artwork_ok": True, "artwork_issues": [], "regions": regions}
