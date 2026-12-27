import json

import pytest
from fastapi import HTTPException

from chalk.documents import material
from chalk.options import Generation


class Notes:
    def call(self, op, **args):
        assert op == "document" and args == {"id": "notes", "owner": "reader"}
        return {"status": "ready", "analysis": "ref"}

    def chunks(self, ref):
        assert ref == "ref"
        yield json.dumps(
            {
                "pages": [{}, {}],
                "concepts": [
                    {
                        "id": "c1",
                        "title": "One",
                        "summary": "Both pages",
                        "evidence": [{"page": 1, "quote": "First"}, {"page": 2, "quote": "Second"}],
                    },
                    {
                        "id": "c2",
                        "title": "Two",
                        "summary": "Page two",
                        "evidence": [{"page": 2, "quote": "Second fact"}],
                    },
                ],
            }
        ).encode()


def resolve(**overrides):
    g = Generation(
        topic="Explain this concept",
        study={"mode": "teach", "document": "notes", "concepts": [], **overrides},
    )
    g.notes = material(Notes(), "reader", g)
    return Generation.model_validate_json(g.model_dump_json()).planner_request().notes


def test_filter_pages_before_generation():
    notes = resolve(first=1, last=1)
    assert len(notes.concepts) == 1
    assert "Second" not in notes.model_dump_json()
    assert "Both pages" not in notes.model_dump_json()
    assert resolve(concepts=["c2"]).concepts[0].summary == "Page two"


@pytest.mark.parametrize(
    "selection",
    [
        {"first": 2, "last": 1},
        {"last": 3},
        {"first": 1, "last": 1, "concepts": ["c2"]},
        {"concepts": ["c4"]},
        {"concepts": ["c2", "c2"]},
    ],
)
def test_invalid_study_selection(selection):
    with pytest.raises(HTTPException) as exc:
        resolve(**selection)
    assert exc.value.status_code == 422
