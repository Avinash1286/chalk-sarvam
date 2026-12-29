"""Schedule independent scene work and commit a sample-accurate lesson manifest."""

import json
import os
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import contextmanager
from pathlib import Path

import httpx

from . import pruna, speech
from .alignment import SAMPLE_RATE, align, label_onset
from .authoring import author_key
from .brief import lesson_brief
from .direction import direct
from .languages import DEFAULT_LANGUAGE, LANGUAGES, Language
from .lesson import LessonRequest
from .models import provider
from .paid import digest, freeze
from .planning import director_inputs
from .run import RunError, _encode, run_directory
from .sarvam import ReplyError, read_reply
from .stream_progress import SceneSlots
from .voiceover import write_script


@contextmanager
def _exclusive(directory: Path, name: str = ".assets.lock"):
    """Use a kernel lock so process exit frees the run, even after a crash."""
    with (directory / name).open("a+b") as handle:
        try:
            if os.name == "nt":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RunError("This run is already producing assets.") from None
        yield


class _EarlySpeechGuide(LessonRequest):
    """Before voice calibration every language used the English word guide."""

    @property
    def target_words(self) -> int:
        return LessonRequest(topic=self.topic, seconds=self.seconds, pace=self.pace).target_words


def _load(directory: Path) -> tuple[LessonRequest, list[dict]]:
    try:
        from .planning import restore_titles
        from .run import read_captured_plan

        brief = LessonRequest.model_validate_json((directory / "brief.json").read_bytes())
        original, raw, current_titles, plan_version = read_captured_plan(directory, brief)
        sent = json.loads(original["messages"][1]["content"])
        legacy = sent != lesson_brief(brief)
        unscoped_chapter = legacy and sent == lesson_brief(brief, unscoped_chapter=True)
        legacy = legacy and not unscoped_chapter
        classic = legacy and "teaching" not in sent["quality_contract"]
        # A saved plan and every scene director must agree on the entire original
        # teaching brief. Never mix new guidance into a prior paid lesson.
        prior = legacy and sent != lesson_brief(brief, classic=classic, legacy=True)
        replay = brief
        if prior and sent != lesson_brief(brief, classic=classic, prior=True, legacy=legacy):
            if not classic or plan_version != 1 or brief.notes or brief.model:
                raise ValueError
            replay = _EarlySpeechGuide.model_validate(brief.model_dump())
            if sent != lesson_brief(replay, classic=True):
                raise ValueError
            prior = False
        plan, _ = read_reply(
            raw, replay, streaming=original["stream"], legacy=legacy, plan_version=plan_version
        )
        if current_titles:
            restore_titles(plan, brief)
        if (
            legacy
            and brief.notes
            and _encode(plan.model_dump()) != (directory / "plan.json").read_bytes()
        ):
            plan, _ = read_reply(
                raw,
                brief,
                streaming=original["stream"],
                legacy=legacy,
                prior=True,
                plan_version=plan_version,
            )
        jobs = director_inputs(
            plan,
            replay,
            classic=classic,
            prior=prior,
            legacy=legacy,
            unscoped_chapter=unscoped_chapter,
            plan_version=plan_version,
        )
        if legacy and brief.notes and _encode(jobs) != (directory / "directors.json").read_bytes():
            # An earlier paid plan may have counted a fixed condition as a variable.
            jobs = director_inputs(plan, brief, classic=classic, prior=True, legacy=legacy)
        if (
            _encode(plan.model_dump()) != (directory / "plan.json").read_bytes()
            or _encode(jobs) != (directory / "directors.json").read_bytes()
        ):
            raise ValueError
        return brief, jobs
    except (ReplyError, OSError, KeyError, TypeError, ValueError, IndexError):
        raise RunError(
            "Supply a completed, unmodified plan run before generating assets."
        ) from None


# The scene clock is shared by AAC (1024 samples) and video (960 samples).
# Include the original lead and tail, rounding once at the scene boundary.
_LEAD = SAMPLE_RATE // 5
_TAIL = SAMPLE_RATE * 4 // 5
_BLOCK = 16 * (SAMPLE_RATE // 25)


def _planned_rate(brief, jobs, voice):
    """Set one Bulbul rate from the script available before media fan-out."""
    estimates = []
    for job in jobs:
        step = job["scene_plan"]
        budget = step["target_words"]
        spoken = sum(len(line.split()) for line in step.get("spoken_steps", []))
        # A director reauthors a wildly off-budget paragraph. Don't let
        # unusable drafts make every other board unnaturally fast or slow.
        estimates.append(spoken if 0.7 * budget <= spoken <= 1.3 * budget else budget)
    return speech.lesson_pace(voice, brief.pace, sum(estimates), brief.target_words)


def _clock_samples(voice_samples: int) -> int:
    return ((_LEAD + voice_samples + _TAIL + _BLOCK - 1) // _BLOCK) * _BLOCK


def _record(client: httpx.Client, key: str, script: str, settings: dict, directory: Path) -> bytes:
    audio = speech.narrate(
        client=client,
        key=key,
        script=script,
        voice=settings["voice"],
        language=settings.get("language", DEFAULT_LANGUAGE),
        pace=settings["speech_rate"],
        directory=directory / "bulbul",
        units=settings.get("units"),
    )
    output = audio
    if settings.get("pipeline") == "v15":
        # Keep silence out of Saaras. Only the exported track is padded.
        samples = speech.read_pcm(audio)
        total = _clock_samples(len(samples) // 2)
        output = speech.write_wav(
            bytes(2 * _LEAD) + samples + bytes(2 * (total - _LEAD) - len(samples))
        )
    freeze(directory / "narration.wav", output)
    return audio


def _listen(
    client: httpx.Client, key: str, audio: bytes, directory: Path, language: Language
) -> tuple[int, list]:
    observations = speech.transcribe(
        client=client, key=key, wav=audio, directory=directory / "saaras", language=language
    )
    freeze(directory / "observations.json", _encode(observations))
    return len(speech.read_pcm(audio)) // 2, observations


def _timing(directory, director, script, recording, *, classic: bool = False):
    if script != director["script"]:
        raise RunError("The board and recording need the same spoken phrases.")
    frames, observations = recording
    beats = director["beats"]
    try:
        track = align(
            script, observations, frames, [beat["phrase"] for beat in beats], classic=classic
        )
    except ValueError:
        raise RunError(
            "Insufficient word timing evidence. Inspect the saved audio and transcript."
        ) from None

    track["duration_samples"] = frames
    track["heading"] = {"text": director["heading"]["text"], "start_sample": 0}
    if (directory / "spoken.json").is_file():
        from .storyboard.adapter import apply_anchors

        track["voice_samples"] = frames
        track["duration_samples"] = _clock_samples(frames)
        for row in (*track["words"], *track["cues"]):
            row["start_sample"] += _LEAD
            row["end_sample"] += _LEAD
        apply_anchors(director, track)
    for beat, cue in zip(beats, track["cues"], strict=True):
        cue["beat_id"] = beat["id"]
        cue["labels"] = [
            label_onset(label["text"], cue, track["words"], classic=classic)
            for label in beat["labels"]
        ]
    freeze(directory / "timing.json", _encode(track))
    return track


# A scene becomes readable only after its immutable manifest is committed.
# Incremental publication announces the requested duration, then uses actual samples at each cut.
type Opening = Callable[[dict, dict[str, Future[dict]]], None]


def _board(client, sarvam_key, pruna_key, scene, prompt, settings, progress=None):
    joint = settings.get("pipeline") == "v15"
    pruna.generate(
        client=client,
        key=pruna_key,
        prompt=prompt,
        quality=settings["quality"],
        directory=scene / ("image-original" if joint else "image"),
        on_accepted=(lambda: progress("illustrating")) if progress else None,
    )
    if joint:
        from .storyboard.measurement import measure

        if progress:
            progress("inspecting")
        measure(
            client,
            sarvam_key,
            scene,
            language=settings.get("language", DEFAULT_LANGUAGE),
            pruna_key=pruna_key,
            quality=settings["quality"],
            progress=progress,
        )


def _schedule(
    directory: Path,
    jobs: list[dict],
    settings: dict,
    client: httpx.Client,
    sarvam_key: str,
    pruna_key: str,
    workers: int,
    opening: Opening | None = None,
    incremental_seconds: int | None = None,
    *,
    cerebras_key: str = "",
) -> dict | None:
    pending = {}
    committed = SceneSlots(jobs, settings["quality"])
    joint = settings.get("pipeline") == "v15"
    track_progress = joint and opening is not None and incremental_seconds is not None
    classic = not joint and "teaching" not in jobs[0]["quality_contract"]
    recorded = set()
    timeline = None
    ready = {}

    def record_and_align(scene, script, voice):
        audio = _record(client, sarvam_key, script, voice, scene)
        return voices.submit(
            _listen, client, sarvam_key, audio, scene, settings.get("language", DEFAULT_LANGUAGE)
        )

    def release(sid, director, prompt):
        scene = directory / sid
        voice = settings
        if joint:
            spoken = json.loads((scene / "spoken.json").read_bytes())
            units = [u["text"] for u in spoken["narration"]]
            voice = {**settings, "units": units}
            if " ".join(units).split() != director["script"].split():
                raise RunError("The spoken text and board must agree before synthesis.")
        ready[sid] = {"direction": director}
        if track_progress:
            committed.mark(sid, "image_queue")
        pending[voices.submit(record_and_align, scene, director["script"], voice)] = (
            scene,
            "narration",
        )
        signal = (lambda stage: committed.mark(sid, stage)) if track_progress else None
        pending[
            boards.submit(_board, client, sarvam_key, pruna_key, scene, prompt, settings, signal)
        ] = (
            scene,
            "board",
        )

    with (
        ThreadPoolExecutor(1, thread_name_prefix="decisions") as decisions,
        ThreadPoolExecutor(workers, thread_name_prefix="voice") as voices,
        ThreadPoolExecutor(workers, thread_name_prefix="board") as boards,
    ):
        for sid, slot in committed.items():
            marker = directory / sid / "manifest.json"
            if marker.is_file():
                slot.set_result(json.loads(marker.read_bytes()))
                recorded.add(sid)
        try:
            if joint:
                from .storyboard.workflow import scenes

                # Start on the first committed scene. Never delay scene 1 behind
                # a later direction, a script review or the last voice request.
                if opening and incremental_seconds is not None:
                    opening(
                        {
                            "incremental": True,
                            "duration_samples": incremental_seconds * SAMPLE_RATE,
                            "sample_rate": SAMPLE_RATE,
                            "scenes": [],
                        },
                        committed,
                    )
                    opening = None
                stream = scenes(
                    client,
                    author_key(jobs[0].get("model"), sarvam_key, cerebras_key),
                    jobs,
                    directory,
                    settings["quality"],
                    settings["rate"],
                    workers,
                    progress=committed.mark if track_progress else None,
                )
                pending[decisions.submit(next, stream, None)] = (directory, "direction")
            else:
                # Only resume previously receipted work in the format it was authored in.
                for job in jobs:
                    sid = job["scene_plan"]["id"]
                    if sid not in recorded:
                        scene = directory / sid
                        scene.mkdir(exist_ok=True)
                        director, prompt = direct(
                            client=client, key=sarvam_key, job=job, directory=scene
                        )
                        if director["script"] != " ".join(job["phrases"]):
                            raise RunError("Saved speech and board differ.")
                        release(sid, director, prompt)
            if opening and len(recorded) == len(jobs):
                timeline = _timeline(directory, jobs)
                opening(timeline, committed)
            while pending:
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    scene, kind = pending.pop(future)
                    if kind == "direction":
                        decision = future.result()
                        if decision is not None:
                            release(*decision)
                            pending[decisions.submit(next, stream, None)] = (directory, "direction")
                        continue
                    sid = scene.name
                    try:
                        result = future.result()
                    except RunError as exc:
                        raise RunError(f"{sid} {kind}. {exc}") from None
                    parts = ready[sid]
                    if kind == "narration":
                        if track_progress:
                            committed.mark(sid, "recorded")
                        recorded.add(sid)
                        pending[result] = (scene, "transcription")
                        if opening and len(recorded) == len(jobs):
                            timeline = _timeline(directory, jobs)
                            opening(timeline, committed)
                    elif kind == "transcription":
                        director = parts["direction"]
                        parts["track"] = _timing(
                            scene, director, director["script"], result, classic=classic
                        )
                        if track_progress:
                            committed.mark(
                                sid, "aligned", parts["track"]["duration_samples"] / SAMPLE_RATE
                            )
                    else:
                        parts["board"] = True
                        if track_progress:
                            committed.mark(sid, "reviewing")
                    if "track" in parts and "board" in parts:
                        _commit_scene(scene, parts["track"])
                        committed[sid].set_result(
                            json.loads((scene / "manifest.json").read_bytes())
                        )
        finally:
            for queued in pending:
                queued.cancel()
            for slot in committed.values():
                slot.cancel()
    return timeline


ARTIFACTS = (
    "director.json",
    "prompt.json",
    "narration.wav",
    "observations.json",
    "timing.json",
    "image/board.png",
)


V15_ARTIFACTS = (*ARTIFACTS, "board.json", "board_prompt.json", "spoken.json", "selectors.json")


def scene_artifacts(scene: dict) -> tuple[str, ...]:
    """Only fixed relative names are ever accepted in manifests and archives."""
    names = V15_ARTIFACTS if "board.json" in scene["sha256"] else ARTIFACTS
    if set(scene["sha256"]) != set(names):
        raise RunError("Incomplete or unexpected scene artifacts.")
    return names


def _commit_scene(scene: Path, track: dict) -> None:
    names = V15_ARTIFACTS if (scene / "board.json").is_file() else ARTIFACTS
    freeze(
        scene / "manifest.json",
        _encode(
            {
                "id": scene.name,
                "duration_samples": track["duration_samples"],
                "word_count": len(track["words"]),
                "coverage": track["coverage"],
                "sha256": {name: digest((scene / name).read_bytes()) for name in names},
            }
        ),
    )


def _timeline(directory: Path, jobs: list[dict]) -> dict:
    scenes = []
    pcm = bytearray()
    for job in jobs:
        scene = directory / job["scene_plan"]["id"]
        offset = len(pcm) // 2
        pcm.extend(speech.read_pcm((scene / "narration.wav").read_bytes()))
        scenes.append(
            {
                "id": scene.name,
                "start_sample": offset,
                "end_sample": len(pcm) // 2,
                "duration_samples": len(pcm) // 2 - offset,
            }
        )
    wav = speech.write_wav(bytes(pcm))
    freeze(directory / "lesson.wav", wav)
    return {
        "sample_rate": SAMPLE_RATE,
        "duration_samples": len(pcm) // 2,
        "audio_sha256": digest(wav),
        "scenes": scenes,
    }


def bind_scene(slot: dict, committed: dict) -> dict:
    if slot["id"] != committed["id"] or slot["duration_samples"] != committed["duration_samples"]:
        raise RunError("The scene does not match the narration clock.")
    return {**committed, "start_sample": slot["start_sample"], "end_sample": slot["end_sample"]}


def _assemble(directory: Path, jobs: list[dict], settings: dict, timeline=None) -> dict:
    clock = timeline or _timeline(directory, jobs)
    scenes = [
        bind_scene(slot, json.loads((directory / slot["id"] / "manifest.json").read_bytes()))
        for slot in clock["scenes"]
    ]
    manifest = {"version": 1, "settings": settings, **clock, "scenes": scenes}
    freeze(directory / "manifest.json", _encode(manifest))
    return manifest


def _verify_committed(directory: Path, jobs: list[dict]) -> None:
    """Never replace lost or damaged published media with a second generation."""
    committed = (directory / "manifest.json").exists()
    try:
        for job in jobs:
            scene = directory / job["scene_plan"]["id"]
            marker = scene / "manifest.json"
            if not committed and not marker.exists():
                continue
            manifest = json.loads(marker.read_bytes())
            for name in scene_artifacts(manifest):
                if digest((scene / name).read_bytes()) != manifest["sha256"][name]:
                    raise ValueError
    except (ValueError, KeyError, TypeError, OSError):
        raise RunError(
            "Committed assets missing or changed. Restore this run from backup."
        ) from None


def build(
    *,
    root: Path,
    run_id: str,
    client: httpx.Client,
    sarvam_key: str,
    pruna_key: str,
    cerebras_key: str = "",
    voice: str | None = None,
    quality: str = "high",
    workers: int = 6,
    opening: Opening | None = None,
    incremental: bool = False,
) -> dict:
    """Continue one private lesson. Never create a replacement plan."""
    run = run_directory(root, run_id)
    brief, jobs = _load(run)
    credentials = [("SARVAM_API_KEY", sarvam_key), ("PRUNA_API_KEY", pruna_key)]
    if provider(brief.model) == "cerebras":
        credentials.append(("CEREBRAS_API_KEY", cerebras_key))
        if any(job.get("model") != brief.model for job in jobs):
            raise RunError("The scene author does not match the selected Cerebras model.")
    for name, key in credentials:
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            raise RunError(f"Configure {name} in the environment or local .env.")
    profile = LANGUAGES[brief.language]
    if voice is None:
        voice = profile.default_voice
    if quality not in ("high", "medium") or voice not in profile.voices or workers < 1:
        raise RunError(
            "Check settings. Choose a compatible voice, high or medium quality, and at least one worker."
        )
    settings = {
        **({"language": brief.language} if brief.language != DEFAULT_LANGUAGE else {}),
        "voice": voice,
        "pace": brief.pace,
        "quality": quality,
        "plan_sha256": digest((run / "directors.json").read_bytes()),
    }
    with _exclusive(run):
        directory = run / "assets"
        directory.mkdir(mode=0o700, exist_ok=True)
        path = directory / "settings.json"
        saved = json.loads(path.read_bytes()) if path.exists() else None
        legacy = (directory / "script").is_dir() or (saved is not None and "pipeline" not in saved)
        if legacy and provider(brief.model) == "cerebras":
            raise RunError("A Cerebras lesson cannot use the archived Sarvam pipeline.")
        if not legacy:
            settings["pipeline"] = "v15"
            # Existing receipts bind the original speed. Recompute the same
            # rate on resume and never introduce it into a historical request.
            if (saved is None or "speech_rate" in saved) and all(
                job["scene_plan"].get("spoken_steps") for job in jobs
            ):
                settings["speech_rate"] = _planned_rate(brief, jobs, voice)
        freeze(path, _encode(settings))
        _verify_committed(directory, jobs)
        timeline = None
        if not (directory / "manifest.json").exists():
            assignments = jobs
            if legacy:
                if not (directory / "script" / "receipt.json").is_file():
                    raise RunError(
                        "Missing narration record for a partial run. Check previous usage."
                    )
                scripts = write_script(
                    client=client, key=sarvam_key, jobs=jobs, directory=directory
                )
                spoken = sum(len(p.split()) for phrases in scripts.values() for p in phrases)
                rate = speech.lesson_pace(voice, brief.pace, spoken, brief.target_words)
                freeze(
                    directory / "speech-rate.json", _encode({"pace": rate, "spoken_words": spoken})
                )
                assignments = [{**job, "phrases": scripts[job["scene_plan"]["id"]]} for job in jobs]
            else:
                rate = settings.get("speech_rate") or speech.lesson_pace(
                    voice, brief.pace, brief.target_words, brief.target_words
                )
            timeline = _schedule(
                directory,
                assignments,
                {**settings, "speech_rate": rate, "rate": brief.target_words / brief.seconds},
                client,
                sarvam_key,
                pruna_key,
                min(workers, len(jobs)),
                opening,
                brief.seconds if incremental else None,
                cerebras_key=cerebras_key,
            )
        return _assemble(directory, jobs, settings, timeline)
