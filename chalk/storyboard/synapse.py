"""Reference views for a lesson specifically about chemical transmission between neurons."""

# The quality contract supplies the underlying chemistry and the distinction
# between messengers and ions. Keep the shared plan focused on spatial continuity.
PLAN = """
Use two nerve cells and the gap of a typical chemical synapse as hook_object.
Begin on these cells in the first scene. Show two whole, uncropped multipolar
neurons with branching dendrites, cell bodies with nuclei and long fine axons
ending in terminal branches. Follow one electrical pulse to the sending tip.
Face it toward a receiving dendrite. The receiver's axon leads away from the gap.
Give each cell its own color and each messenger, receptor and ion a distinct form.
Save microscopic details for a close-up at this junction with the same orientation.
Calcium enters from outside the sending tip. When vesicles fuse with the membrane,
show the tiny sacs opening toward the gap. Follow only their contents across it.
Show binding and the local electrical change without promising a new pulse.
Return to these same two neurons in the final scene. No analogy or other setting."""


HANDOFF = """
Stay inside the assigned step of one typical chemical synapse. In speech, give
the function in familiar words first. An axon is the long fiber of a nerve cell.
Its tip is the terminal. Vesicles are tiny sacs. Receptors catch matching molecules.
Make the change of signal explicit: electrical pulse along the fiber, chemical
messenger across the gap, electrical change in the receiver. Limit the chemistry
to the crossing. Conclude with how the receiving cell becomes more or less likely
to send its own electrical pulse. Use that plain meaning of firing in every
language. No combustion. Draw ONLY the assigned view and events:
Whole view: a textbook multipolar nerve cell has an irregular soma with nucleus,
many tree-like tapering dendrites, one much longer narrow continuous axon with
fine branches ending in boutons beside the receiving dendrite. No wire or icons.
Detail view: enlarge that bouton with a short neck continuous with its axon.
Keep its color. Face the neighboring dendritic membrane across a narrow white
cleft. Include BOTH surfaces in graphics when the composition shows both.
For calcium entry, show ions entering from outside through a channel spanning
the bulb wall, away from the axon neck. For release, draw a sac fused into that
wall opening toward the gap. Only messenger molecules cross to the other cell.
For binding, the receiving surface, embedded receptor and one messenger visibly
seated in its matching pocket MUST be in one graphic on the binding cue. Other
free molecules can precede it. Make the consequence visible on the next cue.
Skip future events, technical digressions, stray crosses and decorative symbols."""


def _synapse_view(task: dict) -> str:
    """Keep the active view beside the plan rather than blending all scales in one image."""
    plan = task["scene_plan"]
    topology = plan.get("visual_topology", "").casefold()
    if (
        plan.get("id") == "s01"
        and not task.get("is_finale")
        and not any(
            term in topology for term in ("magnified", "detail view", "enlarged", "close-up")
        )
    ):
        return (
            "Opening wide view. In EACH cell's graphic.description require a whole multipolar "
            "neuron from fine tapering tree branches through its irregular cell body and round "
            "nucleus to a long, thin, uninterrupted branching axon. Place the first cell's tips "
            "beside one dendrite of the second. Keep both bodies inside the frame. Draw the "
            "nerve cells themselves as two separate graphics, never just two enlarged ends. "
            "Do not mirror them. Both axons point the same way. The receiving dendrites "
            "face the incoming axon tip. Its own axon leads away on the far side. "
            "Omit all internal chemistry "
            "and graphs at this scale. Use one discrete pulse cue along the sending fiber. "
            "The gap is unpainted space, never a white graphic. Give its name a text-only "
            "cue. Begin by explaining what neurons are and how the message reaches the tip. "
            "Use the actual term neuron and the familiar meaning nerve cell together."
        )
    if any(
        word in topology
        for word in ("bind", "dock", "bound", "attach", "receiving membrane", "receptor pocket")
    ) and not any(word in topology for word in ("calcium", "fusing", "fusion", "releas")):
        return (
            "Explain the handoff at the receiving branch. Start with chemical messengers in "
            "the gap. Explain that matching proteins catch them, then name these receptors. "
            "Show that contact at the catching verb. Explain what changes next in this example "
            "and how this can affect the chance of another electrical pulse. The chemical "
            "step was the crossing. Finish by answering the opening puzzle in words. One "
            "focused close-up. Each channel is embedded in the receiving membrane, including "
            "in any cutaway. Never draw the channel floating alone. If a current crosses it, "
            "put an ion inside its open passage with membrane visible on both sides. "
            "Omit extra summary diagrams, duplicate footers and fades."
        )
    if (
        ("channel" in topology or "ion flow" in topology)
        and "receiv" in topology
        and not any(word in topology for word in ("calcium", "sending", "release", "vesicle"))
    ):
        return (
            "Continue from the messenger caught by a receptor. Show how that contact opens "
            "a tiny passage through the receiving surface. Call the charged particles ions. "
            "Show the local electrical change before explaining whether it is enough to start "
            "a new pulse. Keep the pore embedded in the surface. Omit floating channels, "
            "dismembered axons and decorative verdict badges."
        )
    if not any(word in topology for word in ("releas", "sac", "vesicle", "calcium", "fusion")):
        return (
            "Stay with the assigned action. Follow the same signal and identify the part in "
            "familiar words. Keep the anatomy continuous at the chosen scale. Only add a "
            "structure when this step requires it. Omit later stages and invented examples."
        )
    return (
        "In a release view follow the electrical pulse into the same swollen tip. Describe "
        "calcium entering through a tiny opening and triggering tiny sacs to release chemical "
        "messengers. The sacs merge with the outer membrane and open to the outside. They "
        "do not burst, break or cross the gap. Describe fusion in the graphic itself. "
        "Explain the cause in classroom language. Use tiny sacs before vesicles "
        "and chemical messengers before neurotransmitters. Omit technical names that would "
        "crowd out their meaning. No camera instructions in speech. For each action, the "
        "working parts belong to one graphic. Keep a short neck of axon attached to the tip. "
        "Draw the ions outside by the channel, a fused open sac as part of the membrane, "
        "then dots in the gap. Never nest several later drawings inside the tip. "
        "If the dots appear in a separate detail, the overview must have an EMPTY gap. "
        "Name the messengers in speech and define any label the learner would not know."
    )


def preflight(task: dict) -> dict:
    preflight = {}
    preflight["this_view"] = _synapse_view(task)
    preflight["spoken_vocabulary"] = (
        "Use only the applicable concepts in the learner's language. A neuron is a "
        "nerve cell that passes messages. Its long fiber is the axon. An electrical "
        "pulse travels along that fiber to its tip. Tiny sacs merge with the cell's "
        "outer membrane, opening to release chemical messengers "
        "called neurotransmitters. Matching proteins called receptors catch those "
        "messengers. Charged particles called ions pass through tiny openings. "
        "Use the biological names in narration and cues. Never refer to a color, "
        "letter shape, dot or drawing in speech. A child listening without the picture "
        "should be able to explain what crossed the gap."
    )
    return preflight
