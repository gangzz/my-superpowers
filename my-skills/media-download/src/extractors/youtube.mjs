import { execFile } from 'node:child_process';
import { promisify } from 'node:util';

const runDefault = promisify(execFile);
const fail = (code, message) => Object.assign(new Error(message), { code });

export function resolveYouTubeUrl(value) {
  try {
    const url = new URL(value);
    if (!['http:', 'https:'].includes(url.protocol)) return null;
    let id;
    if (url.hostname === 'youtu.be') id = url.pathname.slice(1);
    else if (['youtube.com', 'www.youtube.com', 'm.youtube.com'].includes(url.hostname)) {
      id = url.pathname === '/watch' ? url.searchParams.get('v') : /^\/(?:shorts|embed)\/([^/]+)\/?$/.exec(url.pathname)?.[1];
    }
    if (!/^[A-Za-z0-9_-]{11}$/.test(id ?? '')) return null;
    return { contentId: id, canonicalUrl: `https://www.youtube.com/watch?v=${id}` };
  } catch {
    return null;
  }
}

function isSubtitleUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === 'https:' && !url.username && !url.password
      && ['www.youtube.com', 'youtube.com'].includes(url.hostname)
      && url.pathname === '/api/timedtext' && !url.searchParams.has('tlang');
  } catch {
    return false;
  }
}

export function youtubeManifestFromInfo(info, source) {
  if (info?.id !== source.contentId || resolveYouTubeUrl(info.webpage_url)?.contentId !== source.contentId) {
    throw fail('content_identity_mismatch', 'YouTube returned a different work');
  }
  if (info.entries || info._type === 'playlist' || info.is_live || info.is_upcoming) {
    throw fail('unsupported_content', 'Only single public, non-live YouTube videos are supported');
  }
  const assets = [];
  for (const [automatic, groups] of [[false, info.subtitles ?? {}], [true, info.automatic_captions ?? {}]]) {
    for (const [key, formats] of Object.entries(groups)) {
      const isOriginal = key.endsWith('-orig') || key === info.language;
      if (automatic && !isOriginal) continue;
      const format = formats.find(item => item.ext === 'vtt' && isSubtitleUrl(item.url));
      if (!format) continue;
      assets.push({
        id: `subtitle-${automatic ? 'auto' : 'author'}-${key}`,
        kind: 'subtitle',
        format: 'vtt',
        language: key.replace(/-orig$/, ''),
        automatic,
        isOriginal,
        access: { mode: 'direct-http', url: format.url, requestHeaders: info.http_headers ?? {} },
      });
    }
  }
  if (!assets.length) throw fail('subtitles_unavailable', 'YouTube has no supported subtitle resources for this work');
  return {
    schemaVersion: 1,
    source: { site: 'youtube', ...source },
    ...(info.channel_id && info.channel ? {
      author: { id: info.channel_id, nickname: info.channel, url: `https://www.youtube.com/channel/${info.channel_id}` },
    } : {}),
    content: { kind: 'video', title: info.title ?? '', description: info.description ?? '', duration: info.duration ?? null },
    assets,
    evidence: { discovery: 'yt-dlp-youtube-subtitles' },
  };
}

export function youtubeManifestFromPlayer(player, source) {
  const details = player?.videoDetails;
  const status = player?.playabilityStatus?.status;
  if (status === 'LOGIN_REQUIRED') throw fail('login_required', 'YouTube requires sign-in to play this video');
  if (status !== 'OK') throw fail('youtube_unplayable', 'YouTube did not make this video playable');
  if (details?.videoId !== source.contentId) throw fail('content_identity_mismatch', 'YouTube returned a different work');
  const duration = Number(details.lengthSeconds);
  if (!Number.isFinite(duration) || duration <= 0 || details.isLive || details.isUpcoming) {
    throw fail('unsupported_content', 'Only single, non-live YouTube videos with a finite duration are supported');
  }
  return {
    schemaVersion: 1,
    source: { site: 'youtube', ...source },
    ...(details.channelId && details.author ? {
      author: { id: details.channelId, nickname: details.author, url: `https://www.youtube.com/channel/${details.channelId}` },
    } : {}),
    content: { kind: 'video', title: details.title ?? '', description: details.shortDescription ?? '', duration },
    assets: [{
      id: 'youtube-player',
      kind: 'video',
      isCurrent: true,
      tracks: { video: true, audio: true },
      access: { mode: 'browser-playback', url: source.canonicalUrl, contentId: source.contentId, duration },
    }],
    evidence: { discovery: 'youtube-watch-player' },
  };
}

export function parseWatchPlayer(html) {
  const assignment = /(?:var\s+ytInitialPlayerResponse|window\["ytInitialPlayerResponse"\])\s*=\s*(?=\{)/u.exec(html);
  if (!assignment) throw fail('youtube_response_invalid', 'YouTube watch page did not expose player metadata');
  const start = assignment.index + assignment[0].length;
  let depth = 0;
  let quoted = false;
  for (let index = start; index < html.length; index++) {
    const character = html[index];
    if (quoted && character === '\\') {
      index++;
    } else if (character === '"') {
      quoted = !quoted;
    } else if (!quoted && character === '{') {
      depth++;
    } else if (!quoted && character === '}' && --depth === 0) {
      try {
        return JSON.parse(html.slice(start, index + 1));
      } catch {
        break;
      }
    }
  }
  throw fail('youtube_response_invalid', 'YouTube watch page returned invalid player metadata');
}

async function readPlayer(page, source) {
  if (!page) throw fail('browser_page_required', 'YouTube video download needs a visible browser page');
  const response = await page.request.get(source.canonicalUrl, { timeout: 20_000 });
  try {
    const location = new URL(response.url());
    if (location.hostname === 'accounts.google.com') throw fail('login_required', 'YouTube redirected to sign-in');
    if (!response.ok() || resolveYouTubeUrl(location.href)?.contentId !== source.contentId) {
      throw fail('youtube_watch_unavailable', 'YouTube did not return the requested watch page');
    }
    return parseWatchPlayer(await response.text());
  } finally {
    await response.dispose();
  }
}

async function readSubtitleInfo(run, source) {
  let stdout;
  try {
    ({ stdout } = await run('yt-dlp', [
      '--ignore-config', '--skip-download', '--dump-single-json', '--no-playlist',
      '--no-warnings', '--no-check-formats', '--ignore-no-formats-error',
      '--socket-timeout', '20', '--retries', '0', source.canonicalUrl,
    ], { encoding: 'utf8', timeout: 120_000, maxBuffer: 32 * 1024 * 1024 }));
  } catch (error) {
    if (error.code === 'ENOENT') throw fail('dependency_missing', 'YouTube subtitle extraction requires yt-dlp on PATH');
    throw fail('youtube_extraction_failed', 'Unable to resolve subtitles for this public video');
  }
  try {
    return JSON.parse(stdout);
  } catch {
    throw fail('youtube_response_invalid', 'yt-dlp returned invalid subtitle metadata');
  }
}

export function createYouTubeExtractor({ run = runDefault, getPlayer = readPlayer } = {}) {
  return Object.freeze({
    id: 'youtube',
    browserCapability: 'visible-required',
    matches: url => resolveYouTubeUrl(url) !== null,
    requiresBrowser: ({ job }) => !job?.selectionPolicy?.omitVideo,
    async extract({ url, job, page } = {}) {
      const source = resolveYouTubeUrl(url);
      if (!source) throw fail('unsupported_url', 'Expected one public YouTube video URL');
      const policy = job?.selectionPolicy;
      const subtitles = policy?.subtitles
        ? youtubeManifestFromInfo(await readSubtitleInfo(run, source), source)
        : null;
      if (policy?.omitVideo) {
        if (!subtitles) throw fail('unsupported_mode', 'Omitting YouTube video requires a subtitle request');
        return subtitles;
      }
      const video = youtubeManifestFromPlayer(await getPlayer(page, source), source);
      if (subtitles) video.assets.push(...subtitles.assets);
      return video;
    },
  });
}

export const youtubeExtractor = createYouTubeExtractor();
