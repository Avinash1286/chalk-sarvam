import json
from unittest.mock import Mock

import httpx
import pytest
from fastapi import FastAPI, HTTPException

from chalk.control import ControlError
from chalk.learning_agent.notes import get_notes, install_notes


class Library:
    status = "ready"
    active = True

    def call(self, op, **args):
        if args["owner"] != "learner":
            raise ControlError(404)
        if op == "document":
            if args["id"] != "private-document" or not self.active:
                raise ControlError(404)
            return {
                "title": "private-name",
                "status": self.status,
                "analysis": "private-analysis",
                "pdf": "private-original",
            }
        assert op == "library" and args["cursor"] is None
        saved = {
            "status": "complete",
            "title": "A visual explanation",
            "details": {"study": {"document": "private-document", "first": 2, "last": 2}},
            "sceneEnds": [3.01, 12.4],
            "sourceIds": [[], ["c2"]],
        }
        return {
            "items": [
                dict(saved, status="failed"),
                dict(saved, details={"study": {"document": "elsewhere"}}),
                dict(saved, details={"study": {"document": "private-document", "first": 3}}),
                saved,
            ]
        }

    def chunks(self, ref):
        assert ref == "private-analysis"
        concepts = [
            {
                "id": f"c{i}",
                "title": f"Topic {i}",
                "summary": "Learn this relationship.",
                "evidence": [{"page": i, "quote": "private-quote"}],
                "prerequisites": [f"c{i - 1}"] if i > 1 else [],
            }
            for i in range(1, 22)
        ]
        concepts[1]["title"] = "प्रकाश"
        concepts[2]["evidence"].append({"page": 2, "quote": "private-second-page"})
        yield json.dumps(
            {
                "pages": [{"number": i, "text": "private-page"} for i in range(1, 22)],
                "concepts": concepts,
                "practice": [{"answer": "private-answer"}],
            }
        ).encode()


def test_focused_selection_keeps_citations_and_exact_saved_video_boundary():
    data = get_notes(Library(), "learner", "private-document", "Explain प्रकाश")
    assert [row["id"] for row in data["concepts"]] == ["c1", "c2"]
    assert data["concepts"][1]["prerequisites"] == ["c1"]
    assert data["concepts"][1]["pages"] == [2]
    assert data["lessons"] == [{"title": "A visual explanation", "atMs": 3040, "concepts": ["c2"]}]
    assert "private-" not in json.dumps(data)


def test_pages_exclude_other_prerequisites_and_partially_supported_claims():
    data = get_notes(Library(), "learner", "private-document", "पृष्ठ २")
    assert [c["id"] for c in data["concepts"]] == ["c2"]
    assert data["concepts"][0]["prerequisites"] == []
    both = get_notes(Library(), "learner", "private-document", "Pages 2-3")
    assert both["concepts"][1]["pages"] == [2, 3]
    missing = get_notes(Library(), "learner", "private-document", "Page 999")
    assert missing["concepts"] == missing["lessons"] == []


def test_outline_is_sampled_across_the_entire_syllabus():
    data = get_notes(Library(), "learner", "private-document", "Build a study schedule")
    concepts = data["concepts"]
    assert data["pages"] == data["totalConcepts"] == 21
    assert len(concepts) == 8
    assert concepts[0]["id"] == "c1" and concepts[-1]["id"] == "c21"
    assert all(set(row["prerequisites"]) <= {r["id"] for r in concepts} for row in concepts)


@pytest.mark.parametrize("status", ["idle", "running", "failed"])
def test_does_not_analyse_unready_or_failed_documents(status):
    lib = Library()
    lib.status = status
    with pytest.raises(HTTPException) as error:
        get_notes(lib, "learner", "private-document")
    assert error.value.status_code == 409


def test_rechecks_ownership_and_deletion_each_turn():
    lib = Library()
    assert get_notes(lib, "learner", "private-document")["concepts"]
    with pytest.raises(ControlError):
        get_notes(lib, "other", "private-document")
    lib.active = False
    with pytest.raises(ControlError):
        get_notes(lib, "learner", "private-document")


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_preview_is_private_and_uses_only_saved_outline():
    app = FastAPI()
    check = Mock()
    install_notes(app, Library(), lambda: "learner", check)
    path = "/v1/coach/notes/private-document"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="https://test"
    ) as client:
        response = await client.get(path)
        assert response.status_code == 200
        assert "private-" not in response.text
        check.side_effect = HTTPException(403)
        assert (await client.get(path)).status_code == 403
