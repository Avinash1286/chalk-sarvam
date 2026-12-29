"""Replay measured cut points without requesting any new provider output."""

from chalk.playback import ready_for_playback
from chalk.stream_progress import Forecast, Milestone, SceneSlots, _History


def _snapshot():
    forecast = Forecast(("replay", "high"))
    third = {"id": "s03", "stage": "queued", "since": 7.4}
    progress = {
        "started": 7.4,
        "target_seconds": 60,
        "forecast": forecast,
        "scenes": [
            dict(id="s01", stage="verifying", audio_ready=26.98, duration=19.84, since=42),
            dict(id="s02", stage="verifying", audio_ready=42.78, duration=21.76, since=48),
            third,
        ],
    }
    state = {
        "records": {"0": {"frame_count": 496}, "1": {"frame_count": 544}},
        "input": {"fps": 25},
    }
    return progress, state, third


def test_aligned_audio_and_edit_progress_release_the_same_two_verified_scenes():
    progress, state, third = _snapshot()
    assert not ready_for_playback(progress, state, 2, 41.6, 50.65)
    forecast = progress["forecast"]
    for note in (
        Milestone("designing", 7.4),
        Milestone("image_queue", 37.18),
        Milestone("illustrating", 37.55),
        Milestone("recorded", 41.1),
        Milestone("aligned", 42.82, 21.12),
        Milestone("inspecting", 43.17),
        Milestone("editing", 47.67),
    ):
        forecast.note(third, note)
    assert third["audio_ready"] == 42.82 and third["duration"] == 21.12
    assert ready_for_playback(progress, state, 2, 41.6, 50.65)
    assert not ready_for_playback(progress, state, 2, 30, 50.65)
    assert not ready_for_playback(progress, state, 2, 41.6, 120)
    forecast.note(third, Milestone("remapping", 53.37))
    assert ready_for_playback(progress, state, 2, 41.6, 53.37)
    progress["provider_pressure"] = True
    assert not ready_for_playback(progress, state, 2, 41.6, 53.37)
    forecast.note(third, Milestone("art_ready", 60.46))
    assert ready_for_playback(progress, state, 2, 41.6, 60.46)


def test_never_infer_the_last_scene_from_audio_alone():
    progress, state, third = _snapshot()
    forecast = progress["forecast"]
    forecast.note(third, Milestone("aligned", 42.82, 21.12))
    assert third["stage"] == "queued"
    assert not ready_for_playback(progress, state, 2, 41.6, 50.65)


def test_alignment_or_encoder_stall_waits_for_actual_progress():
    progress, state, third = _snapshot()
    forecast = progress["forecast"]
    forecast.note(third, Milestone("recorded", 20))
    forecast.note(third, Milestone("reviewing", 50))
    assert not ready_for_playback(progress, state, 2, 41.6, 51)
    forecast.note(third, Milestone("aligned", 52, 21))
    assert ready_for_playback(progress, state, 2, 41.6, 52)
    forecast.note(third, Milestone("encoding", 53))
    assert not ready_for_playback(progress, state, 2, 41.6, 83)
    forecast.note(third, Milestone("verifying", 84))
    assert ready_for_playback(progress, state, 2, 41.6, 84)


def test_adaptive_history_requires_enough_observations_and_keeps_slow_tail():
    history = _History()
    for n in range(1, 21):
        history.record(n)
    assert history.tail(0) == 19
    assert history.tail(4) == 16
    assert history.tail(10) is None  # only ten comparable samples
    for _ in range(64):
        history.record(2)
    assert history.tail(0) == 2


def test_slow_scene_history_delays_a_similar_future_scene_only():
    forecast = Forecast(("test-only-model", "high"))
    scene = {"id": "s01", "duration": 16}
    for n in range(12):
        forecast.note(scene, Milestone("inspecting", n))
        forecast.verified(scene, n + 60)
    assert forecast.estimate(scene, 4, 22) == 56
    assert forecast.estimate({**scene, "duration": 35}, 4, 22) == 22
    assert Forecast(("other", "high")).estimate(scene, 4, 22) == 22


def test_progress_does_not_complete_the_scene_promise():
    slots = SceneSlots([{"scene_plan": {"id": "s01"}}], "high")
    slots.mark("s01", "aligned", 18.3)
    sid, kind, note = slots.events.get_nowait()
    assert sid == "s01" and kind == "progress"
    assert note.stage == "aligned" and note.seconds == 18.3
    assert not slots["s01"].done()


def test_only_an_active_local_preparation_can_use_a_fast_first_scene():
    progress, state, _ = _snapshot()
    first, second, third = progress["scenes"]
    state["records"] = {"0": {"frame_count": 496}, "2": {"frame_count": 528}}
    forecast = progress["forecast"]
    forecast.note(first, Milestone("preparing", 30))
    forecast.verified(first, 34)
    forecast.note(second, Milestone("art_ready", 36))
    assert not ready_for_playback(progress, state, 1, 19.84, 37)
    forecast.note(second, Milestone("preparing", 37))
    assert ready_for_playback(progress, state, 1, 19.84, 38)
    assert not ready_for_playback(progress, state, 1, 19.84, 50)
    first["render_seconds"] = 9
    assert not ready_for_playback(progress, state, 1, 19.84, 38)
    del first["render_seconds"]
    assert not ready_for_playback(progress, state, 1, 19.84, 38)
