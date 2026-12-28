// Make editorial frames from the captured UI. Keep the lesson and text in
// separate rectangles. Only the click marker is drawn over the website.
import assert from "node:assert/strict";
import { readFile, writeFile, mkdir } from "node:fs/promises";
import { join, resolve } from "node:path";
import { chromium } from "playwright";
import { reels } from "./story.mjs";

const root = resolve("outputs/jury28");
const read = async (path) => (await readFile(path)).toString("base64");
const logo =
  "data:image/svg+xml;base64," +
  (await read("showcase/gallery-dist/favicon.svg"));
const assets = JSON.parse(await readFile(join(root, "capture/shots.json")));
async function picture(name) {
  if (!name) return null;
  assert(assets[name], "Missing Chrome view: " + name);
  const src =
    "data:image/png;base64," +
    (await read(join(root, "capture", name + ".png")));
  return { src, tap: assets[name].tap };
}

// This function runs in Chrome. Capture the natural app pixels with a
// fixed margin on every side, preserving their aspect ratio at both sizes.
async function frame({ w, title, caption, label, logo, main, action, board }) {
  const c = document.createElement("canvas");
  c.width = w;
  c.height = 1080;
  const ctx = c.getContext("2d");
  const square = w === 1080;
  ctx.imageSmoothingQuality = "high";
  ctx.fillStyle = "#161e30";
  ctx.fillRect(0, 0, w, c.height);
  const load = async (src) => {
    const img = new Image();
    img.src = src;
    await img.decode();
    return img;
  };
  const type = (str, size, weight, color, x, y, space, align = "left") => {
    ctx.fillStyle = color;
    ctx.textAlign = align;
    ctx.textBaseline = "middle";
    ctx.letterSpacing = size > 40 ? "-1px" : "0px";
    do {
      ctx.font = weight + " " + size + "px 'Segoe UI',system-ui,sans-serif";
      size--;
    } while (ctx.measureText(str).width > space);
    if (size < 26) throw Error("Shorten " + str);
    ctx.fillText(str, x, y);
  };
  ctx.drawImage(await load(logo), 34, 20, 86, 86);
  type("Chalk AI", 44, 700, "#fff", 130, 62, 202);
  type(label, 29, 600, "#ffce61", w - 54, 64, 550, "right");
  if (!square) {
    ctx.fillStyle = "#46536c";
    ctx.fillRect(364, 40, 2, 56);
    type(title, 50, 650, "#fff", 408, 62, 1030);
  } else type(title, 60, 650, "#fff", w / 2, 156, w - 88, "center");
  const link = "chalk-sarvam.vercel.app";
  if (square) {
    type(caption, 44, 600, "#fff", 540, 931, 1000, "center");
    type(link, 36, 600, "#ffce61", 540, 1006, 1000, "center");
  } else {
    type(caption, 38, 500, "#fff", 56, 1000, 1330);
    type(link, 34, 600, "#ffce61", w - 56, 1000, 420, "right");
  }
  const surface = square ? [22, 210, 1036, 656] : [40, 132, 1840, 800];
  ctx.fillStyle = "#fff";
  ctx.beginPath();
  ctx.roundRect(...surface, 28);
  ctx.fill();
  let click = null;
  async function place(pic, maxW, maxH, cy) {
    const img = await load(pic.src);
    const scale = Math.min(maxW / img.width, maxH / img.height);
    const width = img.width * scale,
      height = img.height * scale;
    const x = (w - width) / 2,
      y = cy - height / 2;
    ctx.drawImage(img, x, y, width, height);
    if (pic.tap) click = [x + pic.tap[0] * width, y + pic.tap[1] * height];
  }
  if (main) {
    if (board && !square) {
      await place(main, 1200, 632, 474);
      if (action) await place(action, 990, 96, 854);
    } else {
      await place(
        main,
        w - (square ? 70 : 120),
        square ? 604 : 752,
        square ? 538 : 532,
      );
    }
  }
  window.plate = c;
  return { image: c.toDataURL().split(",")[1], click };
}

function pointer({ click, t }) {
  const plate = window.plate;
  const c = document.createElement("canvas");
  c.width = plate.width;
  c.height = plate.height;
  const ctx = c.getContext("2d");
  ctx.drawImage(plate, 0, 0);
  const travel = (1 + Math.cos(Math.PI * Math.min(1, t / 0.8))) / 2;
  ctx.translate(
    click[0] + (click[0] > c.width / 2 ? -1 : 1) * 145 * travel,
    click[1] + (click[1] > 625 ? -76 : 76) * travel,
  );
  ctx.globalAlpha = Math.min(1, 5 * t);
  ctx.fillStyle = "rgba(255,196,50,.35)";
  ctx.strokeStyle = "#da8400";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.arc(0, 0, 29 - 13 * Math.max(0, (t - 0.8) * 5), 0, 2 * Math.PI);
  ctx.fill();
  ctx.stroke();
  ctx.lineJoin = "round";
  ctx.strokeStyle = "#fff";
  ctx.lineWidth = 4;
  ctx.fillStyle = "#161e30";
  const arrow = new Path2D(
    "M 0 0 L 11 48 L 21 33 L 35 51 L 45 44 L 31 27 L 50 24 Z",
  );
  ctx.fill(arrow);
  ctx.stroke(arrow);
  return c.toDataURL().split(",")[1];
}

// Reuse each still until the next action instead of encoding redundant PNGs.
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const page = await browser.newPage();
  for (const { name, shots, seconds, width } of reels) {
    const dir = join(root, name);
    await mkdir(dir, { recursive: true });
    const durations = [],
      clips = [];
    async function save(image, frames) {
      assert(frames >= 1);
      await writeFile(
        join(dir, durations.length + ".png"),
        Buffer.from(image, "base64"),
      );
      durations.push(frames);
    }
    for (const [i, [start, source, title, caption]] of shots.entries()) {
      const end = shots[i + 1]?.[0] ?? seconds;
      const frames = Math.round((end - start) * 25);
      const movie = typeof source === "number",
        board = /^(open|closed)\d$/.test(source);
      if (movie) {
        // Adjacent captions never break a sentence or seek a second time.
        const prev = clips.at(-1);
        if (
          prev &&
          prev.end === start &&
          Math.abs(prev.seek + start - prev.start - source) < 0.001
        )
          prev.end = end;
        else clips.push({ start, end, seek: source });
      }
      const control =
        board && width === 1920
          ? await picture(
              source === "closed2"
                ? "follow"
                : source === "open2"
                  ? null
                  : source + "-next",
            )
          : null;
      const label = movie
        ? "Sarvam Bulbul narration"
        : board
          ? "Guided tutor"
          : "Guided preview";
      const views = board ? 36 : 1;
      for (let n = 0; n < views; n++) {
        const main = movie
          ? null
          : await picture(board ? source + "-" + n : source);
        const { image, click } = await page.evaluate(frame, {
          w: width,
          title,
          caption,
          label,
          logo,
          main,
          action: control,
          board,
        });
        if (n < views - 1) {
          await save(image, 1);
          continue;
        }
        const taps = click ? 17 : 0;
        await save(image, frames - n - taps);
        for (let j = 1; j <= taps; j++)
          await save(await page.evaluate(pointer, { click, t: j / taps }), 1);
      }
    }
    assert.equal(
      durations.reduce((a, b) => a + b),
      seconds * 25,
    );
    const list = durations
      .map((frames, i) => "file " + i + ".png\nduration " + frames / 25 + "\n")
      .join("");
    await writeFile(
      join(dir, "frames.txt"),
      list + "file " + (durations.length - 1) + ".png\n",
    );
    await writeFile(join(dir, "clips.json"), JSON.stringify(clips));
    console.log(name, durations.length, "unique frames");
  }
} finally {
  await browser.close();
}
