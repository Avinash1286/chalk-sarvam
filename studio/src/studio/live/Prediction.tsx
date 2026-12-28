import { useState } from "react";

export function Prediction({ ask }: { ask: (text: string) => void }) {
  const [change, setChange] = useState("");
  const [guess, setGuess] = useState("");
  return (
    <details className="prediction">
      <summary>What if something changes?</summary>
      <div className="grid gap-3">
        <label>
          Change one thing about the selected part
          <input
            value={change}
            onChange={(event) => setChange(event.target.value)}
            maxLength={180}
            dir="auto"
            placeholder="For example, the arrow reverses"
          />
        </label>
        <label>
          What do you predict will happen?
          <input
            value={guess}
            onChange={(event) => setGuess(event.target.value)}
            maxLength={240}
            dir="auto"
          />
        </label>
        <button
          className="moment-primary"
          type="button"
          disabled={!change.trim() || !guess.trim()}
          onClick={() =>
            ask(
              "Change to this part: " +
                change.trim() +
                "\nMy prediction: " +
                guess.trim() +
                "\nCheck my prediction. Draw the consequence, or explain what else we need to know.",
            )
          }
        >
          Ask Chalk to check
        </button>
      </div>
    </details>
  );
}
