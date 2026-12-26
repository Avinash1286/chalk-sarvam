"""Write a single spoken explanation before independently illustrating its phrases."""

import re
from difflib import SequenceMatcher
from pathlib import Path

import httpx

from .brief import SYNAPSE_RELEASE, neuron_pair, wrong_synapse_path
from .paid import exchange, freeze
from .run import RunError, _encode
from .sarvam import ENDPOINT, MODEL, ReplyError, read_completion

SYSTEM = """Write a warm English voiceover for a learner encountering this topic for
the first time. Explain the supplied topic. Tell one connected story. The listener cannot
see your notes. Use ordinary words, short sentences and concrete cause and effect.
Open with an intriguing question the listener can picture. Each scene answers
the last and moves forward. Close by answering that question. Teach each idea
once. Give the listener a reason to care about what happens next.

Return each scene as an array of consecutive spoken phrases. Joining phrases
with a single space produces the exact speech. Use varied sentence lengths.
Split a sentence at a natural pause when the drawing adds another idea.
Stay with the actual subject. No imaginary observer, unrelated opening or vague analogy.
Finish explaining the assigned cause and effect before moving to the next scene.
Keep the rhythm conversational. Avoid filler adverbs and verbal padding.
Use a mix of short questions and longer explanations. Vary how sentences end.
No headings, greetings, colors, drawing instructions or stage directions.
Introduce a technical term through its meaning. Read formulas in spoken English.
Prioritize the subject notes over any mistakes in the outline."""


def _request(jobs: list[dict], repair: str | None) -> dict:
    first = jobs[0]
    outline = {}
    for job in jobs:
        scene = job["scene_plan"]
        idea = scene["micro_idea"]
        if neuron_pair(first["topic"]) and wrong_synapse_path(idea):
            idea = SYNAPSE_RELEASE
        outline[scene["id"]] = (
            f"{scene['id']} needs {max(2, round(job['target_words'] / 9))} flowing phrases, "
            f"around {job['target_words']} words altogether. Teach {idea}"
        )
    schema = {
        "type": "object",
        "properties": {
            scene_id: {
                "type": "array",
                "items": {"type": "string", "minLength": 1},
                "minItems": 2,
                "maxItems": 12,
            }
            for scene_id in outline
        },
        "additionalProperties": False,
        "required": list(outline),
    }
    brief = [
        f"Explain this learner question in natural speech: {first['topic']}",
        "Develop each of these ideas into a connected explanation.",
        *outline.values(),
        "Science notes for accuracy only:",
        *first["quality_contract"]["relevant_subject_rules"],
    ]
    if neuron_pair(first["topic"]):
        brief.append(SYNAPSE_RELEASE)
        brief.append(
            "At a chemical synapse two brain cells are separated by a gap. "
            "Use a literal explanation, without metaphors, wires, sparks or imaginary scenes. "
            "The electrical impulse reaches the terminal. The neurotransmitter crosses "
            "the gap. The receiving cell combines many signals, which may either increase "
            "or reduce its chance of firing. Ask a direct question "
            "about how the neurons communicate across the gap. Introduce the sending "
            "neuron's long fiber, the axon. Follow its electrical signal to the "
            "terminal. Define vesicles as tiny sacs that fuse with the terminal membrane. "
            "Their membranes merge and the contents diffuse out. The sacs never burst. "
            "Teach both the word neurotransmitter and what this chemical messenger does. "
            "Explain in everyday language how the second neuron combines inputs. "
            "A vesicle fuses with the membrane because calcium enters through channels "
            "opened by the arriving impulse. Describe that cause before its effect. "
            "Leave all color and layout cues out of the narration."
        )
    if repair:
        brief.append(repair)
    total = sum(job["target_words"] for job in jobs)
    brief.append(
        f"Write around {total} words in total in flowing conversational English. "
        "Stay within the single idea assigned to each scene. Use specific names and explain what they do. "
        "Do not pad a sentence to hit a word count. Return only speakable words."
    )
    return {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": "\n".join(brief)},
        ],
        "reasoning_effort": "low",
        "temperature": 0.45,
        "frequency_penalty": 0.15,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "lesson_voiceover",
                "strict": True,
                "schema": schema,
            },
        },
        "stream": False,
    }


def _without_echo(lines: list[str]) -> list[str]:
    """Drop a redundant closing sentence copied from earlier in the same scene."""
    if len(lines) < 3 or not lines[-2].endswith((".", "?", "!")) or not lines[-1].endswith("."):
        return lines

    def tokens(line: str) -> list[str]:
        return re.findall(r"[\w']+", line.casefold())

    previous = tokens(" ".join(lines[:-1]))
    ending = tokens(lines[-1])
    if len(ending) < 9:
        return lines
    # Require a long exact phrase and no new vocabulary, numbers or qualifiers.
    common = SequenceMatcher(None, previous, ending, autojunk=False).find_longest_match()
    if common.size >= 9 and all(w in previous or w.removesuffix("s") in previous for w in ending):
        return lines[:-1]
    return lines


def write_script(
    *, client: httpx.Client, key: str, jobs: list[dict], directory: Path
) -> dict[str, list[str]]:
    ids = {job["scene_plan"]["id"] for job in jobs}
    target = sum(job["target_words"] for job in jobs)
    repair = None
    best = None
    distance = None
    for name in ("script", "script-correction"):
        turn = directory / name
        raw = exchange(turn, client=client, key=key, url=ENDPOINT, body=_request(jobs, repair))
        try:
            data, meta = read_completion(raw, streaming=False)
        except ReplyError as exc:
            if str(exc) not in ("invalid_answer", "truncated"):
                raise RunError(f"Voiceover failed ({exc}). No additional request sent.") from None
            repair = "Return complete phrases for all scenes as valid JSON."
            continue
        freeze(turn / "usage.json", _encode(meta))
        if set(data) != ids or not all(
            isinstance(lines, list)
            and 2 <= len(lines) <= 12
            and all(
                isinstance(line, str)
                and re.search(r"[^\W\d_]", line)
                and "spoken_words" not in line.casefold()
                and "JSON_PLACE" not in line.upper()
                for line in lines
            )
            for lines in data.values()
        ):
            repair = "Every scene needs complete, spoken phrases without placeholders."
            continue
        speech = " ".join(p for lines in data.values() for p in lines)
        if neuron_pair(jobs[0]["topic"]) and wrong_synapse_path(speech):
            repair = (
                "Your first draft confused where molecules go. Describe exactly where calcium "
                "enters and how neurotransmitters bind to the OUTSIDE of the second neuron. "
                "Include the term neurotransmitter. " + SYNAPSE_RELEASE
            )
            continue
        count = len(speech.split())
        if distance is None or abs(count - target) < distance:
            distance = abs(count - target)
            best = {scene_id: [p.strip() for p in lines] for scene_id, lines in data.items()}
        if distance <= target * 0.12:
            break
        repair = (
            f"The previous draft had {count} words. Rewrite for {target} spoken words. "
            "Use concise, concrete language. Explain the topic directly, without an analogy."
        )
    if best is None:
        raise RunError("Voiceover still incomplete after one correction. No media submitted.")
    result = {scene: _without_echo(lines) for scene, lines in best.items()}
    freeze(directory / "lesson-script.json", _encode(result))
    return result
