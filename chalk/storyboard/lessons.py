"""Subject-specific scientific accuracy rules applied when matching topics are directed."""

from __future__ import annotations

import re
from copy import deepcopy

QUALITY_CONTRACT_VERSION = 1

_NETWORK_RULE = {
    "id": "neural_network_layers_and_learning",
    "applies_when": "Explaining an artificial neural network to a beginner.",
    "requirement": (
        "Name and define a neural network out loud in the opening. A neural network learns patterns "
        "from examples by passing signals through layers of connected units. Follow one familiar "
        "example from input to prediction and show how learning improves the result. In an image "
        "example, show how small patches of pixels can reveal edges, then how several edges "
        "can form a recognizable feature. Later layers combine clues to make a prediction. "
        "A weight controls how strongly one signal affects the next unit. For supervised learning, "
        "compare a prediction with the known label. Training adjusts many weights over many "
        "examples to reduce error. Test the learned pattern on a new example."
    ),
    "checks": [
        "Distribute this explanation across the lesson. Follow one timeline. Start with the input "
        "and how its features emerge. End the opening on the feature BEFORE any verdict or class "
        "label. For supervised learning, make the first prediction in the training scene. Compare "
        "that incorrect prediction to the known answer and explain the adjustment. Only after many "
        "training examples, use a genuinely new input in the final scene and explain the result. "
        "Show real evidence during the opening "
        "definition. For example, 'A cat photo contains tiny patches of pixels. A neural network "
        "learns from examples. Its connected layers find edges in those patches ...' Cue the photo "
        "and the patches separately in that first sentence. Draw the same recognizable feature "
        "when it returns. Avoid blanket claims about memorization. One correct prediction is an "
        "example of possible generalization, not proof. "
        "Do not spend a cue on an empty answer card. In the training scene actually SAY what a "
        "weight does and why repeated examples improve the prediction. Leave talk of the "
        "illustration itself out of narration.",
        "Keep the example concrete. Show the actual feature being detected, with a detached "
        "plain-language caption. In the voice script use common nouns in lowercase, e.g. 'a cat' "
        "even when its printed label is CAT. Give the learner a direct explanation instead of "
        "ending each board with a question. Say class names in full. Avoid invented voting characters, "
        "single-letter classes, decorative tags and exact scores unless requested.",
        "Compose the training board as a clear comparison, with room to see the difference. "
        "Show the wrong guess beside the known answer, then an enlarged view of one connection "
        "with its weight, then the effect of improving predictions. Teach that many connections "
        "adjust over many examples in speech. Leave out counters, tallies, scoreboards, invented "
        "numbers, extra dials and bar charts. Use a single illustration for an entire connection "
        "and its two endpoints on the same cue. White space separates this close-up from the "
        "comparison. Do not route wires through other pictures. For a general beginner lesson "
        "use a row of self-contained captioned illustrations, without connectors between groups. "
        "For a three-scene photo example, a clear middle board can use just four pictures: "
        "the dog's face for the guess, the cat's face for the known answer, one enlarged connection, "
        "and what changes after practice. Say the guess and answer in full. Leave the new photo for "
        "the next scene. Skip extra verdict icons and recap copies of the input or layers.",
        "For an opening photo example, show the same feature at successive scales in one "
        "left-to-right row. Give each step its own large illustration and a short caption "
        "directly underneath. For example, show a photo, the pixel patch across an ear, a "
        "small layer of connected units, the diagonal edge they detect, then two edges forming "
        "that ear. Preserve the angle and color of the edge across these views. Let spoken cues "
        "and position carry the sequence. Keep the white gutters clear. Draw the connections "
        "inside the layer illustration. The network detects the edge, the patch supplies the "
        "pixels. Say that early layers can detect edges. Avoid claiming this is all they do.",
    ],
}


_NEURON_RULES = [
    {
        "id": "neuron_transmitter_is_not_ion",
        "applies_when": "Explaining how biological neurons communicate at a chemical synapse.",
        "requirement": (
            "Follow one signal through the handoff. In a typical chemical synapse an electrical "
            "spike reaches the axon terminal and opens calcium channels. Calcium enters the "
            "terminal, triggering vesicles to fuse with its membrane and release neurotransmitter. "
            "The transmitter diffuses across the gap and binds to receptors on the receiving cell. "
            "Explain the consequence in speech. A change in ion flow can make the receiving neuron "
            "more or less likely to fire. One arriving spike need not trigger another."
        ),
        "checks": [
            "For a general question about communication, let the puzzle be how two nerve cells "
            "can communicate across a gap. Stay with these two cells as the running example. "
            "Introduce a neuron as a nerve cell and an axon as its long signal-carrying fiber. "
            "Name the chemical messenger as a neurotransmitter and explain how binding affects "
            "the receiver. Save reflex circuits and sensory coding for questions about those topics.",
            "Preserve the synaptic gap and distinguish transmitter shapes from ion symbols.",
            "Do not depict transmitter traveling through an ion channel as if it were the ion.",
            "For inhibition, distinguish the released transmitter from chloride passing through "
            "a channel. Chloride flow depends on the electrochemical gradient.",
            "End the electrical spike at the sending terminal. Show electrical activity as a small "
            "voltage trace in its own white space above the middle of the sending axon. Leave the "
            "space between cells free of lightning bolts, wires and electrical symbols. Reserve the "
            "cleft for released molecules. The transmitter carries the signal "
            "across this cleft. Distinguish electrical synapses if the topic asks for them.",
        ],
    },
    {
        "id": "neuron_compartment_topology",
        "applies_when": "Drawing the route along a neuron or a close-up of a synapse.",
        "requirement": (
            "Make the route visible in the anatomy. In a typical multipolar neuron, branching "
            "dendrites join the cell body and one continuous axon runs from it to branched endings. "
            "If myelin is shown, the axon continues through the gaps between sheaths. Keep the "
            "receiving cell separate. For a skin sensory neuron, show the peripheral ending and "
            "the branch toward the spinal cord with the cell body off the main path."
        ),
        "checks": [
            "In visual_conventions and visual_topology identify the sending terminal by its "
            "shape, color and orientation. Carry those details into the image prompt. When "
            "moving closer, say which ending we are examining. Enlarge that same terminal with "
            "its attached axon entering from the same side. Face its release sites toward the "
            "receiving membrane with receptors across a narrow visible cleft.",
            "Reveal each cell's connected outline as one graphic on its cue. Use a separate complete "
            "close-up for the next scale. Keep the sender and receiver in the same positions "
            "relative to each other. Put vesicles inside the sending terminal, released molecules "
            "in the gap and receptor binding sites facing the gap.",
            "The invagination lumen remains continuous with the extracellular side before pinching off.",
            "A recycled vesicle is surrounded by cytoplasm inside the terminal.",
            "Masked reveals do not cut the membrane or expose later transmitter/ion fragments.",
        ],
    },
    {
        "id": "neuron_rate_not_amplitude",
        "applies_when": "Explaining sensory signals, input integration, spike initiation or firing rate.",
        "requirement": (
            "Separate what was sensed from how strong it was. The active receptors and sensory "
            "pathways help the brain distinguish touch from heat. Increasing the firing rate of a touch "
            "fiber cannot by itself turn touch into heat. To explain intensity coding, keep the "
            "same sensory neuron and stimulus type. Within its response range a stronger stimulus "
            "can elicit more spikes per second. Other fibers may also be recruited."
        ),
        "checks": [
            "For a rate comparison draw equal-height spikes over equal time windows at the same "
            "scale. More closely spaced spikes mean more events per second. Keep spike height "
            "and travel speed distinct from firing rate. Match the visible change to the narration.",
            "In a typical central neuron, excitatory and inhibitory inputs combine. Show the "
            "axon initial segment reaching threshold for a spike. In a sensory fiber, spikes "
            "can start near the receptor ending.",
            "If illustrating withdrawal from harmful heat, show how a heat-sensitive nerve ending "
            "in the skin converts heat into an electrical response. Follow its spikes toward the "
            "spinal cord. An interneuron can activate a separate motor neuron that makes a muscle "
            "contract and pull the limb away. Signals also ascend to the brain. The spinal reflex "
            "can begin before conscious awareness of pain.",
        ],
    },
]


_DNA_RULES = [
    {
        "id": "dna_pairing_counts_and_legend",
        "applies_when": "DNA base pairing, base tiles or copied DNA sequences are illustrated.",
        "requirement": "DNA A pairs with T and C with G. If individual hydrogen bonds are drawn, A–T has two and C–G has three. Retain the chosen base-to-color key across all scenes.",
        "checks": [
            "Inspect every depicted rung, including decorative miniatures and summaries.",
            "Align matching letters in overlapping reads and connect the corresponding tiles, not offset neighbors.",
            "Do not impose DNA A–T pairing on RNA diagrams.",
        ],
    },
    {
        "id": "dna_label_endpoint_and_structure",
        "applies_when": "Library adapters/indexes, separated Sanger products or nanopore translocation are illustrated.",
        "requirement": "Point an index/barcode leader to the actual index segment, not its neighboring adapter. Depict the separated Sanger products and the strand passing through the illustrated nanopore as single stranded.",
        "checks": [
            "Keep the intended product-length ordering and terminal labels when correcting strand structure.",
            "Do not reuse a generic double helix where the mechanism requires a single strand.",
        ],
    },
]


def quality_contract(topic: str) -> dict:
    """Return a fresh JSON-compatible contract, with only relevant subject rules."""
    if not isinstance(topic, str):
        raise TypeError("The quality-contract topic must be text.")
    text = topic.casefold()
    biological_context = re.search(
        r"\b(biological|brain|synapses?|synaptic|neurotransmitters?|neuroplasticity|action potentials?|nerve impulses?)\b",
        text,
    )
    neuron_topic = re.search(
        r"\b(neurons?|neuronal|synapses?|synaptic|neurotransmitters?|neurotransmission|neuroplasticity|"
        r"nerve (?:impulses?|cells?|signals?)|axons?|dendrites?|nociceptors?|"
        r"neural (?:communication|transmission|signall?ing))\b",
        text,
    )
    # Action potentials also occur in muscle, including cardiac tissue.
    neuron_spikes = re.search(r"\baction potentials?\b", text) and not re.search(
        r"\b(cardiac|heart|muscles?|myocytes?|cardiomyocytes?|pacemakers?)\b", text
    )
    artificial_context = re.search(
        r"\b(artificial|ai|anns?|machine[- ]learning|deep[- ]learning|neural[- ]nets?|neural[- ]networks?|"
        r"perceptrons?|transformers?)\b",
        text,
    )
    explicit_biology = re.search(
        r"\b(biological|nerve cells?|neurons? in (?:the )?brain|neurotransmitters?|"
        r"synaptic cleft)\b",
        text,
    )
    dna_topic = re.search(
        r"\b(dna|genome sequencing|genomic sequencing|sanger|nanopore|base pairs?|base pairing|next generation sequencing|ngs)\b",
        text,
    )
    dna_metaphor = re.search(r"\b(brand|corporate|company|organizational)\s+dna\b", text)
    dna_mechanism = re.search(
        r"\b(sequencing|genome|sanger|nanopore|base pairs?|base pairing|nucleotides?)\b", text
    )
    rna_without_dna = re.search(r"\brna\b", text) and not re.search(
        r"\b(dna|sanger|nanopore)\b", text
    )
    selected = []
    if (neuron_topic or neuron_spikes) and (not artificial_context or explicit_biology):
        selected.extend(_NEURON_RULES)
    if not biological_context and re.search(r"\b(?:neural networks?|deep learning)\b", text):
        selected.append(_NETWORK_RULE)
    if dna_topic and not rna_without_dna and (not dna_metaphor or dna_mechanism):
        selected.extend(_DNA_RULES)
    return {"version": QUALITY_CONTRACT_VERSION, "relevant_subject_rules": deepcopy(selected)}
