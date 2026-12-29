# Chalk AI · Learn a New Skill

**Can you explain how a message crosses the gap between two neurons?** A student might remember the picture of two cells yet still think electricity jumps directly across. Chalk lets them follow the signal, test that idea and explain the mechanism in their own words.

[Try the guided example](https://chalk-sarvam.vercel.app/lesson/neurons#explore) · [Watch the 90-second tour](https://chalk-sarvam.vercel.app/demo/Chalk-AI-Guided-Tour.mp4) · [Browse seven lessons](https://chalk-sarvam.vercel.app/)

## Private Studio walkthrough

Watch the [Hindi demo with multilingual examples](https://chalk-sarvam.vercel.app/demo.mp4). Its generation wait and drawing replay are shortened and labeled. The [gallery](https://chalk-sarvam.vercel.app/) player includes optional English captions.

During the review window, choose the judge sign-in link on the gallery and use the test account provided privately. Open the sample lesson, pause at a drawing and try **Ask Chalk**. Ask what would happen if one step were missing. Try the quiz and resume the lesson. To make a new video, select **New chat**, enter a question and choose a language and length. Shared reviewers see the same library. Please use sample material only.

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

A learner chooses a goal or uploads notes. They check the plan, generate one chapter and pause wherever an explanation stops making sense. A question can refer to a visible part of the diagram or a page of the notes. The tutor draws a response separately so that the lesson can resume at the same frame. A prediction, application question or teach-back gives the learner a reason to recall the concept. Saved evidence and due dates let them return to that specific idea.

### Lesson architecture

```mermaid
flowchart TD
    A["Question, goal or private PDF"] --> B["React Studio and FastAPI"]
    B --> C["Convex stores sessions, lessons, jobs and files"]
    C --> D["Private Python worker"]
    D --> E["Plan and narration script"]
    E --> F["Scene directions"]
    F --> G["Pruna draws one complete board per scene"]
    E --> H["Narration and word timing"]
    G --> I["Detect lettering and group painted pixels"]
    I --> J["Match regions with spoken cues"]
    H --> J
    J --> K["Render 1080p scenes in parallel"]
    K --> L["Publish contiguous scenes as HLS"]
    L --> Media["Convex storage"]
    Media --> Serve["FastAPI serves private media"]
    Serve --> M["Studio playback"]
    K --> N["Remux approved media into an MP4"]
    N --> C
    M --> O["Pause, ask, practice and teach back"]
    O --> P["Save evidence and schedule review"]
    P --> C
```

Each generated board already includes its headings, labels and illustrations. The renderer locates strokes with local image processing and OCR, groups them by position and colour, then assigns pixels to narration cues. Optional Cerebras vision can help map regions during a private CLI render. Words appear together and diagrams develop over time. Accurate speech timing alone cannot fix a misspelled painted word or a region matched to the wrong concept. See the [rendering details](README.md#how-a-lesson-comes-together) and [streaming protocol](STREAMING.md).

### Where Sarvam is used

```mermaid
flowchart LR
    PDF["Pages needing OCR"] --> DOC["Document AI"]
    DOC --> Notes["Page-linked concepts"]
    Text["Text PDF"] --> Notes
    Notes --> Long["Long document questions"]
    Long --> TF["Token Factory embeddings"]
    TF --> Evidence["Relevant excerpts"]
    Notes --> LLM["Sarvam 105B"]
    Evidence --> LLM
    Mic["Spoken question or teach-back"] --> STT["Saaras"]
    STT --> LLM
    LLM --> Lessons["Optional Sarvam authoring"]
    Default["Cerebras Inkling 2 Small"] --> LessonsDefault["Default lesson authoring"]
    Default --> Tutor["Live tutor drawing steps"]
    STT --> Tutor
    LessonsDefault --> TTS
    Lessons --> TTS["Bulbul"]
    Tutor --> TTS
    TTS --> Sound["Spoken explanation"]
    Sound --> Timing["Saaras word times for lessons"]
    Timing --> Renderer["Phrase-synced reveals"]
    Practice["Practice and captions"] --> MT["Sarvam Translate"]
    MT --> Bilingual["Bilingual study"]
```

The worker extracts embedded PDF text locally. Only flagged pages require Document AI. Short documents use local matching and longer documents can use Token Factory to rank excerpts. The gallery reads published bilingual copy, so visitors incur no model charges. [PDF processing and data flow](STUDIO.md#learn-from-your-notes) · [Language coverage and caveats](LANGUAGES.md)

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
