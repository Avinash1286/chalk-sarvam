# Public lesson preview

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
