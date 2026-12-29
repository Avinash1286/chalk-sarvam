# Private Chrome lesson benchmark

Run from the repository root using Python 3.12 with the locked development dependencies, Node 24, npm, Git and installed Google Chrome. Prepare Python with `uv sync --locked`. Use a clean committed checkout. The runner exports HEAD and installs its locked npm dependencies. Keep at least 3 GiB available and ports 3290 and 3291 idle. The Git push checks use separate ports 3390 and 3391. Keep those checks and other CPU-intensive work out of a benchmark to avoid skewing the measurements.

These commands list the test cases and planned image charges without reading credentials or launching anything.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python -B -m scripts.bench_suite languages
& $python -B -m scripts.bench_suite streaming
& $python -B -m pytest -q tests/test_bench_suite.py
```

The language suite has five 30-second lessons in Gujarati, Kannada, Malayalam, Punjabi and Odia. The streaming suite covers neurons and neural networks in English, photosynthesis in Hindi, an English pendulum lesson from three original PDF pages, fractions in Bengali and electricity in Tamil. The fractions lesson targets 30 seconds and the others target 60. All use high image quality and normal speaking pace.

## Running paid tests

Only run after approval. Check the rates below and put SARVAM_API_KEY and PRUNA_API_KEY in the ignored root `.env`. The example caps are for the **entire campaign across both commands**. Set them within your authorized budget. Include allowances for existing reservations. Only the isolated worker receives the provider keys.

```powershell
$cap = @("--campaign", "release", "--usd", "0.50", "--inr", "80", "--live")
& $python -B -m scripts.bench_suite languages @cap
& $python -B -m scripts.bench_suite streaming @cap
```

Each command starts anonymous loopback-only Convex and FastAPI with a temporary account. Each lesson gets a preloaded one-job worker, a new headless Chrome session, one Generate click, playback through the end, MP4 download and byte-range verification. The PDF uses one explicit analysis click. Ctrl+C shuts down the process trees owned by the runner. It does not cancel charges for requests already sent.

From a second terminal you can check current reservations with `python -B -m scripts.bench_suite status --campaign release` using the same virtual environment. Keep raw assets, logs, prompts and receipts private under `.local/benchmarks/release/`. Each case folder contains the worker's `run/lesson.mp4`, its private generation records, Chrome screenshots and `report.json` when available. Review `worker.log` and `chrome.log` on failure. Startup logs are in the campaign's `startup-*` folder.

The first failed case stops the command. A claimed case cannot run again within the campaign. Check the charge ledger and receipts before continuing. To run only remaining unclaimed cases, add for example `--only fractions electricity` to the streaming command. Changing campaign names starts a separate budget. Never use a new campaign to bypass an existing cap or replay a request with unknown billing status.

### Measure one lesson on an existing local worker

Use `node scripts/studio.mjs --stream-benchmark --live --screenshots` only with permission for a fresh generation. This uses the running worker's billing controls, independently of the campaign ledger. Set `CHECK_ORIGIN` to the local Studio URL such as `http://127.0.0.1:8793`, supply the temporary login through `CHECK_USERNAME` and `CHECK_PASSWORD`, and set `CHECK_TOPICS` to a JSON array of one question. Use a new lowercase slug in `CHECK_RUN`. The account must have generation enabled, Inkling 2 Small selected, high image quality and normal narration speed. Chrome requests a one-minute English lesson, then signs out. If a run stops, inspect receipts before authorizing another attempt.

Open `.local/stream-checks/<slug>/report.json`. In `lessons[0]`, `progress` records observed segment counts and the server's playable flag. `streamMarksMs` measures publication, manifest, contiguous browser buffer, approval, play request and first playback from the same click. A network stall that the buffer absorbs is separate from a playback wait. `smoothUnder40s` requires uninterrupted automatic 1080p playback with decoded audio and an observed running job after playback started. A completed measurement can miss this target. Omit `--screenshots` to skip the separate MP4 scene review. Chrome suppresses speaker output during this check.

## Reading results

`languages.json` and `streaming.json` record each tested revision. The command exits successfully for completed, verified measurements even when timing goals are missed. Report the measured numbers and failures. Times run from the Generate click. PDF upload through concept readiness is a separate interval. Completion is when Chrome observes the published MP4. First playback is Chrome's first playing event with automatic unmuted playback, decoded audio and an earlier HLS segment. It does not measure the speakers. The report includes every post-start waiting event and a separate count over 250 ms.

The `progressiveStarts` count requires a verified lesson and a browser observation that the job was still running after playback began. HLS by itself does not demonstrate overlap. The summary tracks median time below 20 seconds, individual starts below 20 seconds, worst time below 30 seconds, 100% verified completions, zero waits, 1920×1080 output, a single playing media element and fewer than 5% extra image submissions per planned board. A full set is required for the automated goals. Direction corrections are counted separately. The browser download hash must match both the local MP4 and the renderer's verification record. Provider POST intervals measure the response to that request. For Pruna inspect `run/assets/s*/image/receipt.json` for polling and delivery time.

Watch each entire recording with sound, verify the narration and diagram against the concept, and check for repeated audio. Scientific errors and duplicated speech remain unknown until review. Save a case-local `review.json` with the full `downloadSha256` from that case, boolean `reviewedFullLesson` and measured integer counts `scientificErrors` and `duplicateAudioEvents`. Run `python -B -m scripts.bench_suite report --campaign release` to recompute from saved evidence without paid calls. An edited MP4 or mismatched review hash invalidates the review.

## Cost accounting

The private SQLite ledger reserves millionths of each currency before each billable HTTP POST using atomic transactions. Incomplete responses retain their holds. The ledger excludes credentials, prompts and response bodies. Estimated spend includes unresolved holds. Check actual billing with the providers.

- [Pruna P-Image-2](https://docs.api.pruna.ai/guides/models/p-image-2) lists USD 0.014 per 1536×864 quality PNG with prompt enhancement. Ten language boards and seventeen streaming boards total USD 0.378.
- [Sarvam pay-as-you-go](https://www.sarvam.ai/api-pricing) lists INR 2 per 1,000 Bulbul v4 Flash characters and INR 0.49 per minute of Saaras audio. The guard counts UTF-16 units and rounds mono PCM16 request length including multipart overhead up to seconds.
- [Sarvam 105B](https://docs.sarvam.ai/api/token-factory/models/sarvam-105b) has a 128K context window. Each call initially reserves INR 3.2768 at the full output rate and reconciles valid usage at INR 10 per million input tokens and INR 25 per million output tokens. Cached-input discounts are excluded.
- The embedded PDF text needs no scan processing. Unpriced provider operations are blocked. The guard applies to this single-user benchmark. It cannot account for other processes using the same provider balances.
