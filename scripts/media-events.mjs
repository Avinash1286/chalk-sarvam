export function observeMedia() {
  const stats = { waitsMs: [], maxPlayers: 0, muted: false, resets: 0 };
  window.chalkBenchmark = stats;
  let waitingSince;
  let previous = 0;
  const record = event => {
    const v = event.target;
    if (!(v instanceof HTMLVideoElement)) return;
    const now = Date.now();
    stats.maxPlayers = Math.max(stats.maxPlayers, document.querySelectorAll("video").length);
    if (event.type === "error") stats.error = true;
    if (event.type === "playing" && !stats.playing) {
      stats.playing = now;
      stats.startSeconds = v.currentTime;
    }
    if (!stats.playing) return;
    stats.muted ||= v.muted || v.volume === 0;
    if (event.type === "waiting" && !v.paused && !v.seeking) waitingSince ??= now;
    if (waitingSince && ["playing", "ended"].includes(event.type)) {
      stats.waitsMs.push(now - waitingSince);
      waitingSince = undefined;
    }
    if (v.currentTime < previous - 0.25) stats.resets++;
    previous = v.currentTime;
    stats.position = previous;
    if (event.type === "ended") {
      stats.ended = now;
      stats.audioDecoded = v.webkitAudioDecodedByteCount > 0;
      const quality = v.getVideoPlaybackQuality();
      stats.frames = quality.totalVideoFrames;
      stats.dropped = quality.droppedVideoFrames;
    }
  };
  for (const name of ["playing", "waiting", "timeupdate", "volumechange", "error", "ended"]) {
    document.addEventListener(name, record, true);
  }
}
