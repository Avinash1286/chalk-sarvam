from .annotation import inspect_ownership
from .image_scene import ImageSceneError
from .mask_repair import propose_masks


def ownership_failure(error):
    return isinstance(error, ImageSceneError) and any(
        marker in str(error)
        for marker in (
            "source-ink pixels have no semantic region",
            "source pixels have overlapping",
            "source region contains no matching ink",
            "embedded glyph selector",
        )
    )


def reported_embedding_conflict(annotation):
    return any(
        note.upper().startswith("ARTWORK:")
        and any(word in note.lower() for word in ("glyph", "letter", "label", "standalone"))
        and any(
            word in note.lower() for word in ("embedded", "inside", "tinted glyph", "tinted letter")
        )
        for note in annotation.get("artwork_issues", [])
    )


def recover_scene_geometry(
    image,
    regions,
    design,
    annotation,
    work,
    tag,
    size,
    *,
    boundaries_failed=True,
    replay_old_proposal=False,
):
    from .boundary_recovery import recover_boundaries
    from .glyph_recovery import recover_glyphs

    directory = work / f"{tag}-masks"
    has_glyphs = any(t.get("embedded_in") for t in design["texts"]) or any(
        r["kind"] == "text" and r.get("pixel_mode") == "dark" for r in annotation.get("regions", [])
    )
    if replay_old_proposal or (boundaries_failed and not has_glyphs):
        try:
            proposal, report = propose_masks(image, regions, directory, size)
            renderer, checks = inspect_ownership(image, proposal, work, size)
            return proposal, report, renderer, checks
        except ImageSceneError:
            if replay_old_proposal:
                raise
    proposal = regions
    bounds = {}
    if boundaries_failed:
        proposal, bounds = recover_boundaries(image, regions, size)
    proposal, glyphs = recover_glyphs(image, proposal, design, directory, annotation=annotation)
    if not boundaries_failed and not glyphs["glyphs"]:
        raise ImageSceneError("The reported embedded letter has no measured glyph selector.")
    renderer, checks = inspect_ownership(image, proposal, work, size)
    deferred = {part["id"]: part for part in glyphs.get("deferred_graphics", [])}
    # Keep cue associations in the approved source receipt. Strip these
    # private fields before handing regions to the public v2 timeline schema.
    output = [
        {**r, "_deferred_face": deferred[r["id"]]} if r["id"] in deferred else r for r in proposal
    ]
    return (
        output,
        {
            "method": "local_boundary_recovery",
            "boundaries": bounds,
            "glyphs": glyphs,
            "enlarged_interfaces": [],
        },
        renderer,
        checks,
    )
