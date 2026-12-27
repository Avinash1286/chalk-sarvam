# Worker and file retention

Studio stores the library, recovery bundles and published movies in Convex. Each generation worker also keeps private prompts, provider responses, speech, drawings, caches and movie files on its own disk. Deleting a chat revokes access and schedules removal of its linked Convex files. The worker files have a separate cleanup step.

## Voice questions

Studio sends a short recording to the gateway when recording stops or reaches 25 seconds. Cancel during recording to discard it locally. The gateway strips WAV metadata and temporarily queues the audio in Convex. One worker claims it and deletes the stored clip in the same transaction. The worker checks the audio digest and sends the clip to Saaras once. Chalk does not write these microphone recordings to the worker's lesson directory.

Unclaimed requests expire after six seconds. The worker has 17 seconds from claim to return a transcript. The owner can fetch a successful transcript for 60 seconds. A scheduled sweep every 30 seconds removes expired content in bounded batches, so physical cleanup can take longer under load. It keeps the owner, language and request digests for another 24 hours to prevent duplicate charges. These rules cover Chalk's application records. Provider retention and infrastructure backups are separate.

Sending the edited question as a lesson creates a separate private lesson record covered by the normal library and worker rules.

## Inspect before removing data

On each worker, stop local writers and use the project root and worker configuration for the deployment that owns the files. The following command previews eligible runs. It queries Convex with the worker credential and makes no provider requests.

```sh
uv run --frozen python -m chalk.retention
```

The default threshold is seven days. Set `--days` to an integer of at least one day. To inspect one generation, add `--job` followed by the 32-character job ID. The JSON report shows an eligible count and payload bytes, plus retained and protected counts. It omits IDs, topics and paths. No timer removes worker files by default.

After reviewing the preview, repeat the same command with `--apply` to **permanently remove** those eligible local payloads. The command checks eligibility again. Existing Studio playback stays available for complete jobs, but the local files can no longer be used for editing or offline replay. Keep backups and exported copies under a separate access and retention policy.

## What stays on disk

- The command considers only `runs/generated-<job-id>/`. Convex must confirm the same generation is complete or cancelled. Both its final update and local data must be old enough. Other job states and unknown IDs stay on disk. A failed control request stops the scan.
- Every recorded operation must have a complete receipt. The tool checks the hashes of remaining request and response payloads, including uploaded audio and accepted drawings. Missing or unsettled receipts, active locks, linked files, unexpected content and changed payloads protect the run. A protected run causes a nonzero exit. Inspect uncertain operations privately with the provider before doing anything that could incur another charge.
- The command keeps the run and operation directories, lock files and original `receipt.json` records indefinitely. Those small, private records preserve the claims against repeated submissions and include request and response hashes and accepted prediction IDs. Keep them restricted to worker operators. The Convex job and cancellation records continue to protect the original idempotency key.
- Files are removed individually under the worker locks. A crash or I/O error can leave a partly cleaned directory. Preview it again after the age threshold, then reapply. Reusing a run ID or deleting its receipts to retry generation can cause duplicate charges.

For provider interruptions and failed jobs, follow [Studio recovery](STUDIO.md#recover-an-interrupted-lesson).

## Unattached files in Convex

A worker or gateway can stop between uploading an object and saving its file reference. Only enable the following sweep on a **dedicated Chalk deployment** where every retained file has a row in the `files` table. It cannot recognize files owned by a different application.

1. Verify the selected Convex deployment. Run `npx convex run storage:audit '{}'` to preview counts and bytes in the next batch. It changes neither files nor the cursor. It covers at most 64 objects.
2. After confirming the storage is dedicated and reviewing the policy, opt in by setting `CHALK_DEDICATED_STORAGE=1` in that Convex deployment. The default is off. Set it to `0` to suspend the sweep.
3. Every five minutes an enabled sweep considers up to 64 uploads strictly older than 24 hours. It checks the storage binding and deletes only unattached objects in one transaction. The cursor advances through a fixed time range before opening the next range. If a late publication wins the transaction, the file remains. If cleanup wins, the missing object cannot be published.

User-requested deletion follows its own path. It immediately fences access and schedules batches of up to 16 linked files for removal. Completed lessons stay available until their owner deletes them. Session expiry is independent. Every five minutes a separate task removes up to 128 expired credentials, and every read enforces expiry immediately.

## PDF study material

A private document links its original, local text and analysis in Convex. The analysis includes page text, OCR locations where available, the outline and generated practice questions. Deleting the document revokes its read access and unlinks the analysis. Delete the resulting lessons separately if they contain sensitive material. Follow the worker cleanup instructions above for lesson files. A tutor question can send excerpts to Sarvam, and lesson generation can send details to Pruna. Local deletion cannot change those services' retention policies. The public study guide uses a separately prepared companion PDF.
