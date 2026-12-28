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
  const timer = setTimeout(
    () => close("Voice connection timed out. Try typing."),
    15000,
  );
  const finished = new Set<string>();
  function close(reason = "") {
    if (closed) return;
    closed = true;
    clearTimeout(timer);
    sound.stopListening();
    ws.close(1000);
    onStop(reason);
  }
  const unavailable = () => close("Voice input stopped. You can still type.");
  ws.onerror = unavailable;
  ws.onclose = unavailable;
  ws.onmessage = async (e) => {
    if (closed) return;
    try {
      const event = JSON.parse(e.data);
      if (event.type === "ready") {
        clearTimeout(timer);
        await sound.listen((chunk) => {
          if (ws.readyState !== WebSocket.OPEN || ws.bufferedAmount > 64000)
            return unavailable();
          ws.send(chunk);
        }, unavailable);
        if (!closed) onReady();
      } else if (
        (event.type === "partial" || event.type === "final") &&
        !finished.has(event.id)
      ) {
        if (event.type === "final") finished.add(event.id);
        onTranscript(event.text, event.type === "final", event.id);
      }
    } catch {
      unavailable();
    }
  };
  return close;
}
