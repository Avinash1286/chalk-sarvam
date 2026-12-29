# Chalk AI · Learn a New Skill

**Can you explain how a message crosses the gap between two neurons?** A student might remember the picture of two cells yet still think electricity jumps directly across. Chalk lets them follow the signal, test that idea and explain the mechanism in their own words.

[Try the guided example](https://chalk-sarvam.vercel.app/lesson/neurons#explore) · [Watch the 90-second tour](https://chalk-sarvam.vercel.app/demo/Chalk-AI-Guided-Tour.mp4) · [Browse seven lessons](https://chalk-sarvam.vercel.app/)

## Private Studio walkthrough

The [Hindi demo with multilingual examples](https://chalk-sarvam.vercel.app/demo.mp4) runs for 2 minutes 44 seconds. The [gallery](https://chalk-sarvam.vercel.app/) player offers English captions. The film shortens the generation wait and drawing replay.

**Try a follow-up without waiting for a new lesson**

1. On the gallery, select **Judge sign in → Continue to sign in**. Use the credentials provided in the submission. Reviewers share the same library. Please use sample material only.
2. Open **The Gap Puzzle**. At **0:16**, the narrator says the impulse reaches the gap but cannot jump across it. Select **Live tutor** or **Ask Chalk** to pause there.
3. Type “Why can’t the signal jump across this gap?” or select **Voice** and ask aloud. Watch the answer develop on the board. Follow up with “What if calcium can’t get in?”
4. Open the **Live tutor** menu and choose **Try a quiz**. After answering, select **Resume** to continue the original video. At **0:40**, listen for the link between calcium entry and the release of chemical messengers.

**Try a fresh lesson**

Choose **New chat**, select a language and one minute, then send “Why does a straight pencil look bent in water?” After watching, try **Teach back** and explain which part of the light’s path changes. For a comparison, try the same question in Hindi.

> पानी के गिलास में सीधी पेंसिल टेढ़ी क्यों दिखती है?

Generation and live tutoring consume provider credits. If you only want to explore the interaction, the public example below uses prepared material and needs no credentials.

## Try the public example in under two minutes

| Tour time | Try it | What to notice |
|---|---|---|
| 0–26 s | Pick the axon in the sample notes. | The recording jumps to the explanation. Watch the electrical signal approach the gap. |
| 26–43 s | Choose the dots first, follow the hint and trace the route. Switch to Hindi. | The diagram distinguishes the axon, chemical messengers and receptors. Your place is preserved. |
| 43–57 s | Return to page two and play the calcium cue. | Calcium entering the terminal triggers vesicle fusion. |
| 57–77 s | Compare the tutor's prepared drawings for closed and open channels. | Removing one step changes what the next cell receives. |
| 77–90 s | Explain the route without looking. Compare against the checklist and revisit a missed idea. | The progress view shows which activities you completed and which ideas you checked yourself. |

Two shorter clips cover [tracing the route](https://chalk-sarvam.vercel.app/demo/Chalk-AI-Trace-the-Signal.mp4) and [changing the calcium condition](https://chalk-sarvam.vercel.app/demo/Chalk-AI-Calcium.mp4).

The public experience uses prepared examples. It clears progress when you exit the preview. The English recording came first and the companion PDF lets you jump to specific concepts. Public visitors cannot record speech, upload notes or generate videos. The tour uses this same public experience.

## What happens inside private Studio

### Lesson architecture

The hosted Studio uses Cognito for sign-in. FastAPI checks access to each lesson. Convex stores jobs, media and lesson progress. Python workers process the scenes in parallel. The public gallery is a separate static deployment.

```mermaid
flowchart TD
    A["Question or selected PDF concepts"] --> B["Plan the lesson and direct each scene"]
    B --> C["Pruna draws the complete board"]
    B --> D["Bulbul narrates the scene"]
    C --> E["Locate lettering and group pixels"]
    D --> F["Saaras measures spoken word times"]
    E --> G["Match drawing regions to spoken cues"]
    F --> G
    G --> H["Render each scene at 1080p"]
    H --> I["Publish HLS segments in order"]
    I --> J["Reuse the packets for the final MP4"]
```

The board already contains all headings, labels and illustrations. The renderer uses OCR to find the lettering and pixel masks to isolate individual regions. A label appears in full on its cue. A diagram builds up as the narrator explains it. The player can start while later scenes are still rendering. A timing match cannot fix a misspelled word in the original illustration. See the [rendering details](README.md#how-a-lesson-comes-together) and [streaming protocol](STREAMING.md).

### How Live tutor follows a question

```mermaid
flowchart TD
    A["Pause video"] --> B["Current phrase and visible diagram regions"]
    C["Voice"] --> D["Saaras transcription"]
    D --> E["Question"]
    F["Typed text"] --> E
    E --> G["Plan an answer using the paused context"]
    B --> G
    G --> H["Draw on a separate Excalidraw canvas"]
    G --> I["Bulbul speaks the explanation"]
    H --> J["Follow up, take a quiz or resume"]
    I --> J
```

For example, “Why can’t it jump?” means something specific at **0:16**. Chalk retrieves the cue and the visible parts of the drawing at that timestamp. The [tutor worker](chalk/live_worker.py) streams drawing steps and speech. The [player](studio/src/studio/LessonViews.tsx) keeps the original video mounted, so returning to it preserves the playback position.

### Where Sarvam is used

| Product | Role in Chalk |
|---|---|
| Bulbul v4 Flash | Narrates lessons and speaks the tutor’s drawing steps. |
| Saaras v4 | Times lesson narration and transcribes spoken questions and teach-back answers. |
| Token Factory | Offers selectable lesson authors, including Sarvam 105B. Gemma 4 can help match ambiguous regions on a board. Embeddings can rank excerpts for questions about long documents. |
| Document AI | Reads PDF pages that need OCR. Chalk extracts ordinary text locally. |
| Sarvam Translate | Supports bilingual review of practice material and captions. The gallery serves saved translations. |
| [Sarvam Cowork](COACH.md) | The optional coach in **My learning** can plan practice around a goal and return the learner to saved material. |

**Which model made the demo?** The film highlights Token Factory. The recorded pencil lesson and live tutor exchange used **Inkling 2 Small on Cerebras** for reasoning. To try a Sarvam-authored lesson, choose **Settings → Director → Sarvam 105B → Save preferences** before starting a new chat. The [video model setting](STUDIO.md#explainer-model) applies to planning and scene direction. Live tutor uses Inkling independently. Sarvam supplies speech recognition and narration in both workflows.

[PDF processing and data flow](STUDIO.md#learn-from-your-notes) · [Language coverage and caveats](LANGUAGES.md)

## What a teach-back check detects

These two independent English assessments used scripted answers to the same chemical-synapse prompt in private testing.

| Attempt | Explanation | Observed assessment |
|---|---|---|
| First | “Electricity jumps across the gap straight into the other neuron.” | The tutor flagged the misconception and asked what happens inside the terminal. |
| Revised | Calcium entry triggers vesicle fusion. Neurotransmitters cross the gap and bind to receptors. | The tutor recognized the calcium-to-fusion link and marked the explanation understood. |

This demonstrates how the evaluator distinguishes two answers. It does not establish a learning gain. The second follow-up used the incorrect phrase “chalk membrane.” One revised Hindi response reached the board parser limit and received no grade. The spoken and drawn responses still need checking against the source.

## Playback and reliability

We generated six lessons twice from the same prompts in local Chrome sessions. Timing starts with the generation click. PDF analysis was measured separately.

| Measure | First six | Second six |
|---|---:|---:|
| Median time to playback | 20.17 s | 18.25 s |
| Slowest start | 22.34 s | 21.97 s |
| Started before generation finished | 6 of 6 | 6 of 6 |
| Post-start waits | 0 | 0 |
| Extra image requests | 0 | 0 |
| Additional script requests | 5 | 3 |
| Verified 1080p files | 6 of 6 | 6 of 6 |

Four of the eight additional targeted trials failed on PDF input. Across all 20 fresh attempts, 16 finished. Sampled frames and listening checks found incorrect geometry, factual mistakes and repeated script passages even on completed videos. Treat generated output as a study aid. Check it against course sources before sharing it. On a separate offline replay of 20 existing boards, all 27 previously missed headings and labels appeared on their assigned frames. This checks reveal timing only. The [full report](BENCHMARKS.md) records both improvements and regressions.

## Reproduce the checks

- [Set up Studio](STUDIO.md#run-studio) with Python 3.12, uv, Node 24, npm and Chrome. Start local Convex, the loopback gateway and the private worker in separate terminals. Paid features start disabled.
- [Run the local suite](README.md#verify-the-build) before pushing. [Build the gallery](showcase/README.md) separately. Only the reviewed static output belongs on Vercel.
- Read the [fresh Chrome measurements](BENCHMARKS.md) alongside the [test protocol](scripts/BENCHMARK.md). Fresh provider calls require credentials and spend approval. Code, playback and educational quality are separate checks.
- [Reproduce the demo](scripts/tour/README.md) using the reviewed public recording. [Read the project description](SUBMISSION.md).
