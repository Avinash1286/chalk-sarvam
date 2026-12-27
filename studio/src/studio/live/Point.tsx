import { createPortal } from "react-dom";
import { MousePointerClick } from "lucide-react";
import type { Region } from "./moment";
import "./point.css";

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
  const parent = video.parentElement;
  if (!parent || !regions.length) return null;
  const name = (r: Region) =>
    r.label ||
    (r.kind === "graphic" ? "Drawing " : "Label ") + (regions.indexOf(r) + 1);
  const area = (r: Region) => (r.box[2] - r.box[0]) * (r.box[3] - r.box[1]);
  return (
    <>
      {createPortal(
        <div className="point-overlay" aria-label="Visible lesson parts">
          {[...regions]
            .sort((a, b) => area(b) - area(a))
            .map((r) => {
              const [l, t, right, b] = r.box;
              return (
                <button
                  type="button"
                  key={r.id}
                  disabled={locked}
                  title={name(r)}
                  aria-label={"Point to " + name(r)}
                  aria-pressed={selected === r}
                  style={{
                    left: l * 100 + "%",
                    top: t * 100 + "%",
                    width: (right - l) * 100 + "%",
                    height: (b - t) * 100 + "%",
                  }}
                  onClick={() => onSelect(selected === r ? undefined : r)}
                />
              );
            })}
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
                {i + 1}. {name(r)}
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
    </>
  );
}
