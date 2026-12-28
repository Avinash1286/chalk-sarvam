"""Exercise the full private pipeline without a live service or API keys."""

import base64
import io
import json
import threading
from collections import Counter

import httpx
import pytest
from PIL import Image

from chalk import pruna, speech
from chalk.__main__ import main
from chalk.alignment import SAMPLE_RATE
from chalk.assets import _exclusive, _timing, build
from chalk.direction import direct
from chalk.lesson import LessonRequest
from chalk.paid import STT, TTS, digest
from chalk.run import RunError, submit
from chalk.sarvam import ENDPOINT
from tests.plan_stream import plan_response

S_KEY = "test-sarvam-credential"
P_KEY = "test-pruna-credential"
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


def read(path):
    return json.loads(path.read_bytes())


def answer(obj):
    return httpx.Response(
        200,
        json={
            "id": "turn",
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


class Providers:
    def __init__(self, *, overlap=False, interrupt=False):
        self.calls = Counter()
        self.overlap = overlap
        self.interrupt = interrupt
        self.directions = threading.Barrier(3, timeout=8)
        self.media = threading.Barrier(6, timeout=8)
        self.lock = threading.Lock()
        data = io.BytesIO()
        Image.new("RGB", pruna.SIZE, "white").save(data, format="PNG")
        self.png = data.getvalue()
        self.pcm = b"\x01\x00" * SAMPLE_RATE * 2

    def __call__(self, request):
        url = str(request.url)
        with self.lock:
            self.calls[url] += 1
            number = self.calls[url]
        if request.url.host == "api.sarvam.ai":
            assert (
                request.headers["api-subscription-key"] == S_KEY and "apikey" not in request.headers
            )
        else:
            assert (
                request.headers["apikey"] == P_KEY and "api-subscription-key" not in request.headers
            )
        if url == ENDPOINT:
            body = json.loads(request.content)
            assert "max_tokens" not in body and "max_completion_tokens" not in body
            assert body["model"] == "sarvam-105b"
            assert body["response_format"]["json_schema"]["strict"]
            assert "$ref" not in str(body["response_format"])
            if body["response_format"]["json_schema"]["name"] == "lesson_voiceover":
                return answer({k: PHRASES for k in ("s01", "s02", "s03")})
            assert json.loads(body["messages"][1]["content"])["spoken_phrases"] == {
                "ink_1": PHRASES[0],
                "ink_2": PHRASES[1],
            }
            if self.overlap:
                self.directions.wait()
            return answer(DRAFT)
        if url == TTS:
            if self.overlap:
                self.media.wait()
            assert json.loads(request.content)["text"] == SCRIPT
            wav = speech.write_wav(self.pcm)
            return httpx.Response(200, json={"audios": [base64.b64encode(wav).decode()]})
        if url == STT:
            assert self.pcm in request.content
            observations = [
                {"text": w, "start": i / 4, "end": i / 4 + 0.2}
                for i, w in enumerate(SCRIPT.split())
            ]
            return httpx.Response(200, json={"words": observations})
        if url == pruna.ENDPOINT:
            if self.overlap:
                self.media.wait()
            return httpx.Response(201, json={"id": f"p{number}"})
        if "/status/" in url:
            return httpx.Response(
                200, json={"status": "succeeded", "output": "/v1/predictions/delivery/finished.png"}
            )
        assert url == pruna.ENDPOINT + "/delivery/finished.png"
        if self.interrupt and number == 1:
            raise httpx.ReadTimeout("network failure")
        return httpx.Response(200, content=self.png, headers={"Content-Type": "image/png"})


def assets(root, handler, **kwargs):
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        return build(
            root=root, run_id="orbit", client=client, sarvam_key=S_KEY, pruna_key=P_KEY, **kwargs
        )


def offline(request):
    pytest.fail(f"Unexpected network call to {request.url.host}")


def test_generation_worker_from_brief_to_stream_with_recorded_contracts(
    tmp_path, monkeypatch, orbit
):
    from PIL import ImageDraw

    from chalk import worker

    monkeypatch.chdir(tmp_path)
    providers = Providers()
    image = Image.new("RGB", pruna.SIZE, "white")
    ImageDraw.Draw(image).ellipse((330, 340, 480, 490), fill="#e9761c", outline="black", width=5)
    data = io.BytesIO()
    image.save(data, format="PNG")
    providers.png = data.getvalue()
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
            assert str(request.url) == ENDPOINT
            planned = True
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
            yield json.dumps({"topic": QUESTION, "seconds": 60}).encode()

        def upload(self, data, mime):
            self.files.append((data, mime))
            return {"size": len(data)}

        def call(self, op, **body):
            assert body["lease"] == "ours"
            if op == "segment":
                self.maps.append(body["cueMaps"])
                published.set()
            if op == "start":
                assert ("checkpoint" in body) == ("start" in self.events)
            if op != "heartbeat":
                self.events.append(op)
            return {"ok": True}

    monkeypatch.setattr(httpx, "Client", client)
    settings = {"CHALK_ENABLE_PAID": "1", "PRUNA_API_KEY": P_KEY, "SARVAM_API_KEY": S_KEY}
    store = Store()
    job = dict(kind="generate", id="abc", lease="ours", source={})
    assert worker.process(store, job, settings)
    assert store.events[:2] == ["start", "segment"]
    assert sorted(store.events[2:4]) == ["segment", "start"]
    assert store.events[4:] == ["finish"]
    assert store.files[0][1] == "video/mp2t"
    assert [kind for _, kind in store.files[3:]] == ["video/mp4", "image/jpeg"]
    (checkpoint,) = (data for data, kind in store.files if kind == "application/zip")
    assert Image.open(io.BytesIO(store.files[4][0])).size == (640, 360)
    assert store.files[3][0][4:8] == b"ftyp"
    # Scene 2 starts inside the first TS segment, before the last board exists.
    assert [[m["startMs"] for m in maps] for maps in store.maps] == [[0, 2000], [4000]]
    second = store.maps[0][1]
    assert second["scene"] == 2 and second["language"] == "en-IN"
    assert second["cues"][1]["words"][0] == {"atMs": 2750, "text": "Gravity"}
    graphic = next(r for r in second["regions"] if r["kind"] == "graphic")
    assert graphic["id"] == "s02:g001"
    left, top, right, bottom = graphic["box"]
    assert 0 <= left < right <= 1 and 0 <= top < bottom <= 1
    assert 2000 < graphic["atMs"] < 4000 and graphic["atMs"] % 40 == 0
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
    assert lesson["duration_samples"] == 6 * SAMPLE_RATE
    assert speech.read_pcm((folder / "lesson.wav").read_bytes()) == api.pcm * 3
    for i, scene in enumerate(lesson["scenes"]):
        sub = folder / scene["id"]
        assert scene["start_sample"] == i * 2 * SAMPLE_RATE
        assert scene["end_sample"] == (i + 1) * 2 * SAMPLE_RATE
        assert scene["coverage"] == 1
        director = read(sub / "director.json")
        assert director["script"] == SCRIPT
        prompt = (sub / "prompt.json").read_text(encoding="utf-8")
        assert prompt == read(sub / "image" / "request.json")["input"]["prompt"]
        assert SCRIPT not in prompt and "phrase" not in prompt and QUESTION not in prompt
        assert json.loads(prompt)["features"][1]["labels"][0]["text"] == "Gravity"
        track = read(sub / "timing.json")
        assert track["heading"]["start_sample"] == 0
        assert track["cues"][1]["beat_id"] == director["beats"][1]["id"]
        assert track["cues"][1]["start_sample"] == 18000
        assert track["cues"][1]["labels"] == [
            {"text": "Gravity", "start_sample": 18000, "source": "saaras"}
        ]
        assert (sub / "image" / "board.png").read_bytes() == api.png
    assert api.calls[ENDPOINT] == 5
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
    assert SCRIPT not in output and QUESTION not in output
    assert json.loads(output)["seconds"] == 6


def test_resume_only_accepted_gets_after_interrupted_transfer(planned):
    api = Providers(interrupt=True)
    with pytest.raises(RunError, match="transfer interrupted"):
        assets(planned, api)
    assert not (planned / "orbit" / "assets" / "manifest.json").exists()
    lesson = assets(planned, api)
    assert len(lesson["scenes"]) == 3
    assert api.calls[pruna.ENDPOINT + "/delivery/finished.png"] == 4
    assert api.calls[ENDPOINT] == 5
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


def test_speech_does_not_wait_for_first_director(planned):
    api = Providers()
    speech_started = threading.Event()

    def request(req):
        if str(req.url) == TTS:
            speech_started.set()
        if str(req.url) == ENDPOINT and b"board_direction" in req.content:
            assert speech_started.wait(5)
        return api(req)

    assets(planned, request, workers=1)
    assert api.calls[TTS] == 3


def test_unfinished_scene_waiters_are_released_on_failure(planned, monkeypatch):
    slots = {}
    recording_ready = threading.Event()

    def open_preview(clock, committed):
        slots.update(committed)
        assert clock["duration_samples"] == SAMPLE_RATE * 6
        recording_ready.set()

    def fail_board(**kwargs):
        assert recording_ready.wait(5)
        raise RunError("No board.")

    monkeypatch.setattr(pruna, "generate", fail_board)
    with pytest.raises(RunError, match="No board"):
        assets(planned, Providers(), opening=open_preview)
    assert len(slots) == 3 and all(slot.cancelled() for slot in slots.values())
    assert not (planned / "orbit/assets/manifest.json").exists()
