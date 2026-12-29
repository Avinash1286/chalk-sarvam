# Learning in eleven languages

Private Studio accepts English, Hindi, Bengali, Marathi, Tamil, Telugu, Gujarati, Kannada, Malayalam, Punjabi and Odia. Choose a lesson language before generating. [Live tutor](STUDIO.md#ask-chalk-on-the-live-board) and Teach back use the lesson language for voice input, replies, drawing labels and feedback. You can also type a question in another language. Inkling 2 Small on Cerebras generates the replies and feedback. Sarvam transcribes speech and narrates answers.

Practice translation keeps the original answer keys, page citations and quantities. Switch back to the source to check a term. A translation that fails verification leaves the original card available. An incomplete tutor assessment does not count as a successful attempt. The public site's language selector does not authorize a generation request.

## Five additional languages in Chrome

Two fresh runs of the same five 30-second prompts, each with two quality boards, local workers and real provider calls. After the first pass we adjusted language-specific pacing, the speaker for Punjabi, and the explanations and diagrams requested for science topics. Each row reports the revised run. Times are in seconds from Generate except for the video length. See [the measurement method](scripts/BENCHMARK.md).

| Lesson | First HLS | Playing | MP4 ready | Length | Dropped frames | Extra script / image requests |
|---|---:|---:|---:|---:|---:|---:|
| Gujarati · refraction | 13.83 | 16.05 | 24.15 | 26.97 | 1/675 | 1/0 |
| Kannada · blue sky | 13.83 | 16.04 | 23.96 | 28.57 | 0/715 | 1/0 |
| Malayalam · rain | 15.36 | 18.17 | 25.42 | 25.37 | 4/635 | 1/0 |
| Punjabi · shadows | 14.29 | 16.49 | 23.26 | 24.51 | 6/613 | 0/0 |
| Odia · water transport | 17.28 | 19.04 | 27.95 | 32.32 | 1/809 | 1/0 |

All ten lessons started progressively, reached the end without post-start waits and verified the downloaded 1080p MP4. Median start moved from 16.634 to 16.486 seconds and the worst from 19.103 to 19.044. These are individual trials, too few to infer a speed improvement. The first pass needed three additional script requests and the second four. Neither needed an extra board. The two passes together accounted for an estimated ₹10.40 and $0.28, excluding separate tutor and practice checks.

## What still needs review

Listening and sampling the visuals uncovered issues that a playback test cannot detect. These recordings are private test material. None has a formal educational sign-off.

- Gujarati now explains refraction more consistently, but the pencil still appears straight in the first view. The back projection and lettering need work.
- Kannada explains wavelength and scattering. The 38.44-second original is now 28.57 seconds. A wave inset arrives late and a label repeats.
- Malayalam now explains condensation and collisions. The large drop is drawn late and the updraft is missing.
- Punjabi slowed from roughly 206 to 179 words per minute. The hand pose still changes with distance and the rays need to meet the shadow edges.
- Odia follows water from the tree into a leaf. The evaporation diagram arrives late and the blue dots can be confused with liquid drops.

Generated lettering across these scripts can differ from the requested text. Check labels, geometry, timing and pronunciation with a fluent subject reviewer before publishing a lesson.
