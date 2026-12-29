# Private Studio streaming benchmark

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
