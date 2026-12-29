import { lazy, Suspense, type ComponentProps } from "react";
import { Board } from "./Board";

// Load the private drawing engine on opening the dialog, independently of
// microphone, audio and provider work. The player stays usable on a slow link.
async function loadSurface() {
  Object.assign(window, { EXCALIDRAW_ASSET_PATH: "/whiteboard/" });
  return import("./Surface").catch(() => ({ default: Board }));
}
let pending: ReturnType<typeof loadSurface> | undefined;
export function prepareBoard() {
  return (pending ??= loadSurface());
}
const Surface = lazy(prepareBoard);

export function LiveBoard(props: ComponentProps<typeof Board>) {
  return (
    <Suspense fallback={<Board {...props} />}>
      <Surface {...props} />
    </Suspense>
  );
}
