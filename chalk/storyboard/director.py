"""One scene turn owns narration, spoken cues and the complete whiteboard design."""

import json
import re
import unicodedata
from copy import deepcopy
from functools import partial
from pathlib import Path

import httpx
from pydantic import ValidationError

from ..brief import SYNAPSE_RELEASE, diagram_guidance, neuron_pair, wrong_synapse_path
from ..languages import DEFAULT_LANGUAGE, LANGUAGES
from ..models import apply_model, chat_endpoint
from ..paid import accepts_complete_length, exchange, freeze
from ..pronunciation import spoken_notation
from ..run import RunError, _encode
from ..sarvam import ReplyError, read_completion
from ..voiceover import _direct_sun_view, _script_issue
from . import compact, inkling, pacing, planning, prompts
from .core import SCRIPT_WORD, PlanError, script_tokens
from .direction_turn import DirectionCorrection, visual_direction

SIZE = "1536x864"
INVALID_CREATIVE = (
    ValueError,
    PlanError,
    TypeError,
    KeyError,
    IndexError,
    AttributeError,
    RecursionError,
)


def unusable_draft(error: ReplyError, raw: bytes, *, streaming: bool) -> bool:
    """Recover only a completed creative answer, never a refusal or uncertain delivery."""
    if str(error) not in {"invalid_answer", "truncated", "empty_answer"}:
        return False
    return streaming or not json.loads(raw)["choices"][0]["message"].get("refusal")


def _direction_feedback(error: str) -> str:
    # Keep the provider diagnostic focused on the failed decision. Do not repeat
    # an entire rejected script or request fields omitted by the compact schema.
    if error.startswith("Teaching phrases must be unique"):
        return (
            error + " Finish the narration first. For each visual, copy the first few "
            "distinctive words spoken when it appears, in order. Never cue a title, "
            "a paraphrase or a handoff that is absent from the final narration."
        )[:2000]
    if ".graphic_ids: List should have at most 4 items" in error:
        return (
            "Too many objects on one cue. Recompose, do not repeat the earlier list. "
            "For a comparison, give each case ONE complete illustration with all its connected "
            "parts listed as internal_details. Reserve a separate rectangle for the second case. "
            "Reveal the second case when its difference is first mentioned. Never duplicate their "
            "bounds. For a sequence, group simultaneous parts into one illustration per step. "
            "Keep later labels on their own spoken cues."
        )
    if error.startswith("Plan up to 12 distinct graphics"):
        return (
            error + ". Group details of the same drawing under one ID when they arrive "
            "together. Count separate arrows as graphics. Use the same object to show "
            "cause and effect across the board."
        )[:2000]
    return error


def _patch(previous, feedback, *, classic=False):
    crossing = re.match(
        r"Differently cued ([a-z][a-z0-9_]*) and .+ cross in the design\.", feedback
    )
    if (
        not crossing
        and "First drawing cue is too far" not in feedback
        and not feedback.startswith("Teaching phrases must be unique")
    ):
        return None
    try:
        # The saved submission predates deterministic repairs. Recreate the
        # same normalized direction that produced the validation feedback.
        repaired = planning.pre_repair_structured_response(
            "SceneDirection", previous, classic=classic
        )
        original = planning.SceneDirection.model_validate(repaired).model_dump()
    except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
        return None
    if crossing:
        key = crossing.group(1)
        matches = [g for g in original["design"]["graphics"] if g["id"] == key]
        if len(matches) != 1 or matches[0]["kind"] not in ("arrow", "leader_line"):
            return None
        return DirectionCorrection(original, key)
    return DirectionCorrection(original, None)


# Art direction assigns arbitrary colors to distinguish recurring objects.
# Keep genuinely instructional uses (light, pigments, counting, cited observations).
_PAINT = re.compile(
    r"\b(?:sky[- ]blue|coral(?:[- ]red)?|lavender|amber|teal|mint|turquoise|peach|"
    r"green|blue|yellow|orange|red|purple|pink|gray|grey|black|white)\b"
)
_MARK = re.compile(
    r"(?:\s+[a-z-]+){0,2}\s+(?:oval|circle|rectangle|square|triangle|arrow|lozenge|"
    r"badge|outline|shape|line|box|star|hexagon|trace|cross|fill|dot)s?\b"
)


def _reads_palette(job: dict, speech: str) -> bool:
    lesson = job["lesson_plan"]
    scene = job["scene_plan"]
    subject = " ".join(
        (
            job["topic"],
            lesson["title"],
            lesson["hook_object"],
            lesson["lesson_arc"]["aha_sentence"],
            scene["title"],
            scene["micro_idea"],
            json.dumps(job.get("notes", {}), ensure_ascii=False),
        )
    ).casefold()
    if re.search(r"\b(?:colou?rs?|pigments?|palette|wavelengths?|spectrum|shades?)\b", subject):
        return False
    # Palettes may be expressed only as hex swatches while the director uses
    # color names in the camera notes. Include those aliases in the same check.
    art_notes = [
        *lesson["visual_conventions"],
        scene.get("opens_on", ""),
        scene.get("visual_topology", ""),
    ]
    colors = {c.replace("-", " ") for c in _PAINT.findall(" ".join(art_notes).casefold())}
    subject_colors = {c.replace("-", " ") for c in _PAINT.findall(subject)}
    text = speech.casefold()
    # The marked region is itself the evidence in a comparison of areas,
    # proportions or groups. A speaker may legitimately point to it by color.
    compares_parts = re.search(
        r"\b(fractions?|halves|half|quarters?|ratios?|percent(?:age)?s?|proportions?|"
        r"areas?|partitions?|subsets?|equal parts|shaded regions?)\b",
        subject,
    )
    if compares_parts and re.search(
        r"\b(?:areas?|regions?|shares?|portions?|shaded parts?|quarters?|halves)\b", text
    ):
        return False
    leaked = set()
    for match in _PAINT.finditer(text):
        color = match[0].replace("-", " ")
        if color not in colors or color in subject_colors:
            continue
        leaked.add(color)
        if _MARK.match(text, match.end()) or len(leaked) >= 2:
            return True
    return False


def _native_cue(text: str, phrase: str, script: str) -> str:
    """Restore a mixed-script typo only when the spoken span is unambiguous.

    A decoder may switch writing systems halfway through a single word.
    Require an intact adjacent word and matching native edges in the same
    position. Keep real code-switching, ordinary typos and ambiguous anchors
    for the normal validator. Never synthesize or rewrite narration.
    """
    words = script_tokens(phrase)
    if len(words) < 2:
        return phrase

    def native(ch: str) -> bool:
        return unicodedata.name(ch, "").startswith(script.upper() + " ")

    mixed = []
    for index, word in enumerate(words):
        if any(native(c) and c.isalpha() for c in word):
            foreign = [i for i, c in enumerate(word) if c.isalpha() and not native(c)]
            if foreign:
                mixed.append((index, foreign))
    if len(mixed) != 1:
        return phrase
    slot, foreign = mixed[0]
    if foreign[-1] - foreign[0] + 1 != len(foreign):
        return phrase
    left = words[slot][: foreign[0]]
    right = words[slot][foreign[-1] + 1 :]
    source = unicodedata.normalize("NFC", text).replace("’", "'")
    spans = list(SCRIPT_WORD.finditer(source))
    spoken = [m[0].lower() for m in spans]
    candidate = None
    for start in range(len(spoken) - len(words) + 1):
        chunk = spoken[start : start + len(words)]
        if chunk == words:
            return phrase
        if chunk[:slot] != words[:slot] or chunk[slot + 1 :] != words[slot + 1 :]:
            continue
        token = chunk[slot]
        if (
            len(token) <= len(left) + len(right)
            or not token.startswith(left)
            or not token.endswith(right)
            or not all(native(c) for c in token)
        ):
            continue
        if candidate is not None:
            return phrase
        candidate = source[spans[start].start() : spans[start + len(words) - 1].end()]
    return candidate or phrase


def verbalize(job: dict, scene: dict) -> None:
    """Normalize the same units in the spoken words and their anchors before validation."""
    language = job.get("language", DEFAULT_LANGUAGE)
    if isinstance(scene.get("narration"), str):
        text = " ".join(scene["narration"].split())
        # Keep an authored handoff once when it was appended a second time.
        # All cue phrases must still validate against the resulting text.
        handoff = " ".join(job["scene_plan"].get("handoff_question", "").split())
        if handoff:
            while text.endswith(handoff + " " + handoff):
                text = text[: -len(handoff)].rstrip()
        scene["narration"] = spoken_notation(text, language)
    for beat in scene.get("beats") or []:
        if isinstance(beat, dict) and isinstance(beat.get("phrase"), str):
            beat["phrase"] = spoken_notation(beat["phrase"], language)
            if language != DEFAULT_LANGUAGE and isinstance(scene.get("narration"), str):
                beat["phrase"] = _native_cue(
                    scene["narration"], beat["phrase"], LANGUAGES[language].script
                )


def check_subject(
    job: dict, scene: dict, *, warnings: list[str] | None = None, route_profile: bool = False
) -> None:
    """A bad subject is never eligible for the duration tiebreak or a paid recording."""
    code = job.get("language", DEFAULT_LANGUAGE)
    language = LANGUAGES[code]
    text = scene["narration"]
    script = language.script.upper() + " "
    if not any(c.isalpha() and unicodedata.name(c, "").startswith(script) for c in text):
        raise PlanError(
            f"Use spoken {language.native_name} in {language.script} script. "
            "Write cues in exactly the same words as the narration."
        )
    if prompts.copied_example({"scene": scene}, job, route_profile=route_profile):
        raise PlanError(
            "Explain only this lesson's topic. Never narrate the worked example or drawing instructions."
        )
    if code == DEFAULT_LANGUAGE and _reads_palette(job, text):
        # A speaker can point at a color on the board. Ask for a cleaner first
        # draft, but never discard an otherwise verified explanation for that
        # choice alone. Explicit production instructions still fail.
        if warnings is None or re.search(
            r"#[0-9a-f]{6}\b|\b(?:palette|fill[_ ]colou?r|stroke[_ ]width|beat[_ ]id|"
            r"master[_ ]prompt|camera angle|canvas bounds)\b|"
            r"(?:^|[.!?]\s+)(?:draw|paint|render|place|animate|reveal)\s+(?:a|an|the)\b",
            text,
            re.I,
        ):
            raise PlanError(
                "The narration reads visual design notes. Explain what the actual objects do "
                "and why, in everyday words. Keep shape, palette and position only in the design."
                + (
                    " Rewrite narration AND cue phrases. Refer to chemical messengers, receptors, "
                    "tiny sacs or charged particles as appropriate. Delete every artistic color "
                    "adjective and replace all dot/shape aliases with what they represent."
                    if not job.get("notes") and neuron_pair(job["topic"])
                    else ""
                )
            )
        warnings.append("spoken_palette")
    if issue := _script_issue([job], {scene["id"]: [text]}, code):
        raise PlanError(issue)
    if _direct_sun_view(text) and diagram_guidance(job["topic"], spoken=True):
        raise PlanError("Show only indirect light from the sky. Keep the sun behind the observer.")
    if neuron_pair(job["topic"]) and wrong_synapse_path(text):
        raise PlanError(SYNAPSE_RELEASE)


def _check_artist(job: dict, design: dict, *, route_profile: bool = False) -> None:
    # A private design can contain literal typography and constraints. It must
    # not contain the model debating its instructions with itself.
    if re.search(
        r"\bwait[, ]+(?:(?:the|this) )?(?:instruction|requirement|prompt)s? (?:says?|reads?|requires?)\b",
        json.dumps(design, ensure_ascii=False),
        re.I,
    ):
        raise PlanError("Give the final drawing decisions only. Remove private drafting notes.")
    if prompts.copied_example({"design": design}, job, route_profile=route_profile):
        raise PlanError(
            "Draw this scene's own evidence. Do not copy the worked example or instructions."
        )


def _feedback(stage: str, error: Exception) -> str:
    if isinstance(error, ValidationError):
        fields = [
            f"{'.'.join(map(str, item['loc']))}: {item['msg']}"
            for item in error.errors(include_input=False)[:10]
        ]
        return (f"Invalid {stage}. " + " | ".join(fields))[:2000]
    return str(error)[:2000]


def _restore_metadata(value: dict, payload: dict, *, legacy_limits: bool = False) -> None:
    """Resolve redundant provider metadata using only approved plan and design fields.

    Some structured decoders emit explicit empty strings and empty arrays even
    where the schema declares a minimum. Keep the spoken words, paint inventory
    and every owned cue unchanged. A spoken-only handoff stays in the audio,
    without scheduling a nonexistent drawing.
    """
    if not isinstance(value, dict) or not isinstance(payload, dict):
        return
    scene, design = value.get("scene"), value.get("design")
    if not isinstance(scene, dict) or not isinstance(design, dict):
        return
    if scene.get("accuracy_constraints") in (None, "", []):
        contract = payload.get("quality_contract")
        if isinstance(contract, dict) and isinstance(
            rules := contract.get("relevant_subject_rules"), list
        ):
            facts = [r.get("requirement") if isinstance(r, dict) else r for r in rules]
            if facts and all(isinstance(f, str) and f.strip() for f in facts):
                scene["accuracy_constraints"] = facts[:8] if legacy_limits else facts
        if not scene.get("accuracy_constraints") and payload.get("cue_contract"):
            # Restore only the specific conclusion of this approved step.
            # An absent or unstructured idea still needs a real correction.
            idea = payload["scene_plan"].get("micro_idea", "")
            fact = idea.partition("Takeaway:")[2].strip()
            if fact:
                scene["accuracy_constraints"] = [fact]
    explanation = scene.get("visual_explanation")
    if explanation is None or (isinstance(explanation, str) and not explanation.strip()):
        plan = payload.get("scene_plan")
        if isinstance(plan, dict) and isinstance(plan.get("visual_topology"), str):
            scene["visual_explanation"] = plan["visual_topology"]

    # A malformed link must survive for validation, never be mistaken for
    # an intentionally speech-only beat and dropped from the inventory.
    beats = scene.get("beats")
    if not isinstance(beats, list) or not all(
        isinstance(b, dict) and isinstance(b.get("id"), str) and b["id"].strip() for b in beats
    ):
        return
    details: dict[str, list[str]] = {}
    for group, field in (("graphics", "description"), ("texts", "text")):
        items = design.get(group)
        if not isinstance(items, list):
            return
        for item in items:
            if not isinstance(item, dict):
                return
            owner, text = item.get("beat_id"), item.get(field)
            if (
                not isinstance(owner, str)
                or not owner.strip()
                or not isinstance(text, str)
                or not text.strip()
            ):
                return
            details.setdefault(owner, []).append(text)
    scene["beats"] = [
        beat
        for beat in beats
        if beat["id"] in details or beat.get("graphic_ids") or beat.get("painted_text")
    ]
    for beat in scene["beats"]:
        # The full visual specification is kept in the immutable design.
        illustration = beat.get("illustration")
        if illustration is None or (
            isinstance(illustration, str)
            and (not illustration.strip() or (legacy_limits and len(illustration) > 1000))
        ):
            if marks := details.get(beat["id"]):
                if legacy_limits:
                    summary = " ".join(" ".join(v.split()[:15]) for v in marks)
                    beat["illustration"] = ("Reveal " + summary)[:1000]
                else:
                    beat["illustration"] = "Reveal " + " ".join(marks)


class _Turn:
    def __init__(self, job, quality, *, direction=None):
        self.job = job
        self.quality = quality
        self.direction = direction
        self.index = int(job["scene_plan"]["id"][1:]) - 1
        # The scheduler already projected the original direction payload.
        # Only this plan row and the preceding handoff are needed by the validator.
        scenes = list(job["lesson_plan"]["outline"])
        scenes[self.index] = job["scene_plan"]
        self.lesson = dict(job["lesson_plan"], scenes=scenes)
        self.review_required = False
        self.corrected = False
        self.previous = None
        self.patch = None
        self.feedback = ""
        self.paced = None
        self.classic = False
        self.legacy_limits = False
        self.profile = "compact"

    def prepare(self, *, recorded: Path | None = None):
        plan = self.job["scene_plan"]
        if self.direction is not None:
            self.subject = planning.V15Scene.model_validate(self.direction["scene"]).model_dump()
            self.subject.update(
                visual_conventions=self.lesson["visual_conventions"],
                heading_layout=self.lesson["heading_placement"]["alignment"],
                review_brief=self.job["topic"],
                source_review_version=17,
                pipeline_version=17,
                detailed_image_direction=True,
            )
            return "SceneDesign", dict(
                planning.design_brief(self.subject, self.lesson["title"]),
                lesson_arc=self.lesson["lesson_arc"],
                hook_object=self.lesson["hook_object"],
                **{
                    key: self.job[key]
                    for key in (
                        "previous_scene",
                        "next_scene",
                        "is_opening",
                        "is_finale",
                        "callback_board",
                        "notes",
                    )
                    if key in self.job
                },
                visual_topology=plan["visual_topology"],
                visual_direction=(
                    "Use the neighboring plans for continuity only. Draw only this scene's approved "
                    "beat_evidence. Any corrected facts and the exact beat inventory take precedence. "
                    + visual_direction(plan)
                ),
                validation_feedback=self.feedback
                or (
                    ""
                    if self.direction.get("repaired")
                    else self.direction.get("design_feedback", "")
                ),
            )
        previous = self.previous
        if previous and isinstance(previous.get("scene"), dict):
            self.review_required |= previous["scene"].get("claims_risk") == "high"
        self.patch = _patch(previous, self.feedback, classic=self.classic) if previous else None
        if self.patch and not self.patch.connector:
            # A cue-only reply cannot supply missing visual links.
            empty = [
                b["id"]
                for b in self.patch.original["scene"]["beats"]
                if not b["graphic_ids"] and not b["painted_text"]
            ]
            if empty:
                self.patch = None
                self.feedback += (
                    " Also link a new visible graphic or label to each empty beat using its beat_id: "
                    + ", ".join(empty)
                    + ". Return the complete corrected scene and design."
                )
        if self.patch:
            patch_task = self.patch.task(self.feedback)
            if not self.patch.connector:
                patch_task["opens_on"] = plan["opens_on"]
            return self.patch.schema.__name__, patch_task
        payload = {k: v for k, v in self.job.items() if k not in {"target_word_count", "model"}}
        # A pacing-only rejection has already passed subject and speech checks.
        # Keep its content as quoted data so a length edit does not replace a
        # good explanation with the camera notes. Never quote off-topic drafts.
        if previous and re.match(r"^s\d+ narration has \d+ words\.", self.feedback):
            # Previously submitted full edits must retain their original wire shape.
            # The exact payload and receipt are still verified before any replay.
            original_turn = False
            if recorded is not None and recorded.is_file():
                try:
                    spec = json.loads(recorded.read_bytes())["response_format"]["json_schema"]
                    original_turn = (
                        spec["name"] == "SceneDirection"
                        and "moments" not in spec["schema"]["properties"]["scene"]["properties"]
                    )
                except (ValueError, TypeError, KeyError):
                    raise RunError(
                        "Direction request changed. No additional request sent."
                    ) from None
            if not original_turn:
                try:
                    self.paced = pacing.verify(
                        previous, self.feedback, self.lesson, self.index, SIZE, self.quality
                    )
                    check_subject(self.job, self.paced["scene"])
                    _check_artist(self.job, self.paced["design"])
                except INVALID_CREATIVE as error:
                    # Full correction should fix the actual geometric issue too.
                    self.paced = None
                    if (
                        not self.classic
                        and isinstance(error, PlanError)
                        and (
                            "encloses multiple differently cued graphics" in str(error)
                            or str(error).startswith("Differently cued ")
                        )
                    ):
                        self.feedback += " " + str(error)
                else:
                    return pacing.STAGE, pacing.task(self.job, self.paced)
            payload["pacing_revision"] = {
                "spoken_draft": previous["scene"]["narration"],
                "instruction": (
                    "Revise this spoken draft for length. Keep the definitions and causal "
                    "sequence. If short, explain a missing step or why it happens. If long, "
                    "trim repetition. Never recite opens_on or visual_topology. Those are "
                    "private drawing notes. Re-anchor each beat in the new spoken words."
                ),
            }
        payload["validation_feedback"] = _direction_feedback(self.feedback)
        # The saved wire determines which creative projection to reconstruct.
        # _chat still requires its complete, byte-identical request before replay.
        if plan.get("spoken_steps"):
            previous_cues = False
            if recorded is not None and recorded.is_file():
                try:
                    content = json.loads(recorded.read_bytes())["messages"][-1]["content"]
                    recorded_task = json.loads(content)["task"]
                    if "cue_contract" not in recorded_task:
                        return "SceneDirection", payload
                    previous_cues = recorded_task["cue_contract"] == compact.INITIAL_CUES
                except (ValueError, TypeError, KeyError, IndexError):
                    raise RunError("Invalid recorded scene request.") from None
            payload = compact.teaching_task(payload, previous=previous_cues)
        return "SceneDirection", payload

    def _direction(self, value, warnings):
        # Animator's final word allowance precedes any exhausted-budget warning.
        total = self.job["target_word_count"]
        extra = min(round(5 * total / self.job["target_seconds"]), round(total * 0.1))
        value = planning.SceneDirection.model_validate(value).model_dump()
        if self.classic:
            # A previously paid classic request used an uppercase title throughout.
            value["scene"]["title"] = value["scene"]["title"].upper()
        if self.review_required:
            value["scene"]["claims_risk"] = "high"
        # A targeted patch is only appropriate when the underlying subject is right.
        # Check relevance before a bad anchor can force a cue-only correction.
        check_subject(
            self.job,
            value["scene"],
            warnings=warnings if self.corrected else None,
            route_profile=self.profile in {"strokes", "routes"},
        )
        _check_artist(
            self.job, value["design"], route_profile=self.profile in {"strokes", "routes"}
        )
        return planning.check_scene_direction(
            value,
            self.lesson,
            self.index,
            SIZE,
            self.quality,
            version=18 if self.profile == "strokes" else 17,
            final_layout=self.corrected,
            extra_final_words=extra if self.corrected else 0,
            warnings=warnings if self.corrected else None,
        )

    def _best_direction(self, value, prior):
        warnings = []
        current = self._direction(value, warnings)
        if prior and current["design"] is None:
            raise PlanError("The previous direction has no usable design")
        if prior or not self.corrected or (not warnings and current["design"] is not None):
            return current, warnings
        try:
            previous_warnings = []
            original = planning.pre_repair_structured_response(
                "SceneDirection", self.previous, classic=self.classic
            )
            previous = self._direction(original, previous_warnings)
        except INVALID_CREATIVE:
            return current, warnings

        # Keep the most complete result. Prefer an early opening and the
        # closest natural duration without cutting narration or moving cues.
        def rank(candidate, issues):
            target = self.lesson["scenes"][self.index]["target_words"]
            words = len(script_tokens(candidate["scene"]["narration"]))
            return (
                candidate["design"] is None,
                "spoken_palette" in issues,
                "late_opening" in issues,
                abs(words - target),
            )

        if previous["design"] is not None and rank(previous, previous_warnings) < rank(
            current, warnings
        ):
            return previous, previous_warnings + ["previous_direction"]
        return current, warnings

    def validate(self, stage, submitted, payload, *, prior=False):
        if stage == pacing.STAGE:
            if submitted.keys() != {"narration"} or not isinstance(submitted["narration"], str):
                raise PlanError("A pacing edit may only return narration.")
            scene = dict(deepcopy(self.paced["scene"]), narration=submitted["narration"])
            verbalize(self.job, scene)
            warnings = []
            edited = self._direction(dict(self.paced, scene=scene), warnings)
            if "late_opening" in warnings:
                raise PlanError("The edit delayed the first drawing.")
            pacing.check_edit(self.paced, edited, self.job["scene_plan"]["target_words"])
            return edited
        if self.patch and not prior:
            submitted = self.patch.apply(submitted)
            stage = "SceneDirection"
        if stage == "SceneDirection" and isinstance(submitted.get("scene"), dict):
            self.review_required |= submitted["scene"].get("claims_risk") == "high"
            verbalize(self.job, submitted["scene"])
        value = planning.pre_repair_structured_response(
            stage, submitted, payload, classic=self.classic
        )
        if stage == "SceneDirection":
            direction, _ = self._best_direction(value, prior)
            return direction
        design = planning.V15SceneDesign.model_validate(value).model_dump()
        design = planning.check_image_budget(
            planning.auto_repair_design(design, self.subject),
            self.subject,
            SIZE,
            self.quality,
            final_layout=self.corrected,
        )
        _check_artist(self.job, design)
        return design

    def _chat(self, client, key, path, stage, payload):
        redraw = self.direction is not None and self.direction.get("repaired", False)
        options = dict(
            correction=self.corrected or redraw,
            language=self.job.get("language", DEFAULT_LANGUAGE),
        )
        model = self.job.get("model")
        # Layout-only repairs cannot revise a single word of a bound script.
        # Keep factual/script turns on their normal review settings.
        guided = "cue_contract" in payload and (
            not options["correction"] or bool(compact.score(payload))
        )

        def candidates():
            if stage == pacing.STAGE:
                yield (
                    apply_model(pacing.body(payload, options["language"]), model),
                    "compact",
                    False,
                )
                return
            if stage == "SceneDirection":
                for profile, caption_guide in (
                    ("strokes", True),
                    ("strokes", False),
                    ("routes", False),
                    ("inventory", False),
                ):
                    inventory = prompts.sarvam_body(
                        stage,
                        payload,
                        inventory_model=model or "sarvam-105b",
                        prior_inventory=profile == "inventory",
                        stroke_layout=profile == "strokes",
                        caption_guide=caption_guide,
                        **options,
                    )
                    yield apply_model(inventory, model, guided=guided), profile, False
            for legacy in (False, True):
                request = partial(
                    prompts.sarvam_body, stage, payload, legacy_limits=legacy, **options
                )
                intent = request()
                yield apply_model(intent, model, guided=guided), "compact", legacy
                if guided:
                    yield apply_model(intent, model), "compact", legacy
                if stage == "SceneDirection":
                    yield apply_model(request(prior_compact=True), model), "compact", legacy
                    yield apply_model(request(classic=True), model), "classic", legacy

        recorded = path / "request.json"
        saved = recorded.read_bytes() if recorded.is_file() else None
        # Only the current format can be sent. An older format must match
        # the entire recorded request and its receipt before replay.
        for body, profile, legacy in candidates():
            if saved is None or saved == _encode(body):
                if stage == "SceneDirection":
                    self.classic = profile == "classic"
                    self.profile = profile
                self.legacy_limits = legacy
                break
        else:
            raise RunError("Direction request changed. No additional request sent.")
        raw = exchange(path, client=client, key=key, url=chat_endpoint(model), body=body)
        return raw, body.get("stream", False)

    def _answer(self, raw, streaming, path, stage, payload, *, replay=False):
        try:
            submitted, usage = read_completion(
                raw, streaming=streaming, allow_complete_length=accepts_complete_length(path)
            )
        except ReplyError as error:
            if not unusable_draft(error, raw, streaming=streaming):
                raise RunError(f"Direction failed ({error}). No additional request sent.") from None
            raise ValueError("Return the complete requested JSON concisely.") from None
        freeze(path / "usage.json", _encode(usage))
        # A paid answer with no saved derivatives can use the complete text.
        legacy = self.legacy_limits and replay
        if stage == "SceneDirection":
            submitted = inkling.expand_direction(
                submitted,
                payload,
                legacy_limits=legacy,
                normalize_inventory=self.profile in {"inventory", "routes", "strokes"},
            )
            _restore_metadata(submitted, payload, legacy_limits=legacy)
        if legacy and stage in ("SceneDirection", "SceneDesign"):
            if stage == "SceneDirection":
                scene = submitted.get("scene")
                if isinstance(scene, dict) and isinstance(scene.get("handoff_question"), str):
                    scene["handoff_question"] = scene["handoff_question"].strip()[:160]
                design = submitted.get("design")
            else:
                design = submitted
            if isinstance(design, dict) and isinstance(design.get("graphics"), list):
                for item in design["graphics"]:
                    if isinstance(item, dict) and isinstance(item.get("description"), str):
                        item["description"] = item["description"].strip()[:2000]
        return submitted

    def run(self, client, key, root):
        name = "direction" if self.direction is None else "design"
        output = root / f"{name}.json"
        correction = root / f"{name}-correction"
        for path in (root / name, correction):
            self.corrected = path == correction
            if not path.exists() and (
                output.exists() or correction.exists() or (root / "board.json").exists()
            ):
                raise RunError(f"Missing {name} receipt. No additional request sent.")
            stage, payload = self.prepare(recorded=path / "request.json")
            # Transport, receipts and local setup errors must never buy a correction.
            raw, streaming = self._chat(client, key, path, stage, payload)
            submitted = None
            try:
                replay = not self.corrected and correction.exists()
                submitted = self._answer(raw, streaming, path, stage, payload, replay=replay)
                value = self.validate(stage, submitted, payload)
                if (
                    self.legacy_limits
                    and output.is_file()
                    and output.read_bytes() != _encode(value)
                ):
                    # An interrupted old request may first be completed under
                    # either version. Only accept the byte-identical derivative.
                    prior = self._answer(raw, streaming, path, stage, payload, replay=not replay)
                    value = self.validate(stage, prior, payload)
            except INVALID_CREATIVE as error:
                if not self.corrected:
                    self.feedback = _feedback(stage, error)
                    self.previous = submitted
                    continue
                if self.paced is not None:
                    # A speech-only correction cannot invalidate the verified artwork.
                    freeze(output, _encode(self.paced))
                    return self.paced
                # A correction can fail while the first candidate is still renderable.
                # Re-run every scene, subject and cue check, using the final layout allowance.
                if self.previous is None:
                    break
                try:
                    operation = "SceneDirection" if self.direction is None else "SceneDesign"
                    value = self.validate(operation, self.previous, payload, prior=True)
                except INVALID_CREATIVE:
                    break
            freeze(output, _encode(value))
            return value
        raise RunError(f"Scene {name} still unusable after one correction. No media submitted.")


def direct(client: httpx.Client, key: str, job: dict, root: Path, *, quality: str = "high") -> dict:
    """Return the one joint direction for review. No image or voice is started here."""
    return _Turn(job, quality).run(client, key, root)


def complete_design(
    client: httpx.Client, key: str, job: dict, root: Path, direction: dict, *, quality: str = "high"
) -> dict:
    """Redraw only when the approved scene actually lacks a usable design."""
    scene = direction["scene"]
    if scene["id"] != job["scene_plan"]["id"]:
        raise RunError("The reviewed scene does not match its plan.")
    design = direction["design"]
    if design is None:
        design = _Turn(job, quality, direction=direction).run(client, key, root)
    return {"scene": scene, "design": design}
