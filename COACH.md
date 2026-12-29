# Learning coach in private Studio

The signed-in **My learning** view can host a Sarvam Managed Agent. The public gallery has no coach endpoint, credentials or generation controls. This is independent of lesson rendering and disabled by default.

## Local setup

1. Deploy the updated Convex schema and functions to the private development deployment. Run the standard local checks before pushing.
2. Set `CHALK_COACH_API_KEY` in the private gateway environment to a Sarvam key authorised for Managed Agents. In that environment, run `uv run --frozen python -m chalk.learning_agent.configure` once. This provisions and versions a private agent on Sarvam. Keep the returned `CHALK_COACH_AGENT_ID` in server configuration. With this ID set, rerunning the command revises this agent.
3. Set `CHALK_ENABLE_COACH=1` only on the private service and restart it. Rebuild Studio with `npm run build`. Leave media generation disabled for coach-only testing. Agent interactions can consume credits from the key owner's balance.

## 26A · Private conversation

Each learner has a pseudonymous remote session and the last eight exchanges in Convex. The same-origin API streams answer text and never returns keys or provider session IDs. Reset deletes the remote conversation and clears local history. A minimal usage receipt survives reset for deduplication. A lost request cannot automatically start a second billed turn. If a session needs recovery after an interruption, reopen My learning and check its history before asking again.

[Managed Agents documentation](https://docs.sarvam.ai/managed-agents/overview)

## 26B · Learner memory

A learner can give the coach a study goal, time per day and optional deadline. At question time the gateway reads current path checks and revision outcomes. Self-reported recall is distinguished from assessed practice. A bounded summary goes to the private agent, without recordings, raw answers or permanent media links. Reset also clears the goal. Existing lesson, practice and revision records are preserved. Previous messages can still mention older material until reset.

## 26C · Owner-scoped actions

Re-run the configuration command with the private agent ID to publish this version. The coach can check progress, search saved lessons and suggest an existing lesson or path. Compact references resolve against a fresh owner-filtered snapshot. The agent receives no media URLs or generic execution tools. It can propose an activity but cannot submit an answer or create a paid job. Sarvam reserves platform control tools even under the default-deny policy. All configurable built-ins stay off.

In one live Chrome test with a new learner, the agent called both progress and library tools in one round. First response text arrived in 4.074 s and the turn finished in 4.914 s. These are single developer-machine observations, not a service guarantee.

## 26D · Adaptive study plans

Ask for a timetable with a topic and a time budget. The coach first uses an existing learning path when possible. The scheduler orders prerequisites, diagnostics, lessons and practice, includes relevant revision, and flags an infeasible deadline. A new outline uses estimated lesson lengths. The learner decides whether to save the goal or separately confirm a paid full path in a generation-enabled private Studio. Refresh the agent configuration after updating its tools.

A first Chrome test of a household budget plan searched an empty library twice. Passing the current path index with the question removed those searches in the retest. First text arrived at 5.869 s and the timetable at 7.228 s. It flagged that 35 minutes of work exceeded the available 30 and suggested increasing the daily budget from 10 to 12 minutes. Timing depends on the provider.

## 26E · Return to the drawing

Ask about a saved doubt or request teach-back practice. The coach can read the heading and up to three phrases at a saved revision point. The same owner and timestamp checks as the player apply. Sources and grading keys stay on the gateway. The learner chooses when to open a suggested activity. Studio waits for the decoded frame before opening the question or practice panel. With the tutor off, the learner can still revisit the recording. Opening a recommendation never starts a paid question or microphone capture.

## 26F · Daily practice

Daily review is opt-in. Choose a local time under My learning. Studio sends thirty calendar days and an expiry time, including daylight saving transitions. Convex schedules the next wake and prioritises up to three due items, including work that needed practice. Opening a review checks the current lesson and owner, so a deleted lesson or a card already rescheduled is omitted. Pause at any time, or reset the coach to stop the schedule. Nothing is emailed, no external calendar is changed, and the scheduler never spends model or video credits.

## 26G · Study from selected notes

Use my notes lists the signed-in learner's analysed PDFs. An outline preview is local to the application. A question shares only relevant concept summaries and page numbers, plus titles and timings of related lessons. The coach never receives a file URL, raw pages or grading keys. If a requested page range has no matching concept the request stops before any model call.

An attached question uses an isolated remote conversation with a separate pseudonym. The gateway requests deletion when that turn finishes and omits its messages from durable coach history. If deletion fails after binding, the session reference stays on the server for cleanup at reset or before the next paid turn. This is a conversation deletion request, not a guarantee about the provider's log retention. Remove the attachment to return to ordinary conversation memory.

A mobile Chrome check used a sample activity and a two-page sample outline with live Cowork calls. A three-step tool sequence ran out of turns before offering the replay. Combining inspection and the action fixed the missing button. The retest returned the correct 3.2-second position in 5.964 s. A Hindi question grounded in the second page finished in 8.053 s, cited the source and disappeared on reload.

## 26H · Voice and editable lesson drafts

The coach uses private Studio dictation when the existing paid worker and private generation are enabled. Tap the microphone to speak in the current lesson language, then review the transcript. A canceled recording stays local. Sending text is a separate action. Explicit video requests can produce an editable draft in the composer. Replacing unsent work asks first. Drafts are unavailable for attached PDFs, while a lesson request is pending or when generation is disabled. Creating a video still requires the ordinary Generate video action.

A real Chrome check used 6.2 seconds of existing synthetic Hindi narration as the input device. Saaras returned a transcript 965 ms after stopping capture. A separate edited request produced a Hindi draft in 10.612 s. The test verified the language in the editor and zero video requests. This measures one interaction and does not establish transcription accuracy.

## 26I · Recovery and verification

For local development, start the private Convex deployment first. Use a test account and open **My learning**. The gallery is static and does not have these controls. A basic coach session requires an agent ID and key. Voice and lesson draft creation also need private paid mode and a running worker. Ask Chalk and Teach Back at a saved moment additionally require the live tutor service. If it is unavailable, the coach can offer a replay.

1. Ask “I have 10 minutes a day for three days. Make me a study plan for budgeting.” Check the estimate before saving a goal. A proposed timetable is a preview, not a stored course.
2. After saving a doubt in a lesson, ask “What was happening at my latest saved doubt?” Open the suggestion. It should pause on that drawing.
3. Choose an analysed PDF and ask about one page. Inspect its sources, remove the attachment, then reopen My learning. The attached turn should no longer appear.
4. In paid mode, dictate a topic, edit the transcript and request a video draft. Opening the draft must not submit a job.
5. Enable a daily review, then pause it. Reset the coach. Existing lessons and study records should remain accessible.

The gateway acquires a per-learner lease before reading evidence. It cancels interrupted work when possible and preserves the submission key. A later turn marks a stale receipt interrupted. Late completion of the displaced request is rejected. If polling retrieves a different final answer after an interrupted stream, the UI replaces the partial text. No second model call is required. Reset removes the coach conversation, its goal and daily schedule. It does not delete the source documents, video library or revision records.

### What the timings measure

The table records single local Chrome observations against Sarvam. First text is measured from sending a question until a visible reply. Completion includes any tool exchanges. Development hardware, network and provider load affect these results.

| Example | First text | Completion | Outcome |
| --- | ---: | ---: | --- |
| Explain a shadow | 3.982 s | 4.815 s | English reply |
| Look up progress and refraction material | 4.074 s | 4.914 s | Two tools in one round |
| Plan three days, first attempt | 9.102 s | 12.015 s | Searched twice, no timetable |
| Plan three days, retest | 5.869 s | 7.228 s | Timetable with deadline warning |
| Revisit echo, first attempt | 7.138 s | 8.521 s | Explanation but missing action |
| Revisit echo, retest | 5.109 s | 5.964 s | Replay offered at 3.2 seconds |
| Ask about page 2 in Hindi, retest | 6.158 s | 8.053 s | Page cited, no chat retained on reload |

The echo and Hindi page tests used a controlled sample library and real agent calls in a 390 px viewport. Voice used a synthetic audio device. The full pre-push suite separately uses offline providers with local Convex, real codecs, Chrome and the public gallery checks. These figures measure coach interactions only. They do not represent the time to generate a new video.
