# Chalk AI quality and playback measurements

Measured on 28 December 2026 in local Studio on Windows with installed Chrome, local Convex, FastAPI and the Python worker. The comparison starts at [f751b00](https://github.com/Avinash1286/chalk-sarvam/commit/f751b006574e4deed02de210cfdc3427c14c6f31). All private tests used original classroom material. The [public gallery](https://chalk-sarvam.vercel.app/) serves reviewed recordings. Visitors cannot start paid generation.

## Fresh lessons

Each cell gives seconds from clicking Generate to the first Chrome `playing` event and to Studio observing the completed MP4. Each version ran once per topic. Source analysis for the PDF happened before the click. A playback event and decoded audio do not measure the first word heard at a speaker.

| Topic | Target | Previous playback / completion | Trial playback / completion |
| --- | ---: | ---: | ---: |
| Neural networks | 60 s | 21.692 / 40.380 | 20.541 / 36.393 |
| Pendulum length and mass | 30 s | 18.626 / 28.394 | 17.491 / 22.107 |
| Communication between neurons | 60 s | 19.100 / 38.622 | 19.528 / 33.423 |
| Hand shadows in Hindi | 30 s | No playback during observation | 19.054 / 23.639 |
| Area of a triangle | 30 s | Planning failed | 16.981 / 21.583 |
| Refraction at a water surface | 30 s | 22.166 / 29.096 | 16.079 / 20.885 |
| Water transport in trees | 30 s | 18.058 / 25.617 | 20.227 / 25.047 |
| Pendulum from PDF notes | 30 s | 18.694 / 26.066 | 15.504 / 20.705 |

The six matched completions had median startup of 18.897 s before and 18.510 s in the trial. Median completion fell from 28.745 s to 23.577 s. The trial played all eight to the end with decoded audio, zero post-start waits and zero resets. Across those eight, median playback was 18.273 s and median completion was 22.873 s. Three voiceovers used a correction. Each of 18 boards used one image submission. Generated durations, provider load and machine load varied. Two lessons started slower than before. These small samples cannot isolate a provider effect.

Median elapsed time for Sarvam 105B planning was 1.302 s across the eight completed trials. Voiceover took 0.478 s per call across 11 calls. Per-scene medians were 0.974 s for direction, 1.801 s for Bulbul, 0.469 s for Saaras and 7.195 s for Pruna to return the board, including polling and delivery. These operations overlap. Adding the medians would overstate the time on the critical path.

The eight-lesson sample accounts for about $0.252 of images and ₹13.20 of language, speech and document work at [Pruna](https://docs.api.pruna.ai/guides/models/p-image-2) and [Sarvam](https://www.sarvam.ai/api-pricing) list prices. The estimate counts the 2 MP tier, input and output tokens without cache discounts, narration characters, an audio-duration allowance and the sample PDF analysis. It excludes infrastructure, other development trials and taxes.

**Where the measurement stops.** These eight trials preceded the final player, memory and narration changes. In a subsequent live check, a PDF trial using an experimental narration format started at 38.355 s. A pendulum and a neural network started at 15.865 and 16.551 s. All three stopped before finalization. An instrumented replay caught a frame conversion allocation failure with zero Windows commit headroom. This confirms one failure mechanism. It does not establish an identical cause for all three runs.

A PDF script reversed the comparison, another mixed controls, and one draft incorrectly gave a heavier bob the same gravitational force. These outputs were excluded from public examples. The slow free-form narration experiment was removed. The updated prompts distinguish force from acceleration, bind comparisons to their cited scenes and separate the two controls. Local regression cases cover the observed errors. Model accuracy on the final prompts still needs fresh review.

## Whiteboard rendering

The comparison uses one copy of each source image across 34 saved lesson folders. It alternates which schedule runs first. Both versions use identical immutable source images, word times and sample boundaries. Each measured text region must appear in full on exactly one frame. Each final RGB frame must equal its staged board and match the other schedule's final hash.

| Metric | Original cues | Updated cues |
| --- | ---: | ---: |
| Distinct boards | 73 | 73 |
| Frames at 25 fps | 28,434 | 28,434 |
| Frames with visible activity | 51.18% | 58.42% |
| Median longest pause per board | 2.56 s | 1.92 s |
| 90th percentile of longest pauses | 7.424 s | 4.640 s |
| Longest pause anywhere | 15.64 s | 5.52 s |
| Boards with a pause of at least six seconds | 10 | 0 |
| Planned labels the mapper could not locate | 2 | 0 |
| Measured headings over one pixel off centre | 1 | 0 |
| Median board preparation time | 2.272 s | 2.276 s |

A frame counts as active when it reveals at least 30 new source pixels with a channel below 190. A pause is a consecutive run of other frames. A short pause can give the learner time to think. This metric helps find unusually static sections. It cannot establish comprehension, scientific correctness or the semantic accuracy of every mask. The matching text checks apply to detected regions. An independent visual review is still useful.

All 73 comparisons passed the text, duration and final pixel checks. The new policy distributes related drawing strokes over their spoken explanation. Words still appear together at their cue. For example, a board about neurons now reveals a cluster of vesicles over more of the phrase before the next event. Its longest pause measured 3.88 s. Saved directors without the new timing version retain their earlier cue policy.

## Renderer memory and playback

A focused timing test used 14 staged 1080p boards, 25 fps, one OpenCV thread and six fresh Python processes in alternating order. It covered renderer construction, checks and frame iteration. It excluded OCR, encoding, transfers and inference. Median time for the 14 boards fell from 17.37 s to 11.10 s, a 36.1% reduction. Peak working set fell from 518 to 279 MiB. The comparison checked 90 masks, 53 traces with 4,431,228 float32 values, 3,630 changed RGB frames and 2,218 holds. They matched exactly. One extra baseline run exhausted memory outside the completed pairs.

A separate test isolated the memory fix after the earlier speed changes. The encoder now receives a frame iterator without holding all the scene's masks. Each row uses three clean worker processes per version, the same paid assets, real rendering and codecs, a fresh local job and full playback in Chrome. A first baseline run also recovered an earlier queued job, so a clean single-job run replaced it. Each MP4 matched the other runs for that lesson byte for byte.

| Replayed input | Scheduled frames | Median peak worker commit before / after | Median start before / after | Median MP4 before / after |
| --- | ---: | ---: | ---: | ---: |
| PDF | 677 | 367 / 300 MiB | 6.627 / 4.923 s | 17.736 / 12.802 s |
| Pendulum | 714 | 363 / 294 MiB | 5.951 / 4.981 s | 15.833 / 12.734 s |
| Neural network | 1,513 | 390 / 329 MiB | 6.362 / 5.293 s | 27.919 / 25.649 s |

Median peak worker commit across all nine matched runs per version fell from **367 to 300 MiB**. Workstation load varied considerably. The earlier version had one 1.051 s post-start wait. The updated version had none. Chrome reported 51 dropped display frames before and 44 after, out of 8,712 encoded frames per group. Individual runs varied from zero to 16 drops. The results establish that less worker memory was needed for identical output. The timing differences do not isolate memory as the sole cause. The playback policy was held fixed for this test.

A separate test injects PyAV allocation errors during conversion of the second picture. Transient failure must produce an identical file with both clocks verified. Persistent failure must stop after bounded backoff and preserve the prior output. No packet is resubmitted. Exhausting the entire machine's memory can still interrupt a worker.



## Time from the first segment to playback

For this comparison, local Chrome used the actual Studio player and HLS.js. Three saved lessons were remuxed without re-encoding. A local test server replayed segment availability using recorded publication intervals. The clock starts at the first status response showing a playable segment and stops on Chrome's first `playing` event. No provider or rendering work is included in this clock.

| Delivery | Previous player | Updated player |
| --- | ---: | ---: |
| Nine ordinary starts per version, median | 3.080 s | 2.071 s |
| Neural network at 1.65× the original delivery intervals | 3.089 s | 3.103 s |
| Pendulum at 2× | 3.056 s | 3.626 s |
| Hindi shadows at 2.55× | 3.098 s | 4.130 s |
| Uneven 27 s lesson, time to play | 3.141 s | 5.583 s median |
| Uneven lesson, stalls after starting | Two totalling 1.468 s in one run | Zero across three runs |

On ordinary delivery the median improved by 1.009 s (32.8%). Both versions finished one full run per ordinary lesson and the slow Hindi case without a post-start wait or reset. The other ordinary and slowed measurements covered startup only. All uneven runs played to the end. Across the 15 updated player checks, seven were full playbacks and all started unmuted.

The uneven example had a fast opening pair and then a long gap between the third and fourth segments. Starting on the pair alone caused three waits in a development trial. Waiting for a consistently fast latest interval took 14.608 s to start in another trial. The selected policy uses two intervals and a larger buffer when the most recent arrival slows. It waited for about nine seconds of actual media in each uneven replay. This trades some startup speed for continuity. A sudden outage can still drain any finite buffer.

## Private study and tutor

- **Cancelled generation.** Five trials per case simulated a coordinator with a 4 ms round trip and provider responses in flight. Median time until a replacement could submit its first paid call fell from 6.004 to 0.758 s during planning and from 2.004 to 0.758 s during script generation. Seven and six further requests respectively became zero in these runs. A shared lease proof cannot revoke an already accepted charge. A silent connection may still wait for a transport timeout.
- **PDF study.** Enter in a study filter used to reach the lesson submission handler in five tested Chrome layouts. The updated form triggered zero submissions. Tests intercepted all requests. The 320 × 568 layout kept the outline and picker within the viewport. Page entry, zoom, page switching and practice feedback have browser regression coverage.
- **Sources and practice.** On constructed examples, page retrieval selected the intended evidence in 12 of 12 cases, up from 5. The earlier grader accepted 17 unsupported numeric examples. The updated checks rejected all 17 and retained all 10 valid controls. These tests cover units, quantities, signs, duplicate choices and similar cases. They cannot prove the meaning of every generated claim.
- **Narration.** Across 14 saved scenes, 543 of 543 words matched the timing evidence after handling spoken ordinals, up from 542. One onset moved by 9 ms. The 62 cue and 20 label timings stayed fixed.
- **Live board.** In paired trials with 12 questions, nine baseline streams completed. A revised prompt and drawing parser completed all 12 with a 617 ms median to the first complete drawing step, compared with 844 ms among successful baseline streams. A complete stream can still have a weak drawing or an incomplete answer. Several variants were explored on the same questions. Subsequent source-only, timeout and geometry changes have offline coverage only. These are development results, not a held-out accuracy estimate.

## Reproduce locally

Run the [local release checks](LOCAL_CHECKS.md) for the offline application tests. With completed private run folders available, run the following command from the project root, replacing the example run names.

```sh
uv run --frozen python -m scripts.benchmark_reveals runs/first-lesson runs/second-lesson
```

The benchmark reads verified input bundles, deduplicates boards, tests both cue policies and reports aggregates. It neither publishes the lessons nor contacts providers. The exact private input set and browser traces are excluded from Git. [Studio](STUDIO.md) describes how to repeat a fresh, billable browser measurement with separate approval.
