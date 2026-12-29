# Implementation status

## Image prompts and vision latency

- [x] Kept the full board PNG, visual review, approved speech and buffer safeguards. Updated Pruna prompting for whitespace, ownership of captions, physical contact, arrow direction, endpoints and repeated views. Older frozen requests still use their original format.
- [x] Sent a compact, ID-keyed vision schema for new boards. Preserved all native regions, polygons, literal readings and artwork findings in an offline comparison of 22 archived answers. Timed the private test guard separately from HTTP.
- [x] Tested two pairs of fresh one-minute lessons in Chrome using the same fractions and barter prompts. The final pair played at 39.336 and 62.874 seconds. Both played through without buffering. No AWS deployment changes. Stopped temporary services and removed temporary data. Combined measured usage estimate across four fresh jobs was US$0.55 plus ₹15.10.
- [x] Resolved joined baselines, numeral rows, detached measurement marks and text in diagram insets when the original ink and OCR agree. The final six boards requested five repeat vision measurements live and two with the last changes in offline replay. See [the measurements and limitations](REGION_BENCHMARK.md).
- [x] Rechecked 18 older boards against the previous detector. All 18 decisions matched, including both artwork corrections. Verified all six latest re-renders against the source and cue timings, decoded both MP4s and passed 231 focused regression tests after the last mask changes.
- [x] Played both final re-renders through Chrome with the original publication schedules and verified narration. All 43 segments transferred once, with no buffering or dropped frames across 3,048 frames.
- [ ] Consistent sub-40-second playback and near-zero repeats are open. The second barter direction alone took 41.783 seconds. Its 35,912 reasoning tokens are the largest measured opportunity for a separate direction benchmark. The remaining second scenes have geometry ambiguities that should retain review.

## Image region detection and replay

- [x] Recovered the original 18-scene benchmark. Verified 16 source PNG hashes directly and two re-deliveries by the original full-resolution RGB output hashes.
- [x] Compared components and connectors, text recovery, both together, and both disabled. Combined recovery reduced unchanged-board repeat checks from 14 in the archive to seven. Preserved both required remeasurements of edited boards.
- [x] Re-encoded all six archived lessons from their approved pixels. Confirmed timing and pre-encode source identity, then exercised the real Studio player in Chrome over all 133 segments. The archive replay used silent audio.
- [x] Ran fresh Chrome lessons on fractions and money with an isolated worker. Both completed without rebuffering. Analyzed the new failures, fixed empty polygon placeholders, standalone equation detection and detached colored outlines. Replayed the six saved first answers with the final detector. Two repeats remain.
- [x] Re-rendered both lessons with their original verified narration and the final detector. Both played through in Chrome without rebuffering. Verified both remuxed MP4 files with a full decode.
- [x] Stopped the temporary benchmark processes and removed their data from the idle EC2 host. The existing judge service and expiry timer remained active. No deployment or push.
- [x] Passed 1,739 Python tests on the first implementation, 58 focused tests on the final changes, 156 Studio tests and 65 control tests. Ruff checks passed.
- [ ] Reduce the remaining ambiguous cases while preserving cue ownership and bring fresh starting time below 40 seconds. The [benchmark report](REGION_BENCHMARK.md) distinguishes historical release schedules, measured live starts and offline improvements.

## Streaming startup and rendering verification

- [x] Separate the first published HLS segment, the first downloaded segment, contiguous browser buffer, server approval and actual Chrome playback in the benchmark. Retain post-start waiting, resets, frame drops and MP4 download checks.
- [x] Carry image, correction, speech alignment and local render milestones to the publisher. Estimate remaining work using the current opening clip and recent comparable scenes, keeping a safety margin for slow requests and slow links.
- [x] Keep an encoder available for the second scene while preparing a ready third scene in spare capacity. Continue publishing in lesson order.
- [x] Reuse verified masks across inspection and rendering. Keep immutable pixel verification, OCR, cue and timeline checks. Use narrow recovery for thin strokes and repeated marks.
- [x] Remove duplicate board instructions and matching arrow records, preserve the original teaching examples and avoid mistaking white space between thin strokes for an opaque panel. Keep previously submitted requests replayable.
- [x] Ran the isolated verification suite on the working changes. 1,711 Python tests, 156 Studio tests and 65 control tests passed. Chrome covered the public gallery, sign-in, private English and Hindi playback, mobile layouts, tutor, study notes and account isolation. After the final prompt wording change, 257 targeted tests and all 21 archived EC2 directions passed offline.
- [x] Removed the isolated benchmark services, storage and tunnel. Verified that both judge workers, gateway, tutor and original expiry timer remained active.
- [ ] Sustain unbroken playback starting within 40 seconds across topics. See [the Chrome measurements](STREAMING_BENCHMARK.md) for the remaining variance. These changes are local. The judge deployment has not been upgraded.

## Judge experience and generation reliability

- [x] Reproduced a one-minute shadow lesson planning failure on the hosted worker. The initial response was truncated and the correction contained zero scenes. Cerebras now supplies ordered scene fields before the shared art notes. The Inkling planner no longer penalizes repeated JSON tokens. Legacy receipts and PDF selections still replay.
- [x] Tested the revised planner with the same prompt. It produced three scenes on the first request. Two HLS segments can upload concurrently while ordered commits and worker lease checks remain in effect.
- [x] Fixed cut-off tutor narration and empty voice results. A live Chrome question on the saved neuron lesson produced three drawn and spoken steps and returned to 0:16. A second Chrome visit reused all 12 hashed Studio assets. Lesson media, account details and HTML remain uncached.
- [x] Corrected phone player sizing and gallery navigation, tested the public demo on multiple viewport sizes and updated the judge walkthrough and architecture diagrams.

## Judge preview and public film

- [x] Published the Hindi launch film and English captions on the public gallery. The optional Studio link expires automatically. The public deployment has no generation gateway.
- [x] Signed in through Cognito in Chrome, replayed saved media on the two-worker AWS deployment and verified 1080p playback and Live tutor at the paused lesson timestamp.
- [x] Ten simultaneous clients sharing the test session fetched the library, HLS playlists and separate MP4 ranges. Unauthenticated requests returned 401. This exercise did not measure ten parallel paid generations.

## Private Studio · Composer dropdowns

- [x] Replaced the transparent native language and duration selectors with the shared Studio menu. Language names appear alongside their native scripts. The menus show checked selections, fit whole rows, follow the visible viewport and use larger touch targets. Keyboard navigation, type-to-select and Escape are available without submitting a lesson.
- [x] Checked the full catalog of 11 languages and seven durations in Chrome at six viewport sizes from 320 to 1365 pixels wide, including touch emulation. The production build, 149 Studio tests and 65 control tests passed. No provider requests or changes to the public gallery.

## Private Studio · Single-canvas Live tutor

- [x] Replaced the two-column classroom with one board, a timestamped video return, fullscreen and a shared voice and text field. Tap a visible part of the held frame or a drawn label to give a follow-up a specific focus. The header opens optional board controls. Leaving stops audio and capture. Changing the playhead restores the relevant frame.
- [x] Added local point, match and edge exercises when the visible cue supports them. The edge exercise samples the held video pixels. The generated three-question quiz accepts taps, text and speech, checks locally and preserves a checked answer during a drawing clarification. The same canvas also hosts Teach back for completed lessons. The static public gallery is unchanged.
- [x] Chrome 159 exercised wide and narrow screens, the real player and drawing surface, touch, drag and keyboard exercises, label follow-ups, speech interruption, error recovery, local replay, fullscreen and fallback, editing, quiz continuation and return to playback. Used an isolated tutor fixture and a separate generated test frame for the edge, label and point exercises. The final build passed 149 Studio and 65 control tests. All 177 selected Python tests passed. Ruff lint and formatting passed for the five changed Python files. Starlette emitted a test client deprecation warning and Excalidraw triggered a nonfatal unload permission warning in Chrome edit mode.
- [x] On a saved English lesson paused at 9.150 seconds, Chrome received the first drawing step in 5.053 seconds and the first audio packet in 6.216 seconds. The spoken follow-up, supplied by synthetic microphone input, sent 15 prior marks and one previous exchange. Its first drawing and audio packets arrived after 7.512 and 9.133 seconds from the submitted turn. Both answers finished with three steps and audio. The three-question quiz took 2.460 seconds and all three answers received feedback. Playback resumed within 0.022 seconds of the bookmark. Zero browser exceptions in this live run.
- [x] The live check used 7,576 input and 12,242 output tokens, 1,223 speech units and 7.8 seconds of microphone data. Estimated charges are USD 0.0198 and INR 2.51 at the test rates, before any discounts or taxes. One paid conversation and one quiz. No new video or user microphone capture.
- [ ] The live replies ran longer than the learner's short-answer request. Subsequently refined brevity instructions and drawing margins, and added quiz restoration after Explain. These refinements passed offline checks. No second paid run was made.

## Private Studio · Video and Live tutor views

- [x] Added a centered Video / Live tutor switch to playable private lessons. Ask Chalk opens the board at the held frame. The same player keeps its bookmark, speed and prior playback state. Switching views stops speech and capture, preserves the drawing and unsent text, and keeps the lesson sidebar available. Rewinding before the drawing’s creation clears its ink from the next question’s context.
- [x] Normal mode places the lesson frame, quiz and controls beside the board. Fullscreen keeps the board, text and voice input, playback and return controls. Embedded browsers can use a viewport fallback. Added Escape, arrow-key navigation and reduced-motion support.
- [x] Inkling 2 Small on Cerebras with high reasoning now handles the private tutor, quiz and Teach back. It is the new video default. Existing explicit video preferences, receipts, queued models and older untagged jobs retain their semantics. Sarvam provides speech. No change to the static gallery.
- [x] Chrome exercised normal, native fullscreen and the embedded fallback, plus return to the same video, local replay, quiz, label follow-ups, simulated voice and Teach back. The local Studio also passed keyboard, draft and layout checks at widths from 320 to 1365 pixels. The production build, 1,541 Python tests, 130 Studio tests, 58 Convex tests and focused Ruff checks passed. The Python suite emitted one Starlette test client deprecation warning.
- [x] A typed question about a saved English lesson at 8.5 seconds received two drawing steps, 12 drawing commands and 620,160 bytes of speech. Chrome received its first step at 3.879 seconds and first audio data at 4.559 seconds. Playback ended at 17.933 seconds. This turn used 2,521 prompt tokens, 3,523 completion tokens and 162 speech characters. No live microphone was used.
- [ ] The first separate tutor request ended with an interrupted receipt before speech. Its precise cause and bill are unknown. A live chained follow-up remains unverified. Chrome submitted Inkling as the default to an isolated planning test without queuing a video. Two bounded planning requests ended at the verification harness limits of 11,500 and 22,500 completion tokens. These limits are absent from the application. Replaying a prior real Inkling response matched the current request and both saved scenes exactly. No new image or complete video was generated.

## Private Studio · Ask Chalk live classroom

- [x] Added the Drawlive Excalidraw canvas, board camera, geometry, Pip and interactive labels. The classroom keeps the paused lesson visible. The user decides when to type a question or start voice.
- [x] Connected the board to Sarvam 105B, Bulbul v4 Flash and Saaras v4. Follow-ups can highlight or extend existing marks. Speech, narration and microphone capture stop on exit. The lesson resumes at the held position and speed.
- [x] Added a private three-question quiz, local step replay, zoom, editing, voice commands, interruption and duplicate-final handling. The static gallery has no tutor or generation endpoint.
- [x] Local checks passed for 178 Python cases, 130 Studio tests and 58 Convex tests. Chrome exercised the classroom at desktop and mobile sizes, simulated two Hindi microphone turns over one connection, followed a label across turns, tested local replay and editing, and checked quiz scoring, fullscreen exit, Teach back and return to the lesson.
- [x] A saved English lesson was paused at 8.5 s in Chrome for two approved runs of the same typed question and follow-up with live Sarvam responses. The first run received drawing instructions at 1.747 s and 1.585 s, and first speech packets at 2.893 s and 2.278 s. The second run received drawing instructions at 1.912 s and 1.702 s, and first speech packets at 2.604 s and 2.352 s. All four receipts completed. These are browser receipt times, not speaker latency. The local receipts reported 8,625 input and 1,447 output tokens in total. The four replies contained 1,164 characters before speech normalization.
- [ ] The second run improved labels and bent paths, but retraced the physical ray instead of drawing the apparent extension. Added separate dashed guide strokes and a worked projection example. These final changes have offline coverage only. A fresh provider test of that geometry and a live microphone test remain unverified.

## Private Studio · Cerebras lesson authors

- [x] Added all three models returned by the authenticated Cerebras catalog on December 29. [Studio](STUDIO.md#explainer-model) labels both Qwen providers separately and preserves the existing Sarvam default.
- [x] Verified the local signed-in catalog of 12 choices, worker credential separation, plan and direction routing, replay, review and correction handling. Chrome passed provider switching, narrow-screen keyboard selection and the PDF disclosure checks.
- [x] Live text-only check on the same 30-second flashlight shadow question. Time for the plan and first scene direction respectively was 7.75 s and 32.84 s for Inkling, 3.99 s and 22.10 s for Qwen, and 1.46 s and 2.76 s for GPT-OSS. Inkling and Qwen each used one layout correction. All three produced valid first-scene designs.
- [x] Estimated total text cost was $0.14421 at listed token prices. The end-to-end media test used offline provider fixtures with real HLS and MP4 encoding. No live image, speech or playback measurements are implied by the text timings.

## Stage 26 · Personal learning coach

- [x] 26A · Private Sarvam Managed Agent and per-learner streamed conversations.
- [x] 26B · Optional study goals and evidence from assessed practice and self-ratings.
- [x] 26C · Read-only tools for saved lessons and learning paths.
- [x] 26D · Adaptive study timetable with prerequisite ordering and feasibility checks.
- [x] 26E · Open a paused drawing for questions or teach-back practice.
- [x] 26F · Local-time daily review in Convex with opt-in, pause and expiry.
- [x] 26G · Owner-selected PDF outlines, page citations and temporary conversations.
- [x] 26H · Editable voice transcripts and learner-confirmed lesson drafts.
- [x] 26I · Recovery tests, privacy checks and [private setup and measurements](COACH.md).

Public generation remains disabled. Timings are development checks. Full Chrome regression runs use offline providers. Live coach checks used synthetic speech and study examples.

## Stage 1 · Lesson planner

- [x] Python 3.12 project with a locked dependency set and repeatable offline checks.
- [x] Typed user brief, story arc, heading policy, visual conventions and scene contracts.
- [x] Subject-aware teaching guidance and one shared lesson plan from Sarvam 105B.
- [x] Separate advisory timing budgets and linked context for parallel directors.
- [x] Private local artifacts, recorded HTTP timing, request and response digests and a duplicate run guard.
- [x] Offline coverage for single responses, streamed responses, usage, interrupted requests and malformed output.
- [x] Exercise a live one-minute lesson plan and inspect the response.
- [x] Confirm the updated compact instructions and field handling with another live response.
- [ ] Exercise long-form streaming with a live account.

### First service check · December 26, 2026

One live planning request returned HTTP 200 in 3.095 seconds with 763 prompt tokens and 975 completion tokens. This measures one provider round trip. It excludes drawing, narration, streaming and browser playback.

The three-scene response parsed successfully but some descriptions ended mid-thought at the schema's character boundaries. The cause and effect in one sequence also needed clearer ordering. The planner now asks for concise complete sentences and explicit causal order. It checks field lengths after decoding instead of instructing the provider to cut text to size. The initial sample should not be used as an approved lesson.

## Stage 2 · Narrated boards and word timing

- [x] Direct independent scenes with Sarvam 105B. Bind every drawing to a phrase in the spoken script.
- [x] Save full director JSON and the exact compact image prompt separately.
- [x] Start Bulbul v4 Flash narration and Pruna P-Image-2 generation concurrently for each eligible scene.
- [x] Store one complete 1536 × 864 PNG and mono 24 kHz PCM16 narration per scene.
- [x] Split long audio near silence for Saaras v4 and preserve every original sample.
- [x] Map word observations to the script. Mark estimated times and associate spoken labels with their local word onsets.
- [x] Verify hashes, reuse paid responses and resume image transfers by prediction ID.
- [x] Assemble a continuous WAV and ordered scene timeline.
- [x] Verify the three-scene flow offline, including simultaneous requests, a failed image download, zero new submissions on replay and file integrity failures.
- [x] Test live speech, transcription and artwork together. Inspect the three drawings and verify cue timing against the measured audio.

### Offline verification · December 26, 2026

158 tests passed locally. The three-scene integration test uses synchronized HTTP fixtures to exercise actual overlap between three speech requests and three board submissions. The interrupted transfer test completes all three scenes with three image submissions and four download attempts. These checks do not measure provider latency, speech quality or illustration accuracy.

### Live scene test · December 26, 2026

The first 60-second request yielded 37.36 seconds of audio. Independent narrators repeated material across scenes. A shared script now sets the order of ideas and a single speaking rate. The worker keeps the better-length usable draft, removes long closing echoes, and checks for a small set of observed subject errors. Explicit visual guidance keeps recurring parts recognizable between views.

The reviewed sample has three 1536 × 864 drawings and 61.354 seconds of audio. Saaras supplied timestamps for all 131 spoken words across 14 phrase cues. All intervals fit the 24 kHz sample clock. Coverage alone cannot establish perceptual accuracy.

The initial media command took 10.377 seconds with a previously prepared plan and script. Two boards received a separate visual review pass, retaining the original audio. The reviewer selected the original first and second drawings and revised third drawing. Selection and review time are excluded from the command time. Two offline replays verified the selected files without network access.

Four requests in other development trials timed out with uncertain billing. They were left untouched. The provider can still introduce unwanted diagram marks and imprecise explanations. Keep human review before use as teaching material. At this stage animation and playback had yet to be measured.

## Stage 3 · Word-timed whiteboard animation

- [x] Verify every saved board, timing file and voice track before rendering. Check each scene against the exact samples in the full narration.
- [x] Use local OCR, measured heading placement and disjoint pixel masks. Separate attached fibers, inset shapes and lettering.
- [x] Associate drawings with spoken phrases locally. Support word-level adjustments in a reviewed assignment bound to the original inputs.
- [x] Add optional whole-board mapping with Cerebras Inkling 2 Small, immutable receipts and offline replay.
- [x] Trace marker strokes, delay fills around upcoming details, show lettering instantly and cache reusable traces.
- [x] Produce a fast-start 1080p25 H.264/AAC MP4. Check the complete source frame before compression and verify every decoded timestamp after encoding.
- [x] Inspect both automatic and reviewed timing on a previously recorded three-scene lesson.
- [ ] Run an authorized live check of optional Cerebras mapping. The HTTP path and receipt recovery have been exercised with fixtures.

### Offline render check · December 26, 2026

221 tests passed locally. The integration tests cover fractional cuts, visible text onset, stale reviews, damaged assets, trace reuse and vision receipt replay. They use the actual media codecs.

The saved one-minute lesson provided three boards, 131 words and 1,472,500 continuous narration samples. The first pass exposed detached parts and premature holes around later details. Grouping now considers the surrounding shape. The renderer can draw the dark outline first and apply its original interior colors with the later cue.

| Local replay | Setup, tracing and encoding | Full decode check |
|---|---:|---:|
| Automatic mapping | 23.359 s | 2.671 s |
| Reviewed phrase and word assignments | 23.099 s | 4.389 s |

These are individual offline runs with existing media and reusable local caches. They exclude planning, provider latency, human review and browser startup. No new provider requests were made. The reviewed version used a private cue map to resolve misleading drawing instructions and time actions within long phrases.

The reviewed export has 1,534 video frames, 61.354 seconds of narration and 5.83 ms of final picture hold. All three headings were within one output pixel of center. Both spoken labels were absent one frame before their onsets and visible in full at frames 219 and 885. All three completed RGB frames matched the centered boards before H.264 compression. The second drawing has an extra green mark above an arrow. It remains in the video because the board is preserved. This single example does not establish accuracy across subjects.

## Stage 4 · FastAPI, Convex and progressive playback

- [x] Add a private FastAPI gateway and a long-running Python worker with separate Convex roles.
- [x] Queue idempotent jobs with scheduled mutations, heartbeat leases and bounded cron recovery.
- [x] Transfer input bundles, HLS segments and MP4s through Convex File Storage with size and hash checks.
- [x] Stream a growing EVENT playlist while encoding the remaining drawings. Reuse compressed packets for the MP4.
- [x] Test ticket access, token isolation, cancellation, duplicate submissions, expired worker replacement, ordered publication and HTTP byte ranges.
- [x] Run a saved one-minute lesson through the real gateway, local Convex, worker and Chrome through the last frame.
- [x] Test fresh generation through the worker with offline provider fixtures. Paid provider calls stay disabled by default.

### Browser replay · December 26, 2026

The clock starts at the HTTP upload of an existing reviewed three-board lesson. The 11,061,590-byte transfer contains no rendered movie or trace cache. The worker started in a fresh directory. Planning, speech, illustration, alignment and manual cue review were already complete. Chrome was running before submission.

| Observed milestone | Time from upload |
|---|---:|
| API accepted the job | 0.395 s |
| Browser opened the private page | 0.581 s |
| Worker running, first observed | 0.978 s |
| First segment in Convex, first observed | 6.556 s |
| Browser received playlist response | 6.837 s |
| Browser received first segment response | 6.916 s |
| First playing event, unmuted at media time zero | 12.980 s |
| Completed MP4 visible in job status | 32.193 s |
| Browser playback ended | 74.420 s |

The initial player failed to initialize HLS.js because of an invalid live latency setting. After removing that override, Chrome started at 11.038 s but stalled for 5.061 s at a scene change. The worker now prepares the next scene during encoding and the player measures actual buffered time before starting. The machine was under variable load. These observations describe individual trials.

In the final headless Chrome run, one player decoded audio and played the 21-segment video through 61.36 seconds. The browser reported 1,534 frames, zero dropped frames, zero waits after startup and zero resets. The playing event is a browser measurement, not a microphone measurement. The full MP4 downloaded from FastAPI matched the previously verified 9,864,014-byte 1080p25 MP4 byte for byte. The control check also abandoned a 45-second lease after publishing one segment and verified the replacement retained that segment and rejected the stale lease.

249 local tests passed. TypeScript, browser script syntax and Python lint and formatting checks passed. See the [reproduction steps](STREAMING.md).

## Stage 5 · Studio, library and generation controls

- [x] Build the responsive React chat, settings, sidebar search, gallery, progress display and single HLS player.
- [x] Connect private local accounts, persistent preferences, idempotent generation and authenticated media delivery.
- [x] Add verified render checkpoints, operator recovery, owner-only resume, cancellation and scheduled storage cleanup.
- [x] Retain the original movie and board across recovery. Prevent a stale playlist prefix from immediately starting playback after worker replacement.
- [x] Test two new provider-backed topics and two offline fixture topics in installed Chrome. Verify sound decoding, downloads, ranges, mobile layout, gallery, sign-out and account isolation.

### Browser checks · December 26, 2026

Chrome 159 ran the production Studio build against local Convex and FastAPI. All four final checks ran to the end with one unmuted video, decoded audio, no recorded post-start waits and no playback resets. Times below are seconds from the indicated button click. A dash means the movie was already complete. Dropped frames are Chrome playback counters.

| Example | Start of timing | First HLS response for a segment | Playing | MP4 ready | Playback ended | Dropped frames |
|---|---|---:|---:|---:|---:|---:|
| Blue sky | Open saved video | - | 1.092 | - | 29.946 | 16 / 705 |
| Fixed pulley | Resume rendering | 10.067 | 16.079 | 26.300 | 46.899 | 0 / 769 |
| One quarter | Generate with fixtures | 4.411 | 7.512 | 14.950 | 37.632 | 24 / 750 |
| Rectangle area | Generate with fixtures | 4.308 | 7.359 | 12.266 | 37.479 | 0 / 750 |

Both live requests targeted 30 seconds. Neither finished on its first attempt. These results cannot establish fresh generation latency. The first sky segment arrived 43.570 seconds after the original click. The second heading encountered artwork during centering and the renderer stopped. It now looks for the nearest clear row in the heading band and still rejects genuine overlap. A first restart stalled after consuming the retained prefix. A replacement worker completed the movie with the original media. Studio now waits for new publication before autoplay on a resumed job. The final sky test played the saved MP4.

The second pulley direction and its one correction repeated instructions and contradicted the first illustration. The correction prompt now asks for a fresh description without copying the broken draft. A private, manually reviewed direction tied to the recorded response resolved this particular run. Only the missing second image, narration and transcription were requested after review. Both scenes retain the original generated headings, which use story roles. The planner now asks for subject-specific titles. Neither revised prompt was tested with additional live requests.

The two real lessons used four Pruna drawings, 869 Bulbul input characters, 58.893 seconds of Saaras audio, and 7,095 input and 4,736 output tokens across eleven Sarvam 105B calls. No provider operation was resubmitted on an uncertain receipt. The math tests used deterministic provider responses and audio probes with the actual animation, encode, storage and HLS pipeline.

254 Python tests, nine player tests, the TypeScript build and local Convex library and worker replacement checks passed. See [Studio setup and recovery](STUDIO.md) for reproduction.

## Stage 6

- [x] Run narration and board direction concurrently from one approved script. Submit each illustration as its own direction finishes. Start recognition from each recorded clip.
- [x] Freeze a continuous narration clock before illustration completion. Check every scene manifest and audio interval before rendering it. In the integration test the last board cannot finish until the first segment has been published.
- [x] Save the full bundle to Convex as soon as the assets are ready. Require it for generation completion and recovery. Fence replacement workers and verify retained bytes.
- [x] Warm the text recognizer, preserve paint when a title cannot move safely, and trace within smaller masks. Handle adjacent and wrapped labels. Separate vertically connected shapes and map compact drawings relative to their measured span.
- [x] Replace a fixed startup reserve with an earlier start for measured fast, checkpointed first attempts. Retain the longer reserve for uncertain throughput and resumes.
- [x] Add explicitly paid, always-fresh [Chrome tests](STUDIO.md#privacy-and-checks) with per-lesson reports. Keep private inputs, recordings, URLs, screenshots and receipts outside Git.

### Fresh generation in Chrome

Measured on 26 December 2026 in installed Chrome 159.0.8154.112, headless on Windows with a warm local Core i5-10210U worker, FastAPI and local Convex. Times start at the Generate click. HLS measures the first successful segment response. Start measures the first unmuted playing event with decoded audio. MP4 measures the first complete state observed by Studio. End includes playback.

| Latest fresh topic | Requested / actual seconds | HLS (s) | Start (s) | MP4 (s) | End (s) | Frames dropped | Script corrections |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Fixed pulley | 30 / 25.50 | 16.092 | 19.011 | 25.130 | 44.596 | 2 / 638 | 0 |
| Blue sky | 30 / 24.06 | 20.956 | 23.943 | 29.908 | 48.126 | 0 / 602 | 1 |
| Neuron communication | 60 / 63.32 | 24.645 | 27.633 | 48.186 | 91.069 | 5 / 1,583 | 0 |

All three started during generation, used one player, reached the end without a recorded wait or reset, and passed the download and HTTP 206 byte checks. The neuron plan took 2.99 seconds and the script 1.31 seconds. From the start of planning the first board arrived at 18.92 seconds and the last at 23.78 seconds. The opening took 3.26 seconds to prepare while the last image was pending.

**All attempts.** Thirteen fresh submissions produced twelve full movies. The initial sky and pulley trials started at 33.022 and 26.911 seconds. One later sky request stopped before media generation because a 311-character layout exceeded the former 300-character application field. The saved response validated offline after widening that field. The worker did not resubmit the request.

The subsequent ten fresh submissions across three topics started in 19.011–29.064 seconds, with a 21.983-second median. These runs included ongoing prompt and region improvements. No completed lesson stalled or reset. Five scripts needed one correction each. The 26 boards used 26 image submissions and no direction corrections. No completed lesson needed a second worker attempt.

**Quality and limits.** All 26 final staged frames matched their resized sources. The latest seven scenes had zero unlocated planned labels and heading offsets within one output pixel. Each board used Pruna quality with prompt enhancement and a 1536 × 864 source. Output remained 1080p at 25 fps with 24 kHz speech. Sampled frames exposed a two-line label and two adjacent labels that needed different timing. Offline OCR checks then located all 28 expected headings and labels on 15 saved boards. A separate split title was subsequently joined before centering. Both final pulley boards show the lift arrow pointing up and the hand-side arrow down.

Actual duration follows speech and can differ from the requested length. Chrome verifies decoding, not loudspeaker output. Pixel comparisons do not verify scientific meaning. Review the artwork and narration before classroom use. For example, a sky illustration included a mirror while the narration was rejecting the reflection misconception. Connected objects can still appear together on one cue.

**Offline comparison.** An isolated tracer check on seven earlier boards reduced summed preparation from 38.00 to 26.34 seconds in one pass with warm OCR and empty render caches. The original staged pixels and timing hashes matched for those seven. This excludes generation, encoding, delivery and playback. It predates the subsequent intentional changes to grouping and cue ownership.

**Provider usage.** The benchmark including the rejected plan used 56 Sarvam 105B requests (48,353 input and 15,394 output tokens), 5,279 Bulbul v4 Flash characters, about 408 seconds of Saaras audio with per-clip rounding up, and 26 Pruna boards. Applying [Sarvam list prices](https://docs.sarvam.ai/api/getting-started/pricing) to all input tokens as uncached gives approximately INR 14.76. At the [Pruna 2 MP quality tier](https://docs.pruna.ai/en/stable/docs_pruna_endpoints/performance_models/p-image-2.html) the boards cost an estimated USD 0.364. The combined estimate is USD 0.55 using INR 80 per USD, before taxes or credits. No billing statement was inspected.

**Local verification.** 279 Python tests, ten Studio player tests, Ruff checks, TypeScript and the Vite production build passed. The isolated Convex checks covered ownership, checkpoint recovery, lease replacement, retained segments and deletion. Two separate fixture lessons played through installed Chrome with no recorded waits. These offline tests also covered the gallery, mobile layout, download, session isolation and deletion. Fixture timings are excluded from the fresh results.

## Stage 7

### Private Studio and release · December 26, 2026

- [x] Add an optional invite-only Cognito sign-in flow and keep local accounts as the default. Test state, nonce, audience, issuer, expiry, identity type, access group, redirect handling and sign-out with offline provider responses.
- [x] Move Studio sessions, login transactions, one-use tickets and read-only viewing grants to Convex. Keep gateway credentials separate from worker permissions.
- [x] Verify that restarting FastAPI preserves the browser session and that rotation and sign-out invalidate it on peer gateways. Test racing consumers, one-minute expiry in real time, cancellation and a bounded expiration sweep.
- [x] Define [private receipt retention](RETENTION.md) and add a preview-first cleanup command. Keep unsettled work, operation receipts, idempotency records and recovery inputs. Test only on synthetic worker directories.
- [x] Add a read-only Convex storage audit and an opt-in, paginated sweep for unbound uploads. Verify the grace interval and concurrent publication outcomes in isolation.
- [x] Prepare the [read-only preview](showcase/) with the approved [15-second clip](https://drive.google.com/file/d/1MichEs5SUhDemVTjlgQHoR3wZP_-l6Wt/view), English captions and transcript. Verify the approved file digest and test complete playback, replay and network isolation at desktop and mobile widths.
- [x] Document the [hosted configuration](HOSTING.md) and [release notes](RELEASE.md).

### Local verification

318 Python tests, ten player checks, four Convex tests, Ruff, TypeScript and the production Studio build passed locally and in a clean export of the Git index with freshly installed locked dependencies. Installed Chrome also exercised local and managed sign-in screens, callback errors, configuration failure, cross-tab sign-out and a successful return using simulated identity responses. The separate demo page passed at 320, 390, 930 and 1440 CSS pixels.

The real local Convex deployment passed the gateway restart, ticket expiry, service isolation, storage, job recovery, cancellation, retained segment and library checks. The worker and gateway tests ran without external provider calls. No worker retention command was applied to existing lessons. The abandoned upload sweep remained disabled.

| Studio check with offline providers | First segment | Playback | MP4 ready | End | Dropped frames |
| --- | ---: | ---: | ---: | ---: | ---: |
| One quarter | 3.976 s | 6.913 s | 12.180 s | 37.013 s | 1 / 750 |
| Rectangle area | 4.403 s | 7.385 s | 13.265 s | 37.503 s | 0 / 750 |

Times start at Generate in installed Chrome. The two 30-second fixtures used the real Studio, FastAPI, Convex, Python rendering, codec and HLS paths. Both started during generation on the first worker attempt. Each played 1080p25 video to the end in one unmuted player with decoded audio, zero post-start waits and zero resets. These are offline results. See [Stage 6](#stage-6) for paid fresh generation.

### Remaining external verification

- [ ] Exercise the managed login flow with a configured Cognito user pool and a real HTTPS origin.
- [ ] Verify the standalone showcase on a public static host. The public clip is available through the demo link.

## Stage 8

- [x] Replace the hosted workflow with a [local pre-push suite](LOCAL_CHECKS.md). Verify the outgoing commit in isolation with a disposable anonymous Convex deployment.
- [x] Select English, Hindi, Bengali, Marathi, Tamil or Telugu in Studio. Carry the language and compatible speaker through preferences, jobs, lesson planning, voiceover, illustration, word timing and replay.
- [x] Add cancellable microphone input and editable Saaras transcripts with authenticated, short-lived claims. Keep voice input and lesson submission separate.
- [x] Locate Indic text by line geometry on the original board, preserving vowel signs and connected letters. Whole lines appear at their cues. Geometry does not establish correct spelling.
- [x] Verify fresh voice-to-video generation in Chrome with real provider calls.

### Live verification

Installed Chrome 159 ran headless with sound enabled, FastAPI, an anonymous local Convex deployment and a local worker. Each trial used a prerecorded Bulbul question through Chrome's simulated microphone, real Saaras transcription, Sarvam 105B planning and direction, Bulbul narration, Saaras word times and Pruna quality boards. No human microphone was accessed. Every row below is the latest trial in that language during development. The six spoken questions matched their source after ignoring punctuation, case and whitespace. These measurements include changes made during testing. They are separate from the deterministic pre-push suite.

| Language | Question topic | Draft | First HLS response | Playing | MP4 ready | Video duration | Dropped frames |
|---|---|---:|---:|---:|---:|---:|---:|
| English | Refraction in water | 1.522 s | 17.597 s | 20.529 s | 26.849 s | 26.80 s | 3 |
| Hindi | Rainbow | 1.447 s | 17.619 s | 20.669 s | 32.339 s | 31.50 s | 18 |
| Bengali | Blue sky | 1.170 s | 18.647 s | 21.573 s | 29.729 s | 29.03 s | 3 |
| Marathi | Shadows | 1.052 s | 17.562 s | 20.556 s | 28.579 s | 29.31 s | 1 |
| Tamil | Rain clouds | 1.287 s | 20.271 s | 23.207 s | 30.040 s | 27.45 s | 0 |
| Telugu | Photosynthesis | 1.449 s | 21.308 s | 24.258 s | 32.071 s | 30.57 s | 4 |

Draft measures Stop to editable transcript. HLS, playback and MP4 use the Generate click as time zero. The 30-second target is approximate. Median playback start was **21.121 seconds**. All six latest trials completed playback in a single unmuted 1080p player with decoded audio, no resets or post-start waits. Chrome checked each MP4 download and HTTP 206 byte range. Dropped frames are reported separately. The recording, review and editing time is outside startup. This is a small local sample.

### What changed during the trials

Of 16 submitted generation jobs, 13 completed. Two planning requests went unanswered for 180 seconds. Their billing is unknown. Each stayed closed to automatic resubmission. Subsequent Tamil and Telugu questions used streamed Sarvam plans. The worker accepts only complete plans and records headers, first body and completion timings when available. The later successes cannot establish the cause of the original timeouts.

One Telugu trial selected a repeated English draft by length despite having a valid Telugu rewrite. Alignment caught the mismatch after synthesis. The voiceover selector now checks the requested script before comparing word counts. A Marathi trial also misheard the first word. Studio prompts the learner to check and edit the draft, and the test harness can require a reference match before submission. The last Marathi trial passed this check.

The initial Hindi trial was short and Tamil and Telugu ran long. Adjusting speaker pace and the language budgets brought those trials closer to the target. Visual review also found a bad reflection path and an incorrect explanation of scattered light. The new prompts specify the ray path. A targeted safety check rejects direct sun-viewing language in these demonstrations. In the last Bengali board the ray stayed blue, though the illustrator still included a sun outside the requested frame. Text geometry improvements were replayed on saved boards, including a detached Telugu vowel mark, a false detection on air molecules and swapped label assignments. They do not change existing movie files. Similar-size labels may still be associated incorrectly. Review spelling, scientific accuracy and cue timing before using any generated lesson in class.

### Test usage

The 16 trials and synthetic input recordings produced 66 metered Sarvam 105B responses (60,525 input and 22,124 output tokens), 5,387 Bulbul characters, 426 seconds of alignment audio and 64 seconds of microphone input rounded up per clip, plus 28 Pruna boards. [Sarvam list prices](https://docs.sarvam.ai/api/getting-started/pricing) with uncached input give about INR 15.93. [Pruna quality pricing](https://docs.pruna.ai/en/stable/docs_pruna_endpoints/performance_models/p-image-2.html) gives USD 0.392. Combined estimate **USD 0.59** at the same planning rate of INR 80 per dollar used in Stage 6. The estimate excludes the two unconfirmed planner charges, taxes and credits. No billing statement was checked.

### Release checks

The [pre-push suite](LOCAL_CHECKS.md) runs from a clean export of the outgoing commit. It includes the production build, Studio, Convex and Python tests, real local session expiry, lease replacement, private delivery, and Chrome playback of an English typed lesson and a dictated Hindi fixture. The fixtures use real codecs and deterministic audio probes. A failed check blocks the update.

## Stage 9

- [x] Build a [public gallery](https://chalk-sarvam.vercel.app/) with search, language filters, shareable lesson links and a responsive layout. The private Studio entry point is unchanged.
- [x] Package six full 1080p videos and a 13.28-second Hindi excerpt. Verify hashes and preserve the encoded media. The Hindi excerpt stops before a misleading second ray diagram. Some generated labels, especially in Tamil and Telugu, still contain spelling errors. Each player offers captions, the spoken text with clickable times and a reminder to check diagrams.
- [x] Keep public prompts in memory. Clicking the microphone or submitting by button or Enter presents a notice with a way back to Gallery.
- [x] Run the site in signed-out Chrome 159 at widths of 1440, 375 and 320 pixels. Check all seven lesson URLs, native captions, transcript seeking, decoded audio, 1080p video, MP4 byte ranges, back navigation, mobile navigation, search, filters and generation restrictions. Chrome recorded no microphone access, external traffic or backend requests.
- [x] Include the public build and playback tests in the [local release checks](LOCAL_CHECKS.md).

The complete local replay of the 29.04-second Bengali sky lesson had no post-start waits, playback resets or dropped frames. These are saved-video playback checks. See [Stage 8](#stage-8) for fresh-generation measurements and the [public release guide](showcase/README.md) for the deployed-site check.

## Stage 10

- [x] Write two practice questions in each lesson's language. Resolve their replay ranges from the existing caption cues at build time.
- [x] Let learners check their answers, replay a short explanation in the original player and revisit missed questions. Keep the completion mark in page memory.
- [x] Add a language picker to New chat and Gallery with 14 localized prompts. Six languages have recordings and eight offer prompt previews only. Preserve typed drafts on language changes and keep the public generation controls offline.
- [x] Exercise all seven public lessons and the generation restrictions in Chrome, including narrow screens and keyboard interaction.
- [x] Include the new gallery tests in the local release suite. See [publishing instructions](showcase/README.md) for the separate production check.

Installed Chrome 159 tested the static build at 1440, 375 and 320 CSS pixels. All 14 questions were exercised on desktop. The neuron lesson also passed on both phone widths. A replay of its first explanation paused at 20.644 seconds for a caption ending at 20.634 seconds in one local trial. The saved Bengali lesson played to the end with zero recorded waits, resets or dropped frames. The browser checked both prompt boxes in all 14 languages. Generate, Enter and the microphone showed the availability notice with no backend requests or microphone access. These checks used existing video files. They do not measure fresh generation or establish translation quality.

## Stage 11

- [x] Prepare 54 caption lines and 14 practice questions with Sarvam Translate. Edit the drafts against the source, including an incorrect raindrop translation and extra commentary in a Tamil answer choice. No independent native-speaker audit has been performed.
- [x] Add Hindi subtitles and practice to the two English recordings and English text to the other five recordings. Retain all original audio, drawings, timing and answer keys. Keep question selection and scores when switching languages.
- [x] Verify one active player, synchronized subtitles, bilingual transcript seeking and practice in signed-out Chrome 159. The local gallery passed on seven lessons at 1440 pixels and the neuron lesson at 375 and 320 pixels. A complete 29.04-second Bengali playback recorded no waits after startup, resets or dropped frames. These are saved-media checks.
- [x] Keep generation private. Both public prompt boxes showed the availability notice without any backend or microphone requests. The public build includes only static files.
- [x] Handle a missing translated track on the track element itself. Keep the original video, bilingual transcript and translated practice usable and check the fallback in Chrome.

The private translation run recorded 124 successful HTTP 200 responses for 6,581 source characters. At [Sarvam's published rate](https://docs.sarvam.ai/api/getting-started/pricing) of ₹2 per thousand characters, the estimate is ₹13.16 before taxes or credits. The actual invoice was not checked. The [translation guide](showcase/README.md#bilingual-study) explains how to count characters, prepare a draft and review it before publication.

## Stage 12A · Pause and review

- [x] Save the exact player position and speed, replay the current phrase to that position and resume on the original media element.
- [x] Publish private cue maps with scene segments and project visible words and completed regions at the requested time in Convex.
- [x] Cover owner isolation, absent maps, partially published scenes, player state, and the Studio Chrome review flow. No AI calls are required for a review.

## Stage 12B · Ask Chalk

- [x] Stream three drawing steps from a private Sarvam 105B worker, with an authenticated FastAPI relay, fresh owner context, and duplicate protection in Convex.
- [x] Add a separate progressive canvas, complete labels, step navigation, reduced motion, follow-ups and interruption. The video renderer and public build are unchanged.
- [x] Test structured output fragmentation, errors and request isolation offline. A live Chrome 159 test with the saved neuron video, test session and representative 26 s cue returned a first canvas in 0.925 s, completed its three draws in 11.635 s and resumed at 1.25×. These are single-turn measurements with local test state, not a generation or production benchmark.
- [x] Remove a worked pipe example after it leaked into an unrelated drawing. Apply the lesson's scientific reference and deduplicate repeated marks. A generated diagram can still make mistakes.

## Stage 12C · Speak and interrupt

- [x] Connect opt-in Saaras v4 streaming, partial and final transcripts, echo filtering, cancellation and Bulbul v4 Flash through private WebSockets. Play one completed phrase at a time, clock the canvas from audio, and retain the text if speech is unavailable.
- [x] Test audio packetization and interruption, microphone release, malformed commands, speech failure, and same-origin Studio authorization. No network calls in the automated release suite.
- [x] In Chrome 159, feed two synthetic questions through the fake audio device with a saved 26 s neuron cue and real Sarvam APIs. The first board appeared 2.353 s after the first question was submitted. The second question interrupted the first answer and received three spoken steps about the same blocked calcium scenario. Playback continued at 1.25× from 26 s. An earlier run lost the assumption, so follow-ups now include the prior question and displayed explanation. Speaker-to-microphone echo in a physical room remains untested.

## Stage 12D · Point, follow up and change language

- [x] Select a visible lesson region by keyboard or pointer. Resolve it on the server before admission, and reject forged or hidden targets.
- [x] Switch across six Studio languages without changing the original video's language. Add step-specific follow-ups and in-memory replay without provider calls.
- [x] Chrome 159 with a saved neuron lesson and a representative calcium region returned three spoken Hindi steps. A fresh Hindi test took 2.120 s to display the canvas and 11.758 s to finish. Another question timed out in the test client after 25 s, so its provider outcome is unknown. No automatic retry. No physical microphone was used.
- [x] Add a prepared English and Hindi neuron walkthrough to the static gallery. Local Chrome checks cover seven lessons, the example at 1440, 375 and 320 pixels, bilingual switching, exact resume and zero backend or microphone requests. Public generation stays disabled. Independent native-language review remains open.

## Stage 13 · First visit and guided questions

- [x] Reuse the reviewed 15-second preview in the gallery. Deep-link to the calcium cue at 24.208 s.
- [x] Explore two prepared follow-ups in English or Hindi. Restore the original step and resume on the same player.
- [x] Extend signed-out Chrome checks for the preview, both branches, language switching, playback, history and public network isolation.

Production verification for Stage 13: all 35 public assets matched the release bytes on Vercel. Chrome 159 checked 1440, 375 and 320 px, with no external API requests or microphone access. Full playback of the 29.04 s Bengali sky example recorded zero post-start waits, zero resets and four dropped frames on production. All five private route probes returned 404.

## Stage 14 · Adaptive private tutoring

- [x] Let learners choose the depth and switch between explaining, simplifying, an example, asking why, changing a condition and predicting an outcome. Stream one to four steps.
- [x] Keep up to eight exchanges per player, omit future exchanges on rewind and offer explicit clearing. Ask the learner which part they meant when regions overlap.
- [x] Test overlap, session memory, pause and continue, levels and prompt selection in Chrome. Live Sarvam 105B with a saved neuron MP4, a representative cue at 26 s and a local test session produced a three-step beginner answer (first visible ink 0.908 s after POST, finished 8.057 s after the test began) followed by a one-step prediction question. Playback continued at 1.25×. This is a single private text test, not video generation latency. An earlier test gave a statement instead of a question, prompting a dedicated quiz instruction and one-step schema.

## Stage 15 · Voice latency and recovery

- [x] Overlap Bulbul connection setup, Sarvam output and speech. Deliver validated visual steps before their audio packets. Pair the events, close both streams on disconnect and keep an interrupted request from resubmitting.
- [x] Preserve the previous board, selected step, reply language and draft on a failed follow-up. Verify failures and cancellation in Chrome, and partial stream recovery and cleanup in offline tests.
- [x] Compare the Hindi question against the Stage 14 baseline, then test interrupting an English answer with synthetic speech. [Method, observed timings and limitations](STUDIO.md#chrome-results-on-27-december-2026). The earlier 25-second timeout was a browser observation limit. Its exact cause remains unknown.
- [x] Measure private worker and browser stages separately without logging lesson content. Across the Stage 14 and 15 checks, 17 completed text calls reported 25,962 input and 7,428 output tokens. Counting all input as uncached, up to 1,299 speech characters and reserving one minute per synthetic speech session gives an estimated ₹4.51 before taxes or credits at [the listed rates](https://docs.sarvam.ai/api/getting-started/pricing). This is an estimate, not a billing receipt.

## Stage 16A · Private PDF library

- Attach an unlocked PDF to a private Studio draft. Preview individual pages with local PDF.js, read embedded text, detach, reopen or delete it.
- FastAPI runs the parser in a separate process. Upload limits are 100 MiB, 1,000 pages, 8 MiB of extracted text and 30 seconds of parsing. Flags identify pages that may need visual reading.
- Convex stores each owner's original and snapshot with verified hashes. The picker lists the latest 100 documents. Identical content reuses the first entry within that account.
- Seven parser tests, 14 Convex tests and 39 Studio tests passed in development. The full gate also checks upload, two-page preview, extraction and deletion in Chrome. Independent suites run concurrently and all must pass.
- Attaching a file makes no paid request. Public visitors have no upload route.

## Stage 16B · Understand notes

- Private workers send only flagged PDF pages to Sarvam Document AI Parse and use Sarvam 105B to group excerpts into concepts. The original document language and the lesson language are separate choices.
- Each cited excerpt is copied from the page. Citations are validated, but a model's interpretation still needs review, especially for formulas and handwriting. Empty scans remain flagged.
- Studio requires explicit consent. The claim is renewable and lost worker claims fail closed. Reopening a document uses its stored analysis. Deleting the document removes the analysis and prevents stale workers from publishing.
- Targeted checks covered 11 vision tests, 11 concept tests and 18 control tests with no provider spending. The Chrome gate exercises the full queue using a synthetic outline.

## Stage 16C · Ground scenes in notes

- Choose mode, page range and concepts or let Chalk choose the overview. FastAPI resolves the owner's excerpts. Source IDs constrain the plan, dialogue and board direction. Ordinary topic requests retain their original format.
- A live mixed PDF on a pendulum used local text on page one and Document AI on page two. Analysis took 7.828 s including 7.234 s to get through OCR. Both concept links resolved to their intended pages.
- An initial non-streaming planning call timed out at 180.112 s. Its outcome remains unknown. For a separate, focused question, the updated planner used SSE and bounded the concept array by available IDs. Planning completed in 1.683 s. One script correction, two drawings. Local first encoded segment 13.703 s, final MP4 20.687 s from generation with saved analysis. These are worker times, not browser or cloud numbers. This comparison does not isolate the effect of streaming.
- The offline Chrome run now generates its English lesson using an analyzed PDF and checks both scene references. Its Hindi companion uses the regular voice workflow.

## Stage 16D · Follow the source

- Source timestamps use the same frame boundary as playback. Switch between following the current scene and keeping a page pinned. Seek only into the published prefix. The source endpoint requires the owner's Studio session or bearer token.
- Highlight unique PDF text matches or measured OCR blocks. Ambiguous matches show the original page and the excerpt without a guessed rectangle. Mobile Chrome verified both highlight paths with test data.
- The saved live sample played for 27.08 s in local Chrome, with no waiting events during playback, decoded audio and 13 dropped frames. Review found multiple apparent pivots on the opening board and an unsupported implication about path length. Updated guidance to keep fixed points in place and avoid inferring causes from distance. We have not regenerated the sample or approved it for publication.

## Stage 16E · Ask questions about a source

- Added owner-scoped PDF retrieval to the live board. Explicit page references take priority. Longer documents use Sarvam Token Factory to rank a local shortlist. The tutor shows the pages used and reports a fallback or missing document.
- A real 13-page test ranked the target page first. With short original pendulum notes the first worker drawing step arrived in 1.015 s. The response was correct but too terse. After strengthening instructions, a different question returned a first step in 1.000 s, answered in three steps and cited page two. These worker times exclude speech playback. The response gave the small-angle condition without deriving the mass cancellation, so check explanations against their source.

## Stage 16F · Chapters, practice and public companion notes

- Study the next group of concepts, reopen a lesson covering that group or make a different selection. Practice is limited to cited concepts and follows their first scene. It reuses the existing video for replay.
- A live Sarvam 105B call returned two source-linked questions for the original pendulum notes. Both answers matched their cited pages. The question step took 0.798 s separately from video generation. Replaying the saved analysis against the actual scene boundaries mapped question one to page 1 at 0.000 s and question two to page 2 at 12.840 s. A failed practice call retains the outline and uses local recall without resubmission. The source link identifies evidence, and learners should check generated answers.
- Mobile Chrome with test responses and real MP4 playback stopped at 6.964 s for a 7 s replay. The end-to-end Chrome suite uses offline providers, an isolated local Convex deployment, FastAPI and real codecs. It checks a wrong answer, a correct answer, missed-item practice and owner isolation.
- The public neuron lesson uses a curated companion PDF and four linked explanations. There is no public upload or generation. The gallery build pins the reviewed file's hash.

## 28 December 2026 · Playback, teaching quality and reliability

- The [measurement report](QUALITY_REPORT.md) separates fresh provider trials, controlled Chrome playback, re-rendering saved lessons and simulated failures. The eight fresh lessons all played to the end in the first trial. A later interruption under memory pressure led to further changes tested with the saved inputs. A fresh end-to-end check of the final combination remains open.
- Updated drawing cues, heading placement and label matching. Across 73 distinct boards, the longest low-activity interval fell from 15.64 s to 5.52 s. Every final frame and scene length matched. Saved older directors keep their existing schedule.
- Reduced renderer memory, retained the prior verified file after persistent allocation failures and tightened cancellation checks before paid work. Median worker commit fell from 367 to 300 MiB on nine paired runs per version with identical MP4s.
- Studio now observes two publication intervals before choosing a short starting buffer. The median from the first observed segment to playback fell from 3.080 to 2.071 s on nine ordinary starts per player. On uneven delivery it waited longer and avoided both observed stalls.
- Tightened explanation prompts, PDF evidence selection, practice checks and live-board handling. Fixed accidental submissions from study controls, narrow screens and keyboard page navigation. Public access remains limited to the reviewed gallery.
- Added loopback-only local Convex startup, an optional serial mode for the full [pre-push checks](LOCAL_CHECKS.md) and a local benchmark for comparing cue policies without new provider calls.

## Stage 17 · Private learning paths

- Added learning goals, three experience levels, a language selector and structured Sarvam outlines. Individual chapter videos reuse the existing streaming pipeline.
- Convex stores path progress and prevents duplicate chapter submissions across tabs. Deleted paths leave stand-alone lessons intact.
- Local coverage includes owner isolation, worker receipts, duplicate requests, progress after reload, mobile layout and opening the same lesson twice. Provider responses in the automatic Chrome suite are fixtures.

## Stage 18 · Adaptive practice

- One structured Sarvam response supplies the roadmap, predictions, application questions and explanations. Convex grades each first attempt on the server and keeps answer keys private until submission. Practice outcomes change the approach for future video requests. Existing videos stay intact.
- Live English and Hindi prompt trials exposed repeated options, bare letter keys and ambiguous questions. New prompts ask for the conditions, mechanism and answer text. Duplicates collapse and unusable pairs are omitted. The format checks cannot establish scientific correctness.
- Across 13 development requests with different prompt and schema revisions, 12 returned in a median 2.73 s. One timed out after 90 s. It was left unresolved without automatic resubmission. These are outline calls only. They do not measure video latency or learner outcomes.
- Chrome exercises a missed prediction, a correct answer, an application problem and the stored counts after reload. The local verifier staggers the public gallery and private Studio browser suites to reduce memory pressure.

## Stage 19 · Voice and text teach-back

- Added a separate explanation mode for a completed private lesson. The server resolves evidence from the lesson owner’s narration, checks the selected line and returns its replay range. Revision drafts stay in the open panel.
- Earlier tests found that showing the evaluator a previous answer could cause it to repeat a mistake the learner had already fixed. The gateway now rejects history on teach-back turns. The evaluator focuses on one finding and uses a required explanation, which also addresses blank feedback observed in two development trials.
- Live Sarvam 105B test using a synthetic learner and the neuron lesson. A claim that electricity jumped across the gap received a correction in 2.125 s. A new answer describing calcium, vesicles and neurotransmitters was accepted in 1.203 s. These are two example requests, not a learner outcome study.
- In a separate speech check, Saaras returned the words of a 7.06 s synthetic sample. From sending that transcript to the live worker, the first drawing arrived at 1.344 s, first complete Bulbul phrase at 2.016 s and all three phrases at 3.500 s. These worker timings exclude dictation and playback. Automated Chrome tests use offline responses and cover replay, return and revision.

## Stage 20 · Practice on a paused drawing

- Added phrase identification, ordering, label placement and next-line prediction on the actual video frame. The board highlights answers and the retry round includes only missed questions. The original player stays paused and is the only media element.
- A separate private tutor exercise takes the learner’s own proposed change and predicted outcome for a selected region. It requires an explicit send. Local rounds need no provider call.
- Offline coverage check on 17 saved renders with unique video hashes. At the last frame of each of 39 scenes, 34 offered an exercise. Identification and ordering were available in 32 scenes, next-line prediction in 29 and label placement in 16. Five scenes abstained. These counts measure availability, not grading accuracy.
- Browser coverage compares the held pixels with the video and uses a controlled cue map to test all four modes, deliberate errors, retry, keyboard focus, mobile layout and return to the same timestamp.

## Stage 21 · My learning

- Added [private revision](REVISION.md) with chapter progress, paired checks, automatically linked exercise and teach-back outcomes, a flashcard deck and time-specific bookmarks.
- Cards keep source references and short grade histories. Ownership, concurrent grades and cleanup are checked in Convex. Reviews use server time. A second success before the due date cannot skip an interval.
- Original video stills support location recall. Label cards cover the text until reveal. Sequence cards shuffle their clues separately from the answer. Unavailable mappings fall back to recall from the original explanation.
- Verification covers account isolation, deletion, retry keys, early practice, typed answers, scene boundaries, phone layout, reload and a paused return to the same frame.

## Stage 22 · Languages and pronunciation

- Added Gujarati, Kannada, Malayalam, Punjabi and Odia to private Studio. The tutor separates microphone language from spoken and drawn feedback. The visual practice interface remains in English and can show the recorded phrases in their original scripts.
- Private PDF practice now supports a translated view with verified terminology pairs and stable grading. In testing, the model sometimes returned the English question with just a translated glossary. A shorter instruction, a native-language request and higher reasoning produced usable Hindi and Punjabi versions of a pendulum question, including the units. A separate Gujarati practice translation timed out and was not resubmitted.
- In a synthetic English-to-Hindi teach-back test, the first response had English speech and Hindi feedback. After the prompt correction, the tutor produced Hindi speech, diagram labels and feedback. The heading was still in English, so the requested script now also follows the transcript. The first drawing took 844 ms and the first complete audio phrase took 1,594 ms from the tutor request, excluding dictation and playback.
- A 17.46-second English synthesis check preserved both negative temperatures, the squared radius and the square-centimeter unit. More technical notation and regional pronunciation still need review. Live lesson testing is documented separately from these short checks.

- The paired assessment probes are developmental examples. An early Hindi response showed a correction but marked the answer understood. The evaluator now checks contradictions first. In the last paired check, it identified the wrong claim in English and Hindi and accepted the revised English explanation. The revised Hindi turn returned three drawings but exceeded the bounded board parser before verified feedback arrived. Incomplete feedback earns no grade. This remains a limitation, and tutor assessments should be treated as guidance.

- [Five new languages](LANGUAGES.md) were exercised twice with real generation. All ten 1080p lessons streamed to the end in Chrome without waits. The revised median start was 16.486 s. Visual checks found faulty lettering, geometry and late reveals. These examples stay private.

## Stage 23 · Explore Chalk

- The [public walkthrough](https://chalk-sarvam.vercel.app/lesson/neurons#explore) pairs the neuron recording with two pages of notes, a diagram exercise, a guided drawing, a teach-back checklist and a progress summary. English and Hindi share the same selections.
- The walkthrough labels prepared tutor answers and self-assessment. Visitors can repeat a step or reset everything. Leaving clears the preview, no personal data is uploaded and generation remains private.
- Chrome checks cover keyboard navigation, pointer selection, changing languages, clearing progress and keeping the microphone and private API inaccessible. The three standalone demo recordings have a separate hash-checked packaging step.

## Stage 24 · Reliability and lesson review

- [Two fresh six-lesson Chrome runs and eight focused follow-ups](BENCHMARKS.md) tested playback, streamed generation, MP4 ranges, rendering and subject accuracy. The second complete batch began at a median of 18.247 s. All six started within 22 s with zero waits, resets or extra image calls. Four additional PDF trials stopped before completion.
- The renderer now locates the five added scripts, handles stacked labels and tinted edges and uses the next drawing's onset to bound longer strokes. Replaying 20 saved boards located all 27 previously missed planned text groups without a new image request.
- The planner now distinguishes fixed conditions from variables. It can correct a unique, exact quotation with one incorrect source ID. A shorter notes prompt separates evidence from response structure and prevents a repeated long quote from winning on word count alone.
- Playback is verified separately from educational quality. The fresh recordings still contain scientific, diagram and timing defects. Keep them private. The final citation change has offline regression coverage.

## Stage 25 · Judge materials

- The [judge guide](JUDGES.md) walks through the public neuron activity, explains what private Studio adds and maps the lesson pipeline and Sarvam services. A worked teach-back example uses scripted answers. The playback table covers two fresh six-lesson batches and links to the four failed PDF follow-ups.
- The [project description](SUBMISSION.md) and the README link to the interactive preview, public gallery and 90-second recording. The public example uses prepared tutor drawings and self-assessment.
- [Tour production and verification](scripts/tour/README.md) cover the 1080p recording and both 15-second cuts. The checks compare audio with the existing lesson and verify complete playback, resolution, duration, waits and resets in Chrome. Only the three reviewed recordings are packaged for public viewing.

## Private Studio tutor · 28 December 2026

- Ask Chalk opens a quiet board at the saved time. The learner can submit a question by text or speak after pressing Start voice. The tutor uses the current phrase, earlier speech and the most recently revealed parts. At a scene cut it can use the previous scene's last line. The lesson frame stays in the browser. Follow-up questions guide the level of detail. Pointing is optional.
- Teach back opens with a question in the lesson language. The learner can speak, finish and receive feedback, or type. Feedback centers on the selected scene and cites the completed transcript. Pause & review remains available for local practice without a tutor call.
- The private tutor loads Excalidraw on demand. The Studio build serves the sketch fonts locally and removes the editor's external font fallback. The integrated Chrome test checks progressive ink against the audio signal, waiting for actual questions, interruptions, teach-back revision and returning to the saved time at 1.25×.
- The planner introduces a familiar problem before technical vocabulary. The shared script carries prerequisites, transitions and example constraints into each spoken phrase. The director keeps each board focused on the current spoken example and reserves later discoveries for later cues. Repeated plan ideas trigger a new demonstration in the same script and illustration calls. Prior paid requests retain their existing inputs.
- Verification passed with 953 Python tests, 88 Studio tests and 38 Convex tests. The offline Chrome suite exercised English and Hindi lessons and the question-first tutor with synthetic speech and simulated provider replies. A separate Chrome check held the saved classifier video at 0:02 without submitting the draft or opening a voice socket. An archived response rendered as a still on mount. Both previous lessons loaded, including the repeated fourth board in the six-board lesson. No new paid provider calls, public deployment or changes to saved videos. The quality of new model responses still needs live evaluation.


## Private explainer pipeline and model comparison · 29 December 2026

- [x] Private Studio requests and learning-path chapters retain the chosen author across Convex, worker dispatch, receipts and history. Legacy untagged jobs keep their original author. Nine Token Factory authors are available. See [model measurements and caveats](MODEL_BENCHMARK.md).
- [x] Ported shared planning rules, scene direction, factual review, compiler, cue projection, annotation recovery, masking, timing, timeline review and packet publication. The speech and board now originate from the same approved scene. The public showcase stays static. The private worker continues using Bulbul, Saaras, Sarvam chat and vision, and Pruna.
- [x] Verified the compiler against 36 source cases, and the reveal kernel against ten 1080p pixel-map samples. Offline checks rejected the six saved off-topic speech examples. These samples do not establish identical model outputs or pixel ownership on every new board.
- [x] Independently encode ready scenes, attach actual scene clocks to the first segment, gate autoplay by supply forecast and measured browser buffer, and verify the final MP4 against approved HLS packets. FFmpeg and ffprobe are required on PATH. Frozen legacy bundles retain their old playback path.
- [x] Full Python run passed 1,192 tests with one dependency deprecation warning. A subsequent 83-test subset covers timeout recovery and an additional late-scene regression. Studio passed 91 tests and Convex passed 44. Type checks, lint, formatter and whitespace checks passed. Fresh local Chrome tests are recorded separately from offline provider fixtures.
- [ ] Consistent live playback under 30 seconds remains unverified. The latest fresh run encountered a slow optional vision call. Verify the new timeout against live provider latency, improve recovery of nested pixels, and review terminology and timing across languages before making broad quality claims.

## General visual direction and cue ownership · 29 December 2026

- [x] Reviewed narration and sampled frames from all ten local references, including closer checks at scene transitions. [Visual direction and verification notes](VISUAL_DIRECTION.md) links each technique to its implementation.
- [x] Keep the shared worked example about layout and cue relationships. Preserve the reference board privately for copy detection. Isolate synapse-specific direction from unrelated, comparative, advanced and source-grounded lessons. Handle structured subject rules and short prose guidance.
- [x] Project the focal relationship through the detailed board and compact artist request. Support eleven visual approaches and a free-form fallback. Preserve exact lettering case. Reproduced 16 previously submitted image prompts byte for byte across versions 0–3 with quality and prompt enhancement unchanged.
- [x] Repair early reveal of moving and captured marks, and keep a host outline visible before shading. Recheck disjoint ownership and final image identity. Added checks for ambiguous evidence and nonbiological shapes.
- [x] Ran two live authoring passes across five topics, including Hindi, with ten scene designs per pass. The second pass removed empty accuracy-list corrections. Overall direction corrections remained eight out of ten. These were text authoring checks with real compact request generation.
- [x] Tested the quantitative mismatch path on a private copy of a failed visual example. A single edit can leave residual errors. The worker records the remaining measured discrepancy, preserves the original and does not buy another attempt. Final private MP4s are separate from the immutable Studio jobs.
- [x] Completed Chrome playback of corrected neuron and fraction exports. No stalls occurred after playback began. The math video required manual inspection and one targeted image correction on the second board. Details and limitations are recorded in the verification notes.
- [x] Final private build passed 1,310 Python tests. The only warning is the Starlette TestClient dependency deprecation. Ruff lint, formatting and Git whitespace checks passed. Both corrected MP4s preserve their original decoded narration. The private worker has been restarted. No public deployment or push was made.
- [ ] Future evaluation should cover shape and scale differences across scenes, natural language in historical and technical explanations, source-specific accuracy, and the remaining high layout and duration correction rate. The 30-second fresh streaming target was not met in these live runs.

## Private streaming performance · 29 December 2026

- [x] Measure historical first playback and provider receipts separately. Added `scripts.compare_authoring` for reproducible, read-only comparisons.
- [x] Shorten planning instructions without removing the language, notes, factual and subject rules. Preserve the frozen user brief and original model.
- [x] Compile per-scene teaching moments, speech, illustration geometry and typed labels locally into the existing validated full director and artist contracts. Keep legacy paid requests replayable.
- [x] Use one narration-only edit for duration issues after the board and subject pass validation. Preserve mixed-case notation, immutable pixels and high-risk review.
- [x] Check ambiguous point ownership against whole components and OCR before considering a second selector. Compared 86 mask hashes across 11 archived boards.
- [x] Deliver verified opening packets while the same encoder continues. Keep the completed-scene packet identity checks.
- [x] Inspect two intermediate Chrome runs. A failed cue experiment was replaced. Two full videos started in 51.93 and 54.62 seconds, each with zero playback waits. One board needed a paid edit. Further work focuses on the gap between first delivery and actual playback.
- [x] Benchmark fresh 60-second lessons in Chrome across four topics and two languages. The [streaming benchmark](STREAMING_BENCHMARK.md) lists the development iterations, the archived reference and the remaining quality issues. Nine of fourteen submissions completed, with median playback at 53.14 seconds and zero waits after playback started. The fastest start was 33.73 seconds.
- [x] Replayed the exact duplicated heading from the final timeout locally. It now needs only a pacing correction. Left the original uncertain receipt alone. Verified 1,376 Python, 94 Studio and 44 Convex tests, the Studio build, lint and formatting. The local private worker is running with updated code.
- [ ] Establish repeatable 30–40 second starts across subjects, improve numerical consistency and native-script lettering, and verify the final heading repair in a fresh run before release.

## Two-minute teaching review · 29 December 2026

- [x] Run the private Chrome observer against fresh 120-second requests. Keep each job's receipts, progress, MP4 and real playback events distinct.
- [x] Review the first lesson from opening to closing. Identified misleading physical color changes, lost spatial relationships, a repeated spoken question and early fragments of a future label.
- [x] Improve the transfer of evidence from lesson plan to scene direction, protect old paid requests and test first-pass direction.
- [x] Inspect visual timing against source frames and word times. Recovered joined words and displaced subscripted labels from measured components on two real boards. Kept the source pixels intact.
- [x] Compare all available Token Factory lesson authors on one common question and identical media settings. Separate non-authoring models, access restrictions, transport failures and incomplete lessons.
- [x] Finish five distinct videos, inspect each with audio and frames and document what was and was not corrected in the [two-minute review](TWO_MINUTE_REVIEW.md).
- [x] Run the automated checks and leave the private local worker ready.

### Cross-topic results and corrections

- [x] Compared nine eligible authors. Five complete benchmark MP4s played through in Chrome. Logged the incomplete runs separately. Two provisioned authors were unavailable and three catalog entries do not author lessons.
- [x] Tested longer lessons on economics, sound, biology, heat transfer, geometry and climate. Reviewed sound and images. Rejected a persisted count mismatch on a garden grid. Updated the planning guidance on causal comparisons, large exact counts, and introducing quantities before using them.
- [x] Recovered a split temperature reading and the separated end of a caption on actual boards. Preserved every source pixel, measured exact playback durations, and kept editorial fixes and paid requests separate.
- [x] Use the Interactive author by default on new video requests. Keep all explicit model choices and prior paid request identities. Compare every enabled author on one common task. Keep the changed settings and revised trial separate.
- [x] Align new spoken steps with actual drawing IDs. Replayed 30 original direction receipts offline. In four targeted tests all missing IDs were supplied, with one first-pass layout failure. Version 5 prevents duplicate caption instructions and converts unassigned handwriting rows to unlettered marks. Replayed 62 older board prompts byte-for-byte.
- [x] Restore whole lettering inside a colored highlight on its spoken cue. Rechecked both revised boards with the original audio. The enlarged word recovered all 2,296 measured dark pixels on the instant text cue, up from 564. The third board's final hold fell from 11.20 to 6.92 seconds before mastering.
- [x] Verified 1,440 Python tests, 94 Studio tests, 44 control tests, Studio build, lint and formatting. Verified five private MP4s at 120.00 seconds apiece through end of playback in Chrome. The delivery edits are offline. The five source jobs had a 65.954 s median first playback and no observed rebuffers. The 30–40 s goal is still open.

## Private Studio composer and chat · 29 December 2026

- [x] Keep PDF, lesson language, video length, voice input and send in both the welcome and follow-up composers. Remove introductory copy, feature lists, provider shortcuts and generation detail badges from chat. Keep the player controls, status messages and PDF disclosure.
- [x] Save the selected explainer model in Settings → Director and use it for lessons, PDF explanations and path chapters. Leave image quality in Scene images and voice and pace in Narration. Retain the current question, language and length on unrelated saves. Older settings rows remain compatible.
- [x] Verified the private build with 97 Studio tests, 58 Convex tests and 32 targeted Python tests. Chrome checked all 11 language selections at 320, 360, 390, 768 and 1365 pixels, all 12 model options, local preference persistence after reload, PDF and dictation flows, and pending submissions. Chat checks used simulated generating, failed and completed lessons. No paid generation or public deployment.
