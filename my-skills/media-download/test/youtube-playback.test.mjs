import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { createExtractorRegistry } from '../src/core/registry.mjs';
import { createDownloadExecutor } from '../src/runtime/download-executor.mjs';
import { coversPacketTimeline } from '../src/transports/youtube-playback.mjs';
import { createYouTubeExtractor, parseWatchPlayer, youtubeManifestFromPlayer } from '../src/extractors/youtube.mjs';

const contentId = 'abcdefghijk';
const url = `https://www.youtube.com/watch?v=${contentId}`;
const source = { contentId, canonicalUrl: url };
const player = {
  playabilityStatus: { status: 'OK' },
  videoDetails: { videoId: contentId, lengthSeconds: '22', title: 'Fixture' },
};

test('YouTube video uses the visible job page and the browser playback transport', async t => {
  const directory = mkdtempSync(join(tmpdir(), 'youtube-transport-test-'));
  t.after(() => rmSync(directory, { recursive: true, force: true }));
  const page = {};
  const extractor = createYouTubeExtractor({
    run() { assert.fail('video download must not use yt-dlp'); },
    getPlayer(actualPage) { assert.equal(actualPage, page); return player; },
  });
  const registry = createExtractorRegistry([extractor]);
  const executor = createDownloadExecutor({
    registry,
    outputDirectory: directory,
    youtubePlaybackTransport: {
      transfer({ page: playbackPage, access, partialPath }) {
        assert.equal(playbackPage, page);
        assert.equal(access.mode, 'browser-playback');
        assert.equal(access.url, url);
        writeFileSync(partialPath, 'media');
      },
    },
    inspect: async () => ({ bytes: 5, duration: 22, video: { width: 640, height: 360 }, audio: {} }),
    digest: async () => 'test-digest',
  });
  const job = { url };
  assert.equal(executor.requiresBrowser({ job }), true);
  assert.equal(executor.prefersHeadless({ job }), false);
  assert.equal(executor.requiresBrowser({ job: { url, selectionPolicy: { subtitles: true, omitVideo: true } } }), false);
  const result = await executor.executeDownload({ job, page });
  const record = JSON.parse(readFileSync(result.sourcePath, 'utf8'));
  assert.deepEqual(record.access, {
    discovery: 'youtube-watch-player', transports: ['youtube-browser-playback'],
  });
});

test('login, wrong-video metadata and live streams stop before playback capture', () => {
  assert.throws(() => youtubeManifestFromPlayer({ playabilityStatus: { status: 'LOGIN_REQUIRED' } }, source),
    { code: 'login_required' });
  assert.throws(() => youtubeManifestFromPlayer({ ...player, videoDetails: { videoId: 'zzzzzzzzzzz' } }, source),
    { code: 'content_identity_mismatch' });
  assert.throws(() => youtubeManifestFromPlayer({ ...player, videoDetails: { ...player.videoDetails, isLive: true } }, source),
    { code: 'unsupported_content' });
});

test('player JSON ends before subsequent script code even when the title contains braces', () => {
  const sample = { ...player, videoDetails: { ...player.videoDetails, title: 'A "quoted" {title}' } };
  const html = `<script>var ytInitialPlayerResponse = ${JSON.stringify(sample)}; window.ready = true;</script>`;
  assert.deepEqual(parseWatchPlayer(html), sample);
});

test('packet coverage rejects incomplete first blocks and missing time in the middle', () => {
  assert.equal(coversPacketTimeline([[0, 5]], 20), false);
  assert.equal(coversPacketTimeline([[10, 20], [0, 5]], 20), false);
  assert.equal(coversPacketTimeline([[10, 20], [0, 10]], 20), true);
});
