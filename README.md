# Chalk AI

**Learn a New Skill · Sarvam Year-End Hackathon**

Chalk turns a learner's question into a sequence of whiteboard drawings timed to a spoken explanation. Start with one concrete object, change one thing at a time and bring the final drawing back to the opening question.

## Lesson contract

The planner assigns the duration across 2 to 14 connected scenes. Each director receives the same example and visual conventions, the state of its neighbors and the words available for narration. This lets directors work in parallel while maintaining continuity.

For a one-minute lesson at normal pace the budget is 132 words over three scenes. The first scene can take up to 44 words. Timing is ultimately measured against recorded speech.

## Run the contract tests

Install Python 3.12 and [uv](https://docs.astral.sh/uv/), then run

```sh
uv sync --locked
uv run --frozen python -m pytest -q
```

The tests run offline after installation. Local secrets and generated artifacts are excluded from Git.
