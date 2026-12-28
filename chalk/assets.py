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
from .brief import lesson_brief
from .direction import direct
from .languages import DEFAULT_LANGUAGE, LANGUAGES, Language
from .lesson import LessonRequest
from .paid import digest, freeze
from .planning import director_inputs
from .run import RunError, _encode, run_directory
from .sarvam import ReplyError, read_reply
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


def _load(directory: Path) -> tuple[LessonRequest, list[dict]]:
    try:
        receipt = json.loads((directory / "receipt.json").read_bytes())
        body = (directory / "request.json").read_bytes()
        raw = (directory / "response.bin").read_bytes()
        if (
            receipt["status"] != "complete"
            or digest(body) != receipt["request_sha256"]
            or digest(raw) != receipt["response_sha256"]
        ):
            raise ValueError
        brief = LessonRequest.model_validate_json((directory / "brief.json").read_bytes())
        original = json.loads(body)
        sent = json.loads(original["messages"][1]["content"])
        classic = "teaching" not in sent["quality_contract"]
        if sent != lesson_brief(brief, classic=classic):
            raise ValueError
        plan, _ = read_reply(raw, brief, streaming=original["stream"])
        if brief.notes and _encode(plan.model_dump()) != (directory / "plan.json").read_bytes():
            plan, _ = read_reply(raw, brief, streaming=original["stream"], prior=True)
        jobs = director_inputs(plan, brief, classic=classic)
        if brief.notes and _encode(jobs) != (directory / "directors.json").read_bytes():
            # An earlier paid plan may have counted a fixed condition as a variable.
            jobs = director_inputs(plan, brief, classic=classic, prior=True)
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


def _record(client: httpx.Client, key: str, script: str, settings: dict, directory: Path) -> bytes:
    audio = speech.narrate(
        client=client,
        key=key,
        script=script,
        voice=settings["voice"],
        language=settings.get("language", DEFAULT_LANGUAGE),
        pace=settings["speech_rate"],
        directory=directory / "bulbul",
    )
    freeze(directory / "narration.wav", audio)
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
    for beat, cue in zip(beats, track["cues"], strict=True):
        cue["beat_id"] = beat["id"]
        cue["labels"] = [
            label_onset(label["text"], cue, track["words"], classic=classic)
            for label in beat["labels"]
        ]
    freeze(directory / "timing.json", _encode(track))
    return track


# A scene becomes readable only after its immutable manifest is committed.
# The consumer gets a complete sample clock, never an estimated duration.
type Opening = Callable[[dict, dict[str, Future[dict]]], None]


def _schedule(
    directory: Path,
    jobs: list[dict],
    settings: dict,
    client: httpx.Client,
    sarvam_key: str,
    pruna_key: str,
    workers: int,
    opening: Opening | None = None,
) -> dict | None:
    pending = {}
    committed = {job["scene_plan"]["id"]: Future() for job in jobs}
    scripts = {job["scene_plan"]["id"]: " ".join(job["phrases"]) for job in jobs}
    # A partial scene can already have frozen word times while its board is pending.
    classic = "teaching" not in jobs[0]["quality_contract"]
    recorded = set()
    timeline = None
    ready = {}
    # The approved script fixes the exact speech before illustration direction.
    # Use separate pools so a slow board cannot delay another voice or timing.
    with (
        ThreadPoolExecutor(workers, thread_name_prefix="director") as directors,
        ThreadPoolExecutor(workers, thread_name_prefix="voice") as voices,
        ThreadPoolExecutor(workers, thread_name_prefix="board") as boards,
    ):
        try:
            for job in jobs:
                sid = job["scene_plan"]["id"]
                scene = directory / sid
                scene.mkdir(exist_ok=True)
                marker = scene / "manifest.json"
                if marker.is_file():
                    committed[sid].set_result(json.loads(marker.read_bytes()))
                    recorded.add(sid)
                    continue
                future = directors.submit(
                    direct, client=client, key=sarvam_key, job=job, directory=scene
                )
                pending[future] = (scene, "direction")
                audio = voices.submit(_record, client, sarvam_key, scripts[sid], settings, scene)
                pending[audio] = (scene, "narration")
            while pending:
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    scene, kind = pending.pop(future)
                    sid = scene.name
                    result = future.result()
                    parts = ready.setdefault(sid, {})
                    if kind == "narration":
                        recorded.add(sid)
                        timing = voices.submit(
                            _listen,
                            client,
                            sarvam_key,
                            result,
                            scene,
                            settings.get("language", DEFAULT_LANGUAGE),
                        )
                        pending[timing] = (scene, "transcription")
                        if opening and len(recorded) == len(jobs):
                            timeline = _timeline(directory, jobs)
                            opening(timeline, committed)
                        continue
                    if kind == "direction":
                        director, prompt = result
                        parts["direction"] = director
                        image = boards.submit(
                            pruna.generate,
                            client=client,
                            key=pruna_key,
                            prompt=prompt,
                            quality=settings["quality"],
                            directory=scene / "image",
                        )
                        pending[image] = (scene, "board")
                    elif kind == "transcription":
                        parts["transcription"] = result
                    else:
                        parts["board"] = True
                    if "direction" in parts and "transcription" in parts:
                        parts["track"] = _timing(
                            scene,
                            parts["direction"],
                            scripts[sid],
                            parts.pop("transcription"),
                            classic=classic,
                        )
                    if "track" in parts and "board" in parts:
                        _commit_scene(scene, parts["track"])
                        committed[sid].set_result(
                            json.loads((scene / "manifest.json").read_bytes())
                        )
        except RunError as exc:
            raise RunError(f"{scene.name} {kind}. {exc}") from None
        finally:
            for queued in pending:
                queued.cancel()
            # Unblock a waiting encoder even if any paid task failed.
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


def _commit_scene(scene: Path, track: dict) -> None:
    freeze(
        scene / "manifest.json",
        _encode(
            {
                "id": scene.name,
                "duration_samples": track["duration_samples"],
                "word_count": len(track["words"]),
                "coverage": track["coverage"],
                "sha256": {name: digest((scene / name).read_bytes()) for name in ARTIFACTS},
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
            for name in ARTIFACTS:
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
    voice: str | None = None,
    quality: str = "high",
    workers: int = 6,
    opening: Opening | None = None,
) -> dict:
    """Continue one private lesson. Never create a replacement plan."""
    run = run_directory(root, run_id)
    brief, jobs = _load(run)
    for name, key in (("SARVAM_API_KEY", sarvam_key), ("PRUNA_API_KEY", pruna_key)):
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
        freeze(directory / "settings.json", _encode(settings))
        _verify_committed(directory, jobs)
        timeline = None
        if not (directory / "manifest.json").exists():
            if any(directory.glob("s[0-9][0-9]")) and not (directory / "script").is_dir():
                raise RunError("Missing narration record for a partial run. Check previous usage.")
            scripts = write_script(client=client, key=sarvam_key, jobs=jobs, directory=directory)
            spoken = sum(len(p.split()) for phrases in scripts.values() for p in phrases)
            rate = speech.lesson_pace(voice, brief.pace, spoken, brief.target_words)
            freeze(directory / "speech-rate.json", _encode({"pace": rate, "spoken_words": spoken}))
            assignments = [{**job, "phrases": scripts[job["scene_plan"]["id"]]} for job in jobs]
            timeline = _schedule(
                directory,
                assignments,
                {**settings, "speech_rate": rate},
                client,
                sarvam_key,
                pruna_key,
                min(workers, len(jobs)),
                opening,
            )
        return _assemble(directory, jobs, settings, timeline)
