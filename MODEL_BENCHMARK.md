# Choosing a lesson author in private Studio

New video requests default to **DeepSeek V4.1 Flash 1017 Interactive** through Sarvam Token Factory following the [two-minute review](TWO_MINUTE_REVIEW.md). The original one-minute screen below favored Qwen 3.8 27B. The selector changes the planner and scene author, including factual review and correction. Vision measurements use Gemma 4, the voice uses Bulbul and transcriptions use Saaras. Pruna P-Image-2 draws the boards. An unsuccessful authoring call never triggers a switch to another author.

## Scope and method

The subject was communication between neurons. The first screen used one shared opening from a two-minute brief. Each candidate received the same scene, direction schema, worked example and quality instructions. Up to six calls ran concurrently. The measurement covered one request and a local validation and compilation attempt, including the final layout tolerance. No purchased image, voice, or correction was part of that screen. The results apply to this particular task, provider load and version of the adapter.

| Token Factory author | Seconds | First opening |
| --- | ---: | --- |
| Qwen 3.8 27B | 9.31 | Compiled |
| Gemma 4 | 13.60 | Compiled |
| GLM 5.3 Flash | 16.37 | Compiled |
| DeepSeek V4.1 Flash 1017 Interactive | 88.33 | Compiled |
| Sarvam 105B Conversations | 4.21 | Empty accuracy constraints |
| GLM 5.3 | 18.38 | Incomplete or invalid structured answer |
| DeepSeek V4.1 Flash 1214 | 145.14 | Transport timeout |
| DeepSeek V4.1 Flash 1017 | 145.25 | Transport timeout |
| Sarvam 105B | 145.26 | Transport timeout |

Timeouts are inconclusive. The benchmark did not automatically resubmit uncertain requests. All nine IDs are selectable. Availability of provisioned models was not established. See [Sarvam’s V2 API](https://docs.sarvam.ai/api-reference/chat/chat-completions-v2) and [model-specific request handling](chalk/models.py).

## One-minute worker comparisons

Each author generated its own plan for the same English request and high-quality artwork. These measurements used local worker processes, actual provider responses and verification of the MP4 and checkpoint. The models shared machine and provider capacity. Timing ends at the worker, before Chrome. These recordings used the earlier continuous muxer. The final Studio measurements below use independent scene encoding.

| Author and run | First segment | Verified MP4 | Movie length | Direction corrections | Vision corrections |
| --- | ---: | ---: | ---: | ---: | ---: |
| GLM 5.3 Flash A | 231.25 s | 269.36 s | 64.00 s | 3 | 3 |
| DeepSeek Interactive A | 245.37 s | 282.51 s | 63.36 s | 1 | 1 |
| Qwen B | 63.15 s | 86.72 s | 54.40 s | 2 | 2 |
| GLM 5.3 Flash B | 274.70 s | 296.04 s | 62.08 s | 1 | 2 |

The initial Gemma plan failed its schema in 2.71 s. After adding a receipted plan correction, another Gemma lesson stopped at 320.10 s with two unusable third-scene outputs. Qwen A stopped at 46.89 s with an invalid opening. The second round also included changes to recover redundant metadata from the authorized plan and graphic inventory. These are engineering trials with small samples, not a controlled ranking across subjects.

**Why Qwen was initially selected.** Its completed lesson posed a concrete question about two separated cells, used a close-up to show chemical release and related binding to the likelihood of another signal. It named neurotransmitters and kept the diagram labels close to the objects. Its last illustration could show contact more clearly, and it still assumed some vocabulary. DeepSeek explained messenger sacs well but omitted the term neurotransmitter and exposed some particles early. GLM's first lesson made a clear change of scale. Both GLM versions overgeneralized chemical transmission to every message. That selection reflected a judgment about correctness, clarity, visual sequencing and time. It does not imply that learning gains have been measured.

## Fresh generation in Chrome

Each row below starts at a click in a fresh authenticated Chrome profile. The times for publication and completion reflect local Studio observations. The first TS response and the playing event are recorded separately. Chrome reported decoded audio with one unmuted player. Decoded audio is not a measurement of sound coming out of a speaker.

| Build | TS response | Playing | Completion | Lesson | Buffering after start | Dropped frames |
| --- | ---: | ---: | ---: | ---: | --- | ---: |
| Scene publisher | 38.925 s | 39.534 s | 58.608 s | 52.48 s | None | 6 / 1,316 |
| Revised handoff instructions | 30.675 s | 31.267 s | 63.688 s | 49.92 s | One wait of 11.156 s | 2 / 1,252 |
| Worker readiness forecast | 236.585 s | 237.961 s | 245.937 s | 51.84 s | None | 0 / 1,300 |

The first build said the signal stayed chemical after binding. The second correctly described the electrical change but began playing before its second board could arrive. The third test used the [original readiness algorithm](chalk/playback.py). A regression test replays the late middle scene and blocks its premature start. These runs used different generated inputs and overlapped with other local testing. They do not isolate a speed effect for the forecast.

In the last run, plan generation took 2.683 s. Opening direction took 7.253 s and its correction 8.551 s. The image took 7.152 s. Bulbul took 2.073 s and Saaras took 0.472 s. The first vision measurement took 2.435 s. Its correction received no response within 180.436 s. Both later scenes encoded while waiting. The first measurement was retained, local pixel recovery ran and all 19 segments published. New optional measurement calls now use a 90 s read timeout and an 8 s connection timeout. That change passed simulated timeout tests. No fresh latency measurement was taken after changing that transport setting.

The three Chrome runs had 1, 2 and 2 direction corrections and 3, 2 and 3 vision corrections respectively. None purchased a second image for any scene. In the final run the lost correction is included in the three vision attempts. An uncertain request can still be billable. No exact provider balance or cost is inferred from the timing data.

## What the checks establish

- All nine scene transcripts from the three Chrome lessons matched the corresponding Bulbul text after whitespace normalization. The MP4 audio and video packet hashes matched the approved stream in all three. The renderer checked the frame clock, scene order, audio sample count and source pixel identity. No playback resets or multiple audible players were observed.
- The latest lesson identifies the cells, shows messenger release, then shows receptor binding and an electrical response. Its three scenes used best-effort pixel ownership. The receiving cell changes color during the close-up, and an area of the sender briefly stays white until the next cue. A zero timing-warning count does not guarantee perfect ownership. The 60 s request is a target. All three Chrome examples ran short.
- A separate Hindi test exposed a mixed-script cue. The adapter now repairs only unambiguous anchors from the approved narration. The saved Hindi lesson rendered offline with its original words. Its wording for a neuron firing can be interpreted as burning. Later instructions ask for the scientific meaning in the learner’s language. The new Hindi phrasing has not been rated by a native speaker.
- Planning uses temperature 0.65, frequency penalty 0.025 and low reasoning where supported. Directing uses the stage’s supported reasoning setting and provider sampling defaults. There is no application token cap. The selected author applies to text direction and review. Ask Chalk, study tools and image measurement are independent.
- This is a local benchmark. It does not establish performance in a production region, or a consistent sub-30-second start. For a repeatable private test, use [Studio’s fresh Chrome procedure](STUDIO.md) with `CHECK_MODEL` set to a catalog ID. The check verifies the requested model before submission. Each fresh run consumes provider credits.

## Offline playback regression

Isolated Chrome tests used deterministic provider fixtures and real local codecs. The 32 s English and Hindi clips began playing at 9.504 and 13.439 s. Both played through with zero stalls over 250 ms. These tests exercise the player, worker, progressive publication and private access. They do not measure AI provider latency.
