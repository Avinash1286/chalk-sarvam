"""Schedule independent scene work and commit a sample-accurate lesson manifest."""

import json
import os
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import contextmanager
from pathlib import Path

import httpx

from . import pruna, speech
from .alignment import SAMPLE_RATE, align, label_onset
from .brief import lesson_brief
from .direction import direct
from .lesson import LessonRequest
from .paid import digest, freeze
from .planning import director_inputs
from .run import RunError, _encode, run_directory
from .sarvam import ReplyError, read_reply
from .voiceover import write_script


@contextmanager
def _exclusive(directory: Path):
    """Use a kernel lock so process exit frees the run, even after a crash."""
    with (directory / ".assets.lock").open("a+b") as handle:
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
        if json.loads(original["messages"][1]["content"]) != lesson_brief(brief):
            raise ValueError
        plan, _ = read_reply(raw, brief, streaming=original["stream"])
        jobs = director_inputs(plan, brief)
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


def _voice(client: httpx.Client, key: str, director: dict, settings: dict, directory: Path) -> dict:
    script = director["script"]
    audio = speech.narrate(
        client=client,
        key=key,
        script=script,
        voice=settings["voice"],
        pace=settings["speech_rate"],
        directory=directory / "bulbul",
    )
    freeze(directory / "narration.wav", audio)
    observations = speech.transcribe(
        client=client, key=key, wav=audio, directory=directory / "saaras"
    )
    freeze(directory / "observations.json", _encode(observations))
    frames = len(speech.read_pcm(audio)) // 2
    beats = director["beats"]
    try:
        track = align(script, observations, frames, [beat["phrase"] for beat in beats])
    except ValueError:
        raise RunError(
            "Insufficient word timing evidence. Inspect the saved audio and transcript."
        ) from None

    track["duration_samples"] = frames
    track["heading"] = {"text": director["heading"]["text"], "start_sample": 0}
    for beat, cue in zip(beats, track["cues"], strict=True):
        cue["beat_id"] = beat["id"]
        cue["labels"] = [
            label_onset(label["text"], cue, track["words"]) for label in beat["labels"]
        ]
    freeze(directory / "timing.json", _encode(track))
    return track


def _schedule(
    directory: Path,
    jobs: list[dict],
    settings: dict,
    client: httpx.Client,
    sarvam_key: str,
    pruna_key: str,
    workers: int,
) -> None:
    # A slow board must never occupy a director slot or block the next narration.
    with (
        ThreadPoolExecutor(workers, thread_name_prefix="director") as directors,
        ThreadPoolExecutor(workers, thread_name_prefix="voice") as voices,
        ThreadPoolExecutor(workers, thread_name_prefix="board") as boards,
    ):
        pending = {}
        for job in jobs:
            scene = directory / job["scene_plan"]["id"]
            scene.mkdir(exist_ok=True)
            if (scene / "manifest.json").is_file():
                continue
            future = directors.submit(
                direct, client=client, key=sarvam_key, job=job, directory=scene
            )
            pending[future] = (scene, "direction")

        ready = {}
        try:
            while pending:
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    scene, kind = pending.pop(future)
                    result = future.result()
                    if kind == "direction":
                        director, prompt = result
                        audio = voices.submit(_voice, client, sarvam_key, director, settings, scene)
                        image = boards.submit(
                            pruna.generate,
                            client=client,
                            key=pruna_key,
                            prompt=prompt,
                            quality=settings["quality"],
                            directory=scene / "image",
                        )
                        pending[audio] = (scene, "narration")
                        pending[image] = (scene, "board")
                        continue
                    pair = ready.setdefault(scene, {})
                    pair[kind] = result if kind == "narration" else True
                    if len(pair) == 2:
                        _commit_scene(scene, pair["narration"])
        except RunError as exc:
            raise RunError(f"{scene.name} {kind}. {exc}") from None
        finally:
            for queued in pending:
                queued.cancel()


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


def _assemble(directory: Path, jobs: list[dict], settings: dict) -> dict:
    scenes = []
    pcm = bytearray()
    for job in jobs:
        scene = directory / job["scene_plan"]["id"]
        manifest = json.loads((scene / "manifest.json").read_bytes())
        offset = len(pcm) // 2
        pcm.extend(speech.read_pcm((scene / "narration.wav").read_bytes()))
        scenes.append({**manifest, "start_sample": offset, "end_sample": len(pcm) // 2})
    wav = speech.write_wav(bytes(pcm))
    freeze(directory / "lesson.wav", wav)
    manifest = {
        "version": 1,
        "settings": settings,
        "sample_rate": SAMPLE_RATE,
        "duration_samples": len(pcm) // 2,
        "audio_sha256": digest(wav),
        "scenes": scenes,
    }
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
    voice: str = speech.DEFAULT_VOICE,
    quality: str = "high",
    workers: int = 6,
) -> dict:
    """Continue one private lesson. Never create a replacement plan."""
    run = run_directory(root, run_id)
    brief, jobs = _load(run)
    for name, key in (("SARVAM_API_KEY", sarvam_key), ("PRUNA_API_KEY", pruna_key)):
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            raise RunError(f"Configure {name} in the environment or local .env.")
    if quality not in ("high", "medium") or not voice.strip() or workers < 1:
        raise RunError("Choose a voice, high or medium quality, and at least one worker.")
    settings = {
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
        if not (directory / "manifest.json").exists():
            if any(directory.glob("s[0-9][0-9]")) and not (directory / "script").is_dir():
                raise RunError("Missing narration record for a partial run. Check previous usage.")
            scripts = write_script(client=client, key=sarvam_key, jobs=jobs, directory=directory)
            spoken = sum(len(p.split()) for phrases in scripts.values() for p in phrases)
            rate = speech.lesson_pace(voice, brief.pace, spoken, brief.target_words)
            freeze(directory / "speech-rate.json", _encode({"pace": rate, "spoken_words": spoken}))
            assignments = [{**job, "phrases": scripts[job["scene_plan"]["id"]]} for job in jobs]
            _schedule(
                directory,
                assignments,
                {**settings, "speech_rate": rate},
                client,
                sarvam_key,
                pruna_key,
                min(workers, len(jobs)),
            )
        return _assemble(directory, jobs, settings)
