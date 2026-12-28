// Run from the repository root after npm run build:gallery.
// node scripts/tour/capture.mjs
// node scripts/tour/compose.mjs
// node scripts/tour/encode.mjs
// node scripts/tour/check.mjs
// Requires Chrome and FFmpeg (libx264, ffprobe). All outputs stay under outputs/jury28.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { reels } from "./story.mjs";

const lesson = resolve("showcase/gallery-dist/media/neurons.mp4");
const out = resolve("outputs/jury28");
const ff = (args) =>
  execFileSync(
    "ffmpeg",
    [
      "-hide_banner",
      "-v",
      "error",
      "-y",
      "-threads",
      "2",
      "-filter_threads",
      "1",
      "-filter_complex_threads",
      "1",
      ...args,
    ],
    { cwd: out, stdio: "inherit" },
  );

for (const { name, width, seconds, shots } of reels) {
  const clips = JSON.parse(readFileSync(resolve(out, name, "clips.json")));
  const square = width === 1080;
  const movie = square ? "1024:576" : "1344:756";
  const origin = square ? "28:250" : "288:154";
  // Keep a continuous audio timeline apart from video cuts so FFmpeg can
  // trim each phrase at its original sample time.
  const inputs = [
    "-f",
    "concat",
    "-i",
    `${name}/frames.txt`,
    "-vn",
    "-i",
    lesson,
  ];
  const graph = [
    "[0:v]fps=25,scale=out_color_matrix=bt709,format=yuv444p[stage0]",
  ];
  const voices = [];
  clips.forEach(({ start, seek, end }, i) => {
    const duration = (end - start).toFixed(3);
    inputs.push(
      "-threads",
      "1",
      "-an",
      "-ss",
      String(seek),
      "-t",
      duration,
      "-i",
      lesson,
    );
    const delayed = Math.round(start * 25);
    const fade = (duration - 0.02).toFixed(3);
    graph.push(
      `[${i + 2}:v]scale=${movie}:flags=lanczos:out_color_matrix=bt709,setsar=1,settb=1/25,setpts=N+${delayed}[clip${i}]`,
      `[stage${i}][clip${i}]overlay=${origin}:format=yuv444:enable='gte(t,${start})*lt(t,${end})'[stage${i + 1}]`,
      `[1:a]atrim=start=${seek}:duration=${duration},aresample=48000,asetpts=PTS-STARTPTS,` +
        `afade=in:d=0.006,afade=out:st=${fade}:d=0.02,adelay=${delayed * 40}:all=1[voice${i}]`,
    );
    voices.push(`[voice${i}]`);
  });
  graph.push(
    `${voices.join("")}amix=inputs=${clips.length}:normalize=0,apad=whole_dur=${seconds}[sound]`,
    `color=c=0xffc43d:s=${width}x6:r=25:d=${seconds}[line]`,
    `[stage${clips.length}][line]overlay=x='-${width}+${width}*t/${seconds}':y=1074:format=yuv444,format=yuv420p[video]`,
  );
  const video = name + ".mp4";
  ff([
    ...inputs,
    "-filter_complex",
    graph.join(";"),
    "-map",
    "[video]",
    "-map",
    "[sound]",
    "-t",
    String(seconds),
    "-c:v",
    "libx264",
    "-threads",
    "2",
    "-crf",
    "16",
    "-preset",
    "veryfast",
    "-profile:v",
    "high",
    "-level:v",
    "4.0",
    "-colorspace",
    "bt709",
    "-color_primaries",
    "bt709",
    "-color_trc",
    "bt709",
    "-c:a",
    "aac",
    "-ac",
    "2",
    "-ar",
    "48000",
    "-b:a",
    "160k",
    "-movflags",
    "+faststart",
    video,
  ]);
  const {
    streams: [v, a],
  } = JSON.parse(
    execFileSync(
      "ffprobe",
      ["-v", "error", "-show_streams", "-of", "json", video],
      { cwd: out },
    ),
  );
  assert.deepEqual(
    [v.codec_name, v.width, v.height, v.pix_fmt, v.r_frame_rate, +v.nb_frames],
    ["h264", width, 1080, "yuv420p", "25/1", seconds * 25],
  );
  assert.equal(a.codec_name, "aac");
  assert.ok(Math.abs(+a.duration - seconds) < 0.025);
  console.log(video, v.nb_frames + " frames", v.duration + " seconds");
  const sample = shots.map(([start], i) => {
    const stop = shots[i + 1]?.[0] ?? seconds;
    return "eq(n," + Math.round(25 * (start + 0.81 * (stop - start))) + ")";
  });
  const cols = shots.length === 5 ? 5 : square ? 3 : 4;
  const tile = cols + "x" + Math.ceil(shots.length / cols);
  ff([
    "-i",
    video,
    "-vf",
    "select='" +
      sample.join("+") +
      "',scale=" +
      (square ? "360:360" : "480:270") +
      ",tile=" +
      tile,
    "-frames:v",
    "1",
    "-threads",
    "1",
    "-q:v",
    "2",
    name + ".jpg",
  ]);
}
