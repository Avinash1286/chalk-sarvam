# Chalk AI public gallery

Stage 9 adds a [public gallery](https://chalk-sarvam.vercel.app/) alongside the private Studio. See the [public release guide](showcase/README.md) for the separate static build, media checks and deployment. This release does not change the private API.

## Private Studio 0.8.0

**Learn a New Skill** · [Watch the 15-second demonstration](https://drive.google.com/file/d/1MichEs5SUhDemVTjlgQHoR3wZP_-l6Wt/view) · [Run Studio](STUDIO.md)

Ask a question, choose a voice and a length, and start watching while the rest of the lesson is drawn. Open the same lesson later in the gallery or download the finished 1080p video.

## Changes for learners

- Choose English, Hindi, Bengali, Marathi, Tamil or Telugu. Dictate a question, edit the transcript and choose when to generate. The lesson uses a compatible voice, native script on the board and timings measured from that narration.

- Studio keeps you signed in when a gateway restarts. Signing out from this browser revokes access across replicas.
- A hosted Studio can accept invited accounts through Amazon Cognito. Local users can continue to use their existing usernames and passwords.
- The [standalone preview](showcase/) plays a short explanation of the color of the sky with optional English captions, a transcript and a description of the drawing. It never submits generation jobs.

## Changes for operators

Upgrade the Convex schema and functions, gateway, worker and built Studio together. Existing English jobs and account settings remain readable. Review the [voice data lifecycle](RETENTION.md) before enabling paid generation and dictation. Microphone access needs HTTPS or localhost. Follow [local checks](LOCAL_CHECKS.md) to enable the pre-push suite.

1. Update the Python and JavaScript dependencies, rebuild Studio and deploy the Convex functions before starting the new gateway. The first upgrade from process-local sessions requires signing in again and requesting new viewing tickets. Libraries and saved movies use the existing ownership records.
2. Keep the default local sign-in on loopback or follow [hosted sign-in](HOSTING.md) for a private HTTPS deployment. Local and hosted identities have separate libraries. Keep generation disabled unless the operator has approved provider use.
3. Review the [retention policy](RETENTION.md). The worker command defaults to a preview. Convex cleanup of abandoned uploads is opt-in. Neither option authorizes another paid request.

## What was tested

See [Stage 8](IMPLEMENTATION_STATUS.md#stage-8) for the language and voice checks.

The [Stage 7 log](IMPLEMENTATION_STATUS.md#stage-7) covers the local build, replica replacement, one-time tickets, Chrome playback, sign-in simulations and file cleanup. The [Stage 6 measurements](IMPLEMENTATION_STATUS.md#stage-6) cover fresh Sarvam and Pruna calls. The two sets of timings answer different questions.

The Cognito callback was tested offline using signed tokens. A live pool and a production network still require an end-to-end test. Hosted performance will depend on worker capacity, network placement and provider latency. Review factual claims, artwork and timing before using a generated video for teaching.
