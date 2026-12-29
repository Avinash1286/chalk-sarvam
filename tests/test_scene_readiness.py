import pytest

from chalk.playback import ready_for_playback


def snapshot():
    progress = {
        "started": 1,
        "target_seconds": 60,
        "scenes": [
            {"id": "s01", "stage": "published", "since": 20},
            {"id": "s02", "stage": "encoding", "since": 50, "audio_ready": 30, "duration": 20.48},
            {"id": "s03", "stage": "verifying", "since": 49, "audio_ready": 25, "duration": 20.48},
        ],
    }
    return progress, {"records": {"0": {}}, "input": {"fps": 25}}


@pytest.mark.parametrize(
    "stage",
    [
        "queued",
        "image_queue",
        "designing",
        "illustrating",
        "editing",
        "inspecting",
        "reviewing",
        "art_ready",
        "failed",
    ],
)
def test_delayed_second_scene(stage):
    progress, state = snapshot()
    progress["scenes"][1]["stage"] = stage
    assert not ready_for_playback(progress, state, 1, 20.48, 800)


def test_guard_does_not_override_deadline():
    progress, state = snapshot()
    assert ready_for_playback(progress, state, 1, 20.48, 50)
    assert not ready_for_playback(progress, state, 1, 10, 50)
    progress["scenes"][1]["provider_wait"] = True
    assert not ready_for_playback(progress, state, 1, 20.48, 50)
    state["records"].update({"1": {}, "2": {}})
    assert ready_for_playback(progress, state, 3, 61.44, 50)


def test_corrupt_state():
    progress, state = snapshot()
    assert not ready_for_playback(progress, state, 0, 0, 50)
    assert not ready_for_playback(progress, state, 3, 61.44, 50)
    assert not ready_for_playback(progress, state, 1, float("nan"), 50)
    assert not ready_for_playback(progress, {}, 1, 20.48, 50)


def test_gateway_verified_markers_obey_short_opening_guard():
    progress, state = snapshot()
    state["records"] = {"0": True, "2": True}
    assert ready_for_playback(progress, state, 1, 20.48, 51)
    progress["scenes"][1]["stage"] = "reviewing"
    assert not ready_for_playback(progress, state, 1, 20.48, 51)
    state["records"]["1"] = False
    assert not ready_for_playback(progress, state, 1, 20.48, 51)
    state["records"]["1"] = True
    assert ready_for_playback(progress, state, 1, 20.48, 51)


def test_audio_stall_only_credits_one_outstanding_recording():
    progress, state = snapshot()
    progress.update(started=0, target_seconds=90)
    progress["scenes"][0].update(audio_ready=40, duration=20)
    for scene in progress["scenes"][1:]:
        del scene["audio_ready"], scene["duration"]
        scene.update(stage="art_ready", since=42)
    assert not ready_for_playback(progress, state, 1, 30, 600)
    state["audio"] = {"1": {"frame_count": 512}}
    assert ready_for_playback(progress, state, 1, 30, 600)


@pytest.mark.parametrize(
    ("verified", "safe"),
    [(True, True), ({"frame_count": 350}, True), ({"frame_count": 349}, False)],
)
def test_verified_clip_has_no_audio_backlog_and_uses_its_measured_duration(verified, safe):
    progress, state = snapshot()
    state["records"]["1"] = verified
    for scene in progress["scenes"][1:]:
        del scene["audio_ready"], scene["duration"]
        scene.update(stage="art_ready", since=42)
    # Only the last scene still needs speech. Its 15 s estimate + 11 s
    # review + 4 s margin just fits a 16 s opener and a 350-frame clip.
    assert ready_for_playback(progress, state, 1, 16, 50) is safe


@pytest.mark.parametrize("stage", ["art_ready", "inspecting"])
def test_waiting_for_renderer_or_selector_keeps_review_reserve(stage):
    progress, state = snapshot()
    state["records"]["1"] = True
    progress["scenes"][2].update(stage=stage, since=20)
    progress["budget"] = {"art_ready": 14, "reviewing": 14, "inspecting": 24}
    assert not ready_for_playback(progress, state, 2, 17.99, 600)
    assert ready_for_playback(progress, state, 2, 18, 600)
    progress["scenes"][2]["provider_wait"] = True
    assert not ready_for_playback(progress, state, 2, 120, 600)


def test_short_opening_waits_when_the_middle_scene_is_late():
    # Observed scene durations and order. The third clip finished early.
    # A 17.28 second buffer ran out before the middle board had committed.
    progress, state = snapshot()
    state["records"]["2"] = True
    late = progress["scenes"][1]
    late.update(stage="queued", since=0)
    late.pop("audio_ready")
    late.pop("duration")
    assert not ready_for_playback(progress, state, 1, 17.28, 30.606)
    late.update(stage="art_ready", since=51.9, audio_ready=51.9, duration=16)
    assert not ready_for_playback(progress, state, 1, 17.28, 51.9)
    late.update(stage="encoding", since=55.016)
    assert ready_for_playback(progress, state, 1, 17.28, 55.016)
