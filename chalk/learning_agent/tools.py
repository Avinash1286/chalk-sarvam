"""Read-only, owner-bound function tools. Only the learner opens an action."""

import json
from datetime import date
from hashlib import sha256

from ..control import ControlError
from ..languages import LANGUAGES
from .client import AgentError
from .plan import plan


def function(name, description, fields, *required):
    return {
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": fields,
            "required": list(required),
            "additionalProperties": False,
        },
    }


FUNCTIONS = [
    function(
        "draft_lesson",
        "Offer a short editable video lesson topic if the learner requests a video. No job is submitted. Use a concrete intuition, mechanism and prediction.",
        {"topic": {"type": "string"}, "language": {"type": "string", "enum": list(LANGUAGES)}},
        "topic",
        "language",
    ),
    function(
        "plan_study",
        "Build an adaptive schedule for a study request. Supply a pathRef from find_lessons or generate 3-6 ordered, specific chapter names. Daily minutes default to saved goal or 15. Use deadline only if known.",
        {
            "goal": {"type": "string"},
            "level": {"type": "string", "enum": ["beginner", "intermediate", "advanced"]},
            "dailyMinutes": {"type": "integer"},
            "language": {"type": "string", "enum": list(LANGUAGES)},
            "deadline": {"type": "string", "description": "Last possible day, YYYY-MM-DD."},
            "pathRef": {"type": "string"},
            "chapters": {"type": "array", "items": {"type": "string"}},
        },
        "goal",
        "dailyMinutes",
        "language",
    ),
    function(
        "find_lessons",
        "Find saved lessons and learning paths. Empty query lists the library. Return only references in the current result.",
        {"query": {"type": "string"}},
    ),
    function(
        "review_progress",
        "Inspect assessed results, difficult concepts and recent doubts. Do not interpret a saved doubt as failure.",
        {},
    ),
    function(
        "inspect_moment",
        "Read a saved activity and offer its exact frame in one call. Use watch to replay, ask for tutoring or teach for teach-back. Falls back to watch when the tutor is off.",
        {
            "ref": {"type": "string"},
            "activity": {"type": "string", "enum": ["watch", "ask", "teach"]},
        },
        "ref",
    ),
    function(
        "recommend_activity",
        "Offer a lesson or path from a previous tool. For ask or teach use an activity ref to pause at the saved moment. The learner starts any tutor activity.",
        {
            "ref": {"type": "string"},
            "activity": {"type": "string", "enum": ["watch", "path", "ask", "teach"]},
        },
        "ref",
        "activity",
    ),
]


def ref(identifier):
    return sha256(identifier.encode()).hexdigest()[:12]


class Tools:
    def __init__(self, snapshot, today=None, *, context=None, tutor=False, drafts=False):
        self.drafts = drafts
        self.context = context
        self.tutor = tutor
        self.today = today or date.today()
        self.data = snapshot
        self.lessons = {ref(lesson["id"]): lesson for lesson in snapshot.get("lessons", [])}
        self.paths = {ref(p["id"]): p for p in snapshot.get("paths", [])}
        recent = sorted(
            snapshot.get("concepts", []), key=lambda c: c.get("updatedAt", 0), reverse=True
        )
        self.cards = {ref(c["id"]): c for c in recent}
        self.actions = []

    def index(self):
        return json.dumps(
            [{"title": path["title"], "ref": k} for k, path in self.paths.items()],
            ensure_ascii=False,
        )

    def run(self, name, args):
        if name == "draft_lesson":
            if not self.drafts:
                return {"error": "Drafts are off. Explain the idea here instead."}
            topic, language = args.get("topic"), args.get("language")
            if (
                not isinstance(topic, str)
                or not 8 <= len(topic.strip()) <= 2000
                or not isinstance(language, str)
                or language not in LANGUAGES
            ):
                return {"error": "Use a clear topic and a supported lesson language."}
            if not any(a["kind"] == "draft" for a in self.actions):
                self.actions.append({"kind": "draft", "topic": topic.strip(), "language": language})
            return {"offered": True, "generated": False}
        if name == "plan_study":
            return plan(self, args)
        if name == "find_lessons":
            query = str(args.get("query", "")).strip().casefold()

            def matches(rows):
                return [
                    {"ref": k, "title": v["title"][:140], "language": v["language"]}
                    for k, v in rows.items()
                    if query in v["title"].casefold()
                ][:12]

            return {"lessons": matches(self.lessons), "paths": matches(self.paths)}
        if name == "review_progress":
            activities = []
            for key, c in self.cards.items():
                item = self.lessons.get(ref(c["job"]))
                if item:
                    activities.append(
                        {
                            "ref": key,
                            "lesson": item["title"],
                            "scene": c["scene"],
                            "activity": c["kind"],
                            "status": c["status"],
                            "selfReview": c["selfReview"],
                        }
                    )
            return {"goal": self.data.get("profile"), "activities": activities[:12]}
        if name == "inspect_moment":
            key = args.get("ref")
            card = self.cards.get(key) if isinstance(key, str) else None
            if not card or ref(card["job"]) not in self.lessons or not self.context:
                return {"error": "Saved moment unavailable."}
            try:
                cue = self.context(card["job"], card["atMs"])
            except ControlError:
                return {"error": "Saved moment unavailable."}
            mode = args.get("activity", "watch")
            if not self.tutor or mode not in ("ask", "teach"):
                mode = "watch"
            self.run("recommend_activity", {"ref": key, "activity": mode})
            return {
                "offered": mode,
                "scene": cue["scene"],
                "heading": cue.get("heading", "")[:120],
                "phrase": cue.get("phrase", "")[:400],
                "before": [s[:250] for s in cue.get("history", [])[-2:]],
                "canTutor": self.tutor,
            }
        if name == "recommend_activity":
            key, kind = args.get("ref"), args.get("activity")
            if not isinstance(key, str):
                return {"error": "Use an exact current reference."}
            if kind == "path" and (p := self.paths.get(key)):
                self.actions.append({"kind": "path", "path": p["id"], "title": p["title"]})
            elif kind in ("watch", "ask", "teach"):
                if kind != "watch" and not self.tutor:
                    return {"error": "The tutor is off. Offer watch instead."}
                card = self.cards.get(key)
                row = self.lessons.get(ref(card["job"]) if card else key)
                if not row:
                    return {"error": "Lesson unavailable."}
                if any(
                    a.get("job") == row["id"]
                    and a["kind"] == kind
                    and a["atMs"] == (card["atMs"] if card else 0)
                    for a in self.actions
                ):
                    return {"offered": True, "title": row["title"]}
                self.actions.append(
                    {
                        "kind": kind,
                        "job": row["id"],
                        "atMs": card["atMs"] if card else 0,
                        "title": row["title"],
                    }
                )
            else:
                return {"error": "Use a valid lesson or path."}
            return {"offered": True, "title": self.actions[-1]["title"]}
        return {"error": "Unavailable tool."}

    def results(self, calls):
        if not calls or len({c.request_id for c in calls}) != 1:
            raise AgentError()
        return {
            c.tool_call_id: json.dumps(self.run(c.name, c.arguments), ensure_ascii=False)
            for c in calls
        }
