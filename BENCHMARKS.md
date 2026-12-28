# Fresh lessons in Chrome · 28 December 2026

## What we measured

Six prompts, run in order with fresh Sarvam and Pruna requests, high-quality boards and a preloaded worker on the same local Windows machine. Each trial used an isolated Chrome session, loopback FastAPI and Convex. All times below are seconds from the Generate click except **Duration**, which measures recorded media. Upload and concept extraction for the three-page pendulum PDF were measured separately. **HLS** is the first published segment. **Play** is Chrome's first playing event with unmuted autoplay. **Audio decode** is a browser observation, not a speaker measurement.

The browser ran to the end, checked range delivery and compared the MP4 with the worker's file and verification hash. We also listened to the full audio and inspected frames throughout the recordings. A playback pass does not imply scientific accuracy. The results describe individual local trials. Neither production latency nor concurrent load was measured. [Method, cases, evidence and cost accounting](scripts/BENCHMARK.md)

## First pass

| Lesson | Duration | HLS | Play | Audio decode | MP4 ready | Dropped / total | Extra images |
|---|---:|---:|---:|---:|---:|---:|---:|
| Neurons · English | 61.87 | 15.92 | 18.13 | 17.84 | 43.41 | 3 / 1547 | 0 |
| Neural network · English | 59.56 | 18.39 | 21.25 | 20.32 | 47.73 | 32 / 1489 | 0 |
| Photosynthesis · Hindi | 55.32 | 16.88 | 19.095 | 18.73 | 49.32 | 29 / 1383 | 0 |
| Pendulum from PDF · English | 65.78 | 17.83 | 22.34 | 19.84 | 56.70 | 66 / 1645 | 0 |
| Fractions · Bengali | 26.03 | 14.38 | 18.00 | 16.85 | 33.79 | 4 / 651 | 0 |
| Circuit · Tamil | 56.08 | 18.60 | 22.17 | 21.31 | 57.17 | 5 / 1402 | 0 |

All six started during generation, finished in 1080p and had no post-start waits or resets. Three started below 20 seconds. The median was 20.172 seconds and the slowest 22.341. PDF preparation took another 6.009 seconds. The worker sent 6 plans, 11 scripts, 18 directions, 17 image requests, 17 speech requests, 17 timing requests, one notes outline and one practice request. This includes five additional script calls, one extra direction and zero image regenerations. The entire pass cost an estimated **₹12.40 and $0.238**.

### What the player checks missed

| Lesson | Observed problem | Change before repeating the test |
|---|---|---|
| Neurons | Transmitter dots crossed before calcium arrived. Edges of “vesicles” appeared ahead of the word. | Match the requested synapse state to the spoken phase. Keep tinted edges with the rest of the label. |
| Network | The script chose the digit using a loop score. | Distinguish intermediate features from the output scores of the candidate digits. |
| Photosynthesis | The script implied that all energy release stops in darkness. A sun arrow pointed both ways. | Distinguish respiration from photosynthesis. Specify separate arrows for light, water and gases. |
| Pendulum | The script repeated lines and ended mid-sentence. The first drawing varied a condition the text held constant. | Prompt for definitions and distinct observations. Reject repeated long sentences before synthesis and distinguish fixed conditions from variables. |
| Fractions | The first roti had three unequal pieces. | Request the exact cut and shaded region for each spoken state. |
| Circuit | The bulb glowed with an open switch. The battery and return wire were missing. | Specify the complete circuit and tie the glow to the contact state. |

The PDF repetition was already in the generated script. It was audible even though Chrome had just one playing element. A separate offline replay of the first neuron scene checked all 594 decoded frames. At ten seconds the old label region contained 229 early dark pixels with luma below 190. After the fix the peak was zero before frame 428. All 3,183 dark label pixels appeared at 17.12 seconds. The other two scenes kept identical timing maps.

## Second pass with the same six prompts

| Lesson | Duration | HLS | Play | Audio decode | MP4 ready | Dropped / total | Extra images |
|---|---:|---:|---:|---:|---:|---:|---:|
| Neurons · English | 63.37 | 19.76 | 21.965 | 21.46 | 43.18 | 14 / 1585 | 0 |
| Neural network · English | 58.67 | 15.28 | 16.927 | 16.43 | 37.82 | 5 / 1467 | 0 |
| Photosynthesis · Hindi | 57.60 | 16.29 | 19.566 | 17.01 | 41.19 | 30 / 1440 | 0 |
| Pendulum from PDF · English | 50.87 | 14.32 | 16.004 | 15.48 | 40.57 | 43 / 1272 | 0 |
| Fractions · Bengali | 28.14 | 13.32 | 15.141 | 15.14 | 28.17 | 25 / 704 | 0 |
| Circuit · Tamil | 51.99 | 17.36 | 20.212 | 19.83 | 47.94 | 5 / 1300 | 0 |

All six started progressively. Four started below 20 seconds and all six below 30. The median was 18.247 seconds and the worst 21.965. All six passed 1080p playback and file verification with zero post-start waits, resets or extra images. The PDF took an additional 4.009 seconds to analyze. Requests fell from 88 to 85, with three script corrections, no direction corrections and no image regenerations. Estimated charges were ₹11.18 and $0.238.

| Operation | Requests | Median response | Slowest response |
|---|---:|---:|---:|
| Plan | 6 | 1,566 ms | 2,077 ms |
| Script | 9 | 571 ms | 1,546 ms |
| Direction | 17 | 1,025 ms | 6,517 ms |
| Bulbul | 17 | 2,019 ms | 5,194 ms |
| Pruna submission | 17 | 1,143 ms | 1,886 ms |
| Saaras | 17 | 644 ms | 1,160 ms |
| PDF outline | 1 | 501 ms | 501 ms |
| PDF practice | 1 | 667 ms | 667 ms |

These intervals cover the individual HTTP POSTs. Pruna's response accepts a job. Polling and downloading the illustration take additional time. Tasks overlap, so the rows cannot be summed to obtain total generation time.

### Teaching review

- Calcium entered before release on the new neuron board. The axon still looked disconnected in part of the opening. The network script now names digit classes but the image did not distinguish a winning output.
- The Hindi lesson named chlorophyll and showed incoming light earlier. Its final drawing still put sugar and oxygen symbols on a covered area.
- The pendulum definition returned, but separate scenes repeated complete statements about length and mass. The script said “small-source” once. The citations alone were insufficient to guarantee accurate narration.
- The first Bengali fraction drawing now shows two halves. The second omitted the horizontal cut and switched the denominator in speech. This regressed from the first run.
- The Tamil circuit now includes the battery and return path. The final switch and lamp states agree on all three boards. The contacts arrive late, and the Tamil word for lamp is distorted.

These observations prompted a focused follow-up on the last four topics. None of the fresh test recordings was added to the public catalog.

## Targeted follow-up

The following were additional fresh generations after changes to the script and illustration instructions. They do not replace either full batch.

| Lesson | Play | MP4 ready | Outcome |
|---|---:|---:|---|
| Fractions | 17.279 s | 32.94 s | The shading correctly showed one half and two quarters. The two circles had different sizes, and the explanation did not make the invariant area clear. |
| Photosynthesis | 17.951 s | 43.75 s | The script incorrectly described oxygen as useless and light splitting carbon dioxide. Some gas arrows appeared during the wrong phrase. |
| Circuit | 19.181 s | 42.06 s | The lamp was pronounced clearly. A line bypassed the open switch and the lamp appeared late. |

All three finished without buffering or extra image requests. We subsequently tightened the guidance on water splitting, equal portions and open switches. Those last wording changes were checked locally but have not had another fresh visual review. The examples remain private.

### PDF retests

Three additional attempts stopped before speech and image generation. One repeated the same quoted sentence within each scene. Another chose the mass comparison for both the opening and the ending. A third selected the three intended sources in order but repeated the text. Each attempt stopped after one script correction. These are failed jobs, even though declining the bad drafts saved media charges.

We isolated script generation and compared several formats against the same three short source passages. Presenting quoted evidence as arrays resembling the expected answer encouraged copying. Splitting a turn into named fields sometimes caused the model to repeat the instructions. We switched to a shorter teaching prompt with each source line next to its scene ID, keeping the answer schema separate. Reusing a fixed experimental condition is allowed. Repeating a complete quotation across different scenes is checked separately.

A fourth trial passed the speech stage but failed after a scene direction and its correction. Two image requests had already been sent. The script added a false claim about doubling the length. We separated the geometry of a single full swing from the two-variable comparisons and added a regression check for the direction of the period change. Tests also check that the words “same length” cannot make mass evidence count as a length trial.

The fifth targeted PDF run completed. Its page analysis took 5.527 seconds. Playback began at 16.037 seconds after Generate, the MP4 appeared at 31.26 seconds, and Chrome played 54.76 seconds without a post-start wait. It dropped 11 of 1,370 frames. The script came back in one request and the three planned drawings needed no retries. Speech no longer looped, but the length diagram showed equal strings. The final scene quoted the mass comparison in its plan while citing the length page, so the narration omitted the mass result.

We subsequently repaired the citation only when a scene with a single ID reproduced one selected passage verbatim and that passage was unique. Replaying the same raw plan offline changed the source order from 1, 2, 2 to 1, 2, 3. The earlier receipt remains readable. Tests preserve ambiguous, partial and multi-source citations. The final citation change has not had another paid end-to-end run.

### Overall outcome

The two complete batches and the eight focused follow-ups produced 16 verified videos from 20 fresh lesson attempts. Four PDF attempts failed. The last complete batch met the median, maximum, resolution, image request and buffering targets. It did **not** meet the teaching-quality goal. The results cover a sequence of revisions. Do not interpret them as a success rate for the final build. No failed attempt was erased and no generated test video was promoted into the public gallery.

Across the two full runs, subsequent PDF and subject tests, ten additional language lessons, isolated writing trials, translation and tutor checks, estimated API usage was **$0.938 for Pruna and ₹47.61 for Sarvam**. Including a full allowance for five unconfirmed chat responses raises the Sarvam estimate to ₹64.00. These are list-price estimates, not billing statements.

## Replay of 20 existing boards

A detector switch missed the Gujarati, Kannada, Malayalam, Gurmukhi and Odia scripts. As a result, a heading could be treated as a drawing and borrow time from the illustration. We extended the script range, kept detached vowel marks, looked closer at narrow boards with missing labels and used the planned positions to disambiguate stacked labels. Substantial diagrams can use more of the available narration interval without moving the next drawing's start.

We replayed both [five-language runs](LANGUAGES.md) against the original audio, image pixels and 20 saved timing maps. The comparison covered 7,152 output frame positions at 25 fps. No image or voice calls were repeated for this check.

| Observation | Earlier timing | Revised timing |
|---|---:|---:|
| Declared headings and labels missing from instant text | 27 | 0 |
| Malayalam, scene two, large drop's blue core | 9.84–11.08 s | 3.64–8.04 s |
| Malayalam, same caption | 11.40–11.96 s | 3.44 s |
| Odia, scene one, 95% of the water channel painted | 10.04 s | 7.44 s |
| Longest hold across both runs | 5.96 s | 5.04 s |
| Median of each scene's longest hold | 1.68 s | 1.76 s |

Times within diagrams are relative to the scene. The Malayalam phrase ran from 3.444 to 8.905 seconds. The Odia cue ran from 4.202 to 7.940 seconds. All 20 headings and seven declared labels appeared together at their assigned frame per text item. One extra mask had no assigned label. Final images matched the prepared originals and measured heading centers were within one pixel.

The share of frames with activity moved from 57.79% to 60.78% on the revised set and from 52.01% to 49.50% on the initial set. Instant text removes unnecessary drawing time. These results describe cue placement, not spelling or subject accuracy. They do not imply that every scene has less idle time.
