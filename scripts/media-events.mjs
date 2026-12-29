export function observeMedia() {
  const stats = { waitsMs: [], networkStalls: 0, maxPlayers: 0, maxUnmutedPlaying: 0, muted: false, resets: 0 };
  window.chalkBenchmark = stats;
  let previous = 0;
  const record = event => {
    const v = event.target;
    if (v instanceof HTMLMediaElement) {
      const active = [...document.querySelectorAll("audio,video")].filter(
        item => !item.paused && !item.ended && !item.muted && item.volume > 0,
      );
      stats.maxUnmutedPlaying = Math.max(stats.maxUnmutedPlaying, active.length);
    }
    if (!(v instanceof HTMLVideoElement)) return;
    const now = Date.now();
    stats.maxPlayers = Math.max(stats.maxPlayers, document.querySelectorAll("video").length);
    if (event.type === "error") stats.error = true;
    // Chrome can decode before autoplay. This is a decoder observation, not a microphone reading.
    stats.audioDecoded = v.webkitAudioDecodedByteCount > 0;
    if (stats.audioDecoded) stats.audioSeen ??= now;
    if (event.type === "playing" && !stats.playing) {
      stats.playing = now;
      stats.startSeconds = v.currentTime;
      stats.width = v.videoWidth;
      stats.height = v.videoHeight;
    }
    if (!stats.playing) return;
    stats.muted ||= v.muted || v.volume === 0;
    // A network stall may be hidden by the existing buffer. Keep it separate
    // from waiting events that actually interrupt playback.
    if (event.type === "stalled" && !v.paused && !v.seeking)
      stats.networkStalls++;
    if (event.type === "waiting" && !v.paused && !v.seeking) stats.waitingSince ??= now;
    if (stats.waitingSince && ["playing", "ended"].includes(event.type)) {
      stats.waitsMs.push(now - stats.waitingSince);
      delete stats.waitingSince;
    }
    if (v.currentTime < previous - 0.25) stats.resets++;
    previous = v.currentTime;
    stats.position = previous;
    if (event.type === "ended") {
      stats.ended = now;
      const quality = v.getVideoPlaybackQuality();
      stats.frames = quality.totalVideoFrames;
      stats.dropped = quality.droppedVideoFrames;
    }
  };
  for (const name of ["loadeddata", "canplay", "playing", "waiting", "stalled", "timeupdate", "volumechange", "error", "ended"]) {
    document.addEventListener(name, record, true);
  }
}
