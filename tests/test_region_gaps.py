"""A selector retry can be avoided only when the punctuation is actually painted."""

import cv2
import numpy as np
import pytest
from PIL import Image

from chalk.animation import text_triage
from chalk.animation.local_inspect import LocalInspectionResult


@pytest.mark.parametrize(
    ("painted", "read", "second", "passed"),
    [
        ("red, tan, blue", "red, tan blue", ("red, tan, blue", 0.99), True),
        ("red, tan blue", "red, tan blue", ("red, tan, blue", 0.99), False),
        ("red, tan. blue", "red, tan blue", ("red, tan, blue", 0.99), False),
        ("red, tan,, blue", "red, tan blue", ("red, tan, blue", 0.99), False),
        ("red, tan, blue", "red, tan blue", ("red, tan, blue", 0.90), False),
        ("red, tan, blue", "red, tan blue", ("red, tan blue", 0.99), False),
        ("red, tan, blue", "red, tan, blur", ("red, tan, blue", 0.99), False),
    ],
)
def test_list_commas_need_ink_and_exact_second_read(
    tmp_path, monkeypatch, painted, read, second, passed
):
    pixels = np.full((100, 620, 3), 255, np.uint8)
    cv2.putText(pixels, painted, (12, 74), cv2.FONT_HERSHEY_SIMPLEX, 2.5, (0, 0, 0), 3)
    path, mask = tmp_path / "source.png", tmp_path / "mask.png"
    Image.fromarray(pixels).save(path)
    Image.new("L", (620, 100), 255).save(mask)
    readings = iter([(read, 0.99), second])
    monkeypatch.setattr(text_triage, "_recognizer", lambda: lambda _: ([next(readings)], 0))
    local = LocalInspectionResult(
        True, regions=[dict(id="list", kind="text", mask=str(mask))], metrics={}
    )
    design = dict(texts=[dict(id="list", text="red, tan, blue")])
    result = text_triage.triage_text(path, design, local)
    assert result.passed is passed and result.ocr_available
    assert result.metrics["text_triage"]["checked"] == int(passed)
