import { resolvePart, loadIndex, loadTrack, requestQuality, tierHeight } from './bilibili-parts.mjs';

const BILIBILI_HOSTS = new Set([
  'bilibili.com',
  'www.bilibili.com',
  'm.bilibili.com',
]);

function codedError(code, message, details = {}) {
  const error = new Error(message);
  error.code = code;
  Object.assign(error, details);
  return error;
}

function parseHttpUrl(value) {
  try {
    const url = new URL(value);
    return ['http:', 'https:'].includes(url.protocol) ? url : null;
  } catch {
    return null;
  }
}

function isBilibiliHost(hostname) {
  return BILIBILI_HOSTS.has(hostname) || hostname.endsWith('.bilibili.com');
}

export function extractBilibiliContentId(value) {
  const url = parseHttpUrl(value);
  if (!url || !isBilibiliHost(url.hostname)) return null;
  const match = url.pathname.match(/^\/video\/(BV[0-9A-Za-z]{10})\/?$/u);
  return match?.[1] ?? null;
}

function canonicalVideoUrl(value, bvid) {
  const input = parseHttpUrl(value);
  const values = input.searchParams.getAll('p');
  const part = values[0];
  if (values.length > 1 || (part !== undefined && !/^[1-9]\d{0,4}$/u.test(part))) {
    throw codedError('part_not_found', 'Invalid Bilibili part');
  }
  const canonical = new URL(`https://www.bilibili.com/video/${bvid}/`);
  if (Number(part) > 1) canonical.searchParams.set('p', part);
  return canonical.toString();
}

async function currentPageUrl(page) {
  const value = typeof page?.url === 'function' ? page.url() : null;
  return typeof value === 'string' ? value : null;
}

async function readPageRequestHeaders(page) {
  const referer = await currentPageUrl(page);
  let browser = {};
  try {
    browser = await page.evaluate(() => ({
      userAgent: navigator.userAgent,
      acceptLanguage: Array.isArray(navigator.languages) && navigator.languages.length > 0
        ? navigator.languages.join(',')
        : navigator.language,
    }));
  } catch {}
  return {
    accept: '*/*',
    ...(browser?.userAgent ? { 'user-agent': browser.userAgent } : {}),
    ...(browser?.acceptLanguage ? { 'accept-language': browser.acceptLanguage } : {}),
    ...(referer ? { referer } : {}),
  };
}

async function pageAccessState(page) {
  try {
    return await page.evaluate(() => {
      const body = document.body?.innerText ?? '';
      const captcha = /验证码|安全验证|访问异常|完成验证|拖动滑块/u.test(body)
        || Boolean(document.querySelector('[class*="captcha" i], iframe[src*="captcha" i]'));
      if (captcha) return { state: 'captcha' };
      if (/登录后观看|登录后可继续/u.test(body)) return { state: 'login_required' };
      if (/视频不见了|稿件不可见|视频已失效|404/u.test(body)) return { state: 'unavailable' };
      return { state: 'ready' };
    });
  } catch {
    return { state: 'unavailable' };
  }
}

function mediaUrls(track) {
  const values = [
    track?.baseUrl ?? track?.base_url,
    ...(track?.backupUrl ?? track?.backup_url ?? []),
  ];
  const seen = new Set();
  return values.filter((value) => {
    if (typeof value !== 'string' || !parseHttpUrl(value) || seen.has(value)) return false;
    seen.add(value);
    return true;
  });
}

function cleanTitle(value) {
  return typeof value === 'string'
    ? value.replace(/_哔哩哔哩_bilibili$/u, '').trim() || null
    : null;
}

function inputPartNumber(value) {
  const part = Number.parseInt(parseHttpUrl(value)?.searchParams.get('p') ?? '1', 10);
  return Number.isInteger(part) && part > 0 ? part : 1;
}

function dashAssets({ data, requestHeaders }) {
  const videos = Array.isArray(data?.dash?.video) ? data.dash.video : [];
  const audios = Array.isArray(data?.dash?.audio) ? data.dash.audio : [];
  const assets = [];

  videos.forEach((track, index) => {
    const urls = mediaUrls(track);
    if (urls.length === 0) return;
    const quality = Number(track.id);
    assets.push({
      id: `bilibili:video-${String(index + 1).padStart(4, '0')}`,
      kind: 'video',
      qualityHeight: tierHeight(quality),
      qualityId: quality,
      width: Number(track.width) || null,
      height: Number(track.height) || null,
      bitrate: Number(track.bandwidth) || null,
      codec: typeof track.codecs === 'string' ? track.codecs : null,
      isCurrent: Number.isFinite(quality) && quality === Number(data.quality),
      tracks: { video: true, audio: false },
      access: {
        mode: 'browser-session',
        url: urls[0],
        fallbackUrls: urls.slice(1),
        requestHeaders,
      },
      evidenceRefs: [`playurl:dash.video:${index}`],
    });
  });

  audios.forEach((track, index) => {
    const urls = mediaUrls(track);
    if (urls.length === 0) return;
    assets.push({
      id: `bilibili:audio-${String(index + 1).padStart(4, '0')}`,
      kind: 'audio',
      bitrate: Number(track.bandwidth) || null,
      codec: typeof track.codecs === 'string' ? track.codecs : null,
      tracks: { video: false, audio: true },
      access: {
        mode: 'browser-session',
        url: urls[0],
        fallbackUrls: urls.slice(1),
        requestHeaders,
      },
      evidenceRefs: [`playurl:dash.audio:${index}`],
    });
  });
  return assets;
}

function makeManifest({bvid, canonicalUrl, payload, cid, discovery, requestHeaders, metadata, part}) {
  if (payload?.code !== 0 || !payload?.data) {
    throw codedError('playinfo_failed', `Bilibili playurl failed: ${payload?.message ?? payload?.code ?? 'unknown'}`);
  }

  if (part?.duration && (!payload.data.timelength || Math.abs(payload.data.timelength / 1000 - part.duration) > 2)) {
    throw codedError('content_identity_mismatch', 'Bilibili duration does not match selected part');
  }
  const assets = dashAssets({ data: payload.data, requestHeaders });
  for (const asset of assets) {
    asset.access.retryRanges = true;
    if (discovery === 'chrome-bilibili-playurl') {
      asset.access.mode = 'direct-http';
      asset.access.rejectRedirects = true;
    }
  }
  if (!assets.some(({ kind }) => kind === 'video') || !assets.some(({ kind }) => kind === 'audio')) {
    throw codedError('target_media_missing', 'Bilibili playurl has no usable DASH video and audio tracks');
  }
  return {
    schemaVersion: 1,
    source: { site: 'bilibili', contentId: bvid, canonicalUrl,
      page:part.page, cid:part.cid, label:part.label },
    verification: {dimensions:true, durationTolerance:2},
    content: {
      kind: 'video',
      title: cleanTitle(metadata?.title),
      description: metadata?.description ?? null,
      duration: Number(payload.data.timelength) > 0 ? Number(payload.data.timelength) / 1000 : null,
    },
    assets,
    evidence: {
      identityRule: 'view BV + page -> CID -> DASH tracks',
      discovery,
      cid,
      quality: Number(payload.data.quality) || null,
    },
  };
}

export function createBilibiliExtractor({
  navigationTimeoutMs = 60_000,
} = {}) {
  return Object.freeze({
    id: 'bilibili',
    browserCapability: 'visible-required',

    matches(value) {
      return extractBilibiliContentId(value) != null;
    },

    async detectAccessState({ page } = {}) {
      if (!page) return { state: 'unavailable' };
      return pageAccessState(page);
    },

    manualEntryUrl({ job } = {}) {
      return job?.url;
    },

    validateRequest(job) {
      canonicalVideoUrl(job.url, extractBilibiliContentId(job.url));
      requestQuality(job.selectionPolicy);
      if (job.selectionPolicy?.subtitles) throw codedError('unsupported_mode', 'Bilibili subtitles are unsupported');
    },

    async extract({url, page, job, connection} = {}) {
      const bvid = extractBilibiliContentId(url);
      if (!bvid) throw codedError('content_id_unresolved', 'Unable to resolve the Bilibili BV ID');
      const canonicalUrl = canonicalVideoUrl(url, bvid);
      const number = inputPartNumber(canonicalUrl);
      const qn = requestQuality(job?.selectionPolicy);
      if (!connection) {
        if (!page) throw codedError('browser_page_required', 'Bilibili extraction requires a browser page');
        const navigation = await page.goto(canonicalUrl, {waitUntil:'domcontentloaded', timeout:navigationTimeoutMs});
        const status = navigation?.status?.();
        if (status >= 400) throw codedError('navigation_failed', 'Bilibili navigation returned HTTP ' + status);
        await page.evaluate(() => document.querySelector('video')?.pause());
      }
      try {
        const view = connection ? connection.view : await loadIndex(page, bvid);
        const part = resolvePart(view, bvid, number);
        if (connection && (connection.cid !== part.cid || connection.qn !== qn)) {
          throw codedError('content_identity_mismatch', 'Unexpected Chrome track');
        }
        const payload = connection ? connection.payload : await loadTrack(page, bvid, part.cid, qn);
        return makeManifest({bvid, canonicalUrl, payload, cid:String(part.cid), part,
          requestHeaders:connection ? {accept:'*/*',referer:canonicalUrl} : await readPageRequestHeaders(page),
          discovery:connection ? 'chrome-bilibili-playurl' : 'browser-page-playurl-api',
          metadata:{title:view.title, description:view.desc}});
      } catch (error) {
        if (connection) throw error;
        const access = await pageAccessState(page).catch(() => null);
        if (access && access.state !== 'ready') throw codedError(access.state, 'Bilibili work is not ready: ' + access.state);
        if (error.code) throw error;
        throw codedError('playinfo_missing', 'Bilibili metadata or playback request failed');
      }
    },
  });
}

export const bilibiliExtractor = createBilibiliExtractor();
