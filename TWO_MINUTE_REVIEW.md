# Five two-minute lessons and the Token Factory comparison

29 December 2026 · Private local Chrome benchmark · English (India) · 1080p

**Start with the economics lesson.** You have one free afternoon. You can go cycling or play chess. Whichever one you choose, you can see the other option disappear from your afternoon. Swapping the choice makes opportunity cost tangible. A third option then tests whether the viewer understood the idea of the *next best* alternative. This was the clearest progression from a familiar decision to a general principle.

**My preferred author is DeepSeek V4.1 Flash 1017 Interactive.** I changed the default for new video requests. The eight other enabled lesson authors remain selectable. Explicit choices and stored request identities stay intact. Qwen 3.8 27B was the fastest author to finish the original common task. The difference in teaching quality mattered more to me than the result of a single speed trial.

## Comparing authors fairly

The signed-in Sarvam Token Factory model catalog returned 14 entries at test time. Of the 11 chat models, nine were enabled. DeepSeek V4 Pro and Kimi K3.1 Pro required access the account did not have. Clef and Sarvam Prism are decision models. EmbeddingGemma 2 produces embeddings. Those five have no comparable lesson time. There was no substitute author for a failed or unavailable model.

I requested the same two-minute, six-scene explanation of how plants make food from each enabled author. The selected model handled planning, scene direction and any associated factual work. The other parts stayed fixed, including Gemma 4 for visual measurement, Pruna p-image-2 for boards, Sarvam Bulbul v4 Flash with the Aparna tutor voice, Saaras for timing and the same 1080p renderer. I used the high quality setting in the private Studio. The comparison uses one run per model. Account load, model randomness and network conditions may affect the order. A separate connectivity interruption before this comparison was excluded.

### Original common-task results

Times are in seconds. Plan is time spent in planning requests, including a correction if attempted. The subsequent milestones are elapsed time from clicking Generate. A dash means the milestone was never observed.

| Author | Plan | First HLS segment | Chrome playing | MP4 ready | Failure at | Native length |
|---|---:|---:|---:|---:|---:|---:|
| Qwen 3.8 27B | 18.313 | 59.621 | 71.045 | 97.831 | — | 130.56 |
| GLM 5.3 Flash | 12.388 | 117.543 | 140.097 | 160.339 | — | 136.32 |
| DeepSeek V4.1 Flash 1017 Interactive | 48.648 | 159.617 | 174.422 | 200.001 | — | 122.24 |
| DeepSeek V4.1 Flash 1017 | 80.515 | 197.862 | 271.096 | 288.438 | — | 123.52 |
| DeepSeek V4.1 Flash 1214 | 131.689 | 263.717 | 286.863 | 324.081 | — | 127.36 |
| Gemma 4 31B | 3.919 | — | — | — | 5.016 | — |
| GLM 5.3 | 36.761 | — | — | — | 38.273 | — |
| Sarvam 105B Conversations | 6.907 | 29.835 | 39.105 | — | 53.437 | — |
| Sarvam 105B | 14.464 | — | — | — | 206.614 | — |

All five complete versions played through in Chrome with zero observed buffering events or playback resets. The comparison videos are preserved unedited, including their mistakes. The incomplete Conversations run demonstrates why a fast first frame alone can be misleading.

### What the five complete lessons taught

| Author | What I saw and heard | Direction / image / region corrections |
|---|---|---:|
| DeepSeek Interactive | Best explanation of why plants need light, how water and carbon dioxide supply material, and why soil is not the sugar source. One missing-water comparison was ambiguous. The ending repeated itself and part of CO₂ appeared late. | 0 / 0 / 6 |
| Qwen | Got to an example quickly. It introduced a misleading “light-making” explanation, the CO₂ arrow was confusing and its worst board stayed still for 37.76 s after the final reveal. | 5 / 2 / 6 |
| GLM Flash | The story was easy to follow, but an arrow reversed the gas flow and the explanation oversimplified what roots take up. | 3 / 1 / 4 |
| DeepSeek 1017 | A sound progression overall. Repeated conclusions and isolated labels made the final explanation harder to follow. | 0 / 0 / 5 |
| DeepSeek 1214 | Longest wait. A placement instruction appeared as the words “middle right” on the board. The application's image correction instructions contributed to that fault. | 0 / 1 / 5 |

The educational comparison used the distinction between energy and material inputs in [OpenStax’s overview of photosynthesis](https://openstax.org/books/concepts-biology/pages/5-1-overview-of-photosynthesis). Its ranking reflects my judgment about factual clarity, a beginner's ability to follow the example, drawing accuracy, pacing and continuity. No student learning study was conducted. A region correction means revisiting which pixels belong to which cue. It does not imply generating another board.

**Failures.** Gemma produced unusable repeated wording in two plans. GLM 5.3 returned two truncated planning responses at 2,048 output tokens. The requests carried no application output-token limit. Sarvam 105B Conversations played an opening but later scene direction was unusable. Sarvam 105B hit the 180-second scene-request timeout. Uncertain paid requests were left alone. These observations apply to the particular trials, including the prompts and structured-output requirements used here.

### A separate test after changes

On the same photosynthesis question, DeepSeek Interactive took **7.812 s** to plan and **8.798 s** for opening direction, down from 48.648 s and 84.578 s. The first segment arrived at 44.810 s, Chrome started at **57.819 s** and the MP4 was ready at **91.336 s**. The 128.64-second video finished playback without a stall. Compared with its own original run, that is a **66.9% shorter wait for playback** and **54.3% less time to the MP4**. These observations combine changes to the instructions, reasoning settings and execution conditions. They do not isolate one cause. This follow-up did not repeat the full nine-model comparison.

The revised plant lesson still contained a closing question inconsistent with the script and an audible error around 54.35 s in “carbon dioxide.” I excluded it from the five selected lessons. The app now derives new handoff questions from the actual final spoken line, and the offline review flags uncertain speech timing. The speech check only identifies passages to inspect. It cannot certify pronunciation. A follow-up Qwen trial started at 76.348 s, completed at 104.632 s and ran 104.32 s. It did not displace Interactive as my choice.

## Five selected lessons

I chose topics that require different kinds of drawings. The lessons use one economic decision, a sound path, an anatomical route, a chart and an example with a change of one word. All five were fresh private generations using the Interactive author. They were made as improvements were being tested. They are a selected set, so their success rate cannot be used to predict the completion rate for a random prompt.

### Fresh generation, before editing

| Subject | First segment | Chrome playing | MP4 ready | Native seconds | Live dropped frames | Direction / image / region corrections |
|---|---:|---:|---:|---:|---:|---:|
| Opportunity cost | 48.078 | 57.454 | 87.299 | 108.16 | 4 | 1 / 0 / 3 |
| Echoes | 40.821 | 57.404 | 97.708 | 116.48 | 9 | 3 / 1 / 5 |
| Oxygen delivery | 33.996 | 85.406 | 115.664 | 117.76 | 7 | 2 / 1 / 6 |
| Weather and climate | 41.960 | 65.954 | 99.807 | 125.44 | 0 | 3 / 1 / 6 |
| Simile and metaphor | 63.604 | 73.484 | 100.324 | 126.08 | 1 | 1 / 1 / 5 |
| **Median** | **41.960** | **65.954** | **99.807** | **117.76** | **4** | |

Each successful live lesson reached the end in Chrome without a manual start, a playback reset or a recorded wait after playback began. There were 21 dropped frames out of 14,868 reported live. A dropped frame and a buffering pause measure different things.

**The 30–40 second playback target remains open.** The fastest successful start among these five was 57.404 s. The biology lesson illustrates the gap. Its first video segment arrived at 33.996 s but Chrome started at 85.406 s, a further 51.410 s. Counting the first file as playback would hide this delay.

Median planning took 8.076 s. The opening script and direction were released at 17.140 s. From release the opening board branch took a median 20.602 s and the concurrent voice branch took 3.142 s. The first scene's assets were ready at a median 35.711 s. The branches overlap. Medians from different jobs cannot be added to reconstruct an individual job. Subsequent encoding, publication and playback readiness vary with the order and speed of later scenes. Further tuning should measure that gap while preserving uninterrupted playback. These figures do not establish how much delay any single hosting service contributes.

### What changed in the delivered videos

- **Opportunity cost, economics.** A bicycle and a chess pawn make a choice easy to follow. Reversing the decision shows that the forgone alternative changes. A third choice tests whether the learner can apply that rule. The afternoon rectangle can look like a time split in one shot. I kept the original voice and added breathing room at natural pauses. This is my pick to show a first-time viewer.
- **Echoes, physics.** The same clap meets a nearby surface and a distant cliff. Two newly recorded lines make the 5 m and 50 m comparison explicit and answer the final prediction without introducing an unexplained 17 m cutoff. This is my pick for a demonstration of cause and effect.
- **Oxygen delivery, biology.** The diagrams follow a red blood cell and distinguish it from the oxygen that crosses a vessel wall. I rejected a separate trial with misleading blue blood. A replacement line explains why [oxygen diffuses into tissue](https://openstax.org/books/anatomy-and-physiology-2e/pages/22-4-gas-exchange). The [different red shades of blood](https://health.clevelandclinic.org/what-color-is-blood) are important here. A valve label is still farther from the heart than ideal.
- **Weather and climate.** The example uses an imaginary town. A corrected line makes clear that one cold day still counts toward the average. I rendered this lesson again with the original board pixels to keep the number and degree unit together and avoid revealing part of the climate caption early. The chart illustrates a trend. The marks do not represent individual measured years.
- **Simile and metaphor, language.** A busy classroom and a beehive stay in view as the comparison loses the word “like.” I cut one repeated spoken word at low-energy boundaries and preserved the next cue. I tested two new scene directions with the original recorded voice. The final cut uses two newly generated full boards that removed repeated captions and introduced a close-up of “is” when the distinction matters. The original third scene had only two active cues for five teaching moments. The revision has five. The time after its last reveal fell from 11.20 s to 6.92 s before duration adjustment. Part of the remaining time gives the listener a chance to answer a question.

I also set aside other experiments, including a garden diagram whose squares did not match the stated count and a short heat-transfer explanation. Giving the image model a numerical constraint still does not guarantee a correct diagram.

### What runs automatically

1. **Lesson planning.** The planner assigns the spoken steps once. Short, named lines carry the example, cause, effect and question through each independently directed scene. The prompts now ask for familiar starting points, literal subject structure, compatible scales and consistent quantities. On new plans, a closing question comes from the spoken line.
2. **Direction and speed.** Guided Interactive planning and script-bound layout turns use reasoning off. Factual review and script corrections retain their stage-specific settings. Bound drawing turns cannot replace the approved voice text. The voice rate is chosen once for the lesson. Independent board and speech work can still overlap.
3. **Drawing instructions.** In four saved scripts whose drawings missed an explanatory cue, the selected prompt named the required beat IDs in the design arrays. All four new trial directions included the missing IDs. Three passed the first layout check and one had a connector crossing a caption. This was a targeted direction test. It does not establish a general success rate.
4. **Single inscriptions.** A text-bearing card used to receive one implicit request to write inside the shape and a second explicit request to place the same caption below it. Version 5 binds an unambiguous inscription to its single caption. Unspecified handwriting lines become unlettered strokes with their original arrangement. Both revised boards were checked visually. A 62-board replay preserved every previous request byte. Projecting those same inputs under the new compiler changed four prompts, confined to the relevant language boards.
5. **Reveal timing.** Text uses the aligned speech timeline and original painted pixels. Local recovery groups split captions, subscripts, measurement units and letters over a colored fill. In a fixed 1080p inspection window on the enlarged “is,” ownership on the instant text cue improved from 564 to 2,296 of 2,296 dark pixels. The first temperature reading now keeps all 884 measured pixels on one cue. These are measurements of specific regions. They are not a video-wide accuracy score.
6. **Recovery and inspection.** A confirmed failed optional image edit can retain the verified original. Uncertain paid submissions remain protected. The offline comparison script now flags unexpected repeated speech, runs of interpolated word times and long holds for inspection. Flags do not trigger additional provider calls.

### What required an editor

The two-minute target is approximate in live generation. I reviewed the full narration and sampled frames across the complete timelines, with denser checks at suspect passages. I made the voice edits and selected the final boards privately. The user-facing generator does not automatically make these editorial judgments. The unedited model comparison and fresh build timings do not include the additional work.

All five final files have 120.000 s audio and video tracks. The export adjusts low-energy pauses and quiet scene endings, keeping sound and drawing time together. It preserves the H.264 packets that remain from each selected render. The weather and language scenes went through the renderer again before this step. Decoded audio correlation with the intended edited waveform was above 0.9999 on every export. This verifies the audio encode against its source. Factual accuracy required a separate review.

### Playback checks and reproducibility

The five final MP4s played to 120.00 s in the installed Chrome browser, with zero recorded buffering events and zero media errors. Chrome reported 8, 12, 5, 0 and 7 dropped frames respectively in the order of the table above. The clips play locally and require no API calls. Dropped frames depend on the machine and other work on it.

The private review folder contains a local player, five edited lessons and five original complete model trials. Open `index.html` from the extracted folder. The model table expands below the player. Select a model name to inspect its unedited video. The playback CSV includes the exported MP4 hashes. The model CSV includes the first direction request, the number of authoring requests and their summed durations. Concurrent request times overlap and can exceed the wall time.

I used an instrumented local Studio in installed Chrome running headlessly. Segment time is the first successful segment response observed by the browser. Playback time is its first `playing` event. The MP4 timestamp is the first observed completed job, with polling roughly every 0.87 s. The player recorded decoded audio, waits and resets. A decoder timestamp is not a measurement at the listener's speakers.

The read-only command `python -B -m scripts.compare_authoring --before <run-directory> --chrome <observer-directory>` summarizes saved private receipts, measurements and review offsets without generating video. Review offsets refer to the original unedited timeline. The Studio check covered type checking, the production build, 94 Studio tests and 44 control tests. The Python suite passed 1,440 tests, with one Starlette test-client deprecation warning. The public site and original Chalk AI were unchanged.
