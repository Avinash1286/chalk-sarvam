"use strict";

const byId = id => document.getElementById(id);
const video = byId("lesson");
const cover = byId("cover");
const play = byId("play");
const retry = byId("retry");
const download = byId("download");
const statusLine = byId("status");
const job = "/v1/jobs/" + encodeURIComponent(location.pathname.split("/")[2]);
const movie = job + "/lesson.mp4";
const playlist = job + "/index.m3u8";

let state;
let stream;
let attached = false;
let started = false;
let attempting = false;
let fault = false;
let bookmark = 0;
let firstBatch;

function panel(text, action) {
  byId("message").textContent = text;
  byId("message").hidden = !text;
  byId("spinner").hidden = Boolean(action);
  play.hidden = action !== "play";
  retry.hidden = action !== "retry";
  cover.hidden = false;
  video.inert = true;
}

function setStatus(text, kind = "") {
  if (statusLine.textContent !== text) statusLine.textContent = text;
  statusLine.dataset.state = kind;
}

function clock(seconds) {
  const whole = Math.floor(seconds);
  return Math.floor(whole / 60) + ":" + String(whole % 60).padStart(2, "0");
}

function playbackError() {
  if (fault) return;
  bookmark = video.currentTime || bookmark;
  fault = true;
  video.pause();
  stream?.stopLoad();
  panel("Playback was interrupted.", "retry");
  setStatus("Playback unavailable", "error");
}

async function begin() {
  if (attempting || fault || started) return;
  attempting = true;
  try {
    await video.play();
  } catch (error) {
    if (fault) return;
    if (error.name === "NotAllowedError" || error.name === "AbortError") {
      panel("", "play");
    } else {
      playbackError();
    }
  } finally {
    attempting = false;
  }
}

function legacyLead(available) {
  const gained = available - firstBatch.seconds;
  const cost = gained > 0 ? (performance.now()-firstBatch.time)/1000/gained : 1;
  const remaining = Math.max(0, (state.totalSeconds ?? available) - available);
  return 10 + Math.max(0, cost - 1) * remaining;
}

function startWhenReady() {
  if (!attached || started || fault || !play.hidden || video.readyState < 3) return;
  if (state.status === "complete") return begin();
  if (state.status !== "running" || state.streamPlayable === false) return;
  // Match Studio. A worker-approved stream needs two buffered GOPs. Only
  // older streams without a forecast need the publication-rate estimate.
  const available = state.segments.reduce((sum, seconds) => sum + seconds, 0);
  const lead = state.streamPlayable ? 6 : legacyLead(available);
  const needed = Math.min(state.totalSeconds ?? Infinity, lead);
  if (available + 0.05 < needed) return;
  for (let i = 0; i < video.buffered.length; i++) {
    if (video.buffered.start(i) <= video.currentTime + 0.05 &&
        video.buffered.end(i) - video.currentTime >= needed - 0.05) {
      begin();
      return;
    }
  }
}

play.addEventListener("click", begin);
video.addEventListener("canplay", startWhenReady);
video.addEventListener("progress", startWhenReady);
video.addEventListener("playing", () => {
  started = true;
  cover.hidden = true;
  video.inert = false;
});
video.addEventListener("error", playbackError);
video.addEventListener("loadedmetadata", () => {
  if (bookmark > 0) {
    video.currentTime = bookmark;
    bookmark = 0;
  } else if (!started && !stream && state.status !== "complete" && video.seekable.length) {
    // Native HLS may default to the live edge.
    video.currentTime = video.seekable.start(0);
  }
});

function attach() {
  if (attached || fault) return;
  const complete = state.status === "complete";
  if (!complete && !state.segments.length) return;
  panel("Loading your lesson…");
  attached = true;
  if (complete) {
    // Later visits use the saved file. Never swap a playing stream to MP4.
    video.src = movie;
  } else if (window.Hls?.isSupported()) {
    stream = new Hls({
      startPosition: bookmark,
      lowLatencyMode: false,
      enableWorker: false,
    });
    stream.on(Hls.Events.ERROR, (_, data) => {
      // HLS.js handles transient network errors internally.
      if (data.fatal) playbackError();
    });
    stream.attachMedia(video);
    stream.loadSource(playlist);
  } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
    video.src = playlist;
  } else {
    attached = false;
    panel("This browser can play the lesson once it finishes.");
  }
}

retry.addEventListener("click", () => {
  stream?.destroy();
  stream = null;
  video.removeAttribute("src");
  video.load();
  attached = started = fault = false;
  update(state);
});

function update(next) {
  state = next;
  const complete = state.status === "complete";
  const available = state.segments.reduce((sum, seconds) => sum + seconds, 0);
  if (available && !firstBatch) firstBatch = {time: performance.now(), seconds: available};
  byId("duration").textContent = complete
    ? clock(state.totalSeconds ?? available) + " total"
    : available ? clock(available) + " available" : "";
  if (complete) {
    download.href = movie;
    download.hidden = false;
  }
  if (state.status === "failed" || state.status === "cancelled") {
    const text = state.status === "failed" ? "Lesson generation failed" : "Lesson cancelled";
    setStatus(text, "error");
    if (!started) panel(text, "stop");
    return;
  }
  if (fault) return;
  if (complete) setStatus("Lesson ready", "complete");
  else if (available) setStatus("Generating lesson");
  else {
    const queued = state.status === "queued";
    setStatus(queued ? "Queued" : "Generating lesson");
    if (!attached) panel(queued ? "Your lesson is queued." : "Preparing the first drawing…");
  }
  try {
    attach();
  } catch {
    playbackError();
    return;
  }
  startWhenReady();
}

async function poll() {
  const request = new AbortController();
  const timeout = setTimeout(() => request.abort(), 10000);
  let delay = 1000;
  try {
    const response = await fetch(job, {cache: "no-store", signal: request.signal});
    if ([401, 403, 404, 410].includes(response.status)) {
      setStatus("Lesson unavailable", "error");
      if (!started) panel("Open this lesson from an authorized session.", "stop");
      return;
    }
    if (!response.ok) throw new Error("Status unavailable");
    const next = await response.json();
    update(next);
    if (["complete", "failed", "cancelled"].includes(next.status)) return;
  } catch {
    setStatus("Reconnecting…");
    if (!attached) panel("Checking the connection…");
    delay = 3000;
  } finally {
    clearTimeout(timeout);
  }
  setTimeout(poll, delay);
}

poll();
