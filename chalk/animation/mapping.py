"""Map immutable board pixels, then rehydrate their verified cue selectors for encode."""

import json
import re
from pathlib import Path

from pydantic import ValidationError

from ..storyboard.core import CuedAnnotation, PlanError, json_hash
from . import pixel_cache
from .annotation import (
    FragmentedTexture,
    _norm_observed_text,
    checked_region_selectors,
    filter_selector_issues,
    inspect_ownership,
    ownership_diagnostics,
    renderer_ink_bands,
    restored_caption_matches,
    selector_context,
    separate_caption_gutters,
    separate_nested_strokes,
    separated_component_masks,
    source_ink_geometry,
)
from .checks import _hash, _json
from .component_recovery import recover_components
from .contact_recovery import recover_contacts, recover_insets
from .exhausted_mapping import finish_mapping
from .extra_ink import confirmed_extra_ink
from .formula_recovery import recover_formula_masks
from .guide_recovery import recover_guides
from .image_scene import ImageSceneError
from .label_recovery import recover_labels
from .local_inspect import LocalInspectionResult, column_selectors, map_scene_locally
from .mark_recovery import recover_marks
from .masks import _inspect_pixels, _snap_tiny_unowned_ink
from .repeated_markers import joined_tip, separate_binding, separate_markers, separate_shading
from .scene_recovery import ownership_failure, reported_embedding_conflict
from .selector_evidence import (
    correction_ids,
    corroborate_lettering,
    interior_landmarks,
    occluded_point,
)
from .selector_recovery import anchored_component_masks, separate_caption_paper
from .stroke_recovery import recover_strokes
from .text_triage import caption_landmarks, confirmed_typos, triage_text

SIZE = (1920, 1080)
SOURCE = (1536, 864)
TAG = "image-1-regions-1"
REPORT = TAG + "-mask-repair.json"


_COUNTS = dict(
    zip(
        "zero one two three four five six seven eight nine ten eleven twelve".split(),
        map(str, range(13)),
        strict=True,
    )
)
_COUNT = r"(?:\d+|" + "|".join(_COUNTS) + r")\b"


def _count_discrepancy(note, item):
    """Accept an explicit comparison only when the drawing specifies the same counted feature."""
    observed = re.match(
        rf"{re.escape(item['id'])}\s+(?:shows|has|contains) ({_COUNT}) ", note, re.I
    )
    if not observed:
        return False
    required = re.search(
        rf"\b(?:specified|required|expected|requested|instead of)\b[^.;]{{0,60}}?\b({_COUNT}) "
        r"([\w-]+(?: [\w-]+)*)",
        note[observed.end() :],
        re.I,
    )
    if not required:
        return False
    actual, target = (m[1].lower() for m in (observed, required))
    feature = required[2].strip().split()[-1].lower()
    if _COUNTS.get(actual, actual) == _COUNTS.get(target, target):
        return False
    spec = [item["description"], *item.get("internal_details", [])]
    evidence = note[observed.end() : observed.end() + required.start()]
    return bool(
        re.search(rf"\b{re.escape(feature)}\b", evidence, re.I)
        and any(
            re.search(rf"\b{target}\s+[\w -]{{0,60}}\b{re.escape(feature)}\b", part, re.I)
            for part in spec
        )
    )


def _findings(annotation, design, *, edited=False, extra_ink=()):
    """Correlate the selector's ARTWORK reports with the measured source before buying an edit."""
    notes, polish = filter_selector_issues(annotation["artwork_issues"])
    reports = [
        note.split(":", 1)[1].strip()
        for note in notes
        if not annotation["artwork_ok"]
        and note.upper().startswith("ARTWORK:")
        and not reported_embedding_conflict({"artwork_issues": [note]})
        and not re.search(
            r"\b(may|might|possibly|unclear|unconfirmed|uncertain|maybe|illegible|"
            r"not missing|not absent)\b",
            note,
            re.I,
        )
    ]
    missing = [
        note
        for note in reports
        if re.search(
            r"\b(missing|absent|omitted|not (?:drawn|painted|present|visible|shown))\b", note, re.I
        )
    ]
    regions = {region["id"]: region for region in annotation["regions"]}
    findings = []
    # The final selector is asked to report even harmless, same-cue repetitions.
    # Keep these notes in the ownership evidence. Verify all literal text and
    # selectors independently, including when the model says the artwork is OK.
    unresolved = [
        note
        for note in notes
        if not reported_embedding_conflict({"artwork_issues": [note]})
        and (
            not annotation["artwork_ok"]
            or note.upper().startswith(("OWNERSHIP:", "SCRIPT:", "TIMELINE:"))
            or re.match(r"ARTWORK:\s*(?:wrong relationship|missing)\b", note, re.I)
        )
    ]
    for item in design["texts"] + design["graphics"]:
        rid = item["id"]
        region = regions.get(rid, {})
        observed = region.get("observed_text", "").strip()
        expected = item.get("text") or item["description"]
        evidence = None
        if "text" not in item:
            defects = []
            for note in reports:
                if re.match(rf"wrong relationship\s+{re.escape(rid)}\b", note, re.I):
                    defects.append(note)
                elif _count_discrepancy(note, item) or (
                    note in missing
                    and (region.get("boxes") or region.get("polygons"))
                    and re.match(
                        rf"missing\s+.+?\s+(?:in|inside|of)\s+{re.escape(rid)}\b", note, re.I
                    )
                ):
                    # The graphic exists. Preserve it and repair its internal
                    # detail instead of requesting a second copy of the object.
                    defects.append(f"wrong relationship {rid} {note}")
            evidence = "\n".join(dict.fromkeys(defects)) or None
        elif observed and _norm_observed_text(observed) != _norm_observed_text(expected):
            if edited and restored_caption_matches(expected, observed):
                continue
            if any(
                re.search(rf"\b{re.escape(rid)}\b", note)
                and (observed in note or "misspell" in note.lower())
                for note in reports
            ):
                evidence = observed
            else:
                unresolved.append(f"Unverified lettering for {rid}")
        elif not observed:
            unresolved.append(f"No transcription for {rid}")
        if not (evidence or observed or region.get("boxes") or region.get("polygons")):
            names = [rid, item.get("text", "")]
            evidence = next(
                (
                    note
                    for note in missing
                    if any(
                        re.search(rf"(?<!\w){re.escape(name)}(?!\w)", note, re.I)
                        for name in names
                        if name
                    )
                ),
                None,
            )
        if evidence:
            findings.append(dict(element_id=rid, observed=evidence, expected=expected))
    if unresolved and not (findings or extra_ink):
        raise PlanError(" ".join(unresolved))
    if not annotation["artwork_ok"] and not (notes or polish or findings or extra_ink):
        raise PlanError("Selector did not confirm artwork")
    # Never forward the raw report in addition to the measured marks.
    if findings and not extra_ink:
        extras = [
            note
            for note in reports
            if re.search(
                r"\b(extra|additional|duplicate[ds]?|unwanted|stray|spurious)\b", note, re.I
            )
            and not any(f["observed"] == note for f in findings)
        ]
        if extras:
            findings[0]["observed"] += "\n" + "\n".join(extras)
    return sorted([*findings, *extra_ink], key=lambda item: item["element_id"])


def _persist(png, board, root, regions, repair, warnings, method, metrics=None):
    """Carry measurements and source evidence directly into the local encoder."""
    checks = json.loads((root / f"{TAG}-ownership.json").read_bytes())
    proposal = None
    if method == "best_effort":
        proposal = separate_markers(png, board, regions, root)
        metric = "repeated_markers"
        if not proposal:
            proposal = joined_tip(png, board, regions, root)
            metric = "joined_tip_pixels"
    elif method == "local":
        proposal = separate_binding(png, board, regions, root)
        metric = "bound_markers"
    if not proposal:
        proposal = separate_shading(png, board, regions, root)
        metric = "shading_pixels"
    if proposal:
        revised, count = proposal
        try:
            _, verified = inspect_ownership(png, revised, root, SIZE)
        except (ImageSceneError, PlanError):
            pass  # Retain the verified ownership if any mask check disagrees.
        else:
            checks.update(verified)
            regions = revised
            metrics = {**(metrics or {}), metric: count}
    if metrics:
        checks["metrics"] = {key: value for key, value in metrics.items() if key != "checks"}
    if repair:
        checks["repair_sha256"] = _hash(root / REPORT)
    checks.update(
        method=method,
        board_sha256=json_hash(board),
        source_sha256=_hash(png),
        region_ids=[r["id"] for r in regions],
        mask_hashes={r["id"]: _hash(Path(r["mask"])) for r in regions if r.get("mask")},
        warnings=warnings,
    )
    return dict(outcome="ok", png=png, regions=regions, ownership=checks)


def _component_review(png, regions, work, design, *, disputed, allow_strokes=False):
    # A reported ownership concern requires the stricter, independent outer
    # contours. Otherwise try the same check before resolving nested selectors.
    try:
        components = separated_component_masks(png, regions, work)
        method = "outer_contours"
    except PlanError:
        if disputed:
            raise
        try:
            components = anchored_component_masks(
                png, regions, design, work, allow_marks=allow_strokes
            )
            method = "anchored_components"
        except PlanError:
            if not allow_strokes or not (components := recover_strokes(png, regions, design, work)):
                raise
            method = "chromatic_strokes"
    # Stroke ownership already partitions the paper fringe at native resolution.
    measured = components
    if method != "chromatic_strokes":
        measured = _snap_tiny_unowned_ink(png, components, work, TAG, SIZE) or components
    local = triage_text(
        png,
        design,
        LocalInspectionResult(True, regions=measured, metrics={"component_review": method}),
    )
    if not local or not local.passed or (design["texts"] and not local.ocr_available):
        detail = local.reason if local else "No OCR result"
        raise PlanError(f"Cannot confirm separate caption masks from the painted text. {detail}")
    return measured, local


def _measured_candidates(png, regions, scene, design, work):
    measured = recover_components(png, regions, design, work)
    if measured is not None:
        yield measured, {"component_review": "measured_ink"}
    elif split := occluded_point(png, scene, design, regions, work):
        measured, count = split
        yield measured, {"component_review": "occluded_point", "joined_tip_pixels": count}
    contacts = recover_contacts(png, regions, design, work)
    if contacts is not None:
        yield contacts, {"component_review": "contact_recovery"}
    if scene.get("illustration_version", 0) >= 9:
        for recover, name in ((recover_guides, "guide"), (recover_insets, "inset")):
            if masks := recover(png, regions, design, work):
                yield masks, {"component_review": name}
    if scene.get("illustration_version", 0) >= 10:
        if marks := recover_marks(png, regions, design, work):
            yield marks, {"component_review": "detached_marks"}


def _review_selection(png, scene, design, annotation, work, verify_gaps):
    def inspect(selected):
        nonlocal local
        try:
            return _inspect_pixels(
                png, selected, scene, design, work, TAG, SIZE, annotation=annotation
            )
        except FragmentedTexture as error:
            if local is None:
                selected, local = _component_review(
                    png, regions, work, design, disputed=verify_gaps
                )
            if not separate_caption_paper(png, selected, design, error.region_id, SIZE):
                raise
            local = triage_text(png, design, local)
            if not local or not local.passed or not local.ocr_available:
                raise
            local.metrics["caption_gutter"] = error.region_id
            return _inspect_pixels(
                png, selected, scene, design, work, TAG, SIZE, annotation=annotation
            )

    regions = checked_region_selectors(annotation, design, verify_text=False)
    local = None
    if annotation["artwork_ok"] and not annotation["artwork_issues"] and not verify_gaps:
        if scene.get("illustration_version", 0) >= 9:
            # Stacked fractions are not ordinary lines of text. This candidate
            # requires two reads of every caption and individual digit in situ.
            formula = recover_formula_masks(png, regions, design, work)
            if formula:
                try:
                    verified = _inspect_pixels(
                        png, formula, scene, design, work, TAG, SIZE, annotation=annotation
                    )
                except (ImageSceneError, PlanError):
                    pass
                else:
                    return *verified, LocalInspectionResult(
                        True,
                        regions=formula,
                        ocr_available=True,
                        metrics={"component_review": "formula"},
                    )
        for measured, metrics in _measured_candidates(png, regions, scene, design, work):
            candidate = triage_text(
                png,
                design,
                LocalInspectionResult(True, regions=measured, metrics=metrics),
            )
            if candidate and candidate.passed and (not design["texts"] or candidate.ocr_available):
                try:
                    return *_inspect_pixels(
                        png, measured, scene, design, work, TAG, SIZE, annotation=annotation
                    ), candidate
                except (ImageSceneError, PlanError):
                    # Keep the original selectors available to the complete recovery path.
                    pass
    regions = separate_caption_gutters(png, regions, SIZE)
    if verify_gaps:
        regions, local = _component_review(png, regions, work, design, disputed=True)
    try:
        return *inspect(regions), local
    except ImageSceneError as initial:
        nested = separate_nested_strokes(png, regions, work)
        snapped = _snap_tiny_unowned_ink(png, nested, work, TAG, SIZE)
        can_measure = (
            not verify_gaps
            and annotation["artwork_ok"]
            and ownership_failure(initial)
            and not reported_embedding_conflict(annotation)
        )
        if snapped is not None:
            try:
                return *inspect(snapped), local
            except ImageSceneError:
                if not can_measure:
                    raise
        elif not can_measure:
            raise
        try:
            measured, local = _component_review(
                png,
                regions,
                work,
                design,
                disputed=False,
                allow_strokes=not annotation["artwork_issues"],
            )
            return *inspect(measured), local
        except (PlanError, ImageSceneError) as failed:
            raise PlanError(f"{initial} Component review: {failed}") from failed


def require(ok, message):
    if not ok:
        raise PlanError(message)


def map_board(board, png, root, measurement, *, exhausted, artwork_feedback=None):
    """Measure an immutable staged PNG, or request a board selector review."""
    scene, design = board["scene"], board["design"]
    require(re.fullmatch(r"s[0-9]{2}", scene["id"]), "Wrong board")
    require(scene["heading_layout"] in ("left", "center", "right"), "Heading alignment required")
    identifiers = [r["id"] for r in design["texts"] + design["graphics"]]
    require(
        len(identifiers) == len(set(identifiers))
        and all(re.fullmatch("[a-z][a-z0-9_]{0,39}", rid) for rid in identifiers),
        "Invalid inventory",
    )
    source = pixel_cache.board(png, expected_size=SOURCE)
    require(source.opaque, "Transparent source")

    edited = artwork_feedback is not None

    def finish(reason, *, inspected=None, findings=()):
        if inspected is not None:
            # A late spelling concern must not discard a previously verified
            # boundary repair, embedded glyph mask or its source evidence.
            regions, repair, warning = inspected
            warnings = [str(reason), *annotation["artwork_issues"]]
            if warning:
                warnings.append(warning)
            metrics = dict(geometry="reviewed", unmeasured_ids=[], omitted_ids=[])
        else:
            regions, checks, warnings, metrics = finish_mapping(
                png, annotation, scene, design, root, SIZE, reason
            )
            repair = None
            _json(root / f"{TAG}-ownership.json", checks)
        if findings:
            metrics["artwork_findings"] = findings
        return _persist(png, board, root, regions, repair, warnings, "best_effort", metrics=metrics)

    def artwork_defect(findings, *, inspected=None):
        if exhausted or edited:
            return finish(
                "Artwork correction unavailable for "
                + ", ".join(f["element_id"] for f in findings),
                inspected=inspected,
                findings=findings,
            )

        return dict(
            outcome="needs_correction",
            artwork_feedback=dict(source_sha256=source.sha256, findings=findings),
        )

    annotation = local = inspected = None
    if measurement is not None or exhausted:
        if exhausted and measurement is None:
            return finish("No usable final selector measurements")
        try:
            annotation = CuedAnnotation.model_validate(measurement).model_dump()
        except ValidationError:
            if exhausted:
                return finish("Final selector measurements did not satisfy the annotation contract")
            raise
    try:
        if annotation is None:
            if edited:
                raise PlanError("Verify restored items on the corrected PNG")
            semantic = scene["claims_risk"] == "high" or any(
                g.get("kind") in {"arrow", "leader_line"} for g in design["graphics"]
            )
            if semantic:
                raise PlanError("Inspect actual source lettering and relationships")
            local = map_scene_locally(png, scene, design, root, TAG, SIZE)
            if local and local.metrics.get("unresolved_text_layout"):
                columns = column_selectors(png, design)
                if columns:
                    _, local = _component_review(png, columns, root, design, disputed=False)
                    local.metrics["measured_columns"] = True
            else:
                local = triage_text(png, design, local)
            if not local or not local.passed or not local.regions:
                raise PlanError("Inspect actual source lettering and relationships")
            regions, repair, warning = _inspect_pixels(
                png, local.regions, scene, design, root, TAG, SIZE, verified=local.verified
            )
        else:
            notes = annotation["artwork_issues"]
            verify_gaps = bool(
                notes
                and annotation["artwork_ok"]
                and all(note.upper().startswith("OWNERSHIP:") for note in notes)
            )

            def review(proposal):
                defects = _findings(
                    {**proposal, "artwork_issues": []} if verify_gaps else proposal,
                    design,
                    edited=edited,
                    extra_ink=confirmed_extra_ink(png, proposal, design),
                )
                if defects:
                    return defects, None
                return [], _review_selection(png, scene, design, proposal, root, verify_gaps)

            try:
                findings, reviewed = review(annotation)
            except (PlanError, ImageSceneError):
                # Keep paid measurements immutable. Retry locally only when the
                # actual glyphs independently identify a better text boundary.
                proposal = recover_labels(png, annotation, design)
                if proposal == annotation:
                    raise
                findings, reviewed = review(proposal)
                annotation = proposal
            if reviewed is not None:
                regions, repair, warning, local = reviewed
                if local is None:
                    inspected = (regions, repair, warning)
                    findings = sorted(
                        confirmed_typos(png, design, annotation["regions"]),
                        key=lambda item: item["element_id"],
                    )
    except (PlanError, ImageSceneError) as error:
        if exhausted:
            return finish(error)
        landmarks = caption_landmarks(png, design)
        if annotation is not None:
            if typos := corroborate_lettering(png, design, landmarks):
                return artwork_defect(typos)
            diagnostic = ownership_diagnostics(png, annotation, design, SIZE)
        payload = selector_context(scene, design)
        payload.update(
            source_size=list(SOURCE),
            renderer_diagnostic_size=list(SIZE),
            source_ink_geometry=source_ink_geometry(png),
        )
        if landmarks:
            payload["caption_landmarks"] = landmarks
        payload["interior_landmarks"] = interior_landmarks(png, landmarks)
        payload["cue_groups"] = {
            item["id"]: item["beat_id"]
            for item in design["texts"] + design["graphics"]
            if item.get("beat_id")
        }
        if annotation is not None:
            payload.update(
                previous_annotation=annotation,
                renderer_ink_bands=renderer_ink_bands(png, SIZE),
                validation_feedback=str(error)[:1800],
                ownership_diagnostics=diagnostic,
            )
            if not edited and (ids := correction_ids(annotation, diagnostic)):
                payload["correction_ids"] = ids
        elif edited:
            if artwork_feedback:
                payload["restored_ids"] = [
                    item["element_id"] for item in artwork_feedback["findings"]
                ]
        else:
            payload["teaching_checks"] = design.get("acceptance_checks", [])
        return dict(outcome="needs_selector", selector_input=payload)
    if annotation is not None and findings:
        return artwork_defect(findings, inspected=inspected)
    warnings = list(annotation["artwork_issues"]) if annotation else []
    if warning:
        warnings.append(warning)
    return _persist(
        png,
        board,
        root,
        regions,
        repair,
        warnings,
        "selector" if annotation else "local",
        metrics=local.metrics if local else None,
    )


def render_layout(board, regions, ownership):
    """Use only visible cue IDs for staggering and arrow dependencies on an exhausted board."""
    scene, design = board["scene"], board["design"]
    if ownership["method"] != "best_effort":
        return scene, design
    visible = {r["id"] for r in regions}
    beats = [
        {**beat, "graphic_ids": [rid for rid in beat.get("graphic_ids", []) if rid in visible]}
        for beat in scene["beats"]
    ]
    # Keep the arrow's spoken anchor and short connector timing when a
    # missing endpoint has no cue. Do not add a dependency on a phantom mark.
    graphics = [
        {**g, "kind": "leader_line"}
        if g["kind"] == "arrow" and not {g["source_id"], g["destination_id"]} <= visible
        else g
        for g in design["graphics"]
    ]
    return {**scene, "beats": beats}, {**design, "graphics": graphics}
