# Chalk AI Studio

Studio is a private React application served by FastAPI. Convex holds the lesson library, preferences, sessions, job state, verified media and playback manifests. The instructions below use local accounts on a trusted machine. For managed sign-in see [hosted Studio](HOSTING.md).

## Run Studio

Use Python 3.12, uv, Node 24 and npm from the repository root. Run the commands below in PowerShell. Keep this backend separate from any other projects.

**1. Install and start Convex**

```powershell
uv sync --locked
npm ci
npm run build
$env:CONVEX_AGENT_MODE = "anonymous"
npm run convex
```

Leave the terminal running. Wait for the local functions to be ready on ports 3290 and 3291.

**2. Create an account and start the gateway**

```powershell
uv run --frozen python scripts/local.py
uv run --frozen python -m chalk.accounts student
uv run --frozen uvicorn chalk.gateway:create_app --factory --host 127.0.0.1 --port 8793 --no-access-log --no-proxy-headers
```

Choose a password at the prompt. Create each username only once. Accounts get separate private libraries. To see the main CLI user's jobs, create a trusted account with `uv run --frozen python -m chalk.accounts owner --link-cli` instead. This grants full access to that library, including deletion. Keep the ignored `.local/accounts/` directory and `.env.stage4` private and backed up. The password file contains a salted scrypt verifier and the account's library identifier.

**3. Start the worker in another terminal**

```powershell
uv run --frozen python -m chalk.worker
```

Open [Studio](http://127.0.0.1:8793/) and sign in. With generation disabled you can browse or replay existing lessons. For a saved run, use the linked account and the [replay command](STREAMING.md#local-setup).

To enable fresh lessons, place `SARVAM_API_KEY` and `PRUNA_API_KEY` in the worker's private `.env` and set `CHALK_ENABLE_PAID=1` in `.env.stage4`. Restart both the gateway and worker. Every signed-in user can then spend provider credits. Keep both bound to your local machine. To disable spending, turn off the flag and restart both processes.

For UI development run `npm run dev` and visit the loopback address printed by Vite. Vite forwards `/v1` requests to the gateway on port 8793. Rebuild with `npm run build` before checking the production bundle in FastAPI.

## Using Studio

- Choose a language, then type a question or select the microphone. Use localhost or HTTPS and allow microphone access when prompted. Speak for up to 25 seconds. Stop to send the clip for transcription, or cancel while recording to discard it. Check the editable draft before submitting. Enter submits, Shift+Enter adds a line.
- The picker controls both voice input and the lesson. Choose English, Hindi, Bengali, Marathi, Tamil, Telugu, Gujarati, Kannada, Malayalam, Punjabi or Odia. You can also type in a different language. Open **Options** to change the compatible voice, pace or image quality. Changing languages selects a matching default speaker.
- **Settings** saves defaults for new chats. The normal defaults are one minute, Aparna, normal pace and Pruna quality mode. Standard uses speed mode. Both modes use prompt enhancement.
- The sidebar tracks pending and finished jobs. The progress bar counts scenes whose complete audio intervals are covered by published segments. The first scene can begin playing before that count advances. The short rotating captions are decorative.
- Automatic playback starts on the submitting tab once the measured buffer is sufficient. The fast path also needs a confirmed asset checkpoint and two intervals of progress. If the next scene is slow, Studio builds a larger reserve. If the browser restricts sound, use the player prompt. Returning to an existing chat leaves playback under your control.
- The gallery displays the first board of each finished lesson. For older videos without posters it loads a frame from the saved movie when the card enters the viewport. Hover for a silent preview, open a card to watch, or download the MP4 in its chat.
- Deleting a chat revokes media access and schedules removal of its stored files. The server retains a cancellation record to prevent duplicate paid submissions. Worker-local receipts and working files in `runs/` have a separate lifecycle. A request already accepted by a provider may still cost money.
- **Check submission** repeats the original idempotency key after a lost response. A failed render with reusable inputs can be resumed. The first scene can stream before later illustrations are finished. After all inputs are saved in Convex, a replacement worker can resume an interrupted encode. A preview alone cannot qualify a generation for resume. A failed provider operation requires checking the receipts before requesting more paid work.

## Recover an interrupted lesson

First inspect the private receipts in `runs/generated-<id>/`. A missing response to a submitted call needs investigation with the provider. Never delete receipts or change the job ID to bypass this check.

If the direction and its single correction both returned valid JSON but the drawing instructions failed validation, an operator can review the second draft locally. Keep the original files. In that scene directory, write `reviewed-direction.json` with two properties. Set `response_sha256` to the lowercase hex SHA-256 of `correction/response.bin` and `draft` to the reviewed direction object. Use the schema in the correction request, including one `ink_N` per original spoken phrase. The worker verifies the response digest and applies the same drawing and label checks. This does not replace an already committed board.

With approval for any missing paid operations, use the [asset command](README.md#create-the-illustrated-scenes) on the same run ID and settings. When a complete local manifest exists but the original job failed before saving its render inputs, the worker operator can run `uv run --frozen python -m scripts.restore <id>`. Supply the job ID without the `generated-` prefix. This checks the files, uploads the render bundle and binds it to the original request digest. The owner must still select **Resume** in Studio. Restoring a complete bundle and resuming a render do not call providers.

## Privacy and checks

Voice input uses Sarvam credits as soon as you submit a recording for transcription. Generating the lesson is a separate action. Studio sends the clip to the signed-in gateway, and the worker sends its audio to Saaras. Do not record sensitive material. See [retention](RETENTION.md) for how the app handles recordings. If voice capture fails, type your question. A microphone is optional.

For a paid test in installed Chrome with a prerecorded question, provide a short mono 16-bit PCM WAV (8–48 kHz, up to 22 seconds). The test uses a simulated microphone with this file. It generates a real lesson from the returned transcript.

```powershell
npm run test:chrome -- --fresh --language hi-IN --voice-input .local/question.wav --seconds 30
npm run test:chrome -- --fresh --language ta-IN --topic "Why is the sky blue?" --seconds 30
```

For the offline Chrome test, install a Devanagari font for the Hindi board fixture. Supported options include Nirmala UI on Windows and Noto Sans Devanagari on Linux.

Sign-in sets a private HttpOnly, SameSite=Strict cookie. Its 12-hour session survives gateway restarts. Convex stores a digest of the random credential. Signing out revokes the current browser's credentials across gateway replicas. Browser writes require a Studio header and matching origin. The gateway selects the owner and checks access for every media request. Keep CLI credentials, Convex secrets and inference keys on the server. Keep local accounts on loopback. Follow the [retention guide](RETENTION.md) for private worker data.

Run `npm run check` for type checks, the production build and player and control tests. Run `node studio/tests/auth.mjs` for the offline Chrome sign-in flow and `uv run --frozen python -m pytest -q` for Python tests. With an **idle, dedicated local Convex deployment**, configured secrets and no other workers or gateway running, use the following checks.

```powershell
uv run --frozen python -m scripts.check_library
uv run --frozen python -m scripts.check_sessions --expiry
npm run test:chrome
```

The Chrome check starts a temporary local gateway and a test worker. Installed Chrome plays two 30-second lessons using deterministic provider responses and audio probes. The actual queue, animation, encoding, storage, playlist and network paths are exercised. Screenshots and a measurement report go into the ignored `outputs/studio-offline/` directory.

To retest previously recorded live topics without spending, use `npm run test:chrome -- --saved`. This requires both lessons in the linked library and disables new generation on the gateway and worker.

For an explicitly funded test, `npm run test:chrome -- --live` checks two specific topics through the real worker. It opens matching completed lessons, resumes eligible failed renders and submits only missing topics. This uses the primary CLI library and assumes its default settings. Each invocation can incur new charges. The private report and screenshots are saved under `outputs/studio-live/`. The report labels fresh submissions, saved playback and resumed renders separately. Each timer starts at the corresponding click. The playing event and audio decode counters measure browser behavior. They cannot verify speaker volume or instructional quality.

To benchmark new generations even when the same topics are already in the library, run a **paid** check on an isolated queue with the primary account set to high image quality and normal pace.

~~~powershell
npm run test:chrome -- --fresh --seconds 30 --topic "Why the sky is blue" --topic "How does a fixed pulley lift a bucket?"
~~~

The runner creates one new job per topic in sequence and stops at the first test error. It uses installed Chrome in headless mode with audio enabled. It saves a timestamped private report and screenshots in the ignored outputs/studio-fresh/ directory. The click starts the clock. The report distinguishes the first poll observing publication, the first TS response, playback, completion observed by Studio and playback end. A successful run can miss the 30-second goal. Check under30s, waitsMs, resets, dropped frames and runningObservedAfterPlay for every lesson. Never use a saved playback or a resume to estimate fresh startup.

## Pause and review

Use **Pause & review** on the growing preview or a saved lesson. The review shows the current spoken phrase and earlier lines from this scene. Replay stops at your bookmark. Close leaves playback paused. Continue restores the original playhead and rate.

The private endpoint `GET /v1/jobs/{id}/context?atMs=26000` takes whole milliseconds from the beginning of the video. It returns only started words and fully revealed regions from the active scene. Boxes use fractions of the full frame in left, top, right, bottom order. Access requires an owner session or owner API token. A video playback ticket cannot read this data. Newly rendered scenes attach their cue map to their first segment. Older imports or maps over 120 KiB fall back to lesson and scene information without guessing at narration or geometry.

## Ask Chalk on the live board

The optional tutor is a separate, private inference process. It does not need the video generator switched on. It does consume Sarvam credits. On a trusted single host set `CHALK_ENABLE_LIVE=1` and a fresh 32+ character `CHALK_LIVE_SECRET` in the ignored `.env.stage4` shared by the gateway and tutor. Give **only the tutor worker** access to `SARVAM_API_KEY` through its process environment or private `.env`. Restart the gateway and start the worker on loopback with `uv run --frozen python -m chalk.live_worker`. Use one private network namespace for these processes. Do not expose port 8794.

Open a lesson, pause and review, then ask about this moment. The board draws each completed step in order. Select a step to revisit it. Choose Beginner, Intermediate or Advanced. Chalk uses one to four steps. Pick a follow-up to edit it, then send. **Test me** asks for a prediction. Reply in the same panel for feedback. When visible regions overlap, choose the intended part using its position and lesson label.

The current player remembers up to eight exchanges across pauses. The latest four appear under Recent questions, and earlier context can inform the tutor. Rewinding excludes exchanges from later in the lesson. Use **Forget questions** to clear the conversation or leave the lesson. No local storage is used. Stop cancels work in progress. A provider may still bill for work already sent.

Studio posts the question and bookmark to `/v1/jobs/{id}/tutor`. The gateway reads the owner's cue map again and admits one request per owner and idempotency key through Convex. The worker streams Sarvam 105B structured output. Only complete validated drawing steps reach the canvas. The video remains paused and unchanged. Convex retains a hashed admission, timestamp and outcome with available token counts. An interrupted connection can leave an unresolved admission, which is never automatically retried. No conversation is persisted by Chalk. Sarvam receives the question, recent turns and relevant lesson context. This feature is excluded from the static public site.

## Talk while the lesson is paused

Use **Spoken replies** to hear a typed question answered without sharing your microphone. **Start voice** opts into a conversation. The browser asks permission, sends 16 kHz mono audio to Saaras v4 through the authenticated gateway, and automatically asks each finalized question. A new non-echo utterance stops the previous drawing and voice. Select **Stop listening** to release the microphone, or Continue to return to the same lesson. Headphones help if a loud speaker is near the microphone.

The private gateway needs same-origin WebSocket upgrades on `/v1/jobs/{id}/listen` and an HTTPS page or localhost for microphone permissions. The worker opens the Bulbul v4 Flash connection alongside Sarvam 105B and reads up to two drawing events ahead while it speaks. A validated first step can begin drawing its outline while the audio arrives. The browser finishes the stroke against the audio clock. One socket serves one answer. The previous board stays usable if a new question fails before the first step. A speech failure falls back to text and paced drawing. Switching tabs closes the microphone. Sessions end after three minutes at most and require a new deliberate start. Each conversation and answer uses a separate receipt. Audio is never stored by Chalk.

## Point to a lesson part

During a review, select a visible region on the paused player or choose its name in **Lesson part**. Overlapping parts remain individually accessible in the list. The gateway resolves the ID against the owner's map for that instant before admitting a paid turn. It rejects unrecognized or unrevealed parts. This is semantic grounding from the scene's label or spoken phrase. No camera frame or screenshot goes to the tutor. Older lessons without maps still support whole-scene questions.

Use **Ask and answer in** between turns to change the spoken input, answer, and board language independently of the original lesson. Stop listening before changing the language. Choose a completed step, then **Replay this step** for local playback or **Ask about step** to reference it in your next question. The current board and audio live only in memory while the panel is open. A new question creates a new board. Check diagrams and explanations against a trusted source when accuracy matters.

## Inspecting a slow answer

Studio receives newline-delimited JSON. A step with `audioPending` is followed by one `audio` event. Missing PCM means speech was unavailable, so the same step plays at reading speed. An unpaired event ends the stream with an error. The browser keeps the last usable board, restores the question on a pre-answer error and never issues an automatic retry. Stopping a reply aborts its fetch and closes the worker streams.

The Chrome Performance panel lists local measures beginning with `chalk.tutor.`. The latest turn replaces earlier measures. No question or account identifier is included.

| Measure | Interval |
| --- | --- |
| `headers` | Browser request to response headers |
| `step` | Browser request to first complete drawing instruction |
| `audio` | Browser request to first complete speech packet, when available |
| `workerStep` | Worker entry to its first validated step |
| `workerAudio` | Worker entry to its first complete speech packet |

Worker durations arrive with a successful completion event. Client measures include time spent waiting for network and browser work. Audio receipt does not measure when a person hears speech. Inspect both sides before attributing a delay to a provider. A lone client timeout cannot establish whether the provider completed the turn.

## Chrome results on 27 December 2026

In private Studio, Chrome 159 played a saved neuron lesson, paused at 26 seconds, and sent the same Hindi question about a selected calcium region before and after overlapping drawing and speech. The test used a local session and representative region data, real FastAPI and Sarvam services, and a browser audio device with synthetic speech for the separate interruption check.

| Hindi spoken reply | First visible ink after POST, sampled by Chrome | Steps | Full turn from test interaction |
| --- | ---: | ---: | ---: |
| Sequential baseline | 1.950 s | 3 | 13.449 s |
| Overlapped, revised mechanism prompt | 1.404 s | 4 | 15.843 s |

Each row is a single run. Chrome polled for painted pixels from outside the page. In the second run a separate in-page measurement saw the first stroke at 1.040 s from fetch and the first complete audio packet at 1.445 s. The four-step explanation took longer overall and included the link from calcium entry to messenger release. Earlier attempts gave an incomplete one-step answer. The selected-part instruction now calls for the action and its effect.

During the last English interruption test the first stroke came 1.073 s after fetch. The spoken follow-up kept the original assumption and received two steps. The player resumed at 26 s and 1.25×. This used generated test speech. Physical microphone echo and independent Hindi review remain untested.

## Learn from your notes

Use **Attach PDF** in the private composer. Choose an unlocked PDF, switch between the original page and extracted text, and use **Attach notes** to keep it in your draft. Detaching leaves it in your library. **Delete notes** removes the original PDF and text from the private library. Printed scans, diagrams and unusual fonts may require a second reading. Upload only material you can share with this service.

### Read key concepts

Open **Key concepts** and set the source language. Review the flagged page count before authorizing analysis. With paid processing enabled, the private worker sends these pages to [Sarvam Document AI](https://docs.sarvam.ai/doc-ai/parse/overview) and sends extracted excerpts to Sarvam 105B for the concept outline and practice questions. Each batch of up to five concepts can incur an additional question-generation charge. It groups related ideas and links them to the PDF. Review each against the actual page. Deleting the PDF removes Chalk's stored analysis, but does not override provider retention. A failed or interrupted analysis stays stopped to avoid resubmitting a potentially paid operation.

### Generate from a document

After **Key concepts** is ready, choose **Attach notes**. Set the lesson language independently, choose Quick overview, Teach me, Exam revision or Deep dive, then press Generate. The question is optional. For specific coverage choose a page interval or tick concepts. The default overview uses up to 28 concepts spread across the selected range and up to three excerpts per concept. For a long document, choose a chapter or a narrower selection when accuracy matters.

Only the gateway resolves those selections to the owner's saved excerpts. Lesson generation sends the relevant content to Sarvam and sends board prompts to Pruna. Each scene records which concepts it uses. Review the explanation against the original. PDF deletion and lesson deletion are separate, and a generated lesson can still contain details from its sources. See [retention](RETENTION.md) for the separate worker cleanup procedure.

### Follow the source while watching

Open **Sources** below the player. Choose a timestamp to seek or select a page to read the evidence. Turn off **Follow playback** to pin one scene. Digital highlights use exact normalized text matches and scanned pages use measured blocks when available. Compare with the original when a source is imprecise. These are scene-level references, not proof that every explanation or illustration is correct.

### Ask about the PDF

With live tutoring enabled, pause and ask a question about a lesson from notes. Try naming a page. The tutor can consult other pages of the same PDF, including pages outside the lesson range. The displayed numbers identify passages supplied to the model. Check the original before relying on a claim.

Short documents use local matching. For documents over 12 pages or 18,000 characters, the worker can send the question and at most 24 short passages to Sarvam Token Factory for semantic ranking with `embeddinggemma-2`. Up to four excerpts go to the live model. An embedding failure is reported and uses local matching without resubmission. Removing the PDF removes this lookup, while previously generated lessons and saved conversation history may still contain material from it.

### Study by chapter and practice

In an attached PDF, expand **Study by chapter** to choose a small group of related concepts in reading order. Chapters are study groups created from the outline. Selecting one replaces any page filters. Review the selection and press Generate when ready. Each new lesson uses credits. Use **Continue studying these notes** to pick up the next group, or open a completed lesson that already covers it.

After a lesson finishes, choose **Practice** below the player. Answer questions, replay the explanation and retry the items you missed. Questions follow the original excerpt language. If an older analysis lacks questions, practice generation failed, or the chosen pages omit some evidence, Chalk builds a recall exercise from the included passages. Opening practice does not submit a new request to an AI provider. Private answers stay in the open player. Use **Sources** to check a question against the original.

## Learning paths

Open **Learning paths → New path** in private Studio. Choose an experience level and language and describe one skill. Planning sends your goal to Sarvam once and saves a three to six chapter outline. No chapter video starts automatically. Choose the video length and select **Generate video** on a chapter. The path keeps a link back to the lesson, including an unfinished one. Use **Mark complete** to record your own progress and **Mark incomplete** to revisit it.

Deleting a path removes its outline and progress. Its generated videos are separate library entries. Deleting a video unlinks the chapter and permits a new explicit generation. A path is private to your signed-in account. Local generation requires the same worker and paid switch as a single Studio lesson.

## Check what you know

Open a newly planned path and choose **Check what I know**. Each available chapter has a short prediction and a separate application question. Pick an answer or **I’m not sure**. Studio shows the correct answer with an explanation and links to earlier work when a prerequisite may help. Mark a familiar topic complete to move on, or request a video to work through a harder example.

Check a chapter **before** requesting its video to adapt its difficulty. Opening a saved chapter always plays the original lesson. **Try a new example** is available once a video is linked or you have marked a chapter complete. Starting practice skips an unanswered prediction. The private path keeps the first attempt on each question. It never sends your answer text or grade to the video worker.

These are AI-generated study aids. Verify important details against your course materials. A chapter with an unusable question pair stays available for study. Earlier paths without quizzes remain usable.

## Teach back

Enable the private live tutor as above and open a completed Studio lesson. Choose **Teach back**. Type an explanation or dictate it, check the transcript and press **Check my explanation**. Chalk uses the finished lesson’s numbered narration to identify a strength, a missing link or a specific misconception. The answer includes a corrective drawing, optional spoken guidance and a line you can replay from the original lesson.

Use **Revise my answer** to edit your original words. Only the new answer is assessed. Ordinary tutor history, old drafts and the former assessment stay out of that request. Feedback is a study aid and may be wrong. Compare against the cited evidence before relying on it. Opening or replaying a drawing does not start another assessment.

### Practice on a diagram

Pause after several parts of a drawing have appeared and select **Pause & review → Visual practice**. Depending on the board, you can predict the next line, find the drawing that matches a phrase, put the steps in order or put the labels back. Select a region directly or use the keyboard-accessible choices below the frame. Check the answer, compare it with the highlighted parts, then retry the missed questions. Closing the exercise returns to the same point in the video.

These rounds are graded locally. They use the current video frame and the original region map. They never send the image to a model. An early pause, missing region data, or too few distinct targets can leave a scene with no fair question. In that case, continue to the next drawing.

For a different challenge, select a visible part with the private tutor enabled. Open **What if something changes?** and enter one change and a prediction. **Ask Chalk to check** requests an explanation and drawing from the tutor. This is a live tutor turn, separate from local scoring. The tutor can explain missing assumptions when the prediction cannot be evaluated.

### Ask and study in other languages

In private Studio, use **Speak to Chalk in** for the microphone and **Answer in** for narration, feedback and drawing labels. The microphone follows the answer language until you choose a separate one. For example, you can explain a lesson in English and ask for the correction in Hindi. Printed units and powers remain visible while narration reads them in words where supported.

For a private PDF practice question, choose a language and **Translate this question**. The private tutor worker asks Sarvam 105B to translate the question, its choices and the explanation together. Switching language retains your answer. The original choice indices still determine correctness. The glossary only shows pairs found in both versions. If a translation loses a numeric value or other protected symbol, the service keeps the original. Translation and live tutoring require the private tutor configuration. Public gallery translations are prepared separately and never call a provider while you study.

The [private benchmark guide](scripts/BENCHMARK.md) explains the five additional language cases, six streaming cases and cost controls. The public prompt controls preview 14 languages. The public gallery still has six recorded languages.
