# My learning in private Studio

Open **My learning** in the sidebar to continue a path, check chapter completion or revisit a lesson. The dashboard reads the signed-in learner's Convex records. It works with generation switched off.

## Review a card

Choose **Due now**, **Needs practice**, **Saved doubts** or **All cards**. When cards come from several lessons, use **All lessons** to narrow the deck. Pick a card from the queue or use the arrows to browse without rating anything.

Tap the card or choose **Reveal answer** to turn it over. Tap the answer to turn it back. With the card focused, Space flips it and the arrow keys move through the queue. The card switches sides instantly if your device requests reduced motion.

Choose **Again in 10 min** or **I remembered** to save a rating. The queue moves on after the save succeeds. Each card appears once per round unless it becomes due again. Changing filters starts a new round without changing any saved dates. **Focus mode** hides the queue, coach and history until you press Escape or exit using the same control.

Use the play icon above the card to revisit its source. The **Learning coach** shortcut jumps to the coach, goals and daily review below the cards when coaching is available.

Each path points to an unfinished chapter that needs attention or the next chapter in order. Its before-and-after count compares only chapters where you answered both checks. A skipped check is excluded.

## Build a review deck

- Choose a finished lesson in **My learning** to create your first cards. Use **Add cards** to include another lesson, or choose **Make flashcards** under the video. Each scene gets one card. Repeating this preserves earlier grades. If a visible label also occurs in the narration, a recall exercise hides that term. Otherwise, explain the scene and compare your answer with the narration.
- **Pause & review → Save this doubt** stores the exact time, so you can return to the original drawing. The bookmark does not include your conversation.
- Completing a diagram exercise, a teach-back assessment or a question from notes adds or updates a card automatically. A diagram card uses the original mapping at that point. A teach-back card revisits the cited line. A PDF practice card links back to the same question and answer.
- **Reveal answer** shows the lesson evidence. On completed lessons, identification and matching cards use a silent frame with lettered targets. Matching hides the labels until you reveal the answer. Ordering cards shuffle the lines. Scene and doubt cards show the original drawing after you recall the idea. **Revisit lesson** opens the video paused at the bookmark, or at the start of the scene for a full-scene card.

If an older import lacks timed words, use the video to check your answer. Chalk cannot reconstruct omitted words from the review record.

## Review timing

Due cards that need practice appear first. Successful scheduled recalls increase the interval to 1, 3, 7, 14, 30 and then 60 days. A miss resets the interval to ten minutes. An early success counts as practice and keeps the existing review time. A missed idea stays under **Needs practice** until a successful scheduled review.

A review is a learner's own judgment. The dashboard combines these self-ratings with practice outcomes and teach-back feedback. Its counts describe activity, not a measured improvement in learning.

## Privacy and deletion

Convex stores source identifiers, times, counts and the eight latest outcomes per card. Cards are grouped by lesson and scene for each exercise type, by timestamp for doubts, and by cited concept for PDF questions. The app reads the original content when you open the card. Revision does not save tutor dialogue, microphone recordings, submitted answers or copied notes. It makes no paid model calls.

**Remove card** clears that card and its history. Deleting a lesson immediately revokes access to its cards and schedules bounded cleanup. Deleting a source PDF removes the linked PDF practice cards. Cards drawn from a separately retained video stay with that video. Removing a learning path preserves the generated lessons and their cards.

The gateway checks ownership for every request. A playback ticket cannot read or write revision data. The public gallery does not connect to these endpoints.

## Verify

Run the normal [local checks](LOCAL_CHECKS.md). The offline Chrome flow creates a deck, saves a moment, grades a card, reloads, checks a phone viewport and returns to the same paused frame. The control tests exercise account isolation, deletion, concurrent grades, duplicate attempts, scene boundaries and review timing.
