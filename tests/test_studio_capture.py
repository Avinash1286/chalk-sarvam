"""Chrome test inputs must never fall back to a live microphone or a typed prompt."""

import sys
import wave

import pytest

from scripts import check_studio
from tests.studio_worker import question_wav


def test_staged_audio_is_the_original_signal_once_after_a_short_lead_in(tmp_path):
    source = tmp_path / "utterance.wav"
    destination = tmp_path / "capture.wav"
    source.write_bytes(question_wav())
    assert check_studio.microphone(source, destination) == 3500
    with wave.open(str(source)) as original, wave.open(str(destination)) as staged:
        assert original.getframerate() == staged.getframerate()
        lead = staged.getframerate()
        assert staged.readframes(lead) == bytes(2 * lead)
        assert staged.readframes(staged.getnframes()) == original.readframes(original.getnframes())


@pytest.mark.parametrize("frames", [0, 16000, 22 * 16000 + 1])
def test_empty_silent_or_oversize_audio_never_starts_capture(tmp_path, frames):
    source = tmp_path / "bad.wav"
    with wave.open(str(source), "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes((b"\0\0" if frames == 16000 else b"\1\0") * frames)
    with pytest.raises(ValueError):
        check_studio.microphone(source, tmp_path / "capture.wav")


@pytest.mark.parametrize(
    "flags",
    [
        ["--voice-input", "question.wav"],
        ["--live", "--language", "hi-IN"],
        ["--fresh", "--language", "xx", "--topic", "An example"],
        ["--fresh", "--voice-input", "a.wav", "--topic", "Question one", "--topic", "Question two"],
    ],
)
def test_ambiguous_or_unsupported_inputs_stop_before_any_service(monkeypatch, flags):
    monkeypatch.setattr(sys, "argv", ["check_studio", *flags])
    monkeypatch.setattr(check_studio, "settings", lambda: pytest.fail("Reached service setup"))
    with pytest.raises(SystemExit) as result:
        check_studio.main()
    assert result.value.code == 2
