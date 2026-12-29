import numpy as np
import pytest
from PIL import Image, ImageDraw

from chalk.animation.guide_recovery import recover_guides


def _chart(tmp_path, defect=None):
    frame = Image.new("RGB", (400, 250), "white")
    draw = ImageDraw.Draw(frame)
    draw.rectangle((65, 20, 144, 111), fill="navy")
    for left in (230, 273):
        draw.rectangle((left, 20, left + 36, 111), fill="navy")
    draw.rectangle((30, 112, 369, 114), fill="black")
    for edge in (58, 151, 223, 316):
        draw.rectangle((edge, 104, edge + 2, 120), fill="black")
    if defect == "second line":
        draw.rectangle((30, 95, 369, 97), fill="black")
    if defect == "gap":
        draw.rectangle((185, 112, 213, 114), fill="white")
    draw.ellipse((175, 180, 225, 230), fill="gold", outline="black", width=3)
    draw.rectangle((198, 189, 202, 207), fill="black")
    draw.ellipse((198, 213, 202, 217), fill="black")
    if defect == "joined glyph":
        draw.line((200, 180, 200, 189), fill="black", width=2)
    if defect == "unexplained":
        draw.rectangle((6, 6, 10, 10), fill="black")
    draw.line((235, 135, 241, 147, 247, 135), fill="black", width=2)
    draw.line((235, 165, 247, 165), fill="black", width=2)
    image = tmp_path / "chart.png"
    frame.save(image)
    regions = []

    def add(name, kind, x, y, width, height):
        box = dict(x=x * 2.5, y=y * 4, width=width * 2.5, height=height * 4)
        regions.append(dict(id=name, kind=kind, description=name, boxes=[box], pixel_mode="all"))

    add("single", "graphic", 65, 20, 80, 88)
    add("pair", "graphic", 230, 20, 80, 88)
    add("baseline", "graphic", 30, 104, 340, 6)
    add("circle", "graphic", 175, 180, 51, 51)
    add("upper", "text", 232, 133, 18, 16)
    add("lower", "text", 232, 160, 18, 11)
    add("mark", "text", 193, 186, 14, 36)
    if defect == "clipped mark":
        regions[-1]["boxes"][0]["height"] = 60
    if defect == "competing":
        add("duplicate", "text", 232, 160, 18, 11)
    design = {
        "graphics": [dict(id=r["id"]) for r in regions if r["kind"] == "graphic"],
        "texts": [
            dict(id=r["id"], embedded_in="circle" if r["id"] == "mark" else "")
            for r in regions
            if r["kind"] == "text"
        ],
    }
    return image, regions, design


def test_joined_baseline_gets_whole_ticks_and_no_caption_ink(tmp_path):
    path, regions, design = _chart(tmp_path)
    original = path.read_bytes()
    result = recover_guides(path, regions, design, tmp_path)
    assert result
    masks = {r["id"]: np.asarray(Image.open(r["mask"])) == 255 for r in result}
    assert np.all(np.sum(list(masks.values()), axis=0) == 1)
    assert masks["baseline"][112:115, 30:370].all()
    assert masks["baseline"][104:121, 316:319].all()
    assert masks["single"][20:112, 65:145].all()
    assert masks["pair"][20:112, 230:267].all()
    assert masks["pair"][20:112, 273:310].all()
    assert masks["upper"][146, 241] and masks["lower"][165, 241]
    assert masks["mark"][197, 200] and masks["mark"][215, 200]
    assert masks["circle"][181, 200] and masks["circle"][205, 190]
    assert path.read_bytes() == original


@pytest.mark.parametrize(
    "defect", ["gap", "second line", "clipped mark", "joined glyph", "unexplained", "competing"]
)
def test_unproven_guide_and_lettering_stay_unresolved(tmp_path, defect):
    assert recover_guides(*_chart(tmp_path, defect), tmp_path) is None
