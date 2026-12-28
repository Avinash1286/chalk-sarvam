import json

import pytest
from fastapi import HTTPException

from chalk.sources import locate, practice, sources

BOX = [0.2, 0.1, 0.8, 0.3]


def test_highlight_only_unambiguous_source_blocks():
    block = {"text": "an     idea", "box": BOX}
    row = {"page": 3, "quote": "an idea"}
    assert locate({"blocks": [block]}, row) == dict(row, box=BOX)
    assert locate({"blocks": [block, block]}, row) == row
    assert locate({}, row) == row
    second = {"text": "continues", "box": [0.1, 0.4, 0.5, 0.6]}
    combined = dict(row, quote="an idea continues")
    assert locate({"blocks": [block, second]}, combined) == dict(combined, box=[0.1, 0.1, 0.8, 0.6])


@pytest.mark.parametrize(
    "blocks, quote",
    [
        (["light bends", "light", "bends"], "light bends"),
        (["light bends twice if light bends"], "light bends"),
        (["a a a"], "a a"),
    ],
)
def test_ambiguous_ocr_does_not_guess_a_location(blocks, quote):
    page = {"blocks": [{"text": text, "box": BOX} for text in blocks]}
    evidence = {"page": 2, "quote": quote}
    assert locate(page, evidence) == evidence and "box" not in evidence


class Coordinator:
    lesson = {
        "status": "complete",
        "sourceIds": [["c1"], ["c2"]],
        "sceneEnds": [2.015, 4.0],
        "details": {"study": {"document": "doc", "first": 2, "last": 2}},
    }

    def call(self, op, **args):
        assert args["owner"] == "owner"
        if op == "status":
            assert args["id"] == "job"
            return self.lesson
        assert op == "document" and args["id"] == "doc"
        return {"title": "Notes", "analysis": "ref"}

    def chunks(self, ref):
        assert ref == "ref"
        yield json.dumps(
            {
                "pages": [{}, {}],
                "concepts": [
                    {
                        "id": "c1",
                        "title": "A",
                        "evidence": [
                            {"page": 1, "quote": "outside"},
                            {"page": 2, "quote": "inside"},
                        ],
                    },
                    {"id": "c2", "title": "B", "evidence": [{"page": 2, "quote": "second"}]},
                ],
            }
        ).encode()


def test_frame_accurate_cut_and_no_neighboring_excerpts():
    result = sources(Coordinator(), "owner", "job")
    assert result["scenes"][1]["startMs"] == 2040
    assert result["scenes"][0]["endMs"] == 2040
    assert result["scenes"][1]["concepts"][0]["evidence"] == [{"page": 2, "quote": "second"}]
    assert "outside" not in json.dumps(result)


def test_plain_and_cancelled_lessons():
    control = Coordinator()
    for row in [{"status": "complete", "details": None}, {**control.lesson, "status": "cancelled"}]:
        control.lesson = row
        with pytest.raises(HTTPException) as error:
            sources(control, "owner", "job")
        assert error.value.status_code == 404


def test_practice_uses_taught_concepts_once_and_respects_page_exclusions():
    class Reviewed(Coordinator):
        lesson = {**Coordinator.lesson, "sourceIds": [["c1"], ["c1", "c2"]]}

        def chunks(self, ref):
            data = json.loads(next(super().chunks(ref)))
            data["practice"] = [
                {"id": "c1", "question": "outside the selected range", "page": 1},
                {
                    "id": "c2",
                    "question": "Practice B",
                    "page": 2,
                    "choices": ["A", "B", "C"],
                    "answer": 1,
                    "explanation": "second",
                },
                {"id": "c3", "question": "never taught", "page": 2},
            ]
            yield json.dumps(data).encode()

    result = practice(Reviewed(), "owner", "job")
    a, b = result["items"]
    assert "outside" not in json.dumps(result)
    assert (a["id"], a["page"], a["scene"], a["startMs"]) == ("c1", 2, 1, 0)
    assert a["answer"] is None and a["explanation"] == "inside"
    assert (b["id"], b["page"], b["scene"], b["startMs"]) == ("c2", 2, 2, 2040)
    assert b["question"] == "Practice B" and b["choices"][b["answer"]] == "B"


def test_earlier_documents_are_still_usable_for_recall():
    items = practice(Coordinator(), "owner", "job")["items"]
    assert [i["explanation"] for i in items] == ["inside", "second"]
    assert all(i["page"] == 2 for i in items)
