import assert from 'node:assert/strict';
import test from 'node:test';
import { createXExtractor, resolveXUrl, xManifestFromPost } from '../src/extractors/x.mjs';
import { validateManifest } from '../src/core/contracts.mjs';
import { selectAssets } from '../src/core/selector.mjs';

const source = resolveXUrl('http://x.com/person/status/123?s=46');
const variant = { content_type: 'video/mp4', url: 'https://video.twimg.com/a/vid/avc1/1820x1080/a.mp4?secret=1' };
const media = variants => ({ type: 'video', video_info: { duration_millis: 1200, variants } });
const post = { rest_id: '123', core: { user_results: { result: { core: { screen_name: 'person', name: '作者' } } } },
  media_entities2: [media([variant])] };

test('X URL matching accepts aliases and strips query without accepting other entry points', () => {
  for (const url of ['https://twitter.com/person/status/123/video/1', 'https://mobile.twitter.com/person/status/123', 'https://x.com/i/web/status/123']) {
    assert.equal(resolveXUrl(url).contentId, '123');
  }
  for (const url of ['https://x.com/person', 'https://x.com/search?q=123', 'https://evil.test/person/status/123', 'ftp://x.com/person/status/123', 'https://x.com/person/status/123/video/2']) assert.equal(resolveXUrl(url), null);
  assert.equal(source.canonicalUrl, 'https://x.com/person/status/123');
});

test('X filters variants, retains the post ID and delegates quality selection', () => {
  const variants = [variant, { ...variant, content_type: 'application/x-mpegURL' },
    { ...variant, url: variant.url.replace('video.twimg.com', 'evil.test') },
    { ...variant, url: variant.url.replace('1820x1080', '454x270') }];
  const manifest = validateManifest(xManifestFromPost({ ...post, media_entities2: [media(variants)] }, source));
  assert.equal(manifest.source.contentId, '123');
  assert.equal(manifest.author.nickname, '作者');
  assert.equal(manifest.content.duration, 1.2);
  assert.equal(manifest.assets.length, 2);
  assert.equal(selectAssets(manifest).assets[0].height, 270);
  assert.equal(selectAssets(manifest, { videoQuality: 'target', targetHeight: 1080 }).assets[0].height, 1080);
  assert.throws(() => xManifestFromPost({ ...post, rest_id: '456' }, source), { code: 'content_identity_mismatch' });
  assert.throws(() => xManifestFromPost({ ...post, media_entities2: [media(variants), media(variants)] }, source), { code: 'unsupported_content' });
  assert.throws(() => xManifestFromPost(post, source, { width: 10, height: 10 }), { code: 'quality_not_applied' });
});

test('X reads only the target browser response and hides browser errors', async () => {
  const extractor = createXExtractor();
  const url = source.canonicalUrl;
  const response = (result, host='api.x.com') => ({
    url: () => 'https://' + host + '/graphql/hash/TweetResultByRestId',
    ok: () => true, json: async () => ({data:{tweet_result_by_rest_id:{result}}}),
  });
  const page = {
    url: () => url, goto: async target => assert.equal(target, url),
    async waitForResponse(match) {
      assert.equal(await match(response(post, 'evil.test')), false);
      assert.equal(await match(response({ ...post, rest_id: '999' })), false);
      assert.equal(await match(response(post)), true);
    },
  };
  assert.equal(extractor.browserCapability, 'visible-required');
  assert.equal((await extractor.extract({ url, page })).assets[0].access.mode, 'direct-http');
  page.goto = async () => { throw new Error('signed-private-url'); };
  await assert.rejects(extractor.extract({ url, page }), error =>
    error.code === 'x_extraction_failed' && !error.message.includes('signed-private-url'));
});
