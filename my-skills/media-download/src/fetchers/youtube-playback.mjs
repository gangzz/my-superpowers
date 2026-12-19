import { fetchCaptions } from './youtube-captions.mjs';
import { execFile, spawn } from 'node:child_process';
import { appendFileSync, mkdtempSync, rmSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { createInterface } from 'node:readline';
import { setTimeout as wait } from 'node:timers/promises';
import { promisify } from 'node:util';

const exec = promisify(execFile);
const MAX_BYTES = 2 * 1024 ** 3;
const MAX_CHUNK_BYTES = 10 * 1024 ** 2;
const END_TOLERANCE = 0.55;
const fail = (code, message) => Object.assign(new Error(message), { code });

// Runs in the job's main page before YouTube creates its MediaSource.
function installPlaybackCapture({ duration, maxChunkBytes }) {
  if (window.top !== window || !window.MediaSource || !window.SourceBuffer) return;
  const buffers = new WeakMap();
  const addBuffer = MediaSource.prototype.addSourceBuffer;
  const append = SourceBuffer.prototype.appendBuffer;
  let nextId = 0;
  let pendingBytes = 0;
  MediaSource.prototype.addSourceBuffer = function addSourceBuffer(type) {
    const buffer = addBuffer.call(this, type);
    buffers.set(buffer, { id: nextId++, type });
    return buffer;
  };
  SourceBuffer.prototype.appendBuffer = function appendBuffer(chunk) {
    const value = append.call(this, chunk);
    const metadata = buffers.get(this);
    if (!metadata || !/^(audio|video)\/(mp4|webm)\b/.test(metadata.type)) return value;
    const player = document.querySelector('#movie_player');
    const video = player?.querySelector('video');
    if (player?.classList.contains('ad-showing') || video?.mediaKeys
      || (Number.isFinite(video?.duration) && Math.abs(video.duration - duration) > 3)) return value;
    const bytes = ArrayBuffer.isView(chunk)
      ? new Uint8Array(chunk.buffer, chunk.byteOffset, chunk.byteLength)
      : new Uint8Array(chunk);
    if (!bytes.length) return value;
    if (bytes.length > maxChunkBytes || pendingBytes + bytes.length > 4 * maxChunkBytes) {
      window.mediaDownloadCaptureError = true;
      return value;
    }
    let binary = '';
    for (let cursor = 0; cursor < bytes.length; cursor += 0x4000) {
      binary += String.fromCharCode(...bytes.subarray(cursor, cursor + 0x4000));
    }
    pendingBytes += bytes.length;
    void window.mediaDownloadAppend({ ...metadata, bytes: btoa(binary) }).catch(() => {
      window.mediaDownloadCaptureError = true;
    }).finally(() => { pendingBytes -= bytes.length; });
    return value;
  };
  window.mediaDownloadCapturePending = () => pendingBytes;
}

function advancePlayback({ duration, nextWindow, canSeek }) {
  const player = document.querySelector('#movie_player');
  const video = player?.querySelector('video');
  const blocked = [...document.querySelectorAll('yt-playability-error-supported-renderers, #movie_player .ytp-error')]
    .filter(node => node.getClientRects().length)
    .map(node => node.textContent.trim()).filter(Boolean).join(' ');
  if (blocked || video?.error || video?.mediaKeys || window.mediaDownloadCaptureError) {
    return {
      login: /sign in|登录|登入/i.test(blocked),
      error: true,
    };
  }
  if (!video) return {};
  video.muted = true;
  const isTarget = !player.classList.contains('ad-showing') && Math.abs(video.duration - duration) < 3;
  if (video.paused && !video.ended) void video.play().catch(() => {});
  if (!isTarget) return {};
  if (video.playbackRate !== 2) video.playbackRate = 2;
  const targetEnd = Math.min(nextWindow + 43, video.duration - 0.3);
  for (let index = 0; index < video.buffered.length; index++) {
    if (video.buffered.start(index) <= nextWindow + 0.15 && video.buffered.end(index) >= targetEnd) {
      return { duration: video.duration, advanced: true };
    }
  }
  if (canSeek && video.readyState >= 1 && !video.seeking
    && (video.currentTime < nextWindow - 2 || video.currentTime > nextWindow + 38)) {
    video.currentTime = nextWindow;
    return { sought: true };
  }
  return {};
}

async function capture(page, access, append) {
  await page.exposeBinding('mediaDownloadAppend', ({ frame }, packet) => {
    if (frame !== page.mainFrame() || frame.url() !== access.url) return;
    append(packet);
  });
  await page.addInitScript(installPlaybackCapture, { duration: access.duration, maxChunkBytes: MAX_CHUNK_BYTES });
  await page.goto(access.url, { waitUntil: 'domcontentloaded', timeout: 20_000 });
  if (new URL(page.url()).hostname === 'accounts.google.com') {
    throw fail('login_required', 'YouTube redirected to sign-in');
  }
  if (page.url() !== access.url) throw fail('content_identity_mismatch', 'YouTube opened a different page');
  const started = performance.now();
  const deadline = started + Math.max(90_000, access.duration * 650);
  let nextWindow = 0;
  let lastSeek = 0;
  while (performance.now() < deadline) {
    const skip = page.locator('.ytp-ad-skip-button, .ytp-skip-ad-button').first();
    if (await skip.isVisible()) await skip.click({ timeout: 1500 }).catch(() => {});
    const state = await page.evaluate(advancePlayback, {
      duration: access.duration, nextWindow, canSeek: performance.now() - lastSeek > 1600,
    });
    if (state.login) throw fail('login_required', 'YouTube requires sign-in to play this video');
    if (state.error) throw fail('youtube_playback_failed', 'The visible YouTube player could not continue');
    if (state.sought) lastSeek = performance.now();
    if (state.advanced) {
      const next = Math.min(nextWindow + 35, state.duration - 1);
      if (next <= nextWindow + 1) {
        await page.waitForFunction(() => window.mediaDownloadCapturePending?.() === 0, null, { timeout: 5000 });
        return state.duration;
      }
      nextWindow = next;
    }
    await wait(800);
  }
  throw fail('youtube_playback_incomplete', 'The visible YouTube player did not buffer the whole video');
}

async function coversTrack(path, duration, ffprobePath) {
  const child = spawn(ffprobePath, ['-v', 'error', '-show_entries', 'packet=pts_time,duration_time',
    '-of', 'csv=p=0', path], { stdio: ['ignore', 'pipe', 'ignore'], timeout: 120_000 });
  const exit = new Promise(resolve => {
    child.once('error', () => resolve(false));
    child.once('close', code => resolve(code === 0));
  });
  const packets = [];
  for await (const line of createInterface({ input: child.stdout, crlfDelay: Infinity })) {
    const [rawStart, rawDuration] = line.split(',');
    if (!rawStart) continue;
    const start = Number(rawStart);
    if (Number.isFinite(start)) packets.push([start, start + (Number(rawDuration) || 0)]);
  }
  return await exit && coversPacketTimeline(packets, duration);
}

export function coversPacketTimeline(packets, duration) {
  if (!packets.length) return false;
  const ordered = [...packets].sort((a, b) => a[0] - b[0]);
  if (ordered[0][0] > 0.08) return false;
  let coveredTo = ordered[0][1];
  for (const [start, end] of ordered) {
    if (start - coveredTo > 0.2) return false;
    coveredTo = Math.max(coveredTo, end);
  }
  return Math.abs(coveredTo - duration) < Math.min(END_TOLERANCE, duration * 0.03);
}

export class YouTubePlaybackFetcher {
  constructor({ ffmpegPath = 'ffmpeg', ffprobePath = 'ffprobe', run = exec } = {}) {
    this.ffmpegPath = ffmpegPath;
    this.ffprobePath = ffprobePath;
    this.run = run;
  }

  async fetch({ page, access, partialPath }) {
    if (!/^[A-Za-z0-9_-]{11}$/.test(access.contentId) ||
        access.url !== 'https://www.youtube.com/watch?v=' + access.contentId) {
      throw fail('content_identity_mismatch', 'Expected a canonical YouTube playback URL');
    }
    if (!page) throw fail('browser_page_required', 'YouTube playback fetcher needs the visible job page');
    if (access.caption) return fetchCaptions({ page, access, partialPath });
    const directory = mkdtempSync(join(dirname(partialPath), '.youtube-playback-'));
    const tracks = new Map();
    let bytes = 0;
    let accepting = true;
    const append = ({ id, type, bytes: encoded }) => {
      if (!accepting) return;
      if (!Number.isSafeInteger(id) || id < 0 || typeof encoded !== 'string'
        || encoded.length > Math.ceil(MAX_CHUNK_BYTES / 3) * 4
        || !/^(audio|video)\/(mp4|webm)\b/.test(type)) {
        throw fail('youtube_playback_chunk_invalid', 'YouTube player returned an invalid media fragment');
      }
      const buffer = Buffer.from(encoded, 'base64');
      bytes += buffer.length;
      if (!buffer.length || bytes > MAX_BYTES) throw fail('media_too_large', 'YouTube playback exceeded its media size limit');
      const track = tracks.get(id) ?? { kind: type.split('/')[0], path: join(directory, `track-${id}`) };
      tracks.set(id, track);
      appendFileSync(track.path, buffer, { mode: 0o600 });
    };

    try {
      const duration = await capture(page, access, append);
      accepting = false;
      // Leave the player before muxing so it cannot autoplay or send more fragments.
      await page.goto('about:blank', { waitUntil: 'domcontentloaded', timeout: 5000 });
      const selected = {};
      for (const { kind, path } of tracks.values()) {
        if (!selected[kind] && await coversTrack(path, duration, this.ffprobePath)) selected[kind] = path;
      }
      if (!selected.audio || !selected.video) {
        throw fail('youtube_playback_incomplete', 'Captured YouTube audio and video do not cover the full timeline');
      }
      try {
        const options = { timeout: 600_000, maxBuffer: 1024 ** 2 };
        await this.run(this.ffmpegPath, ['-v', 'error', '-xerror', '-nostdin', '-n',
          '-i', selected.video, '-i', selected.audio, '-map', '0:v:0', '-map', '1:a:0',
          '-c:v', 'copy', '-c:a', 'aac', '-movflags', '+faststart', '-f', 'mp4', partialPath], options);
        await this.run(this.ffmpegPath, ['-v', 'error', '-xerror', '-nostdin', '-i', partialPath,
          '-map', '0:v:0', '-map', '0:a:0', '-f', 'null', '-'], options);
      } catch (error) {
        throw fail('youtube_playback_decode_failed', 'The captured YouTube media failed mux or full decode verification');
      }
    } finally {
      accepting = false;
      rmSync(directory, { recursive: true, force: true });
    }
  }
}
