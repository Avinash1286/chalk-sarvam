"""Prepare a private draft of companion text. Never invoked by the website or build."""

import argparse
import json
import os
import time
from pathlib import Path

import httpx
from dotenv import dotenv_values

from chalk.languages import LANGUAGES
from chalk.paid import TRANSLATE, digest, exchange
from chalk.run import RunError, _encode, _save
from showcase.gallery import HERE, companion_language, source_digest

CODES = {profile.name: tag for tag, profile in LANGUAGES.items()}


def draft(lessons, practice, translate):
    result = {}
    for item in lessons:
        slug = item["slug"]
        target = companion_language(item)
        questions = practice[slug]

        def line(text, src=CODES[item["language"]], dst=CODES[target]):
            if not text.strip() or len(text) > 2000:
                raise RunError("Expected a short caption or practice field.")
            return translate(
                {
                    "input": text,
                    "source_language_code": src,
                    "target_language_code": dst,
                    "model": "sarvam-translate:v1",
                    "mode": "formal",
                }
            )

        result[slug] = {
            "language": target,
            "sourceSha256": source_digest(item, questions),
            "captions": [line(cue[2]) for cue in item["captions_ms"]],
            "practice": [
                {
                    "question": line(q["question"]),
                    "choices": [line(c) for c in q["choices"]],
                    "explanation": line(q["explanation"]),
                }
                for q in questions
            ],
        }
    return result


def prepare(lessons, practice, root: Path, *, limit: int, key: str, client: httpx.Client):
    requests = []
    draft(lessons, practice, requests.append)
    chars = sum(len(req["input"]) for req in requests)
    print(f"{len(requests)} fields, {chars} input characters before cache hits.", flush=True)
    if limit == 0:
        return
    if chars > limit:
        raise RunError("Translation exceeds the approved input character budget.")
    next_slot = 0.0

    def translate(body):
        nonlocal next_slot
        slot = root / digest(_encode(body))
        if not slot.exists():
            # Space new submissions for the standard 60 requests/minute tier.
            time.sleep(max(0, next_slot - time.monotonic()))
            next_slot = time.monotonic() + 1.01
        raw = exchange(slot, client=client, key=key, url=TRANSLATE, body=body)
        try:
            value = json.loads(raw)["translated_text"]
        except (ValueError, KeyError, TypeError):
            raise RunError("Invalid translation response. Inspect its receipt.") from None
        if not isinstance(value, str) or not value.strip():
            raise RunError("Empty translation. Inspect its receipt.")
        return value.strip()

    content = draft(lessons, practice, translate)
    _save(root / "draft.json", _encode(content))
    print("Private draft ready. Review all fields before packaging.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--max-characters",
        type=int,
        default=0,
        help="Authorize paid translation up to this many source characters. Default is a dry run.",
    )
    args = parser.parse_args()
    key = ""
    if args.max_characters:
        key = os.getenv("SARVAM_API_KEY") or dotenv_values(
            HERE.parent / ".env", encoding="utf-8-sig", interpolate=False
        ).get("SARVAM_API_KEY")
    with httpx.Client(timeout=45) as client:
        prepare(
            json.loads((HERE / "lessons.json").read_bytes()),
            json.loads((HERE / "practice.json").read_bytes()),
            HERE.parent / "runs" / "gallery-translation",
            limit=args.max_characters,
            key=key or "",
            client=client,
        )


if __name__ == "__main__":
    try:
        main()
    except RunError as exc:
        raise SystemExit(str(exc)) from None
