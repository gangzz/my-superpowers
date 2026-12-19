function failure(code, message) {
  return Object.assign(new Error(message), { code });
}

export function resolveXUrl(value) {
  try {
    const url = new URL(value);
    if (!['http:', 'https:'].includes(url.protocol)
      || !['x.com', 'www.x.com', 'twitter.com', 'www.twitter.com', 'mobile.twitter.com'].includes(url.hostname)) return null;
    const match = /^\/(?:[A-Za-z0-9_]+|i\/web)\/status\/(\d+)(?:\/video\/1)?\/?$/u.exec(url.pathname);
    if (!match) return null;
    return { contentId: match[1], canonicalUrl: `https://x.com${url.pathname.replace(/\/video\/1\/?$/u, '').replace(/\/$/u, '')}` };
  } catch {
    return null;
  }
}

function postFromResponse(body, id) {
  const data = body?.data;
  const root = data?.tweet_result_by_rest_id?.result ?? data?.tweetResult?.result;
  if (root) return root.tweet ?? root;
  const instructions = data?.threaded_conversation_with_injections_v2?.instructions ?? [];
  for (const instruction of instructions) {
    for (const entry of instruction.entries ?? []) {
      const result = entry.content?.itemContent?.tweet_results?.result;
      const post = result?.tweet ?? result;
      if (post?.rest_id === id) return post;
    }
  }
}

async function readPost(page, source) {
  if (!page) throw failure('browser_page_required', 'X requires a visible browser page');
  let post;
  try {
    const response = page.waitForResponse(async res => {
      const url = new URL(res.url());
      if (!res.ok() || !['https://api.x.com', 'https://x.com'].includes(url.origin)
          || !/\/graphql\/[^/]+\/(?:TweetResultByRestId|TweetDetail)$/.test(url.pathname)) return false;
      const result = postFromResponse(await res.json(), source.contentId);
      if (result?.rest_id !== source.contentId) return false;
      post = result;
      return true;
    }, { timeout: 35_000 });
    await Promise.all([response, page.goto(source.canonicalUrl, { waitUntil: 'domcontentloaded', timeout: 35_000 })]);
  } catch {
    throw failure('x_extraction_failed', 'Unable to read the requested X post from the browser');
  }
  if (resolveXUrl(page.url())?.contentId !== source.contentId) {
    throw failure('content_identity_mismatch', 'X opened a different post');
  }
  return post;
}

export function xManifestFromPost(post, source, expectedVideo = null) {
  if (post?.rest_id !== source.contentId) throw failure('content_identity_mismatch', 'X returned a different post');
  const media = post.media_entities2 ?? post.legacy?.extended_entities?.media ?? [];
  if (media.length !== 1 || media[0].type !== 'video') {
    throw failure('unsupported_content', 'Expected a single video on this X post');
  }
  const video = media[0].video_info;
  const assets = [];
  for (const variant of video?.variants ?? []) {
    if (variant.content_type !== 'video/mp4' || !URL.canParse(variant.url)) continue;
    const url = new URL(variant.url);
    const size = /\/vid\/(?:[^/]+\/)?([1-9]\d*)x([1-9]\d*)\/[^/]+\.mp4$/u.exec(url.pathname);
    if (!size || url.origin !== 'https://video.twimg.com' || url.username || url.password) continue;
    const width = Number(size[1]), height = Number(size[2]);
    if (expectedVideo && (width !== expectedVideo.width || height !== expectedVideo.height)) continue;
    assets.push({
      id: 'mp4-' + assets.length, kind: 'video', width, height,
      bitrate: variant.bitrate ?? 0, tracks: { video: true, audio: true },
      access: { mode: 'direct-http', url: url.href },
    });
  }
  if (!assets.length) {
    throw failure(expectedVideo ? 'quality_not_applied' : 'unsupported_content',
      expectedVideo ? 'X has no MP4 matching the requested dimensions' : 'X has no public combined MP4 video');
  }
  const user = post.core?.user_results?.result;
  const author = user?.core ?? user?.legacy;
  const description = post.note_tweet?.note_tweet_results?.result?.text ?? post.details?.full_text ?? post.legacy?.full_text ?? '';
  return {
    schemaVersion: 1,
    source: { site: 'x', ...source },
    ...(author?.screen_name && author.name ? { author: {
      id: author.screen_name, nickname: author.name, url: 'https://x.com/' + encodeURIComponent(author.screen_name),
    } } : {}),
    content: { kind: 'video', title: description.split('\n')[0].slice(0, 100), description,
      duration: video.duration_millis > 0 ? video.duration_millis / 1000 : null },
    assets,
    verification: { dimensions: true, durationTolerance: 1 },
    evidence: { discovery: 'x-browser-post' },
  };
}

export function createXExtractor({ getPost = readPost } = {}) {
  return Object.freeze({
    id: 'x', browserCapability: 'visible-required',
    matches: url => resolveXUrl(url) !== null,
    async extract({ url, job, page } = {}) {
      const source = resolveXUrl(url);
      if (!source) throw failure('unsupported_url', 'Expected an X or Twitter single-post URL');
      return xManifestFromPost(await getPost(page, source), source, job?.expectedVideo);
    },
  });
}

export const xExtractor = createXExtractor();
