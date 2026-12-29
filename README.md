# Chalk AI

**Learn a New Skill · Sarvam Year-End Hackathon**

Chalk turns a question or selected PDF pages into a narrated whiteboard lesson. Pause at a confusing drawing, ask a question by voice or text, then watch the tutor sketch an explanation. Resume the lesson at the same moment.

**[Watch the Hindi demo](https://chalk-sarvam.vercel.app/demo.mp4)** · **[Try the interactive lesson](https://chalk-sarvam.vercel.app/lesson/neurons#explore)** · **[Read the judge guide](JUDGES.md)**

## Try it now

| Where | What to try |
|---|---|
| [Public gallery](https://chalk-sarvam.vercel.app/) · No account | Open **Explore Chalk**. Trace a signal to the end of a neuron. Choose **What if calcium can’t get in?** on the guided board and compare the two outcomes. |
| Private Studio · Invited reviewers | Choose **Judge sign in** on the gallery, then **Continue to sign in**. Open **The Gap Puzzle** and select **Live tutor** at **0:16**. Ask “Why can’t the signal jump across this gap?” Choose **Resume** to pick up at the same point. |
| Private Studio · New lesson | Select **New chat**, choose a language and a one-minute lesson, then ask “Why does a straight pencil look bent in water?” Watch how the drawing changes as the narrator describes the waterline. |

The gallery uses prepared examples. It cannot generate lessons, record speech or accept private uploads. The review account shares its library across sessions. **Use sample material only.** The [judge walkthrough](JUDGES.md#private-studio-walkthrough) includes a follow-up question and a quiz.

### Start with the question

In the public example, choose the axon in the [companion notes](https://chalk-sarvam.vercel.app/lesson/neurons#notes). Follow the hint on a missed question, switch between English and Hindi and compare the drawings on the [guided board](https://chalk-sarvam.vercel.app/lesson/neurons#guided). Explain what crosses the gap, then use the checklist to review your answer.

[Browse seven recorded lessons in six languages](https://chalk-sarvam.vercel.app/) or try a [Bengali lesson with English captions](https://chalk-sarvam.vercel.app/lesson/blue-sky). The public [New chat](https://chalk-sarvam.vercel.app/#ask) menu previews 14 languages. Private Studio supports [eleven lesson languages](LANGUAGES.md).

### Take it further in private Studio

- [Plan a learning path](STUDIO.md#learning-paths) from a goal. Make a prediction, generate the next chapter and apply it to a new situation.
- [Learn from notes](STUDIO.md#read-key-concepts) by connecting PDF pages to narrated scenes and practice questions.
- In [Live tutor](STUDIO.md#ask-chalk-on-the-live-board), ask about a visible label or sketch. Use **Teach back** on a completed lesson to explain the idea yourself and get feedback.
- In **My learning**, try the [Sarvam Cowork coach](COACH.md) when enabled. Ask “I have ten minutes a day for three days. Help me understand household budgeting.” Review any proposed lesson before starting generation.

## How Chalk works

```mermaid
flowchart TD
    A["Question or selected PDF concepts"] --> B["Lesson plan and scene directions"]
    B --> C["Pruna draws one complete board"]
    B --> D["Sarvam Bulbul narrates the scene"]
    C --> E["Locate text and group painted pixels"]
    D --> F["Sarvam Saaras measures word times"]
    E --> G["Reveal each region on its spoken cue"]
    F --> G
    G --> H["Stream scenes in order and export MP4"]
```

The picture and narration branches run in parallel for each scene. In the neuron lesson, the renderer can reveal a whole label when the narrator names it, then trace the signal as the explanation continues. The [renderer](chalk/animation/production.py) uses the original board pixels. [Live tutor](JUDGES.md#lesson-architecture) draws on a separate canvas.

New lessons default to **Inkling 2 Small on Cerebras** unless a model preference is saved. In **Settings → Director**, [choose a Cerebras or Sarvam Token Factory model](STUDIO.md#explainer-model) for planning and scene direction. Live tutor uses Inkling 2 Small independently of this setting. Sarvam handles speech recognition, narration and lesson timing.

[Chrome results for 20 generation attempts](BENCHMARKS.md) · [Two-minute lesson review](TWO_MINUTE_REVIEW.md) · [Historical quality checks](QUALITY_REPORT.md) · [Release notes](RELEASE.md)

## Run locally

Use Python 3.12, uv, Node 24, npm and Chrome. Put both FFmpeg and ffprobe on the worker’s PATH. Run `uv sync --locked`, `npm ci` and `npm run build` from the repository root. Follow [Run Studio](STUDIO.md#run-studio) for local Convex, an account, the gateway and a worker. Paid operations are disabled by default. Start with the offline planner below to check the setup without credentials.

The [public site](showcase/README.md) is a separate static build. Keep Studio, personal documents and provider credentials private. For managed sign-in see [hosted Studio](HOSTING.md).

## Try the planner

Install Python 3.12 and [uv](https://docs.astral.sh/uv/). From the repository root, preview the duration and word allocation without network inference.

```sh
uv sync --locked
uv run --frozen python -m chalk preview --seconds 60 --topic "Why does the sky look blue?"
```

The following command spends Cerebras credits on a plan with Inkling 2 Small. Set `CEREBRAS_API_KEY` in the worker environment or private [`.env` file](.env.example). To plan with [Sarvam](https://indus.sarvam.ai/key-management), set `SARVAM_API_KEY` and add `--model sarvam-105b`.

```sh
uv run --frozen python -m chalk plan --run-id sky-01 --seconds 60 --topic "Why does the sky look blue?"
```

Open `runs/sky-01/plan.json` for the story arc and `runs/sky-01/directors.json` for the per-scene assignments. The console prints timing settings and word counts only. Omit `--topic` to read from standard input when the question should stay out of shell history.

| Option | Values |
|---|---|
| Seconds | 30, 60, 90, 120, 180 (default), 240 or 300 |
| Pace | slow, normal (default) or brisk |
| `--model` | Use the exact [explainer model ID](STUDIO.md#explainer-model) with `preview` or `plan`. The asset stage reads the model from the saved plan. |
| `--language` | `en-IN` (default), `hi-IN`, `bn-IN`, `mr-IN`, `ta-IN`, `te-IN`, `gu-IN`, `kn-IN`, `ml-IN`, `pa-IN` or `od-IN` |
| Run ID | A fresh identifier for each intended paid generation, such as `sky-01` |

## Create the illustrated scenes

Every illustrated lesson needs `SARVAM_API_KEY` for speech and timing and `PRUNA_API_KEY` for drawings. For a Cerebras plan, keep `CEREBRAS_API_KEY` available for scene direction, review and corrections. The next command spends credits with the providers used by that lesson. Use the ID of the completed plan.

```sh
uv run --frozen python -m chalk assets --run-id sky-01
```

Listen to `runs/sky-01/assets/lesson.wav` and open `runs/sky-01/assets/s01/image/board.png` to inspect the first illustration. The duration is measured from the audio. A 60-second request is a pacing target.

| Option | Behavior |
|---|---|
| `--voice` | One compatible [Bulbul v4 Flash speaker](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/voices) for the lesson. Omit to use the first voice for the planned language in [the catalog](chalk/languages.py). |
| `--quality` | `high` selects Pruna quality mode. Explicit `medium` selects speed mode. Both enable prompt enhancement. |
| `--workers` | Concurrent scenes per operation, default 6. Set this to fit the account's available capacity. |

Use the same voice and quality on resume.

## Render the lesson

Once the scene manifest is complete, run this command offline. It reads the saved drawings and audio. No provider key is required.

```sh
uv run --frozen python -m chalk render --run-id sky-01
```

Open `runs/sky-01/lesson.mp4`. The renderer uses the original 24 kHz narration and outputs 1920 × 1080 H.264 at 25 frames per second with one AAC track. The encoder uses two threads by default. To change that setting, pass `--threads 4`.

- `render.json` records every region, cue frame, unlocated label, measured title offset and final board check. Compare the video hash to this report before relying on its measurements.
- `assignment.json` records which phrase owns each graphic. To adjust timing, copy it to `runs/sky-01/review.json`. Keep each scene's signature, change any graphic's beat ID in `assignment`, and optionally set a word in `anchors` such as `{"g002": "scatter"}`. Use the exact word from the selected phrase. Chalk uses its first occurrence. Replay with `uv run --frozen python -m chalk render --run-id sky-01 --review runs/sky-01/review.json`. A successful render replaces the video, report and assignment.
- For optional paid mapping of legacy archives only, set `CEREBRAS_API_KEY` and pass `--vision` instead of a review. The worker sends each full drawing, spoken phrases and measured regions to Cerebras Inkling 2 Small. It keeps receipts in `runs/sky-01/vision/` separately from the rebuildable `render-cache/`. Replays verify the original request and response. An uncertain submission stops without a second charge attempt.

Review the exported lesson before teaching. The mapper can misinterpret a repeated object or a misleading drawing instruction. OCR can miss overlapping or stylized words. A missing label appears in the report and Chalk never draws replacement text.

## How a lesson comes together

1. [The brief](chalk/brief.py) sets the teaching goal, language, duration, subject guidance and any cited PDF evidence. An artificial network and a biological neuron get different visual conventions.
2. [The selected model](chalk/models.py) uses [Sarvam](https://docs.sarvam.ai/api-reference/chat/chat-completions-v2) or [Cerebras](https://inference-docs.cerebras.ai/api-reference/chat-completions) chat completions to create a shared plan with one worked example, the causal steps, a consistent palette and an opening question. The worker validates the complete plan before releasing scenes.
3. [The planner](chalk/planning.py) assigns IDs and speaking budgets. Each director sees its own assignment, its neighbors, the opening and closing connection and the same lesson arc. The first scenes enter the queue first.
4. [Scene direction](chalk/storyboard/director.py) writes speech, drawing cues and the complete board design in one response per scene. Each shorter drawing cue must match the approved narration in order. The worker preserves the full spoken sentences between anchors. The worker checks every anchor against the spoken text and rejects unrelated narration before ranking any corrected response. There is no independent whole-lesson voiceover pass for new jobs.
5. [The scheduler](chalk/storyboard/workflow.py) releases low-risk scenes immediately. One [factual review](chalk/storyboard/review.py) can flag high-risk claims. Only those scenes receive a shared correction. Changing the illustration requires a fresh design before either provider receives the scene.
6. [The compiler](chalk/storyboard/adapter.py) saves the detailed board, the exact compact Pruna JSON and the spoken units together. [Bulbul](https://docs.sarvam.ai/api-reference/text-to-speech/convert) narrates those units while [Pruna P-Image-2](https://docs.pruna.ai/en/stable/docs_pruna_endpoints/performance_models/p-image-2.html) draws one 1536 × 864 PNG with lettering. High quality uses quality mode with prompt enhancement.
7. [Saaras v4](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/how-to/word-level-timestamps) times the voice alone. [Alignment](chalk/alignment.py) places original words on a 24 kHz sample clock. The export includes 200 ms of lead, 800 ms of tail and frame padding so the 25 fps video and AAC audio have a common boundary.
8. [Board inspection](chalk/storyboard/measurement.py) starts as soon as a PNG is ready. Local OCR and image processing measure the artwork. Unresolved regions can use Gemma 4 through Sarvam Token Factory. A confirmed defect can trigger one targeted image edit. An unavailable selector falls back to local recovery and records the failure.
9. [The renderer](chalk/animation/production.py) verifies the board, spoken units and transcript together. It measures painted titles, assigns original pixels to their spoken cues and checks the compiled timeline. The original drawing kernel reveals strokes and fills at 1080p, with instant text. The player and Ask Chalk receive actual reveal and word times from the same scene.

On Indic boards, the detector finds lines and their marks together. The renderer uses relative position, shape and word size to associate these lines with planned cues. If assignments are ambiguous, lines can appear with a nearby drawing. They remain original image pixels. Review the board for spelling and correct associations before teaching with it.

In Studio, each approved clip has its own sample clock. [The publisher](chalk/incremental.py) renders up to two boards at once, then releases clips in order. The first can play while later directions are pending. The export reuses the approved HLS packets and verifies their hashes. [Streaming and recovery](STREAMING.md#streaming-and-failure-recovery) describes which stages a replacement worker may resume. See [the private model benchmark](MODEL_BENCHMARK.md) for Chrome timings and limitations.

The planner assigns the duration across 2 to 14 connected scenes. Each director receives the same example and visual conventions, the state of its neighbors and the words available for narration. This lets directors work in parallel while maintaining continuity.

For a one-minute lesson at normal pace the budget is 132 words over three scenes. The first scene can take up to 44 words. Timing is ultimately measured against recorded speech.

## Reading the timeline

The lesson manifest orders the scenes and records their start and end samples. All intervals use an inclusive start and exclusive end. To locate an event in seconds, add the scene's `start_sample` to the event's local `start_sample` and divide by 24,000. Audio is concatenated in plan order without trimming or stretching.

| Path below `runs/<id>/assets/` | Contents |
|---|---|
| `manifest.json`, `lesson.wav` | Final ordered scene index with hashes and continuous audio |
| `s01/board.json`, `s01/board_prompt.json` | Approved scene with drawing inventory and complete artist request |
| `s01/spoken.json`, `s01/selectors.json` | Spoken units and measured image provenance |
| `s01/director.json`, `s01/prompt.json` | Full script and visual instructions, then the exact compact board prompt |
| `s01/image/board.png`, `s01/narration.wav` | Original drawing and corresponding scene audio |
| `s01/observations.json` | Transcript words and their observed times in seconds |
| `s01/timing.json` | Original script words, phrase cues, label onsets and matching beat IDs |
| `s01/manifest.json` | Scene completion marker and file digests |

Word sources distinguish measured times (`saaras`), shared observations divided across words (`split`) and estimated gaps (`interpolated`). Coverage is the fraction of script words supported by timestamped observations, including splits. It does not measure timing accuracy. Unspoken labels use `phrase`.

## Run privacy and recovery

The [planner](chalk/run.py) reserves a directory for each paid plan. The assets command takes a process lock for that run, validates the plan and records separate receipts for direction, speech, transcription and artwork. The files include request hashes and elapsed milliseconds.

After interruption, rerun **assets** with the same ID and settings. Completed scenes are checked locally. Unfinished scenes reuse recorded model responses and resume accepted Pruna predictions by ID. The worker can retry status reads. It stops on an uncertain submission, a rejected request or damaged files. Check the private receipt and provider usage before starting any replacement run. Deleting a receipt or changing run IDs can lose duplicate protection.

The ignored `runs/` directory contains private topics and exact provider responses, which can include reasoning. Restrict access to it. Never attach it to issues or share it publicly. The key travels only in a request header. This local workflow provides no multi-host coordination.

## Verify the build

```sh
uv run --frozen ruff check chalk tests scripts showcase
uv run --frozen ruff format --check chalk tests scripts showcase
uv run --frozen python -m pytest -q
npm ci
npm run check
```

The suite uses offline HTTP fixtures and real WAV, PNG, H.264 and AAC codecs. It covers malformed replies, incomplete streams, overlap between audio and image work, interrupted transfers, exact cue timing, damaged files and duplicate requests. [Enable the local pre-push checks](LOCAL_CHECKS.md) once per clone with `git config --local core.hooksPath .githooks`. Every push from that clone runs the checked-in suite in a clean export, including local Convex and Chrome, with paid calls disabled.

## Operating the project

See [streaming and recovery](STREAMING.md), [worker and file retention](RETENTION.md) and the [implementation log](IMPLEMENTATION_STATUS.md) for measured results and remaining checks.
