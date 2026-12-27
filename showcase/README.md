# Public gallery

[Open the live gallery](https://chalk-sarvam.vercel.app/) or [watch a lesson](https://chalk-sarvam.vercel.app/lesson/blue-sky). Search by title, subject or language. Select a drawing to play the lesson, use the player's CC control for captions or choose a line of the transcript to replay that explanation. The Share button copies a direct link.

The standalone React app reads only a public catalog on the same origin. Both prompt boxes preview 14 languages. [New chat](https://chalk-sarvam.vercel.app/#ask) shows matching recordings for six of them. Assamese, Gujarati, Kannada, Malayalam, Nepali, Odia, Punjabi and Urdu have localized prompts only. The page keeps drafts in memory and displays a notice for Enter, Generate and the microphone. The site has no account, worker or generation endpoints. Its permissions policy blocks microphone access. Only publish lessons intended for anyone to watch, save and share.

## Practice

Select **Practice** above the player. Answer two questions in the lesson language and use Replay to revisit the explanation. Results let you retry only missed items. Once both are correct, the lesson card shows a check until you reload or leave the page. Closing and reopening the panel preserves the current round while the lesson stays open. No answers are stored on a server.

[practice.json](practice.json) contains editorial questions for each public lesson. Each answer index starts at zero. The inclusive `from` and `to` indexes reference entries in `captions_ms` from [lessons.json](lessons.json). The packager resolves those to start and end milliseconds before writing the public catalog. When replacing a movie, review the questions against its narration and confirm that every range still plays the explanation. The player reuses the existing video and cancels a timed replay when you pause, seek, switch questions or close the panel. The transcript still plays continuously from the selected line.

## Build and check

Use Node 24, Python 3.12, uv and Chrome. Place the exact MP4s in [lessons.json](lessons.json) relative to the ignored `outputs/` folder. The list defines the display names, native captions in milliseconds and poster frames. Only the first scene of the Hindi example is published.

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
