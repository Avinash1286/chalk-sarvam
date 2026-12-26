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

Four requests in other development trials timed out with uncertain billing. They were left untouched. The provider can still introduce unwanted diagram marks and imprecise explanations. Keep human review before use as teaching material. Animation, playback and streaming performance remain unmeasured.

## Next milestones

- [ ] Localize text and illustrations, resolve ambiguous geometry with Cerebras and reveal original pixels.
- [ ] Connect the private API, Convex scheduling and file storage, authentication and Studio.
- [ ] Verify live playback, MP4 assembly, recovery, deletion and account isolation.
- [ ] Publish a measured browser demo and release notes.
