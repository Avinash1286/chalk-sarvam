"""Bind Sarvam pixel measurements to the generated PNG and the frozen scene."""

import json
import logging
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
from pydantic import ValidationError

from .. import pruna
from ..languages import DEFAULT_LANGUAGE
from ..paid import accepts_complete_length, digest, exchange, freeze
from ..run import RunError, _encode
from ..sarvam import ENDPOINT, ReplyError, read_completion
from . import prompts
from .artwork import edit_prompt
from .core import CuedAnnotation


def _targeted(payload: dict) -> bool:
    """Only trusted media diagnostics may narrow an otherwise full correction."""
    ids = payload.get("correction_ids")
    if not isinstance(ids, list) or not ids or payload.get("restored_ids"):
        return False
    try:
        prior = CuedAnnotation.model_validate(payload["previous_annotation"], strict=True)
        if not prior.artwork_ok or prior.artwork_issues:
            return False
        design = payload["design"]
        lettering = {item["id"]: item["text"] for item in design["texts"]}
        graphics = {item["id"] for item in design["graphics"]}
        inventory = graphics | lettering.keys()
        if (
            len(inventory) != len(design["texts"]) + len(design["graphics"])
            or len(prior.regions) != len(inventory)
            or {r.id for r in prior.regions} != inventory
            or len(set(ids)) != len(ids)
            or not set(ids) < inventory
        ):
            return False
        for region in prior.regions:
            if region.id in graphics:
                if region.kind != "graphic" or region.observed_text:
                    return False
            elif (
                region.kind != "text"
                or region.observed_text.split() != lettering[region.id].split()
            ):
                return False
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
    return True


def _expand_regions(design: dict, measured: dict) -> list[dict]:
    """Restore immutable inventory metadata, never the transcription or geometry."""
    inventory = [*design["graphics"], *design["texts"]]
    if not isinstance(measured, dict) or measured.keys() != {item["id"] for item in inventory}:
        raise ValueError("Measurement must include each inventory ID exactly once")
    regions = []
    for index, item in enumerate(inventory):
        text = index >= len(design["graphics"])
        observed = measured[item["id"]]
        fields = (
            {"boxes", "polygons", "pixel_mode", "observed_text"} if text else {"boxes", "polygons"}
        )
        if not isinstance(observed, dict) or observed.keys() != fields:
            raise ValueError(f"Unexpected measurement fields for {item['id']}")
        boxes = observed["boxes"]
        if not isinstance(boxes, list) or any(
            not isinstance(b, list) or len(b) != 4 for b in boxes
        ):
            raise ValueError(f"Expected [x,y,width,height] boxes for {item['id']}")
        regions.append(
            {
                "id": item["id"],
                "kind": "text" if text else "graphic",
                "description": (item.get("text" if text else "description") or item["id"])[:700],
                "pixel_mode": observed["pixel_mode"] if text else "all",
                "observed_text": observed["observed_text"] if text else "",
                "boxes": [dict(zip(("x", "y", "width", "height"), b, strict=True)) for b in boxes],
                "polygons": observed["polygons"],
            }
        )
    return regions


class SelectorTurn:
    """Build and validate the same request in inference and offline replay."""

    def __init__(self, payload: dict, *, correction: bool):
        self.correction = correction
        self.payload = dict(payload)
        if correction and _targeted(payload):
            self.stage = "SelectorPatch"
        else:
            self.stage = "Annotation"
            self.payload.pop("correction_ids", None)

    def body(self, png: bytes, language: str = DEFAULT_LANGUAGE) -> dict:
        pruna._verify_png(png)
        return prompts.sarvam_body(
            self.stage, self.payload, correction=self.correction, png=png, language=language
        )

    def validate(self, submitted: dict) -> dict:
        if self.stage == "Annotation":
            if self.payload.get("geometry_format") == "keyed-v1":
                regions = _expand_regions(self.payload["design"], submitted.get("regions"))
                return CuedAnnotation.model_validate(
                    {**submitted, "regions": regions}, strict=True
                ).model_dump()
            return CuedAnnotation.model_validate(submitted).model_dump()
        replacements = submitted.get("regions")
        if not isinstance(replacements, dict) or replacements.keys() != set(
            self.payload["correction_ids"]
        ):
            raise ValueError("Selector correction changed its scope")
        for values in replacements.values():
            if not isinstance(values, dict) or values.keys() != set(prompts.SELECTOR_FIELDS):
                raise ValueError("Selector correction changed immutable fields")
        prior = self.payload["previous_annotation"]["regions"]
        merged = [dict(region, **replacements.get(region["id"], {})) for region in prior]
        annotation = CuedAnnotation.model_validate({**submitted, "regions": merged}, strict=True)
        for region in annotation.regions:
            if not region.boxes and not region.polygons and annotation.artwork_ok:
                raise ValueError("Missing measured selector")
            if any(b.x + b.width > 1000 or b.y + b.height > 1000 for b in region.boxes):
                raise ValueError("Measured selector exceeds canvas")
            if any(len(p) < 6 or len(p) % 2 for p in region.polygons):
                raise ValueError("Invalid polygon coordinate pairs")
            if region.kind == "graphic" and region.pixel_mode != "all":
                raise ValueError("Graphic selectors require full-color ownership")
        return annotation.model_dump()


def _inspect(board: dict, path: Path, **kwargs) -> dict:
    # Hand verified masks to the live encoder. A cold replay will independently
    # recover them from the same frozen inputs, without any provider request.
    from ..animation.ownership import inspect_board

    with TemporaryDirectory() as scratch:
        return inspect_board(board, path, Path(scratch), handoff=True, **kwargs)


def _unavailable(directory: Path, body: dict) -> bool:
    """Do not retry an interrupted optional measurement or hide a changed intent."""
    try:
        receipt = json.loads((directory / "receipt.json").read_bytes())
        payload = _encode(body)
        if (
            receipt["endpoint"] != ENDPOINT
            or receipt["request_sha256"] != digest(payload)
            or (directory / "request.json").read_bytes() != payload
            or not isinstance(receipt["elapsed_ms"], int)
        ):
            return False
        if receipt["status"] == "rejected":
            return receipt.get("http_status") in (408, 429)
        # A valid HTTP status can precede a broken response stream. Only an
        # explicit read interruption permits recovery after a successful header.
        return receipt["status"] == "unknown" and (
            "http_status" not in receipt
            or receipt["http_status"] in (500, 502, 503, 504)
            or (receipt["http_status"] == 200 and receipt.get("failure") == "read_interrupted")
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


def _select(
    client: httpx.Client,
    key: str,
    directory: Path,
    turn: SelectorTurn,
    png: bytes,
    language: str,
) -> tuple[dict | None, dict | None]:
    body = turn.body(png, language)
    try:
        # Use the source inference worker's transport budget for optional
        # measurement. A timeout retains the receipt and the last verified map.
        raw = exchange(
            directory,
            client=client,
            key=key,
            url=ENDPOINT,
            body=body,
            timeout=httpx.Timeout(90, connect=8),
        )
    except RunError:
        if not key or not key.isascii() or not key.isprintable() or " " in key:
            raise
        if not _unavailable(directory, body):
            raise
        # Keep the uncertain receipt. No new intent, no synthetic measurement.
        return None, None
    submitted = {}
    try:
        if json.loads(raw)["choices"][0]["message"].get("refusal"):
            raise RunError("Sarvam declined this visual inspection.")
        submitted, usage = read_completion(
            raw, streaming=False, allow_complete_length=accepts_complete_length(directory)
        )
        freeze(directory / "usage.json", _encode(usage))
        return turn.validate(submitted), None
    except ReplyError as exc:
        if str(exc) not in {"invalid_answer", "truncated", "empty_answer"}:
            raise RunError("Invalid Sarvam visual response. Inspect the paid receipt.") from None
        feedback = "Return one complete measurement for every inventory item."
    except ValidationError as exc:
        feedback = "Invalid annotation. " + " | ".join(
            f"{'.'.join(map(str, item['loc']))}: {item['msg']}" for item in exc.errors()[:10]
        )
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError) as exc:
        if not submitted:
            raise RunError("Invalid Sarvam visual response. Inspect the paid receipt.") from None
        feedback = str(exc)
    # An invalid first response gives no trusted geometry for a scoped patch.
    retry = {
        **turn.payload,
        "previous_annotation": submitted,
        "validation_feedback": feedback[:1800],
    }
    retry.pop("correction_ids", None)
    return None, retry


def _first_review(board: dict, source: Path, original: bytes) -> dict:
    """A measured proportion error can use the existing edit before mapping."""
    # Keep resumes on the branch that produced their first provider receipt.
    if (
        board["scene"].get("illustration_version", 0) >= 4
        and not (source.parent.parent / "select" / "request.json").exists()
    ):
        from ..animation.area_evidence import area_findings

        findings = [
            {
                "element_id": item["element_id"],
                "observed": f"Colored area measured {item['measured']:.1%} of the enclosed figure.",
                "expected": item["instruction"],
                "area_fraction": {"observed": item["measured"], "expected": item["expected"]},
            }
            for item in area_findings(source, board["design"])
        ]
        if findings:
            return {
                "outcome": "needs_correction",
                "artwork_feedback": dict(source_sha256=digest(original), findings=findings),
            }
    return _inspect(board, source)


def measure(
    client: httpx.Client,
    sarvam_key: str,
    scene: Path,
    *,
    pruna_key: str,
    quality: str,
    language: str = DEFAULT_LANGUAGE,
    progress=None,
) -> dict:
    """Inspect locally, then allow at most two measurement turns and one factual edit."""
    board_raw = (scene / "board.json").read_bytes()
    board = json.loads(board_raw)
    if board["scene"]["id"] != scene.name:
        raise RunError("The generated image and storyboard belong to different scenes.")
    source = scene / "image-original" / "board.png"
    original = source.read_bytes()
    output = scene / "image" / "board.png"
    marker = scene / "selectors.json"
    if marker.exists():
        # The measurement is immutable even if the narration has not yet committed.
        saved = json.loads(marker.read_bytes())
        if (
            saved["board_sha256"] != digest(board_raw)
            or saved["original_sha256"] != digest(original)
            or not output.is_file()
            or saved["source_sha256"] != digest(output.read_bytes())
        ):
            raise RunError("Frozen board measurement changed. No new submission.")
        return saved

    selected, annotation, feedback = original, None, None
    first = _first_review(board, source, original)
    decision = first
    turns = 0
    unavailable = False
    if first["outcome"] == "needs_selector":
        turns += 1
        annotation, retry = _select(
            client,
            sarvam_key,
            scene / "select",
            SelectorTurn(first["selector_input"], correction=False),
            original,
            language,
        )
        if annotation is not None:
            decision = _inspect(board, source, annotation=annotation)
        elif retry is not None:
            decision = {"outcome": "needs_selector", "selector_input": retry}
        else:
            unavailable = True
            decision = {"outcome": "best_effort"}
    elif first["outcome"] not in {"ok", "needs_correction"}:
        raise RunError("Unexpected result of local artwork verification.")

    editing = decision["outcome"] == "needs_correction"
    if editing:
        # Only corroborated artwork findings permit buying an edit.
        # The same PNG may instead require a geometry patch below.
        findings = decision["artwork_feedback"]
        prompt = edit_prompt(board, findings, original)
        freeze(scene / "artwork_feedback.json", _encode(findings))
        saved = scene / "edit_prompt.json"
        if saved.is_file() and saved.read_bytes() != prompt:
            # Resume only a byte-identical earlier edit. A failed or uncertain
            # paid edit never buys a new one after a prompt revision.
            prompt = edit_prompt(board, findings, original, prior=True)
        freeze(saved, prompt)
        if progress:
            progress("editing")
        selected = pruna.generate(
            client=client,
            key=pruna_key,
            prompt=prompt.decode(),
            quality=quality,
            directory=scene / "image-edit",
            original=original,
        )
        if selected != original:
            feedback = findings
            annotation = None  # Nothing measured on the prior image is transferable.
            decision = _inspect(
                board,
                scene / "image-edit" / "board.png",
                revision=1,
                artwork_feedback=findings,
            )
    if decision["outcome"] == "needs_selector":
        turns += 1
        if progress:
            progress("remapping")
        corrected, retry = _select(
            client,
            sarvam_key,
            scene / "select-correction",
            SelectorTurn(decision["selector_input"], correction=feedback is None),
            selected,
            language,
        )
        # The renderer can recover ownership locally after this final turn.
        # A broken patch cannot partially replace its verified predecessor.
        if corrected is not None:
            annotation = corrected
        elif retry is None:
            unavailable = True

    result = {
        "source_sha256": digest(selected),
        "original_sha256": digest(original),
        "board_sha256": digest(board_raw),
        "selector_turns": turns,
        "selector_unavailable": unavailable,
        "model": prompts.VISION_MODEL if turns else None,
        "annotation": annotation,
        "artwork_feedback": feedback,
    }
    if editing and board["scene"].get("illustration_version", 0) >= 4:
        from ..animation.area_evidence import area_findings

        # Recheck the actual selected pixels, even when the provider returned
        # the original. The edit budget is spent. Preserve the evidence privately.
        chosen = scene / "image-edit" / "board.png" if selected != original else source
        unresolved = area_findings(chosen, board["design"])
        if unresolved:
            result["area_discrepancies"] = [
                {k: row[k] for k in ("element_id", "expected", "measured")} for row in unresolved
            ]
            logging.getLogger(__name__).warning(
                "Proportional artwork still has %d measured discrepancies after correction.",
                len(unresolved),
            )
    output.parent.mkdir(mode=0o700, exist_ok=True)
    freeze(output, selected)
    freeze(marker, _encode(result))
    return result
