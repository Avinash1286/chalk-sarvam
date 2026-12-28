import base64
import io
import json
import wave
from email import policy
from email.parser import BytesParser

import httpx
import pytest

from chalk.languages import LANGUAGES
from chalk.run import RunError
from chalk.speech import DEFAULT_VOICE, lesson_pace, narrate, transcribe

TEST_KEY = "offline-sarvam-example-value"
SECOND = b"\x00\x01" * 24_000


def wav(pcm=SECOND, rate=24_000, channels=1, width=2):
    data = io.BytesIO()
    with wave.open(data, "wb") as audio:
        audio.setparams((channels, width, rate, 0, "NONE", "not compressed"))
        audio.writeframes(pcm)
    return data.getvalue()


def bulbul_reply(audio):
    return {"audios": [base64.b64encode(audio).decode("ascii")]}


def multipart(request):
    header = f"Content-Type: {request.headers['content-type']}\r\n\r\n".encode()
    message = BytesParser(policy=policy.default).parsebytes(header + request.content)
    return {
        part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
        for part in message.iter_parts()
    }


@pytest.mark.parametrize(
    "language,script",
    [
        ("hi-IN", "प्रकाश बिखरता है।"),
        ("bn-IN", "আলো ছড়িয়ে পড়ে।"),
        ("mr-IN", "प्रकाश पसरतो."),
        ("ta-IN", "ஒளி சிதறுகிறது."),
        ("te-IN", "కాంతి చెల్లాచెదురవుతుంది."),
        ("gu-IN", "પ્રકાશ વિખેરાય છે."),
        ("kn-IN", "ಬೆಳಕು ಚದುರುತ್ತದೆ."),
        ("ml-IN", "പ്രകാശം ചിതറുന്നു."),
        ("pa-IN", "ਰੌਸ਼ਨੀ ਖਿੰਡ ਜਾਂਦੀ ਹੈ।"),
        ("od-IN", "ଆଲୋକ ବିଚ୍ଛୁରିତ ହୁଏ।"),
    ],
)
def test_same_language_for_audio_and_word_evidence(tmp_path, language, script):
    voice = LANGUAGES[language].default_voice
    calls = []

    def handle(request):
        calls.append(request.url.path)
        if request.url.path == "/text-to-speech":
            body = json.loads(request.content)
            assert body["speaker"] == voice and body["language_code"] == language
            assert body["text"] == script
            return httpx.Response(200, json=bulbul_reply(wav()))
        body = multipart(request)
        assert body["language_code"].decode() == language
        assert body["mode"] == b"transcribe"
        assert body["timestamp_granularity"] == b"word"
        assert body["file"] == wav()
        return httpx.Response(
            200, json={"words": [{"text": script.split()[0], "start": 0.01, "end": 0.5}]}
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        for _ in range(2):
            audio = narrate(
                client=client,
                script=script,
                voice=voice,
                language=language,
                key=TEST_KEY,
                pace=1,
                directory=tmp_path / "bulbul",
            )
            words = transcribe(
                client=client,
                key=TEST_KEY,
                wav=audio,
                language=language,
                directory=tmp_path / "saaras",
            )
            assert words[0]["text"] == script.split()[0]
        with pytest.raises(RunError, match="changed"):
            transcribe(
                client=client,
                key=TEST_KEY,
                wav=audio,
                language="en-IN",
                directory=tmp_path / "saaras",
            )
    assert calls == ["/text-to-speech", "/speech-to-text"]


@pytest.mark.parametrize(
    ("pace", "factor", "voice"),
    [
        ("slow", 0.84, DEFAULT_VOICE),
        ("normal", 0.93, DEFAULT_VOICE),
        ("brisk", 1.1, "dev_en_conversational"),
    ],
)
def test_bulbul_wire_contract(tmp_path, pace, factor, voice):
    assert DEFAULT_VOICE == "aparna_en_edtech"
    script = "Notice how the ball curves."

    def handle(request):
        assert request.method == "POST"
        assert request.url == "https://api.sarvam.ai/text-to-speech"
        assert request.headers["api-subscription-key"] == TEST_KEY
        assert json.loads(request.content) == {
            "model": "bulbul:v4-flash",
            "speaker": voice,
            "language_code": "en-IN",
            "text": script,
            "speech_sample_rate": 24_000,
            "output_audio_codec": "wav",
            "pace": factor,
        }
        return httpx.Response(200, json=bulbul_reply(wav()))

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        audio = narrate(
            client=client,
            script=script,
            key=TEST_KEY,
            voice=voice,
            pace=lesson_pace(voice, pace, 132, 132),
            directory=tmp_path,
        )
    assert audio == wav()


def test_long_narration_splits_at_sentence_and_joins_pcm(tmp_path):
    parts = [("Follow the stone. " * 130).strip(), "It keeps curving " * 20 + "down."]
    sent = []

    def handle(request):
        sent.append(json.loads(request.content)["text"])
        return httpx.Response(200, json=bulbul_reply(wav(SECOND * len(sent))))

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        audio = narrate(
            client=client,
            key=TEST_KEY,
            voice=DEFAULT_VOICE,
            pace=1.0,
            script=" ".join(parts),
            directory=tmp_path,
        )
    assert sent == parts
    assert audio == wav(SECOND * 3)


@pytest.mark.parametrize(
    "response",
    [
        {"audios": []},
        {"audios": ["private!"]},
        bulbul_reply(b"bad wav"),
        bulbul_reply(wav(b"")),
        bulbul_reply(wav()[:-2]),
        bulbul_reply(wav(rate=16_000)),
        bulbul_reply(wav(channels=2)),
        bulbul_reply(wav(width=1)),
    ],
)
def test_malformed_audio_is_not_forwarded(tmp_path, response):
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=response))
    with httpx.Client(transport=transport) as client, pytest.raises(RunError) as error:
        narrate(
            client=client,
            script="private",
            key=TEST_KEY,
            voice=DEFAULT_VOICE,
            pace=1.0,
            directory=tmp_path,
        )
    assert "private" not in str(error.value)


def test_saaras_sends_exact_audio_and_preserves_unknown_times(tmp_path):
    audio = wav(SECOND * 30)
    words = [
        {"text": "A", "start": 0.01, "end": 0.12},
        {"text": "stone", "start": None, "end": None},
    ]

    def handle(request):
        assert request.method == "POST"
        assert request.url == "https://api.sarvam.ai/speech-to-text"
        assert request.headers["api-subscription-key"] == TEST_KEY
        assert multipart(request) == {
            "file": audio,
            "model": b"saaras:v4",
            "mode": b"transcribe",
            "timestamp_granularity": b"word",
            "language_code": b"en-IN",
        }
        return httpx.Response(200, json={"words": words, "transcript": "A stone"})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        assert transcribe(client=client, key=TEST_KEY, wav=audio, directory=tmp_path) == words


def test_saaras_splits_at_pauses_without_losing_audio_or_word_offsets(tmp_path):
    silence = bytes(24_000)
    pcm = (SECOND * 27 + silence) * 2 + SECOND * 7
    clips = []

    def handle(request):
        with wave.open(io.BytesIO(multipart(request)["file"]), "rb") as source:
            assert source.getnframes() <= 30 * 24_000
            clips.append(source.readframes(source.getnframes()))
        return httpx.Response(200, json={"words": [{"text": "A", "start": 0.1, "end": 0.4}]})

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        words = transcribe(client=client, key=TEST_KEY, wav=wav(pcm), directory=tmp_path)
        # Replaying the measured words must not submit any of the clips again.
        assert transcribe(client=client, key=TEST_KEY, wav=wav(pcm), directory=tmp_path) == words
    assert len(clips) == len(words) == 3
    assert b"".join(clips) == pcm
    assert all(part.endswith(bytes(480)) for part in clips[:-1])
    offset = 0
    for part, word in zip(clips, words, strict=True):
        assert word["start"] == pytest.approx(offset + 0.1)
        assert word["end"] == pytest.approx(offset + 0.4)
        offset += len(part) / 48_000


@pytest.mark.parametrize(
    "response", [{}, {"words": []}, {"words": [{"text": "A", "start": "private", "end": 1}]}]
)
def test_saaras_rejects_missing_or_invalid_word_data(tmp_path, response):
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json=response))
    with httpx.Client(transport=transport) as client, pytest.raises(RunError) as error:
        transcribe(client=client, key=TEST_KEY, wav=wav(), directory=tmp_path)
    assert "private" not in str(error.value)


def test_script_pace_adjustment_is_bounded_and_tracks_actual_length():
    assert lesson_pace(DEFAULT_VOICE, "normal", 131, 132) == 0.92
    assert lesson_pace(DEFAULT_VOICE, "normal", 210, 132) == 1.07
    assert lesson_pace(DEFAULT_VOICE, "normal", 20, 132) == 0.79
    assert lesson_pace("another", "normal", 132, 132) == 1.0
