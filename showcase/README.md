# Public gallery

[Open the live gallery](https://chalk-sarvam.vercel.app/) or [watch a lesson](https://chalk-sarvam.vercel.app/lesson/blue-sky). Search by title, subject or language. Select a drawing to play the lesson, use the player's CC control for captions or choose a line of the transcript to replay that explanation. The Share button copies a direct link.

The standalone React app reads only a public catalog on the same origin. Both prompt boxes preview 14 languages. [New chat](https://chalk-sarvam.vercel.app/#ask) shows matching recordings for six of them. Assamese, Gujarati, Kannada, Malayalam, Nepali, Odia, Punjabi and Urdu have localized prompts only. The page keeps drafts in memory and displays a notice for Enter, Generate and the microphone. The site has no account, worker or generation endpoints. Its permissions policy blocks microphone access. Only publish lessons intended for anyone to watch, save and share.

## Explore Chalk

[Try the guided preview](https://chalk-sarvam.vercel.app/lesson/neurons#explore) in English or Hindi. Pick a topic from the sample notes, trace a signal on the recording’s diagram, explore a prepared tutor answer, then explain the process yourself and compare it with three key ideas. Progress reflects actions in this preview and the learner’s own checkmarks. Leaving the preview or reloading clears them. The site never records your voice, uploads answers or runs inference.

The diagram uses the approved neuron poster at frame 519. Recheck the three markers in [explore.css](gallery/explore.css) if the poster changes. The Chrome check exercises the complete roadmap with keyboard and pointer inputs, switches languages mid-activity and verifies the reset.

## Study notes

[How Neurons Communicate](https://chalk-sarvam.vercel.app/lesson/neurons#notes) pairs a curated two-page English PDF with four timestamped concepts. The guide labels are available in English and Hindi. Each jump uses the lesson's existing player. The recording predates the PDF. The static build verifies the file hash in `gallery/vite.config.ts` and copies just that example. Keep uploaded PDFs and private analysis outside the public directory.

## Practice

Select **Practice** above the player. Answer two questions in the lesson language and use Replay to revisit the explanation. Results let you retry only missed items. Once both are correct, the lesson card shows a check until you reload or leave the page. Closing and reopening the panel preserves the current round while the lesson stays open. No answers are stored on a server.

[practice.json](practice.json) contains editorial questions for each public lesson. Each answer index starts at zero. The inclusive `from` and `to` indexes reference entries in `captions_ms` from [lessons.json](lessons.json). The packager resolves those to start and end milliseconds before writing the public catalog. When replacing a movie, review the questions against its narration and confirm that every range still plays the explanation. The player reuses the existing video and cancels a timed replay when you pause, seek, switch questions or close the panel. The transcript still plays continuously from the selected line.

## Bilingual study

Use the **English** or **हिन्दी** button beside Practice to switch subtitles, questions and feedback together. Open Transcript for both versions of each line. Selecting either line plays the same moment. Switching back preserves the current answer and score. The MP4 download contains the original board and narration. The website loads optional subtitles from a separate WebVTT file.

The static build uses [translations.json](translations.json) and works offline. It derives both caption tracks from the same timings and uses one answer key. A source hash ties each translation to its original language, timed captions and practice questions. Review the translation again whenever those inputs change.

To prepare new copy, run `uv run --frozen python -m showcase.translate` to count source characters without sending a request. For a paid draft, set `SARVAM_API_KEY` privately and add `--max-characters N`, replacing N with your approved character budget. The cap applies to the full input before cache hits. [Sarvam Translate](https://docs.sarvam.ai/api-reference/text/translate-text) processes each caption, question, choice and explanation separately. The tool saves the draft and request receipts under the ignored `runs/gallery-translation/` directory. It reuses completed results and stops on uncertain results.

Compare the draft against the source for technical meaning, natural phrasing, answer order and reading time before copying edited text into the public manifest. Translations can include stray commentary or incorrect terminology. Keep the receipts private. Neither building nor visiting the gallery calls Sarvam.

## Build and check

Use Node 24, Python 3.12, uv and Chrome. Include the reviewed 15-second preview linked below under `outputs/checkpoint/`. Place the exact MP4s in [lessons.json](lessons.json) relative to the ignored `outputs/` folder. The list defines the display names, native captions in milliseconds and poster frames. Only the first scene of the Hindi example is published.

~~~sh
npm ci
uv sync --locked
npm run build:gallery
npm run test:gallery -- --screenshots
~~~

The build verifies source hashes and validates tracks and captions before writing the catalog. Without the source movies, run `npm run build:gallery-ui` to check the frontend and test playback against the live site. The UI-only build has no movies and must not be deployed.

~~~sh
node showcase/gallery-check.mjs https://chalk-sarvam.vercel.app
~~~

## Publish

For the launch page, set `VITE_SHOWCASE_DEMO=1` **before** building. The poster opens the Hindi demo with English subtitles. Only the poster loads until the visitor presses play. Set `VITE_JUDGE_URL` to the HTTPS sign-in page of a separate, access-controlled Studio to show **Judge sign in**. Leave it unset to hide the link. Everyone can read the URL, so never include credentials or tokens. The static gallery has no generation endpoint. Studio must enforce authentication independently.

Use this PowerShell release sequence with the reviewed film in the ignored `outputs/launch` folder. Omit the judge URL line if the private Studio is offline. The optional tour pack also requires the three recordings described below.

~~~powershell
$env:VITE_SHOWCASE_DEMO = '1'
$env:VITE_JUDGE_URL = 'https://studio.example.org/'
$env:VITE_JUDGE_END = '2027-01-05T16:55:00Z'
npm run build:gallery
uv run --frozen python showcase/tourpack.py
ffmpeg -v error -y -ss 3.15 -i outputs/launch/Chalk-AI-Sarvam-Hindi.mp4 -frames:v 1 -vf scale=1280:720:flags=lanczos -q:v 2 outputs/launch/demo-cover.jpg
ffmpeg -v error -y -i outputs/launch/Chalk-AI-Sarvam-Hindi.mp4 -map 0:s:0 -c:s webvtt outputs/launch/demo.vtt
Copy-Item outputs/launch/Chalk-AI-Sarvam-Hindi.mp4 showcase/gallery-dist/demo.mp4
Copy-Item outputs/launch/demo-cover.jpg,outputs/launch/demo.vtt showcase/gallery-dist/
npm run test:gallery -- --screenshots
~~~

Replace the example HTTPS origin with your Studio URL. The optional VITE_JUDGE_END value uses UTC with whole seconds and a trailing Z. Set it to the end of the judging window to hide the link even on open pages. Without an end time the link remains visible. The browser clock controls visibility only. Enforce the actual deadline on the server as well.

Verify the sign-in destination separately in a private browser. The gallery check tests playback, captions, closing the player, navigation and public request isolation without visiting the sign-in page. Without the optional launch flag, the existing lesson preview and guided activity still work.

The release also offers a [90-second walkthrough](https://chalk-sarvam.vercel.app/demo/Chalk-AI-Guided-Tour.mp4) and two short clips, [Trace the signal](https://chalk-sarvam.vercel.app/demo/Chalk-AI-Trace-the-Signal.mp4) and [Calcium](https://chalk-sarvam.vercel.app/demo/Chalk-AI-Calcium.mp4). These are recordings of public examples. All activities in Explore work independently of the three videos.

To include the approved walkthroughs in a release, keep the three MP4s in the ignored `outputs/jury28/` folder, run `uv run --frozen python showcase/tourpack.py` **after** the full gallery build and repeat the gallery checks. The script verifies all three SHA-256 digests before copying any recording to `demo/`. Rebuilding the gallery clears this folder. Do not publish other output directories.

Deploy only the contents of `showcase/gallery-dist` to the standalone Vercel project `chalk-sarvam`. The build copies [vercel.json](gallery/public/vercel.json) for direct lesson routes and security headers. Keep the repository root, Studio, private libraries and source media directories out of the upload. After publishing, repeat the HTTPS check above.

## Standalone 15-second preview

This standalone page plays the 15-second whiteboard excerpt about blue skies. It includes English captions, a transcript, a brief description of the drawing and a link to the Chrome measurements. The demo has no account access or generation endpoints.

Download [the public checkpoint demo](https://drive.google.com/file/d/1MichEs5SUhDemVTjlgQHoR3wZP_-l6Wt/view) and save the original file as `outputs/checkpoint/Chalk-AI-Sarvam-Demo.mp4` under the repository root. The build checks the reviewed clip's SHA-256, copies the original bytes and extracts the poster from second 13.

Run these commands from the repository root using Python 3.12, uv, Node 24, npm and installed Google Chrome.

```sh
uv sync --locked
npm ci
uv run --frozen python showcase/build.py
node showcase/check.mjs
uv run --frozen python -m http.server 8180 --bind 127.0.0.1 --directory showcase/dist
```

Open [the preview](http://127.0.0.1:8180/). Add `--screenshots` to the check command to save browser snapshots under `showcase/.checks/`. The check covers four viewport widths, native caption loading, playback controls, one complete playthrough, replay and network isolation.

For a static host, publish **only** `showcase/dist`. Keep both `outputs/` and the repository root private on the publishing machine. The dist directory contains exactly seven public files. The page needs no server process beyond static file delivery, API keys, cookies or environment settings.
