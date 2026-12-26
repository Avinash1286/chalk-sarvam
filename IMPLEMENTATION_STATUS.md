# Implementation status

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

## Next milestones

- [ ] Retest from new prompts through playback in one uninterrupted run with separate spending approval.
- [ ] Add hosted account sign-in and a multi-process session store.
- [ ] Define worker receipt retention and clean up abandoned uploads.
- [ ] Publish a hosted demo and release notes.
