# Chalk AI

**Learn a New Skill · Sarvam Year-End Hackathon**

**[Explore the public gallery](https://chalk-sarvam.vercel.app/)** · [Watch How Neurons Communicate](https://chalk-sarvam.vercel.app/lesson/neurons)

**Learn from your notes** in [private Studio](STUDIO.md#read-key-concepts). Attach a PDF, check its key ideas, then choose a chapter or a question. Watch a narrated whiteboard lesson, follow the original pages, ask the tutor about an excerpt and replay the part you missed in practice.

[Try the public study guide](https://chalk-sarvam.vercel.app/lesson/neurons#notes) with an existing recording and a two-page companion PDF. Pick any of four ideas to jump to its explanation. Private uploads and generation are disabled on this site.

Browse seven narrated examples in six languages without signing in. Open a lesson and choose **Practice** to check your understanding. Each question has a short explanation and a replay button that plays just the part of the video that explains the answer. You can retry the questions you missed or start over. [Gallery build and Chrome checks](showcase/README.md)

**See how it works** plays a captioned preview. [Try the guided board](https://chalk-sarvam.vercel.app/lesson/neurons#guided) to compare blocked and open calcium channels and explore how inputs trigger a signal. Step through the drawing, select हिन्दी to read the same explanation in Hindi, then resume the original recording at your saved time. This example runs in the browser without a microphone or model call.

**In [private Studio](STUDIO.md#ask-chalk-on-the-live-board)**, choose Pause & review. Select a visible drawing or label and ask a question in English, Hindi, Bengali, Marathi, Tamil or Telugu. Chalk draws the answer on a separate board. You can interrupt, replay a step, change the response language or ask a follow-up. Choose the level of detail, try a prediction question or revisit an earlier answer across pauses. The original video stays intact. Voice mode uses Saaras v4, Sarvam 105B and Bulbul v4 Flash. [See the Chrome results](STUDIO.md#chrome-results-on-27-december-2026) for drawing and speech timing, interruption and playback continuity. It requires an enabled private worker.

**Study in two languages.** Open [Why Is the Sky Blue?](https://chalk-sarvam.vercel.app/lesson/blue-sky) and select **English** beside Practice. Listen in Bengali, follow English subtitles and compare both versions in the transcript. Switch during a question without losing your answer. The two English lessons offer Hindi text and the five other recordings offer English. Sarvam Translate provided drafts for the subtitles, questions and explanations. Each lesson keeps its original audio and drawings.

[New chat](https://chalk-sarvam.vercel.app/#ask) previews the prompt box in 14 languages. English, Hindi, Bengali, Marathi, Tamil and Telugu have recorded examples and practice questions. The other eight are prompt previews. Public visitors can play saved lessons and download MP4s. Generation and voice recording stay private.

Ask “Why is the sky blue?” and watch a ray of sunlight reach an air molecule. As the tutor explains scattering, the whiteboard fills in the path of the blue light. Chalk turns a question into a narrated lesson you can pause, replay and download.

[Watch the 15-second demo](https://drive.google.com/file/d/1MichEs5SUhDemVTjlgQHoR3wZP_-l6Wt/view) · [Run Studio](STUDIO.md) · [Measured quality and playback](QUALITY_REPORT.md) · [Release notes](RELEASE.md)

Sarvam 105B plans the lesson and directs each board. Bulbul speaks the script, Saaras measures the words, and Chalk reveals the matching parts of each Pruna drawing as you listen. The player can start before the last scene finishes. In ten consecutive local Chrome trials with live providers, median time from Generate to playback was **21.98 seconds**. [See all attempts and limitations](IMPLEMENTATION_STATUS.md#stage-6).

[See the latest tests](QUALITY_REPORT.md) for a side-by-side comparison of 73 drawn boards, fresh generation in Chrome, PDF study and playback under memory pressure. The public gallery keeps its reviewed recordings.

**Stage 8 · Ask out loud or type.** Choose English, हिन्दी, বাংলা, मराठी, தமிழ் or తెలుగు in [Studio](STUDIO.md). Ask a question in that language, review the Saaras transcript and press Generate. You can also type in English and ask for a lesson in a different language. Sarvam writes the script, speaks it in your selected voice and times each reveal. Pruna draws the diagrams and their labels in a single image per scene.

The private workspace runs on FastAPI, Convex and a Python worker. Keep a private gallery across restarts or configure [invite-only hosted sign-in](HOSTING.md). The separate [captioned demo page](showcase/) needs no account, API keys or worker. Fresh generation, dictation and automatic upload cleanup are disabled by default.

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
| `--language` | `en-IN` (default), `hi-IN`, `bn-IN`, `mr-IN`, `ta-IN`, `te-IN`, `gu-IN`, `kn-IN`, `ml-IN`, `pa-IN` or `od-IN` |
| Run ID | A fresh identifier for each intended paid generation, such as `sky-01` |

## Create the illustrated scenes

Set `PRUNA_API_KEY` alongside `SARVAM_API_KEY` in the private worker environment. The next command spends credits with both providers. Use the ID of the completed plan.

```sh
uv run --frozen python -m chalk assets --run-id sky-01
```

Listen to `runs/sky-01/assets/lesson.wav` and open `runs/sky-01/assets/s01/image/board.png` to inspect the first illustration. The duration is measured from the audio. A 60-second request is a pacing target.

| Option | Behavior |
|---|---|
| `--voice` | One compatible [Bulbul v4 Flash speaker](https://docs.sarvam.ai/api/api-guides-tutorials/text-to-speech/voices) for the lesson. Omit to use the first voice for the planned language in [the catalog](chalk/languages.py). |
| `--quality` | `high` selects Pruna quality mode. Explicit `medium` selects speed mode. Both enable prompt enhancement. |
| `--workers` | Concurrent scenes per operation, default 6. Set this to fit the account's available capacity. |

Use the same voice and quality on resume. No Cerebras key is needed for these stages.

## Render the lesson

Once the scene manifest is complete, run this command offline. It reads the saved drawings and audio. No provider key is required.

```sh
uv run --frozen python -m chalk render --run-id sky-01
```

Open `runs/sky-01/lesson.mp4`. The renderer uses the original 24 kHz narration and outputs 1920 × 1080 H.264 at 25 frames per second with one AAC track. The encoder uses two threads by default. To change that setting, pass `--threads 4`.

- `render.json` records every region, cue frame, unlocated label, measured title offset and final board check. Compare the video hash to this report before relying on its measurements.
- `assignment.json` records which phrase owns each graphic. To adjust timing, copy it to `runs/sky-01/review.json`. Keep each scene's signature, change any graphic's beat ID in `assignment`, and optionally set a word in `anchors` such as `{"g002": "scatter"}`. Use the exact word from the selected phrase. Chalk uses its first occurrence. Replay with `uv run --frozen python -m chalk render --run-id sky-01 --review runs/sky-01/review.json`. A successful render replaces the video, report and assignment.
- For optional paid mapping, set `CEREBRAS_API_KEY` and pass `--vision` instead of a review. The worker sends each full drawing, spoken phrases and measured regions to Cerebras Inkling 2 Small. It keeps receipts in `runs/sky-01/vision/` separately from the rebuildable `render-cache/`. Replays verify the original request and response. An uncertain submission stops without a second charge attempt.

Review the exported lesson before teaching. The mapper can misinterpret a repeated object or a misleading drawing instruction. OCR can miss overlapping or stylized words. A missing label appears in the report and Chalk never draws replacement text.

## How a lesson comes together

1. [The brief](chalk/brief.py) sets the teaching goal, duration and subject guidance. A biological neuron needs recognizable structures. An artificial neural network needs a visible computation.
2. [Sarvam 105B](chalk/sarvam.py) uses [V2 Chat Completions](https://docs.sarvam.ai/api-reference/chat/chat-completions-v2) with structured JSON, low reasoning effort and the provider's output-token default. The worker requests a private event stream for Indic lessons and for English plans with at least four scenes. It waits for a complete answer before releasing any scene.
3. [The planner](chalk/planning.py) assigns stable scene IDs, balances narration and passes visual context across each cut. Each scene can be directed independently. The first and final boards share a reference to the opening example.
4. [The voiceover writer](chalk/voiceover.py) uses Sarvam 105B to write a continuous script. It divides the story into phrases, checks for the selected script in Indic narration and records any correction. The planner budgets 102 words per minute for Tamil, 96 for Telugu and 132 for the other languages at normal pace. English and Hindi have calibrated default speakers. The worker adjusts the speaking rate once for the total script length before synthesis, with at most a 15% change in either direction. Duration is a target.
5. [Scene direction](chalk/direction.py) assigns one drawing and any lettering to each frozen phrase. It saves the full direction separately from the compact JSON sent to the illustrator. Each writing or direction stage has at most one correction, even across restarts.
6. [The worker](chalk/assets.py) starts [Bulbul](https://docs.sarvam.ai/api-reference/text-to-speech/convert) alongside direction once the shared narration is fixed. Each finished direction immediately starts its [Pruna P-Image-2](https://docs.pruna.ai/en/stable/docs_pruna_endpoints/performance_models/p-image-2.html) board. Each board is one complete 1536 × 864 PNG, including the lettering. Each audio track is 24 kHz mono PCM16.
7. [Saaras v4](https://docs.sarvam.ai/api/api-guides-tutorials/speech-to-text/how-to/word-level-timestamps) measures the words as soon as audio is ready. Longer clips split near quiet moments for the 30-second REST limit. [Alignment](chalk/alignment.py) matches the observations to the unmodified script, preserving repetitions, pauses and local offsets. A label uses the first word of its name in the assigned phrase, or the phrase onset for an unspoken caption.
8. [Lettering](chalk/lettering.py) groups dark strokes and applies local OCR. [Region analysis](chalk/regions.py) centers the painted title where there is clear space and gives each drawing and word its own pixels. If centering would clip ink or overwrite artwork, the original title stays in place. [Grounding](chalk/grounding.py) associates parts with phrases using placement, color, the lesson palette and the relationships between shapes.
9. [The animation engine](chalk/animation/image_scene.py) traces outlines and sweeps fills using the original colors. It reveals complete words on their cues. [The scheduler](chalk/cues.py) converts absolute audio sample positions to frames once across the lesson. [The encoder](chalk/encode.py) writes the video in one pass and decodes both tracks to check timestamps and duration.

On Indic boards, the detector finds lines and their marks together. The renderer uses relative position, shape and word size to associate these lines with planned cues. If assignments are ambiguous, lines can appear with a nearby drawing. They remain original image pixels. Review the board for spelling and correct associations before teaching with it.

In Studio, the recorded clips establish the sample clock. Once the first scene is verified, its animation and encoding can overlap the remaining illustrations. [Streaming and recovery](STREAMING.md#streaming-and-failure-recovery) describes which stages a replacement worker may resume. See [Stage 8 measurements](IMPLEMENTATION_STATUS.md#stage-8) for Chrome timings and limitations.

The planner assigns the duration across 2 to 14 connected scenes. Each director receives the same example and visual conventions, the state of its neighbors and the words available for narration. This lets directors work in parallel while maintaining continuity.

For a one-minute lesson at normal pace the budget is 132 words over three scenes. The first scene can take up to 44 words. Timing is ultimately measured against recorded speech.

## Reading the timeline

The lesson manifest orders the scenes and records their start and end samples. All intervals use an inclusive start and exclusive end. To locate an event in seconds, add the scene's `start_sample` to the event's local `start_sample` and divide by 24,000. Audio is concatenated in plan order without trimming or stretching.

| Path below `runs/<id>/assets/` | Contents |
|---|---|
| `manifest.json`, `lesson.wav` | Final ordered scene index with hashes and continuous audio |
| `lesson-script.json`, `speech-rate.json` | Approved phrases in each scene, actual word count and Bulbul pace |
| `s01/director.json`, `s01/prompt.json` | Full script and visual instructions, then the exact compact board prompt |
| `s01/image/board.png`, `s01/narration.wav` | Original drawing and corresponding scene audio |
| `s01/observations.json` | Transcript words and their observed times in seconds |
| `s01/timing.json` | Original script words, phrase cues, label onsets and matching beat IDs |
| `s01/manifest.json` | Scene completion marker and file digests |

Word sources distinguish measured times (`saaras`), shared observations divided across words (`split`) and estimated gaps (`interpolated`). Coverage is the fraction of script words supported by timestamped observations, including splits. It does not measure timing accuracy. Unspoken labels use `phrase`.

## Run privacy and recovery

The [planner](chalk/run.py) reserves a directory for each paid plan. The assets command takes a process lock for that run, validates the plan and records separate receipts for direction, speech, transcription and artwork. The files include request hashes and elapsed milliseconds.

After interruption, rerun **assets** with the same ID and settings. Completed scenes are checked locally. Unfinished scenes reuse recorded Sarvam responses and resume accepted Pruna predictions by ID. The worker can retry status reads. It stops on an uncertain submission, a rejected request or damaged files. Check the private receipt and provider usage before starting any replacement run. Deleting a receipt or changing run IDs can lose duplicate protection.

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
