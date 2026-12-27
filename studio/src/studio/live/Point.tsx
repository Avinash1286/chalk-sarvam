import { useEffect, useRef, useState, type MouseEvent } from "react";
import { createPortal } from "react-dom";
import { MousePointerClick } from "lucide-react";
import type { Region } from "./moment";
import { partsAt, describePart } from "./pointTargets";
import "./point.css";

function position({ box: [l, t, right, b] }: Region) {
  return {
    left: l * 100 + "%",
    top: t * 100 + "%",
    width: (right - l) * 100 + "%",
    height: (b - t) * 100 + "%",
  };
}

export function Point({
  video,
  regions,
  selected,
  onSelect,
  locked,
}: {
  video: HTMLVideoElement;
  regions: Region[];
  selected?: Region;
  onSelect: (value?: Region) => void;
  locked: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [choices, setChoices] = useState<Region[]>([]);
  useEffect(() => {
    const picker = dialog.current;
    if (!picker || !choices.length) return;
    picker.showModal();
    return () => picker.close();
  }, [choices]);
  useEffect(() => {
    if (locked) setChoices([]);
  }, [locked]);
  const parent = video.parentElement;
  if (!parent || !regions.length) return null;
  const name = (r: Region) =>
    r.label ||
    (r.kind === "graphic" ? "Drawing " : "Label ") + (regions.indexOf(r) + 1);
  const dismiss = () => {
    dialog.current?.close();
    setChoices([]);
  };
  const choose = (r: Region) => {
    dismiss();
    onSelect(r);
  };
  const point = (event: MouseEvent<HTMLButtonElement>, region: Region) => {
    // Keyboard and assistive activation already name one specific button.
    if (event.detail > 0) {
      const matches = partsAt(
        regions,
        video.getBoundingClientRect(),
        event.clientX,
        event.clientY,
      );
      if (matches.length > 1) {
        setChoices(matches);
        return;
      }
    }
    onSelect(selected === region ? undefined : region);
  };
  const area = (r: Region) => (r.box[2] - r.box[0]) * (r.box[3] - r.box[1]);
  return (
    <>
      {createPortal(
        <div
          className="point-overlay"
          role="group"
          aria-label="Visible lesson parts"
        >
          {[...regions]
            .sort((a, b) => area(b) - area(a))
            .map((r) => (
              <button
                type="button"
                key={r.id}
                disabled={locked}
                title={name(r)}
                aria-label={"Point to " + name(r)}
                aria-pressed={selected === r}
                style={position(r)}
                onClick={(event) => point(event, r)}
              />
            ))}
        </div>,
        parent,
      )}
      <div className="chalk-point">
        <MousePointerClick size={17} />
        <label>
          Point to a drawing or label above
          <select
            aria-label="Lesson part"
            disabled={locked}
            value={selected?.id || ""}
            onChange={(e) =>
              onSelect(regions.find((r) => r.id === e.target.value))
            }
          >
            <option value="">Whole scene</option>
            {regions.map((r, i) => (
              <option key={r.id} value={r.id}>
                {i + 1}. {name(r)} · {describePart(r)}
              </option>
            ))}
          </select>
        </label>
        {selected && (
          <button
            type="button"
            disabled={locked}
            onClick={() => onSelect(undefined)}
          >
            Clear
          </button>
        )}
      </div>
      {choices.length > 1 && !locked && (
        <dialog
          ref={dialog}
          className="point-choice"
          aria-label="Which part did you mean?"
          onCancel={() => setChoices([])}
        >
          <strong>Which part did you mean?</strong>
          {choices.map((r) => (
            <button type="button" key={r.id} onClick={() => choose(r)}>
              <span className="point-map" aria-hidden="true">
                <span style={position(r)} />
              </span>
              <span>
                <small>
                  {regions.indexOf(r) + 1}. {describePart(r)}
                </small>
                {r.label && <span dir="auto">{r.label}</span>}
              </span>
            </button>
          ))}
          <button type="button" onClick={dismiss}>
            Cancel
          </button>
        </dialog>
      )}
    </>
  );
}
