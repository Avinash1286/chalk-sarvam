// Run against the isolated build only. Never request a lesson or call a provider.
import assert from 'node:assert/strict';
import { readFile, readdir } from 'node:fs/promises';
import { createServer } from 'node:http';
import { chromium } from 'playwright';

const dist = new URL('./dist/', import.meta.url);
const types = {
  'index.html': 'text/html; charset=utf-8',
  'favicon.svg': 'image/svg+xml',
  'style.css': 'text/css',
  'player.js': 'text/javascript',
  'lesson.mp4': 'video/mp4',
  'captions.vtt': 'text/vtt',
  'poster.jpg': 'image/jpeg',
};
assert.deepEqual((await readdir(dist)).sort(), Object.keys(types).sort());
const server = createServer(async (req, res) => {
  const name = req.url === '/' ? 'index.html' : req.url.slice(1);
  if (!Object.hasOwn(types, name)) return res.writeHead(404).end();
  const data = await readFile(new URL(name, dist));
  res.writeHead(200, { 'Content-Type': types[name], 'Content-Length': data.length });
  res.end(data);
});
await new Promise((ready) => server.listen(0, '127.0.0.1', ready));
const baseURL = 'http://127.0.0.1:' + server.address().port;
let browser;
try {
  browser = await chromium.launch({ channel: 'chrome', headless: true });
  for (const width of [1440, 930, 390, 320]) {
    const page = await browser.newPage({ baseURL, viewport: { width, height: 900 } });
    const errors = [];
    page.on('pageerror', (error) => errors.push(error.message));
    page.on('request', (req) => {
      if (new URL(req.url()).origin !== baseURL || req.method() !== 'GET') {
        errors.push('Unexpected network request');
      }
    });
    await page.goto('/');
    const video = page.locator('video');
    assert.equal(await video.count(), 1);
    await page.getByRole('button', { name: 'Read transcript' }).click();
    assert(await page.getByText(/Shorter wavelengths of light/).isVisible());
    assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.getByRole('button', { name: 'Hide transcript' }).click();
    if (process.argv.includes('--screenshots')) {
      await page.waitForFunction(() => document.querySelector('video').readyState >= 1);
      await page.mouse.move(2, 2);
      await page.screenshot({ path: 'showcase/.checks/preview-' + width + '.png', fullPage: true });
    }
    await video.evaluate((v) => { v.textTracks[0].mode = 'showing'; });
    await page.getByRole('button', { name: 'Play lesson' }).click();
    await page.waitForFunction(() => document.querySelector('video').currentTime > 0.5);
    await page.getByRole('button', { name: 'Pause lesson' }).click();
    // Playback and VTT loading are independent. Wait for the track's terminal
    // state and still fail on a network/parse error or an incorrect cue count.
    await page.waitForFunction(() => document.querySelector('video track').readyState >= 2);
    assert.equal(await video.evaluate((v) => v.querySelector('track').readyState), 2);
    assert.equal(await video.evaluate((v) => v.textTracks[0].cues.length), 7);
    if (width === 1440) {
      await page.getByRole('button', { name: 'Play lesson' }).click();
      await page.getByRole('button', { name: 'Replay lesson' }).waitFor();
      assert(await video.evaluate((v) => v.ended && v.duration === 15 && v.webkitAudioDecodedByteCount > 0));
      await page.getByRole('button', { name: 'Replay lesson' }).click();
      await page.waitForFunction(() => !document.querySelector('video').paused);
    }
    assert.deepEqual(errors, []);
    await page.close();
    console.log('Chrome passed at ' + width + 'px');
  }
} finally {
  await browser?.close();
  server.close();
}
