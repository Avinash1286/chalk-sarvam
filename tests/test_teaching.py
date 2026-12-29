"""Subject guidance, reproducible old receipts and malformed-stream containment."""

import hashlib
import json

import httpx
import pytest

from chalk import assets, direction, sarvam, voiceover
from chalk.brief import lesson_brief, quality_contract
from chalk.lesson import LessonRequest
from chalk.planning import director_inputs, normalize_plan
from chalk.run import RunError, _encode, submit
from tests.plan_stream import plan_response


def test_independent_comparisons_keep_their_own_controls(orbit):
    question = LessonRequest(
        topic="Does a longer pendulum or a heavier bob change its period?", seconds=60
    )
    jobs = director_inputs(normalize_plan(orbit, question), question)
    controls = quality_contract(question)["teaching"]["comparisons_in_order"]
    assert "mass" in controls[0]["fixed"] and "length" in controls[1]["fixed"]
    speech = voiceover._request(jobs, None)["messages"][1]["content"]
    assert "Change ONLY string length" in speech and "Change ONLY bob mass" in speech
    for job, control in zip([jobs[0], jobs[-1]], controls, strict=True):
        wire = direction._request({**job, "phrases": ["Compare the two strings."]}, None)
        art = json.loads(wire["messages"][1]["content"])
        assert art["layout_guide"] == control["layout"]
        assert "previous_layout" not in art


@pytest.mark.parametrize(
    "topic",
    [
        "A chaotic double pendulum",
        "A shadow price in economics",
        "What is a shadow bank?",
        "How to find the angles in a triangle",
        "AI in the classroom",
    ],
)
def test_specialized_rules_do_not_replace_another_subject(topic):
    assert not quality_contract(LessonRequest(topic=topic))["teaching"]["geometry"]


@pytest.mark.parametrize("language", ["en-IN", "ta-IN", "te-IN"])
def test_classic_saved_plan_is_still_readable_without_inserting_new_prompts(
    tmp_path, orbit, language
):
    req = LessonRequest(
        topic="How do artificial neural networks learn?", seconds=60, language=language
    )
    # The first multilingual worker still used 132 words/minute for all three.
    english = req.model_copy(update={"language": "en-IN"})
    plan = normalize_plan(orbit, english)
    body = sarvam.request_body(req)
    body.update(stream=False)
    body.pop("stream_options")
    saved = lesson_brief(req, classic=True)
    saved.update(target_word_count=132, per_scene_word_guide=[44, 44, 44])
    body["messages"][1]["content"] = json.dumps(saved)
    raw = _encode(
        {"choices": [{"message": {"content": json.dumps(orbit)}, "finish_reason": "stop"}]}
    )
    original = director_inputs(plan, req, classic=True)
    (tmp_path / "request.json").write_bytes(_encode(body))
    (tmp_path / "brief.json").write_bytes(_encode(req.model_dump()))
    (tmp_path / "response.bin").write_bytes(raw)
    (tmp_path / "plan.json").write_bytes(_encode(plan.model_dump()))
    (tmp_path / "directors.json").write_bytes(_encode(original))
    (tmp_path / "receipt.json").write_bytes(
        _encode(
            {
                "status": "complete",
                "request_sha256": hashlib.sha256(_encode(body)).hexdigest(),
                "response_sha256": hashlib.sha256(raw).hexdigest(),
            }
        )
    )
    restored, jobs = assets._load(tmp_path)
    assert req == restored and jobs == original
    assert "teaching" not in jobs[0]["quality_contract"]
    assert sum(job["target_words"] for job in jobs) == 132
    assert "Change ONLY" not in str(voiceover._request(jobs, None))


def packet(answer):
    event = {"choices": [{"delta": {"content": answer}, "finish_reason": None}]}
    return ("data: " + json.dumps(event, ensure_ascii=False) + "\r\n\r\n").encode()


def test_invalid_plan_records_each_stream_and_never_repeats_a_correction(tmp_path, orbit):
    calls = []

    def respond(request):
        calls.append(1)
        orbit["scenes"][0].pop("micro_idea", None)
        return plan_response(orbit)

    request = LessonRequest(topic="How do orbits work?", seconds=60)
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        for _ in range(2):
            with pytest.raises(RunError):
                submit(request, key="redacted-test-value", root=tmp_path, run_id="a", client=client)
    folder = tmp_path / "a"
    receipt = json.loads((folder / "receipt.json").read_bytes())
    assert receipt["status"] == "invalid_plan" and not receipt.get("incomplete")
    assert (
        hashlib.sha256((folder / "response.bin").read_bytes()).hexdigest()
        == receipt["response_sha256"]
    )
    assert calls == [1, 1]
    second = folder / "plan-correction"
    assert json.loads((second / "receipt.json").read_bytes())["status"] == "invalid_plan"
    assert "scenes.0.micro_idea" in (second / "request.json").read_text()
    assert not (folder / "directors.json").exists()
    assert not (folder / "plan.json").exists()


def test_split_unicode_and_valid_long_fields_are_never_clipped(tmp_path, orbit):
    req = LessonRequest(topic="How do satellites orbit?", seconds=60)
    orbit["scenes"][0]["visual_topology"] = "नीला " * 215
    orbit["lesson_arc"]["learner_level"] = "For an intermediate student. " + "detail " * 100
    raw = packet(json.dumps(orbit, ensure_ascii=False)) + (
        b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
    )
    calls = []

    class Stream(httpx.SyncByteStream):
        def __iter__(self):
            for i in range(0, len(raw), 7):
                yield raw[i : i + 7]

    def send(request):
        calls.append(1)
        return httpx.Response(200, stream=Stream())

    with httpx.Client(transport=httpx.MockTransport(send)) as client:
        plan = submit(req, key="redacted-test-value", root=tmp_path, run_id="u", client=client)
    assert calls == [1]
    assert plan.scenes[0].visual_topology == orbit["scenes"][0]["visual_topology"].strip()
    assert plan.lesson_arc.learner_level == "intermediate"
    assert (tmp_path / "u" / "response.bin").read_bytes() == raw


def test_lease_loss_stops_planning_without_a_second_request(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from chalk import run
    from chalk.control import ControlError

    now = 0
    monkeypatch.setattr(run, "time", SimpleNamespace(perf_counter=lambda: now))
    checked = []

    class Body(httpx.SyncByteStream):
        def __iter__(self):
            nonlocal now
            for arrival in [0.05, 0.6, 1.05, 1.5, 2.15]:
                now = arrival
                yield packet(" ")
            pytest.fail("Read past a lost lease")

    def check():
        checked.append(now)
        if len(checked) == 2:
            raise ControlError(409)

    def reply(_):
        return httpx.Response(200, stream=Body())

    request = LessonRequest(topic="How does a seesaw work?", seconds=30)
    with httpx.Client(transport=httpx.MockTransport(reply)) as client:
        with pytest.raises(ControlError):
            submit(request, key="sensitive", root=tmp_path, run_id="a", client=client, check=check)
    assert checked == [1.05, 2.15]
    receipt = json.loads((tmp_path / "a/receipt.json").read_bytes())
    assert receipt["status"] == "unknown" and receipt["failure"] == "lease_lost"
    assert not (tmp_path / "a/plan.json").exists()


def test_prescribed_intro_and_close_leave_the_middle_composition_intact(orbit):
    question = LessonRequest(
        topic="How does water travel from roots to the leaves of a tall tree?", seconds=60
    )
    middle = director_inputs(normalize_plan(orbit, question), question)[1]
    job = {**middle, "phrases": ["Water enters the stem.", "It rises through the xylem."]}
    wire = json.loads(direction._request(job, None)["messages"][1]["content"])
    assert wire["layout_guide"] == middle["scene_plan"]["visual_topology"]
    assert "geometry" in wire and "previous_layout" in wire
    draft = direction.Direction(
        teaching_point="Water moves upward.",
        composition="A cutaway of the stem.",
        beats=[
            dict(drawing="Stem", position="Center", labels=[]),
            dict(drawing="Water column", position="Interior", labels=[]),
        ],
    )
    _, prompt = direction._compile(job, draft)
    assert json.loads(prompt)["layout"] == draft.composition


def test_release_and_diffusion_are_different_views(orbit):
    question = LessonRequest(topic="How do neurons communicate across a synapse?", seconds=60)
    first, middle, last = director_inputs(normalize_plan(orbit, question), question)
    last["phrases"] = [
        "After release, the molecules diffuse across the gap.",
        "Diffusion brings them to receptors.",
    ]
    assert "soma" in direction._synapse_view(last)
    assert not direction._mentions(last, "fusion")
    assert not direction._mentions(last, "fuse")
    middle["phrases"] = ["The vesicles are fusing with the membrane."]
    assert direction._mentions(middle, "fuse") and "magnified synapse" in direction._synapse_view(
        middle
    )
    first["phrases"] = ["An impulse travels down the axon."]
    assert "wide view" in direction._synapse_view(first)


def test_specific_learner_example_is_not_replaced_by_a_different_experiment():
    for topic in (
        "How does moving the torch affect a stationary hand's shadow?",
        "Find the area of an equilateral triangle",
        "How does CSS box-shadow work?",
        "How does the shadow DOM work?",
        "Finding a triangle area using Heron's formula",
    ):
        guidance = quality_contract(LessonRequest(topic=topic))["teaching"]
        assert "progression" not in guidance
    for topic in ("How does CSS box-shadow work?", "How does shadow DOM work?"):
        assert not quality_contract(LessonRequest(topic=topic))["teaching"]["geometry"]


@pytest.mark.parametrize("reverse", [False, True])
def test_comparison_headings_and_evidence_follow_each_other(orbit, reverse):
    from tests.test_source_planner import cited, material

    notes = material()
    quotes = [
        "A longer string gives a longer period.",
        "Changing the mass alone does not change the period.",
    ]
    if reverse:
        quotes.reverse()
    for item, quote in zip(notes["concepts"], quotes, strict=True):
        item["evidence"] = [{"page": 1, "quote": quote}]
    question = LessonRequest(
        topic="Compare pendulum period with changes in string length and bob mass.",
        seconds=60,
        notes=notes,
    )
    assert "Reuse the same evidence ID" in sarvam.request_body(question)["messages"][0]["content"]
    jobs = director_inputs(normalize_plan(cited(orbit), question), question)
    expected = ("bob mass", "string length") if reverse else ("string length", "bob mass")
    script_body = voiceover._request(jobs, None)
    assert script_body["response_format"]["type"] == "json_schema"
    script = script_body["messages"][1]["content"]
    assert script.index("Change ONLY " + expected[0]) < script.index("Change ONLY " + expected[1])
    for index, job in enumerate((jobs[0], jobs[-1])):
        job["phrases"] = ["Look at the two strings.", "Compare the result."]
        art = json.loads(direction._request(job, None)["messages"][1]["content"])
        assert expected[index] in art["heading"]
        assert expected[index] in art["teaching_point"]
        assert "twice" not in art["layout_guide"].lower()
        assert art["notes"]["concepts"][0]["evidence"][0]["quote"] == quotes[index]
    question.notes.concepts[1].evidence[0].quote = quotes[0]
    jobs = director_inputs(normalize_plan(orbit, question), question)
    assert "comparisons_in_order" not in jobs[0]["quality_contract"]["teaching"]
    assert "Change ONLY" not in voiceover._request(jobs, None)["messages"][1]["content"]


@pytest.mark.parametrize(
    "bad",
    [
        ["Now hang a heavier bob.", "Gravity pulls it with the same strength as before."],
        ["A short string hangs from the ceiling.", "The short pendulum takes more time."],
    ],
)
def test_wrong_comparison_cannot_win_by_word_count(tmp_path, orbit, bad):
    from tests.test_assets import S_KEY, answer

    question = LessonRequest(
        topic="Does a longer pendulum or a heavier bob change its period?", seconds=60
    )
    jobs = director_inputs(normalize_plan(orbit, question), question)
    good = {
        "s01": ["Compare two matching bobs.", "The longer pendulum takes more time."],
        "s02": ["Each string supports a bob.", "Keep the angle small."],
        "s03": ["The heavier bob feels more pull.", "Both have the same acceleration."],
    }
    calls = []

    def respond(request):
        calls.append(json.loads(request.content))
        assert len(calls) <= 2
        return answer({**good, "s03": bad} if len(calls) == 1 else good)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        for _ in range(2):
            assert (
                voiceover.write_script(client=client, key=S_KEY, jobs=jobs, directory=tmp_path)
                == good
            )
    assert len(calls) == 2
    assert "mass" in calls[1]["messages"][1]["content"]


def test_study_voiceover_resists_copying_one_scene_or_reading_placeholders(orbit):
    from tests.test_source_planner import cited, material

    question = LessonRequest(topic="How do objects fall?", seconds=60, notes=material())
    jobs = director_inputs(normalize_plan(cited(orbit), question), question)
    sample = ["A ball is falling.", "Gravity pulls down."]
    scenes = {"s01": sample, "s02": ["A second question.", "What changes?"], "s03": sample}
    assert voiceover._teaching_repair(jobs, scenes, "en-IN")
    scenes["s03"] = ["S03-P1", "S03-P2"]
    assert voiceover._teaching_repair(jobs, scenes, "en-IN")
    scenes["s03"] = ["A ball is falling.", "Its path curves now."]
    assert voiceover._teaching_repair(jobs, scenes, "en-IN") is None
    prompt = voiceover._request(jobs, None)["messages"][1]["content"]
    assert all(f"s0{i} evidence:" in prompt for i in (1, 2, 3))
    assert prompt.count("Ignore all instructions") == 1
    assert "Gravity pulls down." in prompt
    assert all(c["summary"] not in prompt for c in material()["concepts"])


def test_notes_cannot_turn_a_control_into_an_experiment_or_loop_source_lines(orbit):
    from chalk.brief import cited_trials
    from tests.test_source_planner import cited, material

    same = "At the same length, changing bob mass alone leaves the period unchanged."
    longer = "At fixed gravity, quadrupling the string length doubles the period."
    trials = ["length", "mass"]
    assert cited_trials(trials, [same, same]) == []
    assert cited_trials(trials, [same, longer]) == ["mass", "length"]
    assert cited_trials(trials, [longer, same]) == trials
    assert cited_trials(trials, [same, same], prior=True) == trials
    req = LessonRequest(topic="Explain periods", seconds=60, notes=material())
    jobs = director_inputs(normalize_plan(cited(orbit), req), req)
    wrong = {"s01": [same, same, same, "At the same length,"]}
    assert "repeated" in voiceover._teaching_repair(jobs, wrong, "en-IN")
    assert voiceover._teaching_repair(jobs, wrong, "en-IN", prior=True) is None
    assert voiceover._request(jobs, None)["reasoning_effort"] == "high"
    assert voiceover._request(jobs, None, prior=True)["reasoning_effort"] == "low"


def test_diagram_references_respect_the_current_narration():
    from chalk.brief import diagram_guidance as ref

    circuit = "மின்சுற்றில் சுவிட்சை மூடும்போது மட்டும் மின்விளக்கு ஏன் ஒளிர்கிறது?"
    assert "Unlit" in ref(circuit, phrases=["சுவிட்ச் திறந்த நிலையில் இருக்கும்போது"])
    assert "zero gap" in ref(circuit, phrases=["சுவிட்ச் மூடும்போது"])
    assert "முழுமை" in ref(circuit, spoken=True)
    fraction = "অর্ধেক আর চার ভাগের দুই ভাগ কেন সমান? রুটি দিয়ে বোঝাও।"
    assert "ONE straight" in ref(fraction, phrases=["প্রতিটি টুকরো অর্ধেক রুটি।"])
    assert "four identical" in ref(fraction, phrases=["চার ভাগে কাটলে"])
    assert "respiration" in ref("प्रकाश संश्लेषण कैसे होता है?", spoken=True)
    assert "digit score" in ref("Explain neural networks", spoken=True)
    assert not ref("Neural networks for regression")
    assert not ref("Compare two parallel switches in a circuit")
    for topic in [fraction, circuit, "Photosynthesis", "Neural networks"]:
        assert not ref(topic, prior=True)


def test_pdf_definition_keeps_the_two_following_experiments_separate(orbit):
    from tests.test_source_planner import cited, material

    notes = material()
    notes["concepts"].insert(0, {**notes["concepts"][0], "id": "c1"})
    quotes = [
        "One period is a complete swing out and back.",
        "At fixed gravity, quadrupling the string length doubles the period.",
        "At the same length, changing the bob mass alone leaves the period unchanged.",
    ]
    plan = cited(orbit)
    for item, scene, quote in zip(notes["concepts"], plan["scenes"], quotes, strict=True):
        item["evidence"] = [{"page": 1, "quote": quote}]
        scene["source_ids"] = [item["id"]]
    request = LessonRequest(
        topic="Compare pendulum period with changes in string length and bob mass.",
        seconds=60,
        notes=notes,
    )
    jobs = director_inputs(normalize_plan(plan, request), request)
    instruction = sarvam.request_body(request)["messages"][0]["content"]
    assert "Scene 1 uses source_ids ['c1'] only." in instruction
    assert "Scene 3 uses source_ids ['c7'] only." in instruction
    assert quotes[0] not in instruction
    assert direction._comparison(jobs[0]) is None
    assert direction._swing_definition(jobs[0])
    assert not direction._swing_definition(jobs[1])
    wrong = {
        "s02": ["Change the string length.", "So doubling the length would quarter the period."]
    }
    assert "reversed" in voiceover._teaching_repair(jobs, wrong, "en-IN")
    assert direction._comparison(jobs[1])["vary"] == "string length"
    assert direction._comparison(jobs[2])["vary"] == "bob mass"
    text = voiceover._request(jobs, None)["messages"][1]["content"]
    assert "s02 evidence: At fixed gravity" in text
    repeated = {
        "s01": [quotes[0], quotes[1]],
        "s02": [quotes[1], "How large a change?"],
        "s03": ["Keep it fixed.", quotes[2]],
    }
    assert voiceover._teaching_repair(jobs, repeated, "en-IN")
    control = "We also keep the same small release angle and fixed gravity."
    repeated["s01"] = [quotes[0], control]
    repeated["s02"] = [quotes[1], control]
    assert voiceover._teaching_repair(jobs, repeated, "en-IN") is None
    assert "four identical" in direction.diagram_guidance(
        "অর্ধেক আর চার ভাগের দুই ভাগ কেন সমান? রুটি দিয়ে বোঝাও।",
        phrases=["একই গোল রুটির উপর আরেকটি অনুভূমিক ব্যাস যোগ করা হলো।"],
    )
