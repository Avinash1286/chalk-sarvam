# Chalk AI

![Planner checks](https://github.com/Avinash1286/chalk-sarvam/actions/workflows/planner.yml/badge.svg)

**Learn a New Skill · Sarvam Year-End Hackathon**

Chalk is a whiteboard lesson generator. Its planner starts with one concrete object, changes one thing at a time and brings the final drawing back to the opening question.

**Stage 1 · Lesson planning.** A private Python process takes a question and calls Sarvam 105B to plan the explanation. It saves a validated outline and individual briefs for the scene directors. This stage ends before narration, artwork and rendering.

## Try the planner

Install Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, preview the duration and word allocation without network inference.

```sh
uv sync --locked
uv run --frozen python -m chalk preview --seconds 60 --topic "Why does the sky look blue?"
```

For a real lesson plan, set `SARVAM_API_KEY` in your environment or in a local `.env` file following [the example](.env.example). Get a key from [Sarvam](https://indus.sarvam.ai/key-management). The following command uses API credits.

```sh
uv run --frozen python -m chalk plan --run-id sky-01 --seconds 60 --topic "Why does the sky look blue?"
```

Open `runs/sky-01/plan.json` for the story arc and `runs/sky-01/directors.json` for the per-scene assignments. The console prints timing settings and word counts only. Omit `--topic` to read from standard input when the question should stay out of shell history.

| Option | Values |
|---|---|
| Seconds | 30, 60, 90, 120, 180 (default), 240 or 300 |
| Pace | slow, normal (default) or brisk |
| Run ID | A fresh identifier for each intended paid generation, such as `sky-01` |

## How a lesson comes together

1. [The brief](chalk/brief.py) sets the teaching goal, duration and subject guidance. A biological neuron needs recognizable structures. An artificial neural network needs a visible computation.
2. [Sarvam 105B](chalk/sarvam.py) uses [V2 Chat Completions](https://docs.sarvam.ai/api-reference/chat/chat-completions-v2) with structured JSON, low reasoning effort and the provider's output-token default. For four or more scenes the worker requests a private event stream. It waits for a complete answer before releasing any scene.
3. [The planner](chalk/planning.py) assigns stable scene IDs, balances narration and passes visual context across each cut. Each scene can be directed independently. The first and final boards share a reference to the opening example.

The planner assigns the duration across 2 to 14 connected scenes. Each director receives the same example and visual conventions, the state of its neighbors and the words available for narration. This lets directors work in parallel while maintaining continuity.

For a one-minute lesson at normal pace the budget is 132 words over three scenes. The first scene can take up to 44 words. Timing is ultimately measured against recorded speech.

## Run privacy and recovery

The [local worker](chalk/run.py) reserves a directory before submitting a request. The same run ID cannot submit twice in the same directory. Inspect `receipt.json` for status, request digest and response timing. A timeout can leave billing uncertain. Check provider history before creating a new run. The command never retries automatically.

The ignored `runs/` directory contains private topics and exact provider responses, which can include reasoning. Restrict access to it. Never attach it to issues or share it publicly. The key travels only in a request header. This local workflow provides no multi-host coordination.

## Verify the build

```sh
uv run --frozen ruff check chalk tests
uv run --frozen ruff format --check chalk tests
uv run --frozen python -m pytest -q
```

The tests run offline after installation, including malformed replies, incomplete streams, provider errors, timeout handling and duplicate run IDs. GitHub Actions does not need API keys.

## Next stages

Bulbul narration and Saaras word timing come next. Pruna will produce a complete illustrated board for each scene. Cerebras will resolve complex visual regions so the rendering engine can reveal the original ink on the spoken cue. See [implementation status](IMPLEMENTATION_STATUS.md).
