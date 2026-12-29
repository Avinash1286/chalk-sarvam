"""Exercise the full private pipeline without a live service or API keys."""

import base64
import io
import json
import re
import threading
from collections import Counter

import httpx
import pytest
from PIL import Image, ImageDraw, ImageFont

from chalk import pruna, speech
from chalk.__main__ import main
from chalk.alignment import SAMPLE_RATE
from chalk.assets import _exclusive, _planned_rate, _timing, build
from chalk.direction import direct
from chalk.lesson import LessonRequest
from chalk.paid import STT, TTS, digest
from chalk.run import RunError, submit
from chalk.sarvam import ENDPOINT
from tests.plan_stream import plan_response
from tests.storyboard_fixtures import direction, selectors

S_KEY = "test-sarvam-credential"
P_KEY = "test-pruna-credential"
C_KEY = "test-cerebras-credential"
C_CHAT = "https://api.cerebras.ai/v1/chat/completions"
QUESTION = "Why do satellites orbit?"
DRAFT = {
    "teaching_point": "Gravity accelerates the falling stone downward.",
    "composition": "One stone moving down beside a cliff.",
    "beats": {
        "ink_1": {
            "position": "top left",
            "drawing": "Round orange stone beside a cliff edge.",
            "labels": [],
        },
        "ink_2": {
            "position": "below the stone",
            "drawing": "A straight downward blue arrow.",
            "labels": [{"text": "Gravity", "position": "right of arrow"}],
        },
    },
}
PHRASES = ["Drop the stone.", "Gravity pulls it down."]
SCRIPT = "Drop the stone. Gravity pulls it down."


# Distinguishable PCM per scene catches crossed results from concurrent requests.
ORBIT = {
    "s01": [
        "Drop a stone from the edge of a tall cliff and watch where it lands.",
        "Gravity pulls the stone toward Earth, so it falls straight down to the ground. How can a satellite keep moving without falling to Earth?",
    ],
    "s02": [
        "Now throw the stone sideways from that same high cliff instead of simply dropping it.",
        "Gravity still pulls it down, but its sideways motion takes it farther before it lands. A faster throw covers more ground in the same time.",
    ],
    "s03": [
        "Throw it fast enough and the ground curves away as the stone moves around Earth.",
        "Gravity keeps bending its path toward Earth, but now it keeps missing the ground. This constant falling around Earth is what we call an orbit.",
    ],
}
SCRIPTS = {sid: " ".join(lines) for sid, lines in ORBIT.items()}
# The synthetic recording lasts 880 ms. The renderer pads the leading 200 ms,
# reading hold and final silence to three complete 15,360-sample blocks.
CLIP_SAMPLES = 3 * 15_360
CLIP_MS = CLIP_SAMPLES * 1000 // SAMPLE_RATE
VOICE_SAMPLES = 880 * SAMPLE_RATE // 1000
LEAD = 4_800


def orbit_direction(scene):
    return direction(
        scene,
        ORBIT[scene["id"]],
        [
            ("A round orange stone next to the edge of a cliff.", "#E9761C", (200, 350, 150, 175)),
            ("A blue arc tracking the fall.", "#0079D9", (480, 345, 320, 320)),
        ],
        caption="Gravity",
    )


def orbit_board(title):
    image = Image.new("RGB", pruna.SIZE, "white")
    draw = ImageDraw.Draw(image)
    draw.text((768, 60), title, anchor="mt", font=ImageFont.load_default(60), fill="black")
    draw.ellipse((338, 309, 482, 448), fill="#e9761c", outline="black", width=5)
    draw.arc((743, 305, 1222, 900), start=270, end=350, fill="#0079D9", width=12)
    draw.text((1220, 619), "Gravity", anchor="mt", font=ImageFont.load_default(45), fill="black")
    data = io.BytesIO()
    image.save(data, format="PNG")
    return data.getvalue()


def read(path):
    return json.loads(path.read_bytes())


def answer(obj, *, model=None):
    return httpx.Response(
        200,
        json={
            "id": "turn",
            **({"model": model} if model else {}),
            "choices": [{"message": {"content": json.dumps(obj)}, "finish_reason": "stop"}],
            "usage": {"total_tokens": 95},
        },
    )


@pytest.fixture
def planned(tmp_path, orbit):
    root = tmp_path / "runs"
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: plan_response(orbit))
    ) as client:
        submit(
            LessonRequest(topic=QUESTION, seconds=60),
            key=S_KEY,
            root=root,
            run_id="orbit",
            client=client,
        )
    return root


def check_credentials(request):
    names = ("authorization", "api-subscription-key", "apikey")
    credentials = {k: request.headers[k] for k in names if k in request.headers}
    expected = {
        "api.sarvam.ai": {"api-subscription-key": S_KEY},
        "api.cerebras.ai": {"authorization": f"Bearer {C_KEY}"},
        "api.pruna.ai": {"apikey": P_KEY},
    }
    assert credentials == expected[request.url.host]


class Providers:
    def __init__(self, *, overlap=False, interrupt=False, cerebras=None):
        self.cerebras = cerebras
        self.calls = Counter()
        self.overlap = overlap
        self.interrupt = interrupt
        self.directions = threading.Barrier(3, timeout=8)
        self.media = threading.Barrier(6, timeout=8)
        self.lock = threading.Lock()
        self.png = {}
        self.stages = Counter()
        self.pcm = {sid: bytes((n, 0)) * VOICE_SAMPLES for n, sid in enumerate(ORBIT, 1)}

    def __call__(self, request):
        url = str(request.url)
        with self.lock:
            self.calls[url] += 1
            number = self.calls[url]
        check_credentials(request)
        if url in (ENDPOINT, C_CHAT):
            body = json.loads(request.content)
            stage = body["response_format"]["json_schema"]["name"]
            with self.lock:
                self.stages[stage] += 1
            if stage in ("Annotation", "SelectorPatch"):
                assert url == ENDPOINT and body["model"] == "gemma4"
                return answer(selectors(body), model=body["model"])
            assert url == (C_CHAT if self.cerebras else ENDPOINT)
            assert body["stream"] is False
            assert "max_tokens" not in body and "max_completion_tokens" not in body
            assert body["model"] == (self.cerebras or "sarvam-105b")
            assert body["response_format"]["json_schema"]["strict"]
            assert "$ref" not in str(body["response_format"])
            assert body["response_format"]["json_schema"]["name"] == "SceneDirection"
            task = json.loads(body["messages"][1]["content"])["task"]
            if self.overlap:
                self.directions.wait()
            return answer(orbit_direction(task["scene_plan"]), model=body["model"])
        if url == TTS:
            if self.overlap:
                self.media.wait()
            text = json.loads(request.content)["text"]
            sid = next(sid for sid, script in SCRIPTS.items() if text == script)
            wav = speech.write_wav(self.pcm[sid])
            return httpx.Response(200, json={"audios": [base64.b64encode(wav).decode()]})
        if url == STT:
            sid = next(sid for sid, pcm in self.pcm.items() if pcm in request.content)
            observations = [
                {"text": w, "start": i / 50, "end": i / 50 + 0.018}
                for i, w in enumerate(SCRIPTS[sid].split())
            ]
            return httpx.Response(200, json={"words": observations})
        if url == pruna.ENDPOINT:
            if self.overlap:
                self.media.wait()
            composition = json.loads(json.loads(request.content)["input"]["prompt"])["composition"]
            title = re.search("“([^”]+)”", composition)[1]
            with self.lock:
                self.png[f"p{number}"] = orbit_board(title)
            return httpx.Response(201, json={"id": f"p{number}"})
        if "/status/" in url:
            pid = url.rsplit("/", 1)[1]
            return httpx.Response(
                200, json={"status": "succeeded", "output": f"/v1/predictions/delivery/{pid}.png"}
            )
        assert url.startswith(pruna.ENDPOINT + "/delivery/")
        with self.lock:
            if self.interrupt:
                self.interrupt = False
                raise httpx.ReadTimeout("network failure")
        pid = url.rsplit("/", 1)[1].removesuffix(".png")
        return httpx.Response(200, content=self.png[pid], headers={"Content-Type": "image/png"})


def assets(root, handler, **kwargs):
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        return build(
            root=root, run_id="orbit", client=client, sarvam_key=S_KEY, pruna_key=P_KEY, **kwargs
        )


def offline(request):
    pytest.fail(f"Unexpected network call to {request.url.host}")


@pytest.mark.parametrize("model", ["inkling-2-small", "qwen-3.8-27b", "gpt-oss-120b"])
def test_cerebras_worker_requires_its_own_key_before_any_planning(tmp_path, monkeypatch, model):
    from chalk import worker

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(httpx.Client, "send", lambda self, request, **kw: offline(request))
    settings = {
        "CHALK_ENABLE_PAID": "1",
        "PRUNA_API_KEY": P_KEY,
        "SARVAM_API_KEY": S_KEY,
        "CEREBRAS_API_KEY": "",
    }
    source = json.dumps({"topic": QUESTION, "seconds": 60, "model": model}).encode()
    with pytest.raises(RunError, match="CEREBRAS_API_KEY"):
        worker.generate(settings, source, tmp_path, "missing", lambda **kw: None, None)
    assert not (tmp_path / "missing").exists()


@pytest.mark.parametrize(
    "cerebras", [None, "qwen-3.8-27b", "inkling-2-small"], ids=["legacy", "cerebras", "inkling"]
)
def test_generation_worker_from_brief_to_stream_with_recorded_contracts(
    tmp_path, monkeypatch, orbit, cerebras
):
    from chalk import worker

    monkeypatch.chdir(tmp_path)
    providers = Providers(cerebras=cerebras)
    planned = False
    published = threading.Event()
    last_board = pruna.generate

    def gated_board(**kwargs):
        # Do not let the final board finish until a real TS prefix is published.
        if kwargs["directory"].parent.name == "s03":
            assert published.wait(30), "Opening stalled behind the final board."
        return last_board(**kwargs)

    monkeypatch.setattr(pruna, "generate", gated_board)

    def mock(request):
        nonlocal planned
        if not planned:
            check_credentials(request)
            assert str(request.url) == (C_CHAT if cerebras else ENDPOINT)
            body = json.loads(request.content)
            assert body["model"] == (cerebras or "sarvam-105b")
            assert body["stream"] is True
            planned = True
            if cerebras:
                choice = {"delta": {"content": json.dumps(orbit)}, "finish_reason": "stop"}
                packet = {"model": cerebras, "choices": [choice], "usage": {"total_tokens": 42}}
                return httpx.Response(200, text=f"data: {json.dumps(packet)}\n\ndata: [DONE]\n\n")
            return plan_response(orbit)
        return providers(request)

    original = httpx.Client

    def client(**kwargs):
        return original(**kwargs, transport=httpx.MockTransport(mock))

    class Store:
        def __init__(self):
            self.events = []
            self.files = []
            self.maps = []

        def chunks(self, source):
            brief = {"topic": QUESTION, "seconds": 60}
            if cerebras:
                brief["model"] = cerebras
            yield json.dumps(brief).encode()

        def upload(self, data, mime):
            self.files.append((data, mime))
            return {"size": len(data)}

        def call(self, op, **body):
            assert body["lease"] == "ours"
            if op == "segment":
                self.maps.append(body["cueMaps"])
                published.set()
            if op == "start":
                assert body["incremental"] is True
                assert ("checkpoint" in body) == ("start" in self.events)
                if self is store and "checkpoint" not in body:
                    assert body["sceneEnds"] == []
                else:
                    assert body["sceneEnds"] == [i * CLIP_MS / 1000 for i in (1, 2, 3)]
            if op != "heartbeat":
                self.events.append(op)
            return {"ok": True}

    monkeypatch.setattr(httpx, "Client", client)
    settings = {
        "CHALK_ENABLE_PAID": "1",
        "PRUNA_API_KEY": P_KEY,
        "SARVAM_API_KEY": S_KEY,
        "CEREBRAS_API_KEY": C_KEY,
    }
    store = Store()
    job = dict(kind="generate", id="abc", lease="ours", source={})
    assert worker.process(store, job, settings)
    assert providers.stages["SceneDirection"] == 3
    assert providers.calls[C_CHAT] == (3 if cerebras else 0)
    assert providers.calls[TTS] == providers.calls[STT] == providers.calls[pruna.ENDPOINT] == 3
    assert store.events[0] == "start"
    assert store.events.index("segment") < store.events.index("playable")
    assert sorted(store.events[2:-1]) == ["playable", "segment", "segment", "start"]
    assert store.events[-1] == "finish"
    assert store.files[0][1] == "video/mp2t"
    assert [kind for _, kind in store.files[-2:]] == ["video/mp4", "image/jpeg"]
    (checkpoint,) = (data for data, kind in store.files if kind == "application/zip")
    assert Image.open(io.BytesIO(store.files[-1][0])).size == (640, 360)
    assert store.files[-2][0][4:8] == b"ftyp"
    # Each independently approved clip now begins exactly on a segment boundary.
    assert [[m["startMs"] for m in maps] for maps in store.maps] == [[0], [CLIP_MS], [2 * CLIP_MS]]
    assert [maps[0]["endMs"] for maps in store.maps] == [CLIP_MS, 2 * CLIP_MS, 3 * CLIP_MS]
    second = store.maps[1][0]
    assert second["scene"] == 2 and second["language"] == "en-IN"
    assert second["cues"][1]["words"][0] == {"atMs": CLIP_MS + 500, "text": "Gravity"}
    graphic = next(r for r in second["regions"] if r["kind"] == "graphic")
    assert graphic["id"] == "s02:part1"
    left, top, right, bottom = graphic["box"]
    assert 0 <= left < right <= 1 and 0 <= top < bottom <= 1
    assert CLIP_MS < graphic["atMs"] < 2 * CLIP_MS and graphic["atMs"] % 40 == 0
    assert QUESTION not in json.dumps(store.maps) and "composition" not in json.dumps(store.maps)
    counts = providers.calls.copy()
    # A replacement host needs only the committed bundle. All paid work stays off.
    replay = Store()
    replay.chunks = lambda source: iter([checkpoint])
    assert worker.process(replay, {**job, "checkpoint": True, "attempt": 2, "title": "Orbit"}, {})
    assert replay.files == [f for f in store.files if f[1] != "application/zip"]
    assert replay.maps == store.maps
    assert providers.calls == counts
    # A second attempt must stop at the immutable plan reservation.
    assert not worker.process(store, job, settings)
    assert providers.calls == counts and store.events[-1] == "fail"


def test_real_asset_pipeline_overlap_timing_and_order(planned, monkeypatch, capsys):
    api = Providers(overlap=True)
    lesson = assets(planned, api)
    folder = planned / "orbit" / "assets"
    assert lesson == read(folder / "manifest.json")
    assert [s["id"] for s in lesson["scenes"]] == ["s01", "s02", "s03"]
    assert lesson["duration_samples"] == 3 * CLIP_SAMPLES
    assert lesson["settings"]["pipeline"] == "v15"
    assert not (folder / "script").exists()
    before = bytes(2 * LEAD)
    after = bytes(2 * (CLIP_SAMPLES - LEAD - VOICE_SAMPLES))
    expected = b"".join(before + pcm + after for pcm in api.pcm.values())
    assert speech.read_pcm((folder / "lesson.wav").read_bytes()) == expected
    for i, scene in enumerate(lesson["scenes"]):
        sub = folder / scene["id"]
        assert scene["start_sample"] == i * CLIP_SAMPLES
        assert scene["end_sample"] == (i + 1) * CLIP_SAMPLES
        assert scene["coverage"] == 1
        director = read(sub / "director.json")
        scene_data = read(sub / "board.json")["scene"]
        recorded = read(sub / "bulbul/chunk-01/request.json")["text"]
        assert scene_data["narration"] == director["script"] == recorded == SCRIPTS[scene["id"]]
        assert " ".join(b["phrase"] for b in director["beats"]) == recorded
        assert scene_data["beats"][1]["phrase"] == director["beats"][1]["anchor"]
        prompt = (sub / "prompt.json").read_text(encoding="utf-8")
        assert prompt == read(sub / "image-original" / "request.json")["input"]["prompt"]
        assert recorded not in prompt and "narration" not in prompt and QUESTION not in prompt
        assert "“Gravity”" in json.loads(prompt)["composition"]
        assert read(sub / "board_prompt.json")["typography"]["main_heading"]["text"] in prompt
        track = read(sub / "timing.json")
        assert track["heading"]["start_sample"] == 0
        assert track["cues"][1]["beat_id"] == director["beats"][1]["id"]
        assert track["cues"][1]["start_sample"] == LEAD + 15 * SAMPLE_RATE // 50
        assert track["cues"][1]["labels"] == [
            {"text": "Gravity", "start_sample": LEAD + 15 * SAMPLE_RATE // 50, "source": "saaras"}
        ]
        assert (sub / "image" / "board.png").read_bytes() == orbit_board(scene_data["title"])
    assert api.stages["SceneDirection"] == 3
    for url in [TTS, STT, pruna.ENDPOINT]:
        assert api.calls[url] == 3
    for file in folder.rglob("*"):
        if file.is_file() and not file.name.startswith("."):
            assert S_KEY.encode() not in file.read_bytes()
            assert P_KEY.encode() not in file.read_bytes()
    assert assets(planned, offline) == lesson
    monkeypatch.chdir(planned.parent)
    monkeypatch.setenv("SARVAM_API_KEY", S_KEY)
    monkeypatch.setenv("PRUNA_API_KEY", P_KEY)
    monkeypatch.setattr(httpx.Client, "send", lambda self, request, **kw: offline(request))
    assert main(["assets", "--run-id", "orbit"]) == 0
    output = capsys.readouterr().out
    assert all(script not in output for script in SCRIPTS.values()) and QUESTION not in output
    assert json.loads(output)["seconds"] == 3 * CLIP_SAMPLES / SAMPLE_RATE


def test_resume_only_accepted_gets_after_interrupted_transfer(planned):
    api = Providers(interrupt=True)
    with pytest.raises(RunError, match="transfer interrupted"):
        assets(planned, api)
    assert not (planned / "orbit" / "assets" / "manifest.json").exists()
    lesson = assets(planned, api)
    assert len(lesson["scenes"]) == 3
    assert sum(n for url, n in api.calls.items() if "/delivery/" in url) == 4
    assert api.stages["SceneDirection"] == 3
    for url in [TTS, STT, pruna.ENDPOINT]:
        assert api.calls[url] == 3


def test_interrupted_classic_scene_replays_its_frozen_word_and_label_times(tmp_path):
    script = "Choose the first mark."
    director = {
        "script": script,
        "heading": {"text": "Marks"},
        "beats": [{"id": "b1", "phrase": script, "labels": [{"text": "1st"}]}],
    }
    heard = [
        {"text": w, "start": i / 2, "end": i / 2 + 0.4}
        for i, w in enumerate("Choose the 1st mark".split())
    ]
    recording = 2 * SAMPLE_RATE, heard
    saved = _timing(tmp_path, director, script, recording, classic=True)
    assert saved["words"][2]["source"] == "interpolated"
    assert saved["cues"][0]["labels"] == [{"text": "1st", "start_sample": 0, "source": "phrase"}]
    assert _timing(tmp_path, director, script, recording, classic=True) == saved
    with pytest.raises(RunError, match="Existing timing.json differs"):
        _timing(tmp_path, director, script, recording)
    assert read(tmp_path / "timing.json") == saved

    current = tmp_path / "current"
    current.mkdir()
    track = _timing(current, director, script, recording)
    assert track["words"][2]["source"] == "saaras"
    assert track["cues"][0]["labels"] == [
        {"text": "1st", "start_sample": 24_000, "source": "saaras"}
    ]


@pytest.mark.parametrize(
    "name", ["plan.json", "brief.json", "response.bin", "directors.json", "request.json"]
)
def test_changed_plan_blocks_new_spend(planned, name):
    (planned / "orbit" / name).write_bytes(b"{}")
    with pytest.raises(RunError, match="unmodified"):
        assets(planned, offline)


def test_frozen_settings_and_integrity_checks(planned):
    assets(planned, Providers())
    with pytest.raises(RunError, match="settings"):
        assets(planned, offline, voice="different")
    (planned / "orbit" / "assets" / "s02" / "image" / "board.png").unlink()
    with pytest.raises(RunError, match="missing or changed"):
        assets(planned, offline)


def test_duplicate_invocation_excluded(planned):
    with _exclusive(planned / "orbit"), pytest.raises(RunError, match="already"):
        assets(planned, offline)


def test_no_paid_work_if_pruna_key_missing(planned):
    with httpx.Client(transport=httpx.MockTransport(offline)) as client:
        with pytest.raises(RunError, match="PRUNA_API_KEY"):
            build(root=planned, run_id="orbit", sarvam_key=S_KEY, pruna_key="", client=client)
    assert not (planned / "orbit" / "assets").exists()


@pytest.mark.parametrize("valid_repair", [True, False])
def test_only_one_correction_even_after_restart(planned, valid_repair):
    directory = planned / "orbit"
    job = {**read(directory / "directors.json")[0], "phrases": PHRASES}
    bodies = []

    def respond(request):
        bodies.append(json.loads(request.content))
        return answer(DRAFT if valid_repair and len(bodies) == 2 else {"beats": []})

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        for _ in range(2):
            if valid_repair:
                director, _ = direct(client=client, key=S_KEY, job=job, directory=directory)
                assert director["script"] == SCRIPT
            else:
                with pytest.raises(RunError, match="one correction"):
                    direct(client=client, key=S_KEY, job=job, directory=directory)
                assert not (directory / "director.json").exists()
    assert len(bodies) == 2
    assert "fix_fields" in bodies[1]["messages"][1]["content"]


@pytest.mark.parametrize("failure", ["timeout", "malformed", "refused"])
def test_no_creative_correction_on_missing_receipt(planned, failure):
    directory = planned / "orbit"
    job = {**read(directory / "directors.json")[0], "phrases": PHRASES}
    calls = []

    def timeout(request):
        calls.append(request)
        if failure == "malformed":
            return httpx.Response(200, content=b"partial")
        if failure == "refused":
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {"content": None, "refusal": "declined"},
                            "finish_reason": "stop",
                        }
                    ]
                },
            )
        raise httpx.ReadTimeout("lost")

    with httpx.Client(transport=httpx.MockTransport(timeout)) as client:
        for _ in range(2):
            with pytest.raises(RunError):
                direct(client=client, key=S_KEY, job=job, directory=directory)
    assert len(calls) == 1
    assert not (directory / "correction").exists()


def test_overlong_direction_gets_clean_repair_then_private_review(planned):
    directory = planned / "orbit"
    job = {**read(directory / "directors.json")[0], "phrases": PHRASES}
    requests = []

    def repeat(request):
        request_json = json.loads(request.content)
        requests.append(json.loads(request_json["messages"][1]["content"]))
        return answer({**DRAFT, "composition": "Same repeated sentence. " * 90})

    with httpx.Client(transport=httpx.MockTransport(repeat)) as client:
        with pytest.raises(RunError, match="one correction"):
            direct(client=client, key=S_KEY, job=job, directory=directory)
    assert len(requests) == 2
    assert "prior" not in requests[1]["repair"]
    assert requests[1]["repair"]["fix_fields"] == [["composition"]]
    path = directory / "reviewed-direction.json"
    reviewed = {"draft": DRAFT, "response_sha256": "0" * 64}
    with httpx.Client(transport=httpx.MockTransport(offline)) as client:
        path.write_text(json.dumps(reviewed))
        with pytest.raises(RunError, match="mismatched"):
            direct(client=client, key=S_KEY, job=job, directory=directory)
        reviewed["response_sha256"] = digest((directory / "correction/response.bin").read_bytes())
        path.write_text(json.dumps(reviewed))
        director, _ = direct(client=client, key=S_KEY, job=job, directory=directory)
    assert director["script"] == SCRIPT
    assert director["composition"] == DRAFT["composition"]


def test_unrelated_narration_never_reaches_media_even_with_valid_cues(planned):
    """A complete design and suitable duration cannot rescue off-topic speech."""
    attempts = Counter()
    lock = threading.Lock()

    def off_topic(request):
        assert str(request.url) == ENDPOINT
        body = json.loads(request.content)
        assert body["response_format"]["json_schema"]["name"] == "SceneDirection"
        scene = json.loads(body["messages"][1]["content"])["task"]["scene_plan"]
        with lock:
            attempts[scene["id"]] += 1
        draft = orbit_direction(scene)
        draft["scene"]["narration"] = (
            "A wet towel dries faster in a breeze because moving air carries water vapor "
            "out of the fabric. More liquid can evaporate into dry air. Hang the towel "
            "in an open space and feel the difference an hour later."
        )
        first, second = draft["scene"]["beats"]
        first["phrase"] = "A wet towel"
        second["phrase"] = "More liquid can evaporate"
        return answer(draft)

    for _ in range(2):
        with pytest.raises(RunError, match="one correction"):
            assets(planned, off_topic, workers=1)
    assert attempts["s01"] == 2 and max(attempts.values()) == 2
    directory = planned / "orbit/assets"
    assert not (directory / "manifest.json").exists()
    assert not list(directory.glob("s*/board.json"))
    assert not list(directory.glob("s*/bulbul"))
    assert not list(directory.glob("s*/image-original"))


def test_factual_review_holds_only_the_flagged_scenes(planned):
    api = Providers()
    recorded = threading.Event()
    painted = threading.Event()
    reviewed = threading.Event()

    def request(req):
        if str(req.url) == ENDPOINT:
            body = json.loads(req.content)
            stage = body["response_format"]["json_schema"]["name"]
            if stage == "SceneDirection":
                plan = json.loads(body["messages"][1]["content"])["task"]["scene_plan"]
                if plan["id"] != "s01":
                    return answer(orbit_direction({**plan, "claims_risk": "high"}))
            if stage == "FastScriptReview":
                rows = json.loads(body["messages"][1]["content"])["task"]["scenes"]
                assert [row["id"] for row in rows] == ["s02", "s03"]
                assert not reviewed.is_set()
                assert recorded.wait(8) and painted.wait(8)
                reviewed.set()
                return answer({"issues": []})
        elif str(req.url) == TTS:
            if json.loads(req.content)["text"] == SCRIPTS["s01"]:
                recorded.set()
            else:
                assert reviewed.is_set()
        elif str(req.url) == pruna.ENDPOINT:
            if "THE FALLING STONE" in json.loads(req.content)["input"]["prompt"]:
                painted.set()
            else:
                assert reviewed.is_set()
        return api(req)

    lesson = assets(planned, request)
    assert reviewed.is_set() and len(lesson["scenes"]) == 3
    assert api.calls[TTS] == api.calls[pruna.ENDPOINT] == 3
    assert assets(planned, offline) == lesson


def test_speech_waits_for_its_own_direction_only(planned):
    api = Providers()
    first_voice = threading.Event()
    first_board = threading.Event()

    def request(req):
        if str(req.url) == ENDPOINT and b'"SceneDirection"' in req.content:
            task = json.loads(json.loads(req.content)["messages"][1]["content"])["task"]
            if task["scene_plan"]["id"] == "s02":
                assert first_voice.wait(5) and first_board.wait(5)
        elif str(req.url) == TTS and json.loads(req.content)["text"] == SCRIPTS["s01"]:
            assert (planned / "orbit/assets/s01/board.json").is_file()
            first_voice.set()
        elif str(req.url) == pruna.ENDPOINT:
            assert (planned / "orbit/assets/s01/board.json").is_file()
            first_board.set()
        return api(req)

    assets(planned, request, workers=1)
    assert api.calls[TTS] == 3


def test_unfinished_scene_waiters_are_released_on_failure(planned, monkeypatch):
    slots = {}
    recording_ready = threading.Event()

    def open_preview(clock, committed):
        slots.update(committed)
        assert clock["duration_samples"] == 3 * CLIP_SAMPLES
        recording_ready.set()

    def fail_board(**kwargs):
        assert recording_ready.wait(5)
        raise RunError("No board.")

    monkeypatch.setattr(pruna, "generate", fail_board)
    with pytest.raises(RunError, match="No board"):
        assets(planned, Providers(), opening=open_preview)
    assert len(slots) == 3 and all(slot.cancelled() for slot in slots.values())
    assert not (planned / "orbit/assets/manifest.json").exists()


@pytest.mark.parametrize("words,estimate", [(36, 36), (44, 44), (51, 51), (105, 44), (0, 44)])
def test_shared_narration_rate_uses_planned_words_and_ignores_unusable_drafts(words, estimate):
    request = LessonRequest(topic=QUESTION, seconds=120)
    row = {"scene_plan": {"spoken_steps": ["word " * words], "target_words": 44}}
    actual = _planned_rate(request, [row] * 6, speech.DEFAULT_VOICE)
    assert actual == speech.lesson_pace(speech.DEFAULT_VOICE, "normal", 6 * estimate, 264)
