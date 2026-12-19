import { writeFileSync } from 'node:fs';
import { setTimeout as wait } from 'node:timers/promises';

function timestamp(ms) {
  const pad = (value, size = 2) => String(Math.floor(value)).padStart(size, '0');
  return pad(ms / 3600000) + ':' + pad(ms / 60000 % 60) + ':' + pad(ms / 1000 % 60) + '.' + pad(ms % 1000, 3);
}

export function captionsToVtt(body) {
  const cues = [];
  for (const event of body.events) {
    if (!event.segs) continue; // Window positioning and styling events.
    const text = event.segs.map(segment => segment.utf8).join('').trim()
      .replace(/\r\n?/g, '\n').replace(/\n[ \t\n]*\n/g, '\n')
      .replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');
    if (!text) continue;
    const { tStartMs: start, dDurationMs: duration } = event;
    if (!Number.isSafeInteger(start) || start < 0 || !Number.isSafeInteger(duration) || duration <= 0) {
      throw new Error('Invalid caption timing');
    }
    cues.push(timestamp(start) + ' --> ' + timestamp(start + duration) + '\n' + text);
  }
  if (!cues.length) throw new Error('No caption text');
  const vtt = 'WEBVTT\n\n' + cues.join('\n\n') + '\n';
  if (Buffer.byteLength(vtt) > 5 * 1024 * 1024) throw new Error('Subtitle size limit exceeded');
  return vtt;
}

export function matchesCaption(value, { contentId, caption }) {
  const url = new URL(value);
  const params = url.searchParams;
  return url.origin === 'https://www.youtube.com' && url.pathname === '/api/timedtext'
    && params.get('v') === contentId && params.get('lang') === caption.language
    && (params.get('name') ?? '') === caption.name && !params.has('tlang')
    && (params.get('kind') ?? '') === (caption.automatic ? 'asr' : '');
}

// Run in the player page's main world so that its caption controls are available.
function requestTrack({ contentId, caption }) {
  const player = document.querySelector('#movie_player');
  const video = player?.querySelector('video');
  if (!video) return false;
  video.muted = true;
  if (video.paused && !video.ended) void video.play().catch(() => {});
  if (player.classList.contains('ad-showing')) {
    const skip = player.querySelector('.ytp-skip-ad-button, .ytp-ad-skip-button-modern, .ytp-ad-skip-button');
    if (skip?.checkVisibility() && !skip.disabled) skip.click();
    return false;
  }
  if (player.getVideoData?.().video_id !== contentId || !player.setOption) return false;
  const cc = player.querySelector('.ytp-subtitles-button');
  if (cc?.getAttribute('aria-pressed') === 'false' && !cc.disabled) {
    cc.click();
    return false;
  }
  const tracks = player.getOption('captions', 'tracklist', { includeAsr: true }) ?? [];
  const track = tracks.find(item => item.vssId === caption.id) ?? tracks.find(item =>
    item.languageCode === caption.language && (item.kind === 'asr') === caption.automatic
    && (item.name ?? '') === caption.name);
  player.setOption('captions', 'track', track ?? {
    languageCode: caption.language, kind: caption.automatic ? 'asr' : '', vssId: caption.id,
  });
  return true;
}

const fail = (code, message) => Object.assign(new Error(message), { code });

export async function fetchCaptions({ page, access, partialPath }) {
  let response;
  const observe = res => {
    if (res.status() === 200 && matchesCaption(res.url(), access)) response = res;
  };
  page.on('response', observe);
  try {
    await page.goto(access.url, { waitUntil: 'domcontentloaded', timeout: 30_000 });
    if (URL.canParse(page.url()) && new URL(page.url()).hostname === 'accounts.google.com') {
      throw fail('login_required', 'YouTube requires sign-in to load captions');
    }
    if (page.url() !== access.url) {
      throw fail('content_identity_mismatch', 'YouTube opened a different page');
    }
    const deadline = Date.now() + 150_000;
    let nextRequest = 0;
    while (!response && Date.now() < deadline) {
      if (Date.now() >= nextRequest && await page.evaluate(requestTrack, access, false)) {
        nextRequest = Date.now() + 5000;
      }
      await wait(400);
    }
    if (!response) throw new Error('Player did not load the requested caption track');
    const body = await response.body();
    if (body.length > 16 * 1024 * 1024) throw new Error('Caption response size limit exceeded');
    const vtt = captionsToVtt(JSON.parse(body.toString('utf8')));
    writeFileSync(partialPath, vtt, { flag: 'wx', mode: 0o600 });
  } finally {
    page.off('response', observe);
  }
}
