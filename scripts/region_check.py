"""Replay private saved first answers with no network or new paid requests."""

import argparse
import json
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

from PIL import Image

from chalk.animation import mapping
from chalk.paid import digest
from chalk.storyboard.measurement import SelectorTurn, _first_review, _inspect


def read(path):
    return json.loads(path.read_bytes())


def replay(scene, saved, *, export=False):
    record = read(scene / "selectors.json")
    board = read(scene / "board.json")
    source = (scene / "image-original/board.png").read_bytes()
    selected = (scene / "image/board.png").read_bytes()
    original_sha = digest(source)
    selected_sha = digest(selected)
    matching = (original_sha, selected_sha) == (record["original_sha256"], record["source_sha256"])
    if digest((scene / "board.json").read_bytes()) != record["board_sha256"]:
        raise ValueError("Board changed")
    if not matching:
        # Re-delivered PNGs may use different lossless compression. Only admit
        # unedited sources with the archived renderer's exact final RGB hash.
        with Image.open(scene / "image/board.png") as image:
            pixels = image.convert("RGB").resize((1920, 1080), Image.Resampling.LANCZOS)
            if (
                selected != source
                or record["original_sha256"] != record["source_sha256"]
                or digest(pixels.tobytes()) != saved["checks"]["source_frame_sha256"]
            ):
                raise ValueError("Saved source changed")
    with TemporaryDirectory() as temp:
        path = Path(temp) / "image-original/board.png"
        path.parent.mkdir()
        path.write_bytes(source)
        start = perf_counter()
        result = _first_review(board, path, source)
        local_ms = round(1000 * (perf_counter() - start))
        annotation = None
        inspect_ms = 0
        if result["outcome"] == "needs_selector":
            turn = SelectorTurn(result["selector_input"], correction=False)
            annotation = turn.validate(read(scene / "select/answer.json"))
            start = perf_counter()
            result = _inspect(board, path, annotation=annotation)
            inspect_ms = round(1000 * (perf_counter() - start))
    checks = result.get("ownership", {})
    updated = dict(record, original_sha256=original_sha, source_sha256=selected_sha)
    if result["outcome"] == "ok":
        if (
            selected != source
            or checks["method"] not in {"selector", "local"}
            or not checks["all_source_ink_owned"]
            or checks["overlapping_ink"]
            or not checks["final_source_identity"]
            or set(checks["region_ids"])
            != {item["id"] for key in ("texts", "graphics") for item in board["design"][key]}
        ):
            raise ValueError("Unverified outcome")
        updated.update(annotation=annotation, selector_turns=int(annotation is not None))
    elif result["outcome"] == "needs_correction":
        if not record["artwork_feedback"]:
            raise ValueError("No matching artwork edit in archive")
    elif result["outcome"] != "needs_selector" or record["selector_turns"] < 2:
        raise ValueError("Missing saved follow-up")
    if export:
        (scene / "optimized.json").write_text(json.dumps(updated), encoding="utf-8")
    return dict(
        lesson=scene.parents[1].name,
        scene=scene.name,
        outcome=result["outcome"],
        archived_turns=record["selector_turns"],
        turns=updated["selector_turns"],
        local_ms=local_ms,
        inspection_ms=inspect_ms,
        identical_png=matching,
        method=checks.get("method"),
        recovery=checks.get("metrics", {}).get("component_review"),
        warnings=len(checks.get("warnings", [])),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(".local/regions"))
    parser.add_argument("--export", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--variant", choices=("combined", "contacts", "labels", "neither"), default="combined"
    )
    parser.add_argument("lessons", nargs="*")
    args = parser.parse_args()
    if args.export and args.variant != "combined":
        parser.error("Only the complete detector can export measurements")
    with ExitStack() as stack:
        if args.variant in ("labels", "neither"):
            stack.enter_context(patch.object(mapping, "recover_contacts", return_value=None))
        if args.variant in ("contacts", "neither"):
            stack.enter_context(
                patch.object(
                    mapping, "recover_labels", lambda _png, annotation, _design: annotation
                )
            )
        compare(args)


def compare(args):
    rows = []
    for run in sorted((args.root / "data").iterdir()):
        if not run.name.isdecimal() or (args.lessons and run.name not in args.lessons):
            continue
        for saved in read(run / "render.json")["scenes"]:
            row = replay(run / "assets" / saved["id"], saved, export=args.export)
            rows.append(row)
            print(row["lesson"], row["scene"], row["outcome"], row["inspection_ms"], flush=True)
    if not rows:
        raise ValueError("No replayable scenes found")
    args.output.write_text(json.dumps(rows, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
