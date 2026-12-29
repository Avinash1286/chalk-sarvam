import { useCallback, useLayoutEffect, useRef, useState } from "react";

function leaveNative(panel: HTMLElement) {
  if (document.fullscreenElement === panel)
    void document.exitFullscreen().catch(() => {});
}

// In an embedded browser, CSS alone still lets Tab reach the hidden lesson.
function isolate(panel: HTMLElement) {
  const hidden: HTMLElement[] = [];
  for (
    let branch = panel;
    branch.parentElement && branch !== document.body;
    branch = branch.parentElement
  ) {
    for (const node of Array.from(branch.parentElement.children)) {
      if (node instanceof HTMLElement && node !== branch && !node.inert) {
        hidden.push(node);
        node.inert = true;
      }
    }
  }
  return () =>
    hidden.forEach((node) => {
      node.inert = false;
    });
}

type FullscreenSession = { panel: HTMLElement; restore?: () => void };

export function useClassroomFullscreen(active: boolean) {
  const root = useRef<HTMLElement>(null);
  const current = useRef<FullscreenSession | null>(null);
  const [full, setFull] = useState(false);

  const exit = useCallback(() => {
    const session = current.current;
    if (!session) return;
    current.current = null;
    session.restore?.();
    session.panel.classList.remove("dl-immersive");
    leaveNative(session.panel);
    setFull(false);
  }, []);

  useLayoutEffect(() => {
    if (!active) return;
    const changed = () => {
      const session = current.current;
      if (session && document.fullscreenElement !== session.panel) exit();
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || !current.current) return;
      event.preventDefault();
      event.stopPropagation();
      exit();
    };
    document.addEventListener("fullscreenchange", changed);
    document.addEventListener("keydown", escape, true);
    return () => {
      document.removeEventListener("fullscreenchange", changed);
      document.removeEventListener("keydown", escape, true);
      exit();
    };
  }, [active, exit]);

  async function toggle() {
    if (current.current) return exit();
    const panel = root.current?.closest<HTMLElement>(".dl-inline");
    if (!active || !panel || document.fullscreenElement) return;
    const session: FullscreenSession = { panel };
    current.current = session;
    setFull(true);
    if (document.fullscreenEnabled && panel.requestFullscreen) {
      try {
        await panel.requestFullscreen();
        // Switching tabs can finish before the browser grants fullscreen.
        if (current.current?.panel !== panel) leaveNative(panel);
        return;
      } catch {
        // Embedded browsers may expose the API but deny the request.
      }
    }
    if (current.current !== session) return;
    if (document.fullscreenElement) return exit();
    session.restore = isolate(panel);
    panel.classList.add("dl-immersive");
  }

  return { root, full, toggle, exit };
}
