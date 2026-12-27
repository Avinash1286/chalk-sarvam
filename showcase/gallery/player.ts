import { useEffect, useRef, type RefObject } from "react";
import type { Question } from "./practice";

export const lengthLabel = (seconds: number) => {
  const s = Math.round(seconds);
  return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
};

// Bound a replay to the spoken phrase on the original player. Any ordinary
// seek or pause returns the native player to unrestricted playback.
export function useReplay(video: RefObject<HTMLVideoElement | null>) {
  const cancel = useRef<(() => void) | null>(null);
  useEffect(() => () => cancel.current?.(), []);
  function stop() {
    cancel.current?.();
    video.current?.pause();
  }
  function replay({ startMs, endMs }: Question) {
    const player = video.current;
    if (!player) return;
    cancel.current?.();
    const from = startMs / 1000;
    const to = endMs / 1000;
    let frame = 0;
    const release = () => {
      cancelAnimationFrame(frame);
      player.removeEventListener("timeupdate", check);
      player.removeEventListener("seeking", seek);
      player.removeEventListener("pause", pause);
      if (cancel.current === release) cancel.current = null;
    };
    const pause = () => {
      if (player.paused) release();
    };
    const seek = () => {
      if (Math.abs(player.currentTime - from) > 0.05) release();
    };
    const check = () => {
      if (player.seeking || player.currentTime < to) return;
      release();
      player.pause();
    };
    const tick = () => {
      check();
      if (cancel.current === release) frame = requestAnimationFrame(tick);
    };
    cancel.current = release;
    player.currentTime = from;
    player.addEventListener("timeupdate", check);
    player.addEventListener("seeking", seek);
    player.addEventListener("pause", pause);
    frame = requestAnimationFrame(tick);
    player.scrollIntoView({ block: "nearest" });
    void player.play().catch(() => {
      if (cancel.current === release) {
        release();
        player.focus();
      }
    });
  }
  return { stop, replay, cancelReplay: () => cancel.current?.() };
}
