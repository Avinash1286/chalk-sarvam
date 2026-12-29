"""Mechanical board repairs must preserve distinct marks, narration and paid replays."""

from copy import deepcopy

import pytest

from chalk.storyboard import inkling
from chalk.storyboard.director import direct
from tests.storyboard_fixtures import direction
from tests.test_compact_direction import _sample
from tests.test_storyboard_director import DRAWINGS, FALLING, KEY, mock
from tests.test_storyboard_director import job as job


@pytest.mark.parametrize("cue", ["b1", "b2"])
def test_repeated_prose_title_needs_only_one_direction_call_on_both_cues(job, tmp_path, cue):
    draft = direction(job["scene_plan"], FALLING, DRAWINGS, caption="the falling stone")
    design = draft["design"]
    design["labels"] = design.pop("texts")[1:]
    design["labels"][0]["beat_id"] = cue
    design["connectors"] = []
    with mock(calls := [], draft) as client:
        first = direct(client, KEY, job, tmp_path)
        assert direct(client, KEY, job, tmp_path) == first
    assert len(calls) == 1
    assert [t["text"] for t in first["design"]["texts"]] == [job["scene_plan"]["title"]]
    assert first["scene"]["narration"] == " ".join(FALLING)
    assert [b["graphic_ids"] for b in first["scene"]["beats"]] == [["part1"], ["part2"]]
    assert not (tmp_path / "direction-correction").exists()


@pytest.mark.parametrize(
    ("title", "echo"),
    [
        ("Same Hand, Wider Angle", "same hand, wider angle"),
        ("Nearer Hand, Bigger Shadow", "nearer hand, bigger shadow"),
        ("A Falling Stone", "a   falling stone"),
        ("Earth’s Pull", "earth's pull"),
        ("बढ़ता आकार", "बढ़ता\u00a0आकार"),
    ],
)
def test_only_new_expansions_collapse_equivalent_heading_echoes(title, echo):
    job, draft = _sample()
    job["scene_plan"]["title"] = title
    labels = draft["design"]["labels"]
    labels.append(dict(labels[0], id="recap", text=echo))
    old = inkling.expand_direction(deepcopy(draft), job, normalize_inventory=False)
    assert old["scene"]["beats"][-1]["painted_text"] == ["Gravity", echo]
    current = inkling.expand_direction(draft, job)
    assert current["scene"]["beats"][-1]["painted_text"] == ["Gravity"]
    assert [t["text"] for t in current["design"]["texts"]] == [title, "Gravity"]
    assert "recap" not in current["design"]["reading_path"]


@pytest.mark.parametrize(
    ("title", "label"),
    [
        ("NaCl in Water", "nacl in water"),
        ("Co Gas", "CO gas"),
        ("pH Indicator", "PH indicator"),
        ("mRNA Translation", "mrna translation"),
        ("A vs B", "a vs B"),
        ("x + Y", "X + Y"),
        ("जल चक्र", "जल चक्र?"),
        ("Which Way?", "which way"),
    ],
)
def test_case_sensitive_symbols_and_different_text_are_never_discarded(title, label):
    job, draft = _sample()
    job["scene_plan"]["title"] = title
    draft["design"]["labels"][0]["text"] = label
    result = inkling.expand_direction(draft, job)
    assert [t["text"] for t in result["design"]["texts"]] == [title, label]


@pytest.mark.parametrize("protected", ["embedded", "referenced", "symbol"])
def test_preserve_heading_like_marks_with_a_distinct_role(protected):
    job, draft = _sample()
    board = draft["design"]
    label = board["labels"][0]
    label["text"] = job["scene_plan"]["title"].lower()
    if protected == "embedded":
        label.update(embedded_in="part1", beat_id="b1")
    elif protected == "referenced":
        board["connectors"].append(
            dict(
                id="link",
                description="Lead to the label.",
                source_id="part1",
                destination_id=label["id"],
                beat_id="b3",
            )
        )
    else:
        label["relative_size"] = "symbol"
    expanded = inkling.expand_direction(draft, job)
    assert expanded["design"]["texts"][1]["id"] == label["id"]


def test_exact_duplicate_rows_and_mistyped_cue_keys_resolve_before_assigning_marks():
    job, draft = _sample()
    art = draft["design"]
    art["graphics"][0]["beat_id"] = " B1 "
    art["labels"][0]["beat_id"] = "B3"
    art["graphics"].append(deepcopy(art["graphics"][0]))
    art["labels"].append(deepcopy(art["labels"][0]))
    result = inkling.expand_direction(draft, job)
    beats = result["scene"]["beats"]
    assert beats[0]["graphic_ids"] == ["part1"]
    assert beats[2]["painted_text"] == ["Gravity"]
    assert [item["id"] for item in result["design"]["graphics"]] == ["part1", "part2"]


def test_conflicting_ids_and_unknown_beats_still_reach_validation():
    job, draft = _sample()
    labels = draft["design"]["labels"]
    labels.append(dict(labels[0], text="Another claim", beat_id="B99"))
    expanded = inkling.expand_direction(draft, job)
    assert [t["beat_id"] for t in expanded["design"]["texts"]] == ["title", "b3", "B99"]


@pytest.mark.parametrize("change", ["", "bounds", "beat_id", "description", "internal_details"])
def test_routed_arrow_replaces_only_its_own_drawing_echo(change):
    job, draft = _sample()
    art = draft["design"]
    arrow = dict(
        id="a1",
        beat_id="b3",
        bounds=dict(x=405, y=372, width=140, height=35),
        description="Single arrow crossing the gap between the stones.",
        fill_color="#111111",
    )
    art["connectors"].append(
        dict(
            arrow,
            source_id="part1",
            destination_id="part2",
            kind="arrow",
            arrow_route="Horizontal through the white space between the stones.",
        )
    )
    drawing = dict(arrow, description="Single right-pointing arrow.", internal_details=[])
    if change:
        drawing[change] = dict(
            bounds=dict(arrow["bounds"], x=410),
            beat_id="b2",
            description="Another stone.",
            internal_details=["A stone embedded in this drawing."],
        )[change]
    art["graphics"].append(drawing)
    expanded = inkling.expand_direction(draft, job)
    found = [g for g in expanded["design"]["graphics"] if g["id"] == "a1"]
    assert len(found) == (2 if change else 1)
    assert found[-1]["destination_id"] == "part2"
