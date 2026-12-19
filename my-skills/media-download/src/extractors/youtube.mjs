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

function subtitleAssets(player, playback) {
  const list = player.captions?.playerCaptionsTracklistRenderer;
  if (!list?.captionTracks?.length) return [];
  // The selected audio can be a dub. Prefer the original track (.4).
  const audio = list.audioTracks ?? [];
  const original = audio.find(track => track.audioTrackId?.endsWith('.4'))
    ?? (audio.length === 1 ? audio[0] : undefined);
  const candidates = [];
  for (const track of list.captionTracks) {
    if (!URL.canParse(track.baseUrl)) continue;
    const url = new URL(track.baseUrl);
    const params = url.searchParams;
    const language = track.languageCode;
    const automatic = track.kind === 'asr';
    if (url.origin !== 'https://www.youtube.com' || url.pathname !== '/api/timedtext'
        || params.has('tlang') || params.get('v') !== playback.contentId
        || !language || params.get('lang') !== language || !track.vssId
        || (params.get('kind') === 'asr') !== automatic) continue;
    candidates.push({ language, automatic, id: track.vssId, name: params.get('name') ?? '' });
  }
  const asr = candidates.filter(track => track.automatic);
  const language = original?.audioTrackId?.split('.')[0]
    ?? (asr.length === 1 && audio.length <= 1 ? asr[0].language : undefined);
  return candidates.flatMap(track => {
    const isOriginal = language === track.language || language?.startsWith(track.language + '-') === true;
    if (track.automatic && !isOriginal) return [];
    return [{
      id: 'subtitle-' + track.id, kind: 'subtitle', format: 'vtt',
      language: track.language, automatic: track.automatic, isOriginal,
      access: { ...playback, caption: track },
    }];
  });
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

export function createYouTubeExtractor({ getPlayer = readPlayer } = {}) {
  return Object.freeze({
    id: 'youtube',
    playbackLabel: 'youtube-browser-playback',
    browserCapability: 'visible-required',
    matches: url => resolveYouTubeUrl(url) !== null,
    async extract({ url, job, page } = {}) {
      const source = resolveYouTubeUrl(url);
      if (!source) throw fail('unsupported_url', 'Expected one public YouTube video URL');
      const policy = job?.selectionPolicy;
      if (policy?.omitVideo && !policy.subtitles) {
        throw fail('unsupported_mode', 'Omitting YouTube video requires a subtitle request');
      }
      const player = await getPlayer(page, source);
      const manifest = youtubeManifestFromPlayer(player, source);
      if (policy?.subtitles) manifest.assets.push(...subtitleAssets(player, manifest.assets[0].access));
      return manifest;
    },
  });
}

export const youtubeExtractor = createYouTubeExtractor();
