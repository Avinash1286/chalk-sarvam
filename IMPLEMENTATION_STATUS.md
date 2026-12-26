# Implementation status

## Stage 1 · Lesson planner

- [x] Python 3.12 project with a locked dependency set and repeatable offline checks.
- [x] Typed user brief, story arc, heading policy, visual conventions and scene contracts.
- [x] Subject-aware teaching guidance and one shared lesson plan from Sarvam 105B.
- [x] Separate advisory timing budgets and linked context for parallel directors.
- [x] Private local artifacts, recorded HTTP timing, request and response digests and a duplicate run guard.
- [x] Offline coverage for single responses, streamed responses, usage, interrupted requests and malformed output.
- [x] Exercise a live one-minute lesson plan and inspect the response.
- [ ] Confirm the updated compact instructions and field handling with another live response.
- [ ] Exercise long-form streaming with a live account.

### First service check · December 26, 2026

One live planning request returned HTTP 200 in 3.095 seconds with 763 prompt tokens and 975 completion tokens. This measures one provider round trip. It excludes drawing, narration, streaming and browser playback.

The three-scene response parsed successfully but some descriptions ended mid-thought at the schema's character boundaries. The cause and effect in one sequence also needed clearer ordering. The planner now asks for concise complete sentences and explicit causal order. It checks field lengths after decoding instead of instructing the provider to cut text to size. The initial sample should not be used as an approved lesson.

## Next milestones

- [ ] Direct each scene from its brief. Freeze the spoken script, detailed visual specification and compact image prompt.
- [ ] Generate Bulbul audio and Pruna artwork concurrently. Measure spoken cues with Saaras.
- [ ] Localize text and illustrations, resolve ambiguous geometry with Cerebras and reveal original pixels.
- [ ] Connect the private API, Convex scheduling and file storage, authentication and Studio.
- [ ] Verify live playback, MP4 assembly, recovery, deletion and account isolation.
- [ ] Publish a measured browser demo and release notes.
