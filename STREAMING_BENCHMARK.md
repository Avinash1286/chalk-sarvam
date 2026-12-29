# Private Studio streaming benchmark

## 30 December 2026 · Inkling high · one-minute English lessons

**One of six completed EC2 runs played in under 40 seconds.** The median published prefix appeared at 41.02 s, playback began at 59.80 s and MP4 completion was observed at 66.95 s. One additional EC2 job stopped before playback. An early Windows run on a memory-constrained PC is listed separately. All seven completed lessons played through in Google Chrome with decoded audio, no post-start waits and no resets. The last run dropped 13 frames during concurrent local verification. The other six had no drops.

Each row is a fresh request. Times in seconds start at the Generate click. Published means the first job response with segments. First TS is Chrome's first successful segment response. Buffer means the browser had the continuous opening range. Ready means the player saw server approval. Playing is the first actual unmuted playing event. The MP4 column records when Chrome observed completion.

| Lesson | Published | First TS | Buffer | Ready | Playing | MP4 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Hand shadows, Windows | 83.18 | 83.68 | 86.67 | 104.71 | 104.80 | 125.98 |
| Roots and water | 42.05 | 42.76 | 48.25 | 46.66 | 48.26 | 54.68 |
| Equivalent fractions | 32.68 | 34.26 | 35.76 | 36.68 | 36.70 | 44.45 |
| Simile or metaphor | 20.18 | 21.43 | 24.37 | — | Failed | — |
| Hand shadows, EC2 | 45.30 | 45.95 | 49.63 | 93.48 | 93.72 | 100.28 |
| Day and night | 24.54 | 26.05 | 28.04 | 58.21 | 58.49 | 65.22 |
| Classroom nouns | 39.99 | 40.96 | 44.79 | 79.70 | 80.00 | 91.93 |
| Money and barter | 51.00 | 52.89 | 55.21 | 61.09 | 61.11 | 68.68 |

### How to interpret the result

The seven EC2 requests ran one at a time on isolated services on an existing c7i.2xlarge in us-east-1. Idle checks preceded each launch. Chrome 159 ran on Windows over a private port forward. The test worker used its own local Convex instance on EC2. The deployed judge services, cloud deployment and public gallery were unchanged. Model and media settings were Inkling 2 Small with high reasoning, P-Image-2 quality with prompt enhancement, Bulbul narration, Saaras word timing and the existing 1080p 25 fps renderer. System audio was suppressed during the tests. No speaker latency was measured.

These were successive working builds and different provider outputs. The earlier 41.88 s published / 60.75 s playing example was a single production run. The difference between that run and the measurements above does not isolate the effect of this patch. The private spending guard temporarily serialized some concurrent vision requests after a timeout. This particularly affects the later runs. Local verification shared the Chrome machine for the final two runs.

### Findings and changes

1. Chrome now measures the first published prefix, manifest, contiguous buffer, permission to play, play request and actual start separately. It preloads the stream, adapts the minimum lead to slow transfers and rechecks at the opening buffer milestone. Playback still requires ordered, verified video and an adequate buffer. For the six EC2 completions, Chrome started within 0.31 s of the later of its buffer and approval marks.
2. The worker tracks individual scene milestones, actual alignment, edits, provider pressure and verification. It estimates remaining time from the latest matching observations with a conservative cold start. A third clip can use a spare encoder once the first was verified, leaving one encoder available for the missing second clip. The latest two trials include that change and the measured preparation check.
3. The director retains the complete lesson, teaching example, and reasoning effort. Bound scripts avoid repeating outline facts and schemas. Duplicate heading and unambiguous arrow records are resolved before review. A revised painter prompt separates captions and specifies the boundaries of a cast shadow. Thin colored strokes and clipped repeated marks are checked against native ink. Previously verified masks can pass directly to rendering, with a cold recomputation on any mismatch.
4. During the EC2 shadow run the first 17.92 s were buffered well before the next segment appeared at 96.26 s. Starting at 49.63 s would have consumed the opening around 67.55 s. A 39.11 s correction treated the white space between grazing rays as a filled panel. The revised check accepts the same draft offline while preserving checks on opaque objects. This is an avoided correction in replay, not a measured fresh speedup. Scene one still showed a ray extending beyond the opaque hand. The plant board missed a caption. Source identity does not establish illustration accuracy.
5. The language job had conflicting embedded-label timing and a duplicate arrow in the corrected reply. The corrected reply passed offline after repair. A separate optional mapping request timed out with unknown usage and was not resubmitted. No complete video is claimed for this job. The two other long waits included 28.64 s to direct the second Earth scene and 26.77 s to shorten lettering on the last grammar scene.
6. All seven completed downloads matched the renderer's SHA-256. Stream-copy packet and timeline checks passed. All 21 source boards retained original pixel positions and matched their resized source at full reveal. The Windows screenshot check and the Earth download check needed separate follow-up on the saved files. The Earth recheck also verified HTTP 206 and the first 512 bytes. Mapping warnings remain. Sixteen of eighteen completed EC2 scenes used a second selector call, and two purchased an image edit. Those costs are included.

Of those 16 follow-up mapping calls, eight reported overlapping graphic masks, two overlapping text masks, three unassigned ink, one unverified label and two followed a purchased image edit. These are first-pass diagnostics. They do not imply that the exported frame was missing ink. The slowest second selector call in the last run took 25.47 seconds, including time in the test spending guard. The provider's own processing time cannot be isolated from that measurement.

After the fresh tests, the director prompt was updated to state the existing eight-word caption constraint before drafting, distinguish examples from general rules and name the receiver for each transfer. The new wording passed offline request, replay and validation tests. All 21 saved EC2 scene directions replayed without a network request. Existing successful direction files remained byte-identical. The new wording's impact on live quality and timing has not been measured. In the saved money example, a pair of arrows on the final board appears to conflict with the narration. Review before using this example for instruction.

Estimated provider charges from reported usage across all attempts were US$1.289 and ₹29.20. The conservative ledger reserved US$1.317 and ₹52.81 including upload allowances, rounding and an unresolved Sarvam vision request. The provider invoices may differ. No new cloud resources were provisioned.

The separate offline integration suite used provider fixtures, real codecs and local Convex. Chrome started the English example at 15.83 s and the Hindi example at 23.85 s. Both played to the end with zero waits, resets or dropped frames. These are shorter test lessons at a different quality setting and are excluded from the paid results.

Run instructions are in [scripts/BENCHMARK.md](scripts/BENCHMARK.md). Per-run screenshots, prompts and receipts stay private.

## Earlier Qwen results

29 December 2026 · local Chrome · 60-second requests

**The 30–40 second target was reached once and remains inconsistent.** Fourteen fresh Chrome submissions across development iterations produced nine completed videos and five unsuccessful attempts. Among the completed jobs, median first segment was 42.67 seconds, median playback was 53.14 seconds, and median completion was 65.27 seconds. Actual durations ranged from 49.28 to 71.68 seconds. No post-start waiting events, overlapping players or resets were observed. Chrome dropped 33 of 13,332 frames. Across 27 completed scenes, the receipts show 19 direction corrections (including focused edits), seven image edits and 21 second selector calls. The small sample and intermediate changes make these engineering measurements unsuitable as a production reliability estimate.

## What the timings measure

The start is the click on Generate video in the authenticated Studio. First TS is Chrome’s first successful HLS transport-stream response. Playing is Chrome’s first unmuted video playing event. A decoded audio packet can arrive well before playing. This test did not measure speaker output with a microphone. Complete is the first observed completed job, including MP4 verification and delivery, sampled about once per second. Chrome stayed open through ended for completed jobs. Waits count interruptions after playing, excluding startup and seeks.

These are paid, fresh lessons from successive development builds. They use Qwen 3.8 27B through Token Factory, Bulbul narration, Saaras timing, Pruna P-Image-2 with high quality and enhancement, and the 1920 × 1080, 25 fps renderer. Generation ran on a local four-core i5-10210U. The tests used headless Google Chrome through Playwright, local FastAPI and local Convex. No AWS resources or public generation were enabled. Only one generation ran at a time. Some Chrome windows overlapped while an earlier movie was finishing playback. CPU load, provider latency and the generated content varied. The measurements cannot isolate the effect of an individual change.

## Fresh runs

All times in seconds. The last column counts scene direction corrections, Pruna edits and selector corrections across the whole job. Direction corrections include short speech or cue repairs. The rows include intermediate versions so the fastest result can be compared with subsequent attempts. The archived reference predates this work.

| Topic and run | First TS | Playing | Complete | Duration | Waits | Dropped frames | Corrections (direction / image / selector) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Neurons, archived reference | 62.96 | 65.31 | 77.53 | 53.76 | 0 | 9 | 1 / 0 / 1 |
| Neurons, initial compact | 32.53 | 51.93 | 68.15 | 55.04 | 0 | 0 | 2 / 1 / 3 |
| Rim brakes, initial compact | 42.67 | 54.62 | 70.74 | 50.56 | 0 | 0 | 3 / 0 / 1 |
| Neurons, prioritized rendering | 30.82 | 33.73 | 49.34 | 65.28 | 0 | 15 | 1 / 0 / 1 |
| Shadows in Hindi, first | 41.00 | 49.19 | 53.78 | 57.60 | 0 | 0 | 2 / 1 / 3 |
| Rim brakes, repeat | 46.97 | 49.97 | 62.35 | 51.84 | 0 | 12 | 3 / 0 / 2 |
| Shadows in Hindi, repeat | 51.27 | 62.15 | 81.41 | 65.92 | 0 | 6 | 2 / 3 / 3 |
| Neurons, repeat | 44.90 | 59.28 | 83.67 | 71.68 | 0 | 0 | 1 / 1 / 3 |
| Binary search, unsuccessful search example | 46.89 | 53.14 | 64.41 | 64.64 | 0 | 0 | 3 / 0 / 3 |
| Binary search, comparison count error | 32.21 | 54.76 | 65.27 | 49.28 | 0 | 0 | 2 / 1 / 2 |

The final binary-search test produced the correct plan and numbered comparisons. The first HLS segment arrived at 29.15 seconds, but the third director repeated the planned heading as a separate label. The correction timed out after 180.04 seconds. Its receipt is marked unknown. The browser saw the job fail at 188.40 seconds without starting playback. No paid retry was made. The new local rule removes an exact duplicate unreferenced heading before checking the cue inventory. Offline replay of this response now reaches a length-only edit. It does not establish live completion after the fix.

## Where the time went

Opening-scene timings below are measured from saved receipts. The image and selector columns include any second pass. Voice and alignment run concurrently with board production. The opening stream can appear before the full encode finishes. Durations overlap and should not be added to predict playback.

| Run | Plan | Direction | Image | Selector | Bulbul | Saaras | Local preparation | Encode and verify |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Neurons, archived | 4.17 | 25.33 | 10.76 | 8.26 | 1.83 | 0.47 | 4.09 | 4.35 |
| Neurons, prioritized | 2.90 | 6.25 | 6.89 | 4.90 | 2.16 | 0.61 | 4.72 | 6.63 |
| Neurons, repeat | 7.03 | 14.44 | 12.39 | 4.68 | 2.14 | 0.75 | 2.54 | 5.00 |
| Rim brakes, repeat | 3.46 | 24.12 | 8.67 | 2.94 | 2.21 | 0.53 | 4.09 | 6.72 |
| Shadows in Hindi, repeat | 5.54 | 10.87 | 14.42 | 8.94 | 2.21 | 0.79 | 4.04 | 11.45 |

The seven earlier Chrome records matched to completed neuron runs had median playback at 62.62 seconds. One had an 11.16-second stall. In the faster new run the first two directions passed without correction. In the repeat, planning, opening direction and the original image alone took 33.86 seconds. The second board needed an image edit and was ready after about 54 seconds. For the Hindi repeat, all three boards required image edits.

Token Factory reported 45,323 input and 11,449 output tokens across authoring in the archived neuron job. The faster run used 22,938 and 7,566, and the repeat used 23,655 and 9,330. These counts exclude image generation, speech, vision selectors and separate development probes. There was no new model token cap. Different content, response times, correction counts and cache hits affect comparisons.

## Engineering changes and offline evidence

1. Kept a single lesson plan and parallel scene directors. Compacted the planner while retaining native-language and source rules. Kept the original full director and image compiler. The model specifies narration, moment triggers, drawings, labels, connectors, composition and factual checks. The local compiler reconstructs repeated metadata before the same validators. The saved director and artist input stay distinct. Three archived requests reproduced their original classic JSON. Across those three, the newer JSON occupied 99,161 bytes versus 150,646 with identical serialization.
2. A length-only edit must retain the subject, artwork, cue phrases, label mentions and handoff. In offline replay, seven of ten old length failures qualified. Across those seven the requests shrank by 95.45% in bytes. A combined geometry and speech patch failed three trials and was removed. Geometry defects still go through a full correction with the specific layout finding.
3. Rechecked overlapping point ownership using complete ink components and OCR. On eleven archived boards all 86 final mask hashes matched. One previously repeated vision request was unnecessary. That historical call took 3.60 seconds. Uncertain cases still go to review.
4. Prioritized the opening two renders and verified the first three-second groups from one encoder as they became available. Each additional prefix must contain all previously released packets unchanged. The completed clip must reproduce the same packets. Earlier single-prefix offline testing on a saved 448-frame scene measured median first segment at 2.80 versus 4.34 seconds across three runs each. All six MP4 hashes matched. This is an offline measurement of prepared media.
5. The browser requires six contiguous buffered seconds for early playback. The worker checks encoding throughput, remaining scene deadlines, the second scene's progress and a safety reserve. An early segment alone cannot trigger playback.
6. Six one-scene authoring probes tested model behavior. The first compact schema produced an oversized cue with Qwen and an empty exclusion list with GLM Flash. Sarvam Conversations hit a provider length stop. Sarvam 105B, Gemma 4 and DeepSeek Flash 1214 exceeded the probe timeout. No uncertain calls were automatically repeated. With revised instructions Qwen and GLM Flash returned valid directions in 6.01 and 12.41 seconds respectively. This small comparison does not establish a quality ranking. The selected production author was preserved.

## Quality and reliability limits

- Four early Chrome attempts stopped before playback. Causes were collapsed speech cues, an overlong or off-subject script experiment, a cue patch with more phrases than drawings and a repeated overfull comparison cue. Those jobs remain separate from completed runs. Local fixes cover uniquely omitted articles, repeated titles, exact duplicate text drawings and packing brief checklist sentences without dropping any checks. Excessive simultaneous artwork receives explicit regrouping instructions. A new paid job is never substituted for a failed job automatically.
- The browser measurements verify transport and playback. They do not certify teaching quality. Frame inspection found uneven spacing late in the fast neuron example, a detached or mirrored detail in some views, and some dense board regions using the existing best-effort mapping path. The Hindi repeat restored dark shadows but still showed malformed Devanagari and imperfect ray geometry. The first two binary-search lessons contained inconsistent comparisons. These examples should not be used as reviewed teaching material. The new planner gives introductory binary search a checked two-comparison demonstration when the learner has not supplied a different case. Other procedures receive general input and output consistency guidance. The model can still deviate from the plan.
- The original quality, word alignment, packet identity and review controls stayed enabled. The one-edit budget can still leave the existing best-effort renderer with imperfect labels or regions. A consistent 30–40 second start and uniform factual or typography quality have not been established. Recheck multilingual lettering with native readers and test broader subjects before release.

## Reproduction

Use the private Studio and one fresh 60-second request at a time. The browser observer is in `scripts/media-events.mjs`. Keep each completed browser JSON and its run directory private. Run the following command with local input directories containing receipts and browser records.

```powershell
.venv/Scripts/python.exe -m scripts.compare_authoring --before <earlier-run> --after <new-run> --chrome <browser-reports> --summary-only
```

## Local verification

The final local build passed 1,376 Python tests, 94 Studio tests and 44 Convex tests. The private Studio build, TypeScript, Ruff checks and formatting passed. Starlette reported a TestClient dependency deprecation warning. The last heading repair was exercised with saved data and automated tests. The Chrome measurements above span development builds and precede that repair.
