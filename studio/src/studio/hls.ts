// Vite imports the ESM distribution, which has no embedded transmux worker.
// Use the matching, same-origin worker shipped by our pinned hls.js package.
import workerPath from "hls.js/dist/hls.worker.js?url";
export { workerPath };
export const loadHls = () => import("hls.js");

let workerHint: HTMLLinkElement | undefined;
export function warmHls() {
  if (typeof MediaSource === "undefined") return;
  // Only static player code is fetched here. The authenticated playlist is
  // opened by ScenePlayer once the server publishes a contiguous prefix.
  void loadHls().catch(() => {}); // ScenePlayer handles import errors on demand.
  if (workerHint) return;
  workerHint = document.createElement("link");
  workerHint.rel = "prefetch";
  workerHint.as = "script";
  workerHint.href = workerPath;
  document.head.append(workerHint);
}
