# Private streaming preview

For the full chat workspace, gallery and preferences, see [Studio](STUDIO.md).

The gateway, Convex and the worker run as separate processes. Convex owns the queue, leases, job state, input file, published segments and completed movie. The browser sees same-origin URLs from FastAPI. The API can start a fresh lesson or render an existing set of scenes without contacting a provider.

## Local setup

Use Python 3.12, uv, Node 24 and npm. Use a clean checkout without existing Convex deployment overrides. The commands below use PowerShell. The first startup may need to download the native Convex binary. The browser uses the copy of HLS.js installed by npm.

**Terminal 1** starts a separate local database on ports 3290 and 3291. Leave this process running.

```powershell
uv sync --locked
npm ci
$env:CONVEX_AGENT_MODE = "anonymous"
npm run convex
```

Wait for the CLI to print that functions are ready. The CLI writes its local selection to .env.local. The integration run used local backend build `precompiled-2026-12-21-26984c6`. To request that build explicitly, append `-- --local-backend-version precompiled-2026-12-21-26984c6` to the npm command.

**Terminal 2** creates three random secrets in the ignored .env.stage4 file and configures the two service secrets through the CLI's standard input. This helper checks the local deployment identity first and never configures a cloud project. Keep the generated file to preserve access to existing lessons.

```powershell
uv run --frozen python scripts/local.py
uv run --frozen uvicorn chalk.gateway:create_app --factory --host 127.0.0.1 --port 8793 --no-access-log --no-proxy-headers
```

**Terminal 3** starts a warm, single-job worker. Add `--once` to stop after one job. Choose `--threads` to set H.264 thread count, default 2.

```powershell
uv run --frozen python -m chalk.worker
```

**Terminal 4** starts playback for a saved lesson. Replace `sky-01` with a run that completed [asset generation](README.md#create-the-illustrated-scenes). Include `--reviewed` to use its previously rendered assignment.json. Otherwise, the worker maps the graphics locally.

```powershell
uv run --frozen python -m chalk.studio replay --run-id sky-01 --key sky-preview-1
```

The command prints a lesson ID and opens a one-time link in your default browser. If the browser blocks audio, click **Play with sound**. Reuse the same key and source to get the same job. A different lesson or changed input needs a new key. If you close the tab, the worker continues. Reopen it with `uv run --frozen python -m chalk.studio watch YOUR_JOB_ID`.

### New lessons with providers

Generation is disabled by default. To enable it, set `CHALK_ENABLE_PAID=1` for both gateway and worker. Set `SARVAM_API_KEY` and `PRUNA_API_KEY` in the worker's private `.env` or process environment. Add `CEREBRAS_API_KEY` there to use a [Cerebras explainer model](STUDIO.md#explainer-model). Restart both processes. The following command prompts for a topic, spends credits and opens the viewer. Append `--model gpt-oss-120b` to use Cerebras.

```powershell
uv run --frozen python -m chalk.studio generate --key unique-lesson-1 --seconds 60
```

After planning, the worker directs independent scenes in parallel. Each approved direction releases its own Bulbul narration and Pruna drawing together. Saaras times the spoken words as soon as the recording is available. The opening no longer waits for all narration. Keep the private receipts and inputs in `runs/generated-<id>/` and follow the [retention guide](RETENTION.md).

## HTTP interface

Use `Authorization: Bearer <CHALK_API_TOKEN>` on the server side. Studio uses its own authenticated browser session. Both creation routes require an `Idempotency-Key` header. A matching job belongs to the same token. A different token has a different private library. Replacing a token changes which jobs are accessible.

| Request | Result |
|---|---|
| GET /v1/auth/config | Studio sign-in mode, either local or cognito. |
| GET /v1/auth/start, /v1/auth/callback, /v1/auth/logout | Hosted mode only. Begin managed sign-in, exchange the one-time code, or redirect to Cognito sign-out after deleting the Studio session. |
| POST, GET or DELETE /v1/session | Sign in with a local account (POST only in local mode), read the current user, catalog and preferences, or revoke browser credentials. |
| GET or PUT /v1/settings | Read or replace per-account settings with an optimistic revision. |
| GET /v1/jobs | Newest private lessons first. Follow the returned cursor until null. |
| POST /v1/jobs/render | Private application/zip bundle, at most 256 MiB. Returns 202 with id and status. |
| POST /v1/dictation | Short mono PCM16 WAV at 16 kHz. Send Content-Type audio/wav, X-Chalk-Request studio-v1, X-Chalk-Language and an Idempotency-Key. Returns JSON with an editable transcript. Requires explicit provider enablement. |
| POST /v1/jobs/generate | JSON with topic, seconds, pace and optional model, language, voice and quality. Use a `model` ID from the session catalog. Language defaults to en-IN. Omit the voice to use that language’s default. The session catalog lists valid pairs. Requires explicit provider enablement. |
| GET /v1/jobs/{id} | State, attempt, measured duration, ordered segment durations, times and failure code. |
| POST /v1/jobs/{id}/resume | Requeue a failed render with reusable inputs using an Idempotency-Key. Requires the owner. |
| GET /v1/jobs/{id}/poster.jpg | Read the authenticated gallery thumbnail if hasPoster is true. |
| POST /v1/jobs/{id}/tickets | Relative viewing path valid for one use within 60 seconds. |
| GET /v1/jobs/{id}/index.m3u8 | EVENT playlist. Returns 425 until the first segment is ready. |
| GET /v1/jobs/{id}/segments/{n}.ts | Verified MPEG-TS bytes for a published segment. |
| GET or HEAD /v1/jobs/{id}/lesson.mp4 | Completed file with byte ranges, 206 and 416 responses. |
| DELETE /v1/jobs/{id} | Cancels work and revokes further media access. A scheduled task removes the stored files in bounded batches. An idempotency tombstone remains. |

Any gateway replica can redeem a valid ticket once and set a one-hour, read-only HttpOnly cookie scoped to the selected lesson. Convex checks the job owner, session kind and expiry and consumes tickets atomically. Deleting the lesson revokes access. Keep access logs disabled for one-time links and sign-in callbacks. The gateway and worker use separate secrets for Convex HTTP actions. Treat the local machine and ZIP as private. See [hosted sign-in](HOSTING.md) for deployment boundaries.

## Streaming and failure recovery

- A scheduled mutation makes the job available. An atomic claim grants a 45-second lease. Heartbeats extend the deadline. A scheduled watchdog and a bounded recovery cron reclaim expired render jobs with up to three total attempts.
- The worker refreshes its lease before planning, checks again after planning and shares a recent lease across simultaneous provider calls. Paid submissions use a 250 ms freshness window. During a video job, the worker renews its lease every nine seconds independently of the model. Token Factory and Cerebras chat calls can wait for a slow first token or a long answer without a read or total time limit. Losing the lease closes the job's model connections, including a socket waiting for response headers. A lost lease never authorizes resubmission.
- Video generation leaves token limits to the provider. If a model reports `length` at the end of a complete JSON object, the worker checks the full answer against the usual content and scene requirements. A cut-off object, refusal or missing stream terminator cannot pass as a lesson. Existing paid scene receipts retain their original parsing rules on replay.
- A healthy queued or processing image keeps its prediction ID while polling continues. Repeated status-service errors are handled separately. An interrupted optional visual measurement can use the locally verified map without purchasing a duplicate request.
- Live Tutor keeps the stream open between completed drawing and speech events. The worker sends a private heartbeat during quiet intervals. Cancellation and provider inactivity handling remain active. Studio also retries transient status reads for pending paths and PDF analysis without repeating their submissions.
- For a saved lesson, the worker verifies the ZIP structure and hashes before rendering. A replacement worker downloads the same bundle from Convex, rerenders from frame zero and checks already published segment hashes. It cannot replace published bytes. Keep worker codec versions and thread settings identical.
- For new lessons the initial start announces an estimated duration and empty scene boundaries. The worker verifies each board, its exact speech, word times and image hashes independently. Each scene begins on a new HLS segment. Its first segment records the measured cut in milliseconds. Convex appends cuts in order and exposes only available scene context.
- As soon as the final board commits the worker uploads a verified checkpoint and confirms the sample-derived boundaries. Convex preserves the playlist and rejects changes to published cuts. A replacement worker with this checkpoint can reproduce the approved stream without contacting providers.
- An interrupted provider stage or missing checkpoint requires [receipt inspection and recovery](STUDIO.md). The operator can attach verified inputs to a failed job, even if it already had a preview. Only the owner can resume it. Cancellation revokes publication immediately. A provider may still bill an operation already in flight.
- Studio opens an eligible growing playlist once two segments are visible, with a 2.7 s maximum delay after the first when the asset checkpoint is already available. This avoids a full playlist polling interval on fast jobs. Fetching the playlist does not start playback. The player checks how much contiguous media the browser has actually buffered.
- The incremental encoder runs up to two independent scene encodes. A later clip can finish early but stays private until all preceding clips pass. Publication holds at most two pending transfers. Interrupted submissions are never blindly repeated.
- The scene encoder writes H.264 at 1080p25 with a 75-frame GOP. Each mono 24 kHz PCM scene is padded to a multiple of 16 frames. This aligns both AAC and video. Each verified scene produces segments of at most three seconds, including short final segments. The publisher orders clips and maintains continuous transport timestamps. Final MP4 delivery reuses the same compressed video and audio packets, verifies their bitstream hashes and decodes the result to check the clock. Historical pre-storyboard bundles retain their original continuous encoder.
- New jobs preload the first published segments. The worker's [playback forecast](chalk/playback.py) compares the duration already available with the work remaining on each later scene. A short first scene alone cannot authorize autoplay while the next board is awaiting input. An authenticated, lease-bound `playable` mutation releases playback. Retry clears this permission. Completion always releases playback. The browser still checks the real contiguous buffer.
- The player starts at the beginning. Studio can start a first attempt with six seconds buffered when all inputs are saved and it has observed at least two publication intervals covering six or more seconds of new media. The latest interval and the average must each cost at most 90% of the corresponding playback time. If only the average passes and the duration is known, Studio requires at least nine seconds buffered and accounts for any larger projected shortfall at the latest rate, allowing for time already spent fetching. This observation expires after three seconds. Native HLS, slower average rates and resumed jobs retain a ten-second reserve plus any projected shortfall, capped at the lesson length. A replacement must demonstrate new progress after the retained prefix. The active HLS stream remains attached through completion. Later visits use the MP4. The gateway verifies the MP4 before caching it on temporary disk and checks access for every range request.

## Reproduce the checks

Run the control check only with an idle isolated queue and no worker polling it. It deliberately expires a real lease, which takes about a minute. No provider calls are made. Use Chrome for the full playback check, with the worker and gateway running again. The browser check submits a new replay, follows it until playback ends, verifies byte ranges and prints JSON. The exported archive is private. Choose a fresh output path each time.

```powershell
npm run check
uv run --frozen python -m pytest -q
uv run --frozen python -m scripts.check_control
# Start the worker again before the browser check.
uv run --frozen python -m chalk.studio export --run-id sky-01 --output runs/sky-01/test.zip
node scripts/playback.mjs runs/sky-01/test.zip
```

See [the measured local results](IMPLEMENTATION_STATUS.md#stage-4--fastapi-convex-and-progressive-playback).
