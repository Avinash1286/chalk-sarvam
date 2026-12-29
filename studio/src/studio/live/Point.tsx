import { useLayoutEffect, useRef, useState } from "react";
import type { Region } from "./moment";
import { describePart, partsAt } from "./pointTargets";
import "./point.css";

// Mirror the single lesson player locally. The paused pixels never leave the tab.
export function Point({
  video,
  regions,
  selected,
  onSelect,
  replay = false,
}: {
  video: HTMLVideoElement;
  regions: Region[];
  selected?: Region;
  onSelect?: (part?: Region) => void;
  replay?: boolean;
}) {
  const surface = useRef<HTMLCanvasElement>(null);
  const [ready, setReady] = useState(false);
  useLayoutEffect(() => {
    const canvas = surface.current!;
    const ctx = canvas.getContext("2d");
    let frame = 0;
    function paint() {
      if (
        !ctx ||
        video.seeking ||
        video.readyState < video.HAVE_CURRENT_DATA ||
        !video.videoWidth
      )
        return;
      if (
        canvas.width !== video.videoWidth ||
        canvas.height !== video.videoHeight
      ) {
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
      }
      ctx.drawImage(video, 0, 0);
      setReady(true);
    }
    function tick() {
      paint();
      frame = requestAnimationFrame(tick);
    }
    if (replay) tick();
    else paint();
    video.addEventListener("seeked", paint);
    video.addEventListener("loadeddata", paint);
    return () => {
      cancelAnimationFrame(frame);
      video.removeEventListener("seeked", paint);
      video.removeEventListener("loadeddata", paint);
    };
  }, [video, replay]);

  const name = (r: Region) => r.label || describePart(r);
  const area = ({ box: [x, y, r, b] }: Region) => (r - x) * (b - y);
  return (
    <div className="chalk-reference">
      <canvas
        ref={surface}
        role="img"
        aria-label={replay ? "Lesson replay" : "Paused lesson frame"}
      />
      {!ready && <small>Waiting for the lesson frame…</small>}
      {ready && onSelect && regions.length > 0 && (
        <div
          className="point-overlay"
          role="group"
          aria-label="Visible lesson parts"
        >
          {[...regions]
            .sort((a, b) => area(b) - area(a))
            .map((r) => {
              const [l, t, right, b] = r.box;
              return (
                <button
                  type="button"
                  key={r.id}
                  title={name(r)}
                  aria-label={"Point to " + name(r)}
                  aria-pressed={selected === r}
                  style={{
                    left: l * 100 + "%",
                    top: t * 100 + "%",
                    width: (right - l) * 100 + "%",
                    height: (b - t) * 100 + "%",
                  }}
                  onClick={(event) => {
                    // A tap in nested boxes picks the most specific target. All
                    // named targets remain reachable by keyboard, including ties.
                    const target =
                      event.detail > 0
                        ? (partsAt(
                            regions,
                            surface.current!.getBoundingClientRect(),
                            event.clientX,
                            event.clientY,
                          ).sort((a, b) => area(a) - area(b))[0] ?? r)
                        : r;
                    onSelect(selected === target ? undefined : target);
                  }}
                />
              );
            })}
        </div>
      )}
    </div>
  );
}
