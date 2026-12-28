# Recording the guided example

The [90-second product tour](https://chalk-sarvam.vercel.app/demo/Chalk-AI-Guided-Tour.mp4) and the 15-second [signal](https://chalk-sarvam.vercel.app/demo/Chalk-AI-Trace-the-Signal.mp4) and [calcium](https://chalk-sarvam.vercel.app/demo/Chalk-AI-Calcium.mp4) clips use the public neuron movie and the guided gallery. Captions explain what changes. Tutor shots are identified as prepared examples.

## Produce a local cut

Use Node 24, the repository's locked npm dependencies, installed Chrome, FFmpeg with libx264 and ffprobe. Prepare the [full public gallery](../../showcase/README.md) with the approved media. Run these steps from the repository root. The recording and encoding commands write to `outputs/jury28`. Move any previous local edits you want to keep before recording.

```sh
node scripts/tour/capture.mjs
node scripts/tour/compose.mjs
node scripts/tour/encode.mjs
node scripts/tour/check.mjs
```

[The story](story.mjs) pairs the output timeline with screenshots or times in the source recording. The capture step exercises the actual guided flow in Chrome. Composition keeps captions clear of the lesson drawing. The encoder combines the visual cuts with narration from the existing recording. Check playback and inspect the result visually before releasing it.

The site uses an explicit [recording allowlist](../../showcase/tourpack.py). A new local encode may have different bytes. The packager refuses unknown hashes so that a new edit cannot silently replace a reviewed movie. No personal Studio, microphone capture or provider credentials are needed.
