# Drawing a lesson a beginner can follow

## What the viewer should be able to do

After watching, a learner should be able to point to the change that explains the answer. Start with a question they can understand without the vocabulary of the lesson. Follow one case through each change. Show the result before asking the learner to remember its name.

## Drawing and timing

- Establish a recognizable subject before showing a detail. Use a consistent landmark when changing scale. Keep orientation, color and role stable. Preserve real branches, joints, layers and openings. Only the surface treatment becomes simpler.
- For an abstraction use an actual case, a conventional diagram or notation. Give the viewer the input, show how each step changes it, then show the output. Use the same units for comparisons.
- Choose a layout that explains the relationship. A fork represents alternatives. A return path explains feedback. A matched pair keeps everything but the relevant change constant. A number needs a visible reason.
- Reserve space for each new mark. Keep earlier evidence visible. Draw an intact working surface as a single object. Put a later state in a fresh detail view when otherwise it would overwrite the original. Identify the action in the graphic description itself.
- Reveal the outline, then the original fill. Present whole labels with the spoken idea. Preserve signs, units and negations. Explain the consequence while it remains visible. End by applying that consequence to the opening question.

## Reference observations

All ten local examples were reviewed through their narration with sampled frames and closer timing checks. These observations describe techniques. No footage, speech or artwork is distributed with the app.

| Example | Moment | Transferable technique |
| --- | --- | --- |
| Expert routing | 0:39–0:53 | Keep the input visible and mark the selected path only as the narrator follows it. |
| A coding assistant's feedback loop | 2:10–2:27 | Keep a familiar baseline on one side while the new process unfolds on the other. End the loop at the step it changes. |
| A failed test | 0:18–0:35 | Show the concrete task, the failure, then the return to editing. Name the pattern once it is visible. |
| Plant inheritance | 0:34–0:49 | Reuse the last generation as the next parents. Show the outcomes before the ratio. Distinguish an example from a guarantee. |
| Memory and performance | 1:04–1:11 | Draw the baseline before the comparison. Use a shared scale and withhold the conclusion until both quantities are present. |
| A document becomes an interface | 0:20–0:29 | A single anchor branches into functions. Outline, fill and label a branch before starting the next. |
| Comparing tools | 1:34–1:51 | Align matching features and make the exception visible before qualifying the answer. |
| Revision history | 1:09–1:16 | Show the previous revision, the attempted return, then the obstacle as the reason is spoken. |
| Two responses to the same problem | 3:15–3:21 | Repeat the same doorway in two states. Keep the viewpoint constant so the change carries the meaning. |
| Repeated searches | 1:08–1:49 | Draw the repeated cost before introducing the simpler alternative. Follow the familiar object into the technical explanation. |

## Where the behavior lives

- `chalk/sarvam.py` and `chalk/storyboard/prompts.py` give the planner the story arc. The director receives a spoken goal for the current view and a separate set of drawing instructions.
- `chalk/storyboard/direction_turn.py` asks for physical evidence, scene continuity and cue ownership. The final caption cannot do the work of the drawing.
- `chalk/storyboard/illustration.py` adds structural guidance for the current view. The subject contract keeps biological neuron instructions out of artificial network lessons. Notes-based lessons use their source evidence. English drawing instructions are independent of the selected narration and lettering language.
- `chalk/storyboard/planning.py` records that guidance with the full board. `chalk/storyboard/projection.py` places it in the compact JSON sent to the artist. Only the quoted inventory should be painted.
- `chalk/storyboard/adapter.py` preserves paid boards. For a new board, it can separate a uniquely named opening subject from a later action when its ID, label, spoken words and layout agree. It does not move the other cues or alter speech. The existing renderer owns stroke tracing, fill timing, instant lettering and final packet encoding.

## Checks for a typical chemical synapse

Use the [chemical synapses chapter in Neuroscience](https://www.ncbi.nlm.nih.gov/sites/books/NBK11009/) to check the cellular sequence and distinguish the local electrical response from transmission across the gap.

1. With the words hidden, can you identify the branched nerve cells, their cell bodies and the fine axon? The sending tip should face a dendrite of the next cell in this example.
2. Can you find that same tip when the view changes? A tiny sac merges with the membrane and opens into the gap. The contents cross the gap. If calcium entry is taught, it must enter through a channel in the sending membrane.
3. Does a messenger visibly fit its receptor? If an ion channel is taught, the passage belongs in a membrane. Keep the messenger on the outside.
4. Does the explanation distinguish the local response from a guaranteed new pulse? Can the learner answer the original question without reading the labels?

The prompts make these requirements explicit. A generated illustration can still be inaccurate. Inspect the actual lesson before using it as a teaching reference.

## Applying the method to another subject

The director chooses the evidence for each scene. It can use a physical structure, a process, a comparison, a quantity, a worked example, a decision, feedback, a map, a timeline, a language example or an argument. A plain visual hierarchy is valid when none fits. These are suggestions for drawing a relationship, never a user menu or a fixed order of scenes.

| Question | What the learner needs to see | What would make the image misleading |
| --- | --- | --- |
| Why are two fractions equivalent? | Equal wholes, equal subdivisions and the same marked area | Changing the baseline or counting unequal units |
| How do rim brakes work? | The wheel, the pads and the exact surface they contact | Floating parts, or giving the tire the role of the rim |
| Which half of a list can be discarded? | The target, ordered values, chosen comparison and survivors | Dropping a candidate without a comparison that rules it out |
| Why did a trade network have several routes? | Places, barriers, connections and separate alternatives | Inventing a single initial road and presenting a hypothetical event as history |
| What changes when a model adds a bias? | The input values, weighted sum, offset and chosen activation rule | Drawing a biological nerve junction or implying every model uses the same rule |

The shared layout example contains geometry, types and beat links. It carries no example artwork, labels or scientific claims. Reference-specific vocabulary stays with the relevant subject. The notes path takes its facts from the uploaded material. An advanced or comparative question can use different views from a beginner's explanation.

For new boards the director places a short visual relationship in the existing `visual_hierarchy` field after the view name and a vertical bar. The full design keeps the original. The compact request receives the relevant drawing instruction and the cleaned relationship. It never treats the view name as a caption. Version 4 preserves older image requests on replay. The renderer uses cue order and pixel geometry to distinguish a moving mark from the object it passes and free marks from matching marks on a surface. Uncertain ownership leaves the current pixels alone.

## What was checked locally

Two rounds of live text authoring covered fractions, bicycle brakes, binary search, artificial networks and a Hindi lesson on trade routes. Each round produced ten scene designs. They went through the worker's direction, design and compact request code. In the first round four corrections involved a missing accuracy claim. None of the second round's corrections involved that omission. Eight of ten scenes in **each** round used a direction correction. Later corrections involved layout, the speech budget or the lettering inventory. A valid request alone does not establish factual accuracy, natural language or a successful render.

In a separate live run, a three-scene nerve-cell lesson reached the HLS playlist in 62.85 seconds, Chrome playback in 65.31 seconds and MP4 completion in 77.53 seconds. The 53.76-second stream completed without a recorded playback stall. This run preceded the final generalization of the prompts. An offline render then reused its actual boards and narration, with no replacement images. In scene two the free marks first appeared at 22.40 seconds and the seated marks at 32.96 seconds, compared with aligned speech onsets of 22.31 and 32.91 seconds. These are measurements of these two cues. Chrome played the corrected 1080p file to the end with no waits after playback started, dropping two of 1,344 frames.

## Checking the picture as well as the script

A different live run about equivalent areas generated correct narration and incorrect coloring. In two rectangular drawings, the requested shaded share was 50% of the whole. The measured shares were 26.2% and 24.8%. Vision accepted both, so a text-only review would have missed the error. The lesson reached HLS in 38.82 seconds, played in Chrome after 57.99 seconds and completed in 62.20 seconds. It is an example of a failed visual check.

The worker now measures a share when a specified quantity and a flat fill can be matched unambiguously to an enclosed rectangular diagram. It abstains on ambiguous boundaries, multiple competing fills or conflicting evidence. A large mismatch can use the existing single artwork edit. One trial edit fixed the first drawing and missed the second. The edit instruction now identifies an empty neighboring cell when its location can be established. After the correction budget is exhausted, `selectors.json` retains any remaining measured `area_discrepancies` for review. The lesson can still complete with those issues. This check cannot certify a whole lesson.

A second run used a circular comparison. The initial run stopped because referring to the colored region triggered a check intended to keep artist notes out of speech. The saved responses passed the revised check without new planning or direction calls. The recovered lesson used fresh image and speech calls. Manual inspection then found an incorrect colored ring on the second board. One manually directed Pruna correction restored the intended halves. In each board the blue share measured 50% of the sampled interior, excluding the outline and dividers. The circles differ slightly in displayed size. Automatic rectangular checks do not extend to circles.

The rendering repair is independent of that measurement. A later cue can own the colored portion inside a shape without owning half its perimeter. The renderer verifies a shared outline, the fill's hue, the earlier host, and the ordered cues before transferring ownership. It rechecks that the final pixels are unchanged. A private 35.20-second export played to the end in Chrome at 1080p with no recorded waits after playback started and two dropped frames out of 880. It is a manually reviewed export. It does not measure fresh generation latency.
