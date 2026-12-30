# Chalk AI Studio

Studio is a private React application served by FastAPI. Convex holds the lesson library, preferences, sessions, job state, verified media and playback manifests. The instructions below use local accounts on a trusted machine. For managed sign-in see [hosted Studio](HOSTING.md).

## Explainer model

New videos default to **Inkling 2 Small on Cerebras** unless you have a saved model preference. Open **Settings → Director** to choose a Cerebras or Sarvam Token Factory model and the default video length. Select **Save preferences** to use them for new videos, including PDF explanations and learning path chapters. Saved lessons retain their original model. See the [two-minute comparison](TWO_MINUTE_REVIEW.md) and [benchmark limitations](MODEL_BENCHMARK.md).

DeepSeek V4.1 Flash 1017 Interactive and Sarvam’s Qwen 3.8 27B appear first with a **Reliable** badge. All three Cerebras choices also carry that badge, with Inkling 2 Small marked **Default**. The other Sarvam options remain selectable below them with **May be less reliable** badges. These labels are Chalk AI recommendations. Actual results depend on the topic and provider load.

The selected model plans the lesson, directs the scenes and handles any script review or corrections. Chalk never switches providers automatically. [Live tutor](#ask-chalk-on-the-live-board) always uses Inkling 2 Small for answers, quizzes and Teach back feedback. Sarvam handles voice input and narration for both video and tutoring.

| Cerebras model | CLI and API ID |
|---|---|
| Inkling 2 Small | `inkling-2-small` |
| Qwen 3.8 27B | `qwen-3.8-27b` |
| GPT-OSS 120B | `gpt-oss-120b` |

For Qwen, check the provider. Sarvam uses `qwen38-27b` and Cerebras uses `qwen-3.8-27b`. Try `python -m chalk preview --topic "How sound travels" --model qwen-3.8-27b` offline. Use the same `--model` option with `python -m chalk plan` or `python -m chalk.studio generate` for paid work.

## Run Studio

Use Python 3.12, uv, Node 24 and npm from the repository root. Install FFmpeg and ffprobe on the worker's PATH before starting a paid job. Run the commands below in PowerShell. Keep this backend separate from any other projects.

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

For new videos, put `CEREBRAS_API_KEY` (required for the default and other Cerebras models), `SARVAM_API_KEY` and `PRUNA_API_KEY` in the worker's private `.env`. Set `CHALK_ENABLE_PAID=1` in `.env.stage4` and restart both the gateway and worker. Every signed-in user can then spend provider credits. Keep both bound to your local machine. To disable video generation, turn off the flag and restart both processes. [Live tutoring](#ask-chalk-on-the-live-board) has its own spending switch.

For UI development run `npm run dev` and visit the loopback address printed by Vite. Vite forwards `/v1` requests to the gateway on port 8793. Rebuild with `npm run build` before checking the production bundle in FastAPI.

## Using Studio

- Choose a language, then type a question or select the microphone. Use localhost or HTTPS and allow microphone access when prompted. Speak for up to 25 seconds. Stop to send the clip for transcription, or cancel while recording to discard it. Check the editable draft before submitting. Enter submits, Shift+Enter adds a line.
- Choose the lesson language and video length directly in the composer. Click a choice or type the first letters, use the arrow keys and press Enter. Escape closes the menu without changing the selection. The language applies to voice input and narration. Choose English, Hindi, Bengali, Marathi, Tamil, Telugu, Gujarati, Kannada, Malayalam, Punjabi or Odia. You can also type in a different language. **Settings → Narration** controls the default language, voice and pace. **Settings → Scene images** controls image quality. Changing languages selects a compatible speaker.
- **Settings** saves defaults for new chats. The normal defaults are one minute, Aparna, normal pace and Pruna quality mode. Standard uses speed mode. Both modes use prompt enhancement.
- The sidebar tracks pending and finished jobs. The progress bar counts scenes whose complete audio intervals are covered by published segments. The first scene can begin playing before that count advances. The short rotating captions are decorative.
- Automatic playback starts on the submitting tab once the measured buffer is sufficient. The fast path also needs a confirmed asset checkpoint and two intervals of progress. If the next scene is slow, Studio builds a larger reserve. If the browser restricts sound, use the player prompt. Returning to an existing chat leaves playback under your control.
- The gallery displays the first board of each finished lesson. For older videos without posters it loads a frame from the saved movie when the card enters the viewport. Hover for a silent preview, open a card to watch, or download the MP4 in its chat.
- Deleting a chat revokes media access and schedules removal of its stored files. The server retains a cancellation record to prevent duplicate paid submissions. Worker-local receipts and working files in `runs/` have a separate lifecycle. A request already accepted by a provider may still cost money.
- **Check submission** repeats the original idempotency key after a lost response. A failed render with reusable inputs can be resumed. The first scene can stream before later illustrations are finished. After all inputs are saved in Convex, a replacement worker can resume an interrupted encode. A preview alone cannot qualify a generation for resume. A failed provider operation requires checking the receipts before requesting more paid work.

## Recover an interrupted lesson

For a chapter that stopped during planning, open **Learning paths**, select the course, and choose **Retry chapter**. Review the paid request notice, then choose **Confirm paid retry**. Chalk keeps the original chapter, language, model, voice, duration and course progress. It links the new attempt to that chapter. Submitting the same retry twice opens the same attempt. The option appears only when the server can verify that the planner rejected the previous result before any media work began.

Long explanations, repeated filler and layout suggestions are handled after the complete response arrives. The worker keeps the provider response separate from the repaired plan. When a render lease expires and its input bundle still exists, Convex schedules another render without buying more images or narration. Consecutive interruptions increase the delay from one second up to fifteen minutes. Deleting the lesson cancels recovery.

First inspect the private receipts in `runs/generated-<id>/`. A missing response to a submitted call needs investigation with the provider. Never delete receipts or change the job ID to bypass this check.

If the direction and its single correction both returned valid JSON but the drawing instructions failed validation, an operator can review the second draft locally. Keep the original files. In that scene directory, write `reviewed-direction.json` with two properties. Set `response_sha256` to the lowercase hex SHA-256 of `correction/response.bin` and `draft` to the reviewed direction object. Use the schema in the correction request, including one `ink_N` per original spoken phrase. The worker verifies the response digest and applies the same drawing and label checks. This does not replace an already committed board.

With approval for any missing paid operations, use the [asset command](README.md#create-the-illustrated-scenes) on the same run ID and settings. When a complete local manifest exists but the original job failed before saving its render inputs, the worker operator can run `uv run --frozen python -m scripts.restore <id>`. Supply the job ID without the `generated-` prefix. This checks the files, uploads the render bundle and binds it to the original request digest. The owner must still select **Resume** in Studio. Restoring a complete bundle and resuming a render do not call providers.

For a lesson generated from notes, append `--source <private-worker-json>` to the restore command. Supply the exact original private input, including the selected pages and concepts. The planner's excerpts alone cannot reproduce those selections. The worker checks the settings and the server compares the original input digest before attaching the checkpoint.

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

The optional tutor can spend Cerebras and Sarvam credits even with `CHALK_ENABLE_PAID=0`. On a trusted single host set `CHALK_ENABLE_LIVE=1` and a fresh, independent `CHALK_LIVE_SECRET` of at least 32 characters in the ignored `.env.stage4` shared by the gateway and tutor. The tutor worker requires **both** `CEREBRAS_API_KEY` and `SARVAM_API_KEY` in its process environment or private `.env`. Keep provider keys out of the gateway and browser. Restart the gateway and run `uv run --frozen python -m chalk.live_worker` in the same private network namespace. Do not expose loopback port 8794.

In a lesson chat, switch from **Video** to **Live tutor** or select **Ask Chalk** under the player. Studio pauses at the current frame and looks up the words and drawings revealed so far. Opening the board, tapping a mapped detail or typing a draft leaves the microphone off and sends no question. Press Enter or the send arrow to submit, or choose **Voice** to ask aloud.

The single canvas fills the app. The expand icon enters browser fullscreen. Escape exits fullscreen or closes the current activity first. **Resume video** or the spoken command “resume video” returns to the bookmark at the original speed. Click the Chalk logo or press Escape on the main board to return paused. Both exits stop capture and speech. Reopen at the same time to keep your drawing and draft.

A question such as “Why does the curve flatten?” tells Chalk what to explain and how much detail to include. The private Excalidraw board draws one step at a time with narration in the lesson language. Click a label to put it in a follow-up question, edit the text if needed and send it. The tutor can trace the existing diagram or draw additional details in the open space next to it. A different topic or an explicit request for a new sketch can start a fresh drawing.

Click **Live tutor** in the header to open **Board tools**. **Show lesson frame**, **Previous drawing** and **Next drawing** switch the same canvas between views. Up to eight earlier drawings remain in memory. Rewinding excludes later exchanges. **Forget questions** clears the conversation and board. **Stop answer** cancels work in progress. A provider may still bill for work already sent.

Studio posts the question and bookmark to `/v1/jobs/{id}/tutor`. The gateway reads the owner's cue map again and admits one request per owner and idempotency key through Convex. Cerebras receives the question, recent turns, relevant lesson context and any [retrieved PDF excerpts](#ask-about-the-pdf). Sarvam receives microphone audio for transcription and reply text for narration. Only complete, validated drawing steps reach the canvas. Convex retains a hashed admission, timestamp and outcome with available token counts. An interrupted connection can leave an unresolved admission, which is never automatically retried. Chalk keeps tutor history in the current player only. This feature is excluded from the static public site.

## Talk while the lesson is paused

Chalk speaks by default. Opening the board leaves your microphone off. Select the microphone to start a conversation. With permission the browser streams 16 kHz mono audio to Saaras v4 through the authenticated gateway and sends finalized questions. A new non-echo utterance interrupts the previous drawing and voice. Select **Stop listening** to release the microphone. Headphones help if a loud speaker is near the microphone.

The private gateway needs same-origin WebSocket upgrades on `/v1/jobs/{id}/listen` and an HTTPS page or localhost for microphone permissions. The worker opens the Bulbul v4 Flash connection alongside the Inkling 2 Small stream and reads up to two drawing events ahead while it speaks. A validated first step can begin drawing its outline while the audio arrives. The browser finishes the stroke against the audio clock. One socket serves one answer. The previous board stays usable if a new question fails before the first step. A speech failure falls back to text and paced drawing. Switching browser tabs closes the microphone. Sessions end after three minutes at most and require a new deliberate start. Each conversation and answer uses a separate receipt. Chalk does not retain microphone audio.

## Point to a lesson part

If a question concerns one part of a busy frame, tap the visible drawing on the paused lesson preview. **Clear focus** returns to the whole moment. The gateway checks the selected ID against the owner's cue map before admitting a paid turn and rejects unrevealed parts. The frozen frame stays in the browser. Only mapped labels, positions and lesson context go to the tutor. Lessons without maps provide limited context.

**Replay** uses local audio and drawing instructions. In Board tools you can show captions, mute narration or change speed from 0.75× to 2×. Drag to pan, pinch or scroll to zoom and use **Fit whole board** for the overview. **Edit drawing** lets you change the current drawing. Click **Done editing** before asking about it. Replaying the original explanation rebuilds the drawing. Check diagrams and explanations against a trusted source when accuracy matters.

Studio adds `canvas: true` and a teaching style to ordinary Ask Chalk turns. A follow-up can send Cerebras up to 90 visible marks with short identifiers, labels, positions and optional colour and direction. The editor document, image files, raw paths and paused frame stay local. Inkling 2 Small supplies named drawing primitives. The worker resolves targets against the current mark inventory and converts each complete step into drawing commands. A dashed line denotes a guide or projection. The renderer positions additions in the same coordinate space while preserving existing strokes. Teach back keeps its separate assessment contract.

## Practice on the canvas

**Try it on the board** uses the visible frame. Board tools offers the activities supported by that moment. **Point it out** asks you to match a spoken phrase to a drawing. **Connect the labels** lets you drag or tap labels into their recorded positions. **Find an edge** samples an 8×8 pixel patch from a relevant illustration. Select any square with a strong contrast against a neighbour. These activities run in the browser. Skip returns to the same board.

Choose **Try a quiz** or ask “quiz me” for three questions about the paused lesson. The authenticated `POST /v1/jobs/{id}/tutor/quiz` sends only `atMs` in its body and uses the same idempotency and ownership checks as tutoring. Tap an option, type its letter or say it. Feedback is immediate and local. Choose **Explain** for a narrated drawing and **Return to quiz** to restore the checked answer without another quiz request. Quiz creation and explanations use Cerebras credits. Speech uses Sarvam credits.

On completed lessons, **Teach back** in Board tools uses the same question field. Type your explanation or speak across several turns, then say “I'm done” or select **Check answer** to request feedback. You can revise the transcript or ask Chalk to illustrate the missing connection.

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

Only the gateway resolves those selections to the owner's saved excerpts. The selected explainer provider, Sarvam or Cerebras, can receive the relevant excerpts. Sarvam receives narration text and audio for speech and timing. Pruna receives board prompts. Each scene records which concepts it uses. Review the explanation against the original. PDF deletion and lesson deletion are separate, and a generated lesson can still contain details from its sources. See [retention](RETENTION.md) for the separate worker cleanup procedure.

### Follow the source while watching

Open **Sources** below the player. Choose a timestamp to seek or select a page to read the evidence. Turn off **Follow playback** to pin one scene. Digital highlights use exact normalized text matches and scanned pages use measured blocks when available. Compare with the original when a source is imprecise. These are scene-level references, not proof that every explanation or illustration is correct.

### Ask about the PDF

With live tutoring enabled, pause and ask a question about a lesson from notes. Try naming a page. The tutor can consult other pages of the same PDF, including pages outside the lesson range. The displayed numbers identify passages supplied to the model. Check the original before relying on a claim.

Short documents use local matching. For documents over 12 pages or 18,000 characters, the worker can send the question and at most 24 short passages to Sarvam Token Factory for semantic ranking with `embeddinggemma-2`. Up to four excerpts go to Cerebras for tutoring, even if a Sarvam model created the video. An embedding failure is reported and uses local matching without resubmission. Removing the PDF removes this lookup, while previously generated lessons and the current player's history may still contain material from it.

### Study by chapter and practice

In an attached PDF, expand **Study by chapter** to choose a small group of related concepts in reading order. Chapters are study groups created from the outline. Selecting one replaces any page filters. Review the selection and press Generate when ready. Each new lesson uses credits. Use **Continue studying these notes** to pick up the next group, or open a completed lesson that already covers it.

After a lesson finishes, choose **Practice** below the player. Answer questions, replay the explanation and retry the items you missed. Questions follow the original excerpt language. If an older analysis lacks questions, practice generation failed, or the chosen pages omit some evidence, Chalk builds a recall exercise from the included passages. Opening practice does not submit a new request to an AI provider. Private answers stay in the open player. Use **Sources** to check a question against the original.

## Learning paths

Open **Learning paths → New path** in private Studio. Write a goal or choose a suggestion and edit it. Pick your experience level and language, then select **Plan my path**. Sarvam plans three to six chapters. You can leave while planning and return later. No chapter video starts automatically.

The library highlights the most recently updated unfinished path among the paths loaded. **Continue path** takes you to an unfinished chapter you missed on a check, or the first unfinished chapter in order. A practice answer takes priority over an earlier prediction. You can jump to any chapter on the map. On a phone, open **All chapters** to see the map.

Choose the video length and select **Generate video** for the selected chapter. **Open lesson** returns to its linked video, even while it is still generating. Use **Back to learning path** in the lesson to return to the same chapter. Generating a lesson does not mark a chapter complete. Use **Mark complete** to record your progress, **Next chapter** to move on and **Mark incomplete** to put a chapter back into your study plan.

Deleting a path removes its outline and progress. Its generated videos are separate library entries. Deleting a video unlinks the chapter and permits a new explicit generation. A path is private to your signed-in account. Local generation requires the same worker and paid switch as a single Studio lesson.

## Check what you know

Open a newly planned path and choose **Check what I know**. Each available chapter has a short prediction and a separate application question. Pick an answer or **I’m not sure**. Studio shows the correct answer with an explanation and links to earlier work when a prerequisite may help. Mark a familiar topic complete to move on, or request a video to work through a harder example.

Check a chapter **before** requesting its video to adapt its difficulty. Opening a saved chapter always plays the original lesson. **Try a new example** is available once a video is linked or you have marked a chapter complete. Starting practice skips an unanswered prediction. The private path keeps the first attempt on each question. It never sends your answer text or grade to the video worker.

These are AI-generated study aids. Verify important details against your course materials. A chapter with an unusable question pair stays available for study. Earlier paths without quizzes remain usable.

## Teach back

On a completed lesson with the private tutor enabled, press **Teach back**. Studio shows a question about the paused scene in the lesson language. Press **Start explaining**, speak in your own words, then press **Finish explaining** for feedback. If the transcript is incomplete, check it before sending. **Type instead** also works without a microphone. Chalk uses the completed transcript for evidence and focuses feedback on this scene. You can replay the cited line, review a corrective drawing and try again.

Use **Revise my answer** to edit your original words. Only the new answer is assessed. Ordinary tutor history, old drafts and the former assessment stay out of that request. Feedback is a study aid and may be wrong. Compare against the cited evidence before relying on it. Opening or replaying a drawing does not start another assessment.

### Practice on a diagram

Pause after several parts of a drawing have appeared and select **Pause & review → Visual practice**. Depending on the board, you can predict the next line, find the drawing that matches a phrase, put the steps in order or put the labels back. Select a region directly or use the keyboard-accessible choices below the frame. Check the answer, compare it with the highlighted parts, then retry the missed questions. Closing the exercise returns to the same point in the video.

These rounds are graded locally. They use the current video frame and the original region map. They never send the image to a model. An early pause, missing region data, or too few distinct targets can leave a scene with no fair question. In that case, continue to the next drawing.

To try a prediction, open **Ask Chalk** and describe a change and your prediction in one question. You can tap a visible part to focus the question. This asks the private tutor for a drawing and explanation and is separate from local scoring.

### Ask and study in other languages

Ask Chalk and Teach back automatically use the video language for speech recognition, replies, feedback and drawing labels. You can type a question in another language and hear a reply in the video language. Printed units and powers remain visible while narration reads them in words where supported.

For a private PDF practice question, choose a language and **Translate this question**. The private tutor worker asks Sarvam 105B to translate the question, its choices and the explanation together. Switching language retains your answer. The original choice indices still determine correctness. The glossary only shows pairs found in both versions. If a translation loses a numeric value or other protected symbol, the service keeps the original. Translation and live tutoring require the private tutor configuration. Public gallery translations are prepared separately and never call a provider while you study.

The [private benchmark guide](scripts/BENCHMARK.md) explains the five additional language cases, six streaming cases and cost controls. The public prompt controls preview 14 languages. The public gallery still has six recorded languages.
