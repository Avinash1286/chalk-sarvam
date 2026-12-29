# Image region detection and Chrome playback

## Prompt and vision benchmark

The follow-up used the same prompts about equivalent fractions with a chocolate bar and barter with a baker and farmer. Each paid trial used a new one-minute English lesson, an empty job directory and an isolated copy of Studio, FastAPI, Convex and the worker. Google Chrome 159 ran on the same idle c7i.2xlarge as the temporary test service, over loopback. Timings include the real external provider requests. They exclude a viewer's wide-area network latency.

For new boards the compiler separates neighboring silhouettes, preserves physical contact within a subject, and keeps captions away from connector paths. Starting with version 9, the worker sends Sarvam the full board and a compact response schema with each region ID bound to the approved scene. The reply carries actual transcriptions, geometry and artwork findings. The application restores immutable metadata from the approved design. Targeted repairs still reuse verified selectors. Older receipts retain their original request format.

I compared the compact representation offline with the original 22 vision answers from 24 boards. Two boards had used only local measurements. Across 323 regions, the response bodies shrank from 82,469 to 26,940 bytes after conversion. All 21 originally accepted answers had the same geometry and transcriptions, and one existing spelling mismatch still failed. This measures the representation alone. New model answers can differ.

### Fresh intermediate test

| Topic | First HLS | Chrome playing | MP4 complete | Same-image repeats | Rebuffers | Dropped frames |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Fractions, earlier build | 32.638 s | 48.849 s | 57.790 s | 1/3 | 0 | 0 |
| Barter, earlier build | 68.120 s | 71.265 s | 74.928 s | 3/3 | 0 | 0 |
| Fractions, version 9 | 30.609 s | 35.229 s | 44.744 s | 3/3 | 0 | 0 |
| Barter, version 9 | 37.614 s | 47.728 s | 58.280 s | 3/3 | 0 | 0 |

On these six new boards the median initial vision output fell from 1,787 to 486 tokens. The median first request elapsed time fell from 8.505 s to 3.452 s. The earlier figure includes waiting behind the benchmark's ₹40 spending guard. Its conservative ₹23.59 reservation per in-flight vision call serialized most work. The higher approved allowance permits more overlap. The production worker was already parallel. Attributing all of the improvement to model speed would be incorrect.

Version 9 recorded a median 6.1 ms reservation time and 3.325 s HTTP round trip across all 12 vision requests. The first fraction lesson played after the second scene cleared inspection. In barter, scene two spent 23.823 s in direction, then needed script correction, art and two measurements. Chrome started 11 ms after server approval. Both playbacks reached the end. The combined metered estimate was US$0.26822 and ₹7.93.

### Offline fixes and independent retest

The intermediate build initially requested another measurement on all six boards and ultimately used its existing fallback. With the first answers frozen, the revised worker resolved four in one pass. It uses native connected components for a continuous baseline, reads isolated glyphs inside panels, and checks the digits and bars of stacked equations separately from neighboring captions. It still requires the full 1080p ownership check. All four recovered scenes passed without warnings. Two barter scenes remained disputed. One contains a repeated caption and the other has a long arrow crossing the intended destination.

Version 10 now binds an ambiguous caption to a drawing only if both centers agree in the same cue, specifies the total number of text placements and preserves named arrow endpoints. The reviewer receives explicit route information and is asked to examine repeated text locations independently. No playback reserve, rendering resolution, source image, credit ceiling or factual review was relaxed.

The two re-rendered version 9 lessons used their hash-verified original narration and recorded release schedules. Chrome received 45 unique segments at 1080p without waiting events, resets or network stalls. The fraction replay dropped 4 of 1,620 frames and its first post-playing frame callback arrived about three seconds after the playing event under local memory pressure. The barter replay dropped 0 of 1,556 frames. These are continuity checks, not new end-to-end generation times.

### Fresh version 10 retest

| Topic | First HLS | First audio decoded | Chrome playing | MP4 complete | Playback ended | Same-image repeats |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Equivalent fractions | 31.611 s | 31.798 s | 39.336 s | 49.313 s | 101.496 s | 3/3 |
| Barter | 24.146 s | 24.351 s | 62.874 s | 71.805 s | 122.465 s | 2/3 |

Both played through in Chrome at 1920 × 1080, with no rebuffer, network stall, playback reset, duplicate audio or dropped frame. Browser audio decode precedes playback and is not measured acoustic onset. All six scenes had zero unlocated words. Three ended in the established best-effort mask path. Two passed the full selector checks after a second request. The opening barter scene passed locally without vision. There were no image regenerations. Source identity and word location do not guarantee that every illustrated relationship is correct. On visual inspection, for example, the second fractions scene combines two planned transfer arrows into one.

The median first vision call was 3.507 s across five requests, with 555 output tokens. All ten vision requests together had a median HTTP time of 3.441 s and a median reservation wait of 5.0 ms. The fraction opening's second response repeated all ten sets of measurements. A correction can incur cost and delay without resolving the disputed marks.

In the barter retest the second scene's direction took 41.783 s, producing 39,511 completion tokens including 35,912 reasoning tokens. Its board arrived about 52 s after provider dispatch. First inspection and correction finished around 56.8 s and 62.2 s. Scene one contained 19.2 s of media. Starting as soon as HLS appeared would have exhausted it around 43.3 s, before even the next image arrived. Chrome began playing within 20 ms of readiness. The bottleneck here was upstream of the player. The measurements do not establish a reliable sub-40-second start or a near-zero repeat rate.

The final pair cost an estimated US$0.279055 and ₹7.174908. Across both new pairs the conservative meter counted about US$0.55 and ₹15.10 of the original US$1 and ₹80 allowance. These are usage estimates. Both sets of temporary services and workspaces were removed and the original judge services stayed online.

#### Per-scene measurements from the final fresh pair

Times below are elapsed seconds from private request receipts. Independent scenes overlap. Reasoning tokens are included in the direction call. The last column records which repeats the offline check would retain using the saved artwork and initial answer.

| Scene | Direction | Reasoning tokens | Pruna board | First vision | Repeat vision | Repeat still needed |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Fractions 1 | 9.468 | 8,927 | 5.528 | 3.281 | 3.303 | No |
| Fractions 2 | 19.452 | 17,886 | 4.570 | 3.507 | 3.469 | Yes |
| Fractions 3 | 15.593 | 14,686 | 3.323 | 2.493 | 2.270 | No |
| Barter 1 | 10.629 | 9,205 | 5.829 | Local | None | No |
| Barter 2 | 41.783 | 35,912 | 5.886 | 4.296 | 4.591 | Yes |
| Barter 3 | 13.158 | 10,835 | 6.020 | 5.033 | 3.606 | No |

The two slowest directions were both second scenes. The three repeat calls the detector can now avoid were on other scenes. A useful next comparison would isolate direction time on the first two scenes while holding the drawing specifications, independent review and playback reserve fixed.

### Follow-up on the exact version 10 boards

After the last paid tests, the native detector learned to reconnect clipped measurement marks, including the detached dot of a question mark, the two bars of an equals sign and the dashes continuing a measured contour. OCR now checks suspected character omissions against the isolated word or fraction digits and a second full-line read. An uncertain reading keeps the review path.

Replaying the six first responses and local decisions reduced total vision calls from ten to seven. Repeat measurements fell from five to two. The three newly resolved scenes used 9.18 seconds of accumulated repeat request time in the fresh jobs. Those calls overlapped other work, so this is not a prediction of wall-clock savings. The opening barter scene remained local. Both second scenes still required review. All four first-pass successes met source identity and ownership checks with no warnings. These are development cases. There is no additional fresh generation measurement after this last adjustment.

### Regression and playback checks

On the older 18 boards I recompiled the new prompts and replayed the original first measurements, including 16 answers converted to the compact format and two local decisions. All 18 review decisions matched the previous detector. Nine passed on the first attempt, seven still required another measurement of the same image, and two still required artwork corrections. The new detector removed no additional repeats in this archive. This checks the review logic on existing artwork. It cannot predict how Pruna would draw a fresh batch.

The full Python suite passed 1,766 tests before the final mask changes. After those changes, 231 focused tests passed along with formatting, lint and whitespace checks. All six re-rendered scenes passed the pre-encode source-pixel comparison and cue timing checks. Both 1080p MP4 exports reused the original narration and rendered HLS packets and passed a full FFmpeg decode.

Chrome 159 replayed the two final renders at 1080p with verified narration and the original release schedules. Fractions started at 39.578 s and barter at 63.531 s. Across 3,048 frames, Chrome recorded zero dropped frames, waits, stalls or resets. All 43 segments transferred exactly once. These results verify continuity on the updated masks. The replay keeps the recorded publication and readiness times, so it cannot establish a fresh startup improvement.

## Earlier region detection result

The combined detector avoided seven of the 14 repeat measurements of an unchanged board from six archived lessons. One of those seven had already been fixed by the preceding stroke work. Relative to the working tree at the beginning of this experiment, this change eliminated six of 13 remaining repeat measurements. Two checks of genuinely edited boards remain necessary and are counted separately throughout.

The target of near-zero repeats and fresh playback under 40 seconds has **not** been met. CPU-side geometry work helped on cleanly separable ink. Missing objects, conflicting labels and physically joined drawings remain difficult. A complete final frame alone cannot tell whether a stroke appeared on the right spoken phrase.

## Method

I replayed the initial inspection and first vision answer for each original source, including the initial local-only decisions. The historical second answer stayed out of candidate selection. When a candidate still requested review, the render used the original frozen follow-up. No new artwork was purchased for the 18-scene replay.

The first 16 original PNGs came from archived measurement requests. The other two had passed locally, so I retrieved the existing predictions. Their PNG encodings differed. The renderer's full 1920 × 1080 RGB hashes matched the archive for both. All 18 final frames matched their corresponding approved source at output resolution before encoding.

The table shows the number of scenes requiring the same image to be checked twice. Total calls include first inspections and two checks on new artwork after edits. Each detector variant ran once on the same isolated c7i.2xlarge. Timings cover local inspection through the first decision, including parsing and analysis in the worker, with no provider wait, re-encode or browser time. The runs were sequential and the small timing differences are descriptive.

| Detector | Same-image repeats | Total vision calls | Median local work per scene |
| --- | ---: | ---: | ---: |
| Original recorded runs | 14 / 18 | 32 | — |
| Current stroke recovery, both new branches off | 13 / 18 | 31 | 1.307 s |
| Label recovery alone | 11 / 18 | 29 | 1.464 s |
| Connector and component recovery alone | 10 / 18 | 28 | 1.071 s |
| Combined, selected | 7 / 18 | 25 | 1.300 s |

The archived requests that the combined detector avoided occupied 70.111 seconds of accumulated request time. Some overlapped other requests. They do not represent 70 seconds of wall-clock savings. The six newly avoided requests accounted for 65.589 seconds of that total.

| Lesson | Original repeats | Combined repeats | What changed or remains uncertain |
| --- | ---: | ---: | --- |
| Water movement in leaves | 3 | 1 | Resolved adjacent labels and a leader. The previous stroke fix also worked. One expected caption has no clear painted match. |
| Equivalent fractions | 2 | 0 | Recovered stacked numerators, denominators, fraction bars and equality marks. |
| Shadows | 3 | 2 | Separated leaders and confirmed punctuation. Overlapping rays and hand positions remain uncertain. |
| Earth rotation | 2 | 2 | Labels and internal boundaries disagree. One diagram places “night” on the lit half. |
| Nouns | 1 | 1 | The classroom scene still has shared contours. Two separate artwork corrections required new measurements. |
| Barter | 3 | 1 | Recovered dashed links and adjacent arrows. The closing diagram has extra lettering and ambiguous ownership. |

### Why keep a review path

The chosen method tests complete ink components against the first vision selectors. It checks nearby lettering independently, keeps connected glyphs intact, uses the direction and endpoints of connector strokes and requires a unique owner for each mark. It retains the existing pixel, heading, caption, reveal and timing checks. The new OCR routes decline unsupported writing systems. Multilingual lessons retain their existing visual inspection path.

I also tested using the renderer's last-resort pixel partition before requesting a second measurement. Some partitions omitted an intended region or failed to corroborate lettering. Even a partition that passed text checks on the barter ending split connected ink and attached distant marks to arrow cues. I excluded that shortcut. The existing last-resort render is still available after review.

Seven scenes changed from best-effort mapping to verified selection. The other 11 retained their archived masks, pixel timing and event lists. All 18 passed the timeline and final-frame checks, covering 257 regions and 9,216 frames. Nine scenes still used the existing best-effort path after review, including the two edited scenes. These measurements do not establish a semantic accuracy percentage.

## Fresh Chrome tests

The existing judge EC2 host was idle. A separate temporary worker, gateway, local Convex backend and Google Chrome 159 ran on that host. Production services and public access were unchanged. Chrome submitted the same two questions in English with Inkling 2 Small, quality boards, Sarvam narration and the normal 1080p player. Time zero is the Generate click. The test machine was next to the gateway, so a remote viewer can see additional network latency.

| Fresh lesson | First published HLS | First decoded audio | Playing | MP4 ready | Playback finished | Same-image repeats | Rebuffers |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Equivalent fractions | 32.638 s | 32.829 s | 48.849 s | 57.790 s | 112.252 s | 1 / 3 | 0 |
| Barter | 68.120 s | 68.326 s | 71.265 s | 74.928 s | 131.501 s | 3 / 3 | 0 |

Both fresh runs played through without resets, network stalls or dropped frames. Decoded audio can be buffered before playback and is not a measurement of the first audible word. The spending guard reserved up to ₹23.59296 per pending vision request against ₹40 for the entire test. This serialized vision requests. The recorded elapsed times can include time in that queue. The provider's network latency cannot be separated from those waits from these receipts.

For fractions the second scene's first measurement ended about 42.5 seconds after planning started. Its correction finished at 48.3 seconds. The player had buffered by 32.8 seconds and started within about 10 ms of the ready signal. In the barter run, the opening board's first measurement ended around 53.9 seconds and the repeat ended at 63.9 seconds. This delayed the first segment itself. Starting playback unconditionally at the first segment would leave too little protection against these delays.

The two runs used an estimated US$0.254 and ₹8.03 by the isolated worker's conservative meter. This is an estimate from usage and request pricing, not an invoice. All temporary host services and files were removed. The original deployment was left running.

### Follow-up verification

After these runs, I corrected empty polygon placeholders, overlapping standalone formulas and an isolated hollow accent near its intended host. Replaying the six saved first responses now requires two repeat measurements, both on the barter lesson. Those are offline results, not a second paid timing benchmark. The two scenes used for these fixes are development examples, not independent validation.

I re-rendered all six fresh scenes with their hash-verified original narration and the final detector. Both HLS streams played through in Chrome at 1080p under their recorded schedules. All 44 segments were delivered with no rebuffer events, duplicate players or resets. Chrome dropped zero frames on fractions and three on barter. The fraction board used revised masks. The barter board reproduced the same mask and pixel-timing hashes without the second selector answer. Both MP4 remuxes decoded successfully.

The remaining barter boards combine several intended objects in one continuous outline. The opening also shows an arrow whose direction conflicts with its description. A region detector cannot reverse painted artwork. A future test should measure how often the requested arrangement is actually painted before attempting to separate touching objects. More independent subjects are needed before making a general retry-rate claim.

## Reproduction

Keep the private archive outside Git. For each numeric lesson directory under `.local/regions/data`, provide `render.json` and `assets/sNN` containing `board.json`, `director.json`, `timing.json`, `selectors.json`, `image-original/board.png`, `image/board.png` and the decoded first response in `select/answer.json` where applicable. The replay uses the optional `assets/lesson.wav` only when its hash and PCM format match the saved render. Without audio it generates silent AAC and reports that explicitly.

Run the following in the project environment. For ablations use `--variant neither`, `--variant contacts` and `--variant labels` without `--export`.

```powershell
python -m scripts.region_check --variant combined --export --output .local/regions/comparison.json 1 2 4 5 6 7
python -m scripts.region_media --selection optimized 1 2 4 5 6 7
npm run build
node scripts/region-chrome.mjs 1 2 4 5 6 7
```

For each lesson put the observed release schedule in `.local/regions/media/<id>/timeline.json`. The fields are `publishedMs` (first observed availability for each segment in order), `readyMs` (player ready signal) and `completeMs` (MP4 ready), measured from submission. The replay serves these events to the compiled app over loopback. It measures browser behavior independently of changing provider latency.

The six archived lessons used silent AAC because the original tracks were unavailable. All played through in Chrome at 1080p, covering 368.64 seconds and 133 segments. There were no waits, resets, network stalls or duplicate downloads. Chrome reported 10 dropped frames out of 9,240. Playback began 7–184 ms after both buffer and server approval were present. The median start was 60.132 seconds under the original historical schedule. This replay is unsuitable for predicting new generation times.
