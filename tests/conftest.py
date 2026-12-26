import re

import httpx
import pytest


@pytest.fixture(autouse=True)
def offline_http(monkeypatch):
    """A test missing its mock must never reach an external provider."""

    def blocked(*args, **kwargs):
        pytest.fail("Real HTTP is disabled in pytest. Supply a test transport.")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", blocked)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", blocked)


@pytest.fixture
def session_store():
    """HTTP fixture shared by independent gateway instances. The real transactions
    are exercised by scripts.check_sessions against a local deployment."""
    rows = {}

    def send(op, body):
        if op == "revokeSessions":
            for digest in body["digests"]:
                rows.pop(digest, None)
            return httpx.Response(200, json=True)
        digest = body["digest"]
        assert re.fullmatch("[0-9a-f]{64}", digest)
        kind = body["kind"]
        if op == "issueSession":
            rows.pop(body.get("previous"), None)
            assert digest not in rows
            rows[digest] = (kind, {k: body[k] for k in ("owner", "name", "job") if k in body})
            return httpx.Response(200, json=True)
        assert op in ("consumeSession", "session")
        if digest not in rows or rows[digest][0] != kind:
            return httpx.Response(200, content=b"null")
        if op == "consumeSession":
            return httpx.Response(200, json=rows.pop(digest)[1] or {"ok": True})
        return httpx.Response(200, json=rows[digest][1])

    return send


@pytest.fixture
def orbit():
    """Synthetic model output used only in contract and transport tests."""
    sequence = [
        ("The falling stone", "Drop a stone", "Why does a satellite stay up?", "hook"),
        ("A sideways throw", "Keep the same cliff", "Where will it land?", "worked example"),
        ("Missing the ground", "Keep the falling arc", "", "result"),
    ]
    return {
        "title": "Why a satellite stays up",
        "lesson_arc": {
            "learner_level": "First physics lesson",
            "aha_sentence": "In a circular orbit, Earth curves away as fast as the satellite falls.",
            "core_misconception": "Gravity disappears in space.",
            "running_example": "A stone thrown from a very high cliff.",
            "analogy_map": "Ignore air resistance. Treat the stone as a satellite.",
        },
        "hook_object": "One orange stone at a cliff edge",
        "visual_conventions": ["Orange stone, blue arc and a round Earth in cross section."],
        "heading_placement": {"alignment": "center", "user_quote": ""},
        "scenes": [
            {
                "id": f"s{i:02d}",
                "title": title,
                "micro_idea": idea,
                "opens_on": opener,
                "handoff_question": question,
                "visual_topology": topology,
                "story_role": role,
                "target_words": 40,
                "claims_risk": "low",
            }
            for i, ((title, opener, question, role), idea, topology) in enumerate(
                zip(
                    sequence,
                    [
                        "Gravity pulls down.",
                        "A throw covers distance as it falls.",
                        "The ground curves away.",
                    ],
                    [
                        "An orange stone falls towards the ground.",
                        "A second arc reaches farther right.",
                        "The arc bends around Earth and reconnects.",
                    ],
                    strict=True,
                ),
                start=1,
            )
        ],
    }
