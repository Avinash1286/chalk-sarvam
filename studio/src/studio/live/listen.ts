import type { LiveSound } from "./sound";

export function echo(text: string, spoken: string) {
  const normalize = (s: string) =>
    s
      .normalize("NFKC")
      .toLocaleLowerCase()
      .replace(/[^\p{L}\p{M}\p{N}]+/gu, " ")
      .trim();
  const a = normalize(text),
    b = normalize(spoken);
  if (!a || !b) return false;
  if (b.includes(a)) return true;
  const terms = a.split(" ");
  return (
    terms.length >= 4 &&
    terms.filter((t) => b.split(" ").includes(t)).length / terms.length >= 0.8
  );
}

export function listen(
  sound: LiveSound,
  jobId: string,
  atMs: number,
  language: string,
  onTranscript: (text: string, final: boolean, id: string) => void,
  onStop: (reason: string) => void,
  onReady: () => void,
) {
  const url = new URL(
    "/v1/jobs/" + encodeURIComponent(jobId) + "/listen",
    location.href,
  );
  url.protocol = location.protocol === "https:" ? "wss:" : "ws:";
  url.search = new URLSearchParams({
    session: crypto.randomUUID(),
    atMs: String(atMs),
    language,
  }).toString();
  const ws = new WebSocket(url);
  let closed = false;
  let ready = false;
  let starting = false;
  let settle: ((complete: boolean) => void) | undefined;
  let timer = setTimeout(
    () => close("Voice connection timed out. Try typing."),
    15000,
  );
  const finished = new Set<string>();
  const pending = new Set<string>();
  function close(reason = "", complete = false) {
    if (closed) return;
    closed = true;
    clearTimeout(timer);
    if (!settle) sound.stopListening();
    ws.close(1000);
    onStop(reason);
    settle?.(complete);
  }
  const unavailable = () => close("Voice input stopped. You can still type.");
  function send(chunk: ArrayBuffer) {
    if (ws.readyState !== WebSocket.OPEN || ws.bufferedAmount > 64000)
      return unavailable();
    ws.send(chunk);
  }
  function finish(): Promise<boolean> {
    if (closed || settle) return Promise.resolve(false);
    if (!ready) {
      close();
      return Promise.resolve(false);
    }
    return new Promise((resolve) => {
      // Only an explicit teach-back finish drains audio. A normal close,
      // navigation, or interruption must never trigger an assessment.
      settle = resolve;
      const tail = sound.stopListening();
      timer = setTimeout(
        () =>
          close(
            "",
            finished.size > 0 &&
              !pending.size &&
              ws.readyState === WebSocket.OPEN,
          ),
        1500,
      );
      try {
        if (tail) send(tail);
        // The local gateway takes 100 ms frames. Saaras waits for 650 ms
        // of silence, even when the learner stops halfway through a word.
        const silence = new ArrayBuffer(3200);
        for (let i = 0; i < 7 && !closed; i++) send(silence);
      } catch {
        unavailable();
      }
    });
  }
  ws.onerror = unavailable;
  ws.onclose = unavailable;
  ws.onmessage = async (e) => {
    if (closed) return;
    try {
      const event = JSON.parse(e.data);
      if (event.type === "ready") {
        if (starting || ready || settle) return;
        starting = true;
        // Keep the watchdog active while the browser asks for permission.
        await sound.listen(send, unavailable);
        if (!closed) {
          clearTimeout(timer);
          ready = true;
          onReady();
        }
      } else if (ready && !finished.has(event.id)) {
        if (event.type === "start" || event.type === "partial")
          pending.add(event.id);
        if (event.type === "partial" || event.type === "final") {
          if (!event.text.trim()) return;
          if (event.type === "final") {
            pending.delete(event.id);
            finished.add(event.id);
          }
          onTranscript(event.text, event.type === "final", event.id);
        }
      }
    } catch {
      unavailable();
    }
  };
  return Object.assign(() => close(), { finish });
}
