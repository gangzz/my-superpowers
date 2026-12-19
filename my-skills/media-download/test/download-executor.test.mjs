import assert from 'node:assert/strict';
import {
  existsSync,
  mkdtempSync,
  readFileSync,
  readdirSync,
  renameSync,
  rmSync,
  writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import test from 'node:test';

import { createExtractorRegistry } from '../src/core/registry.mjs';
import { createDownloadExecutor } from '../src/runtime/download-executor.mjs';

test('optional comment failure is recorded separately and does not discard a verified video',async t=>{
 const outputDirectory=mkdtempSync(join(tmpdir(),'comment-sidecar-'));t.after(()=>rmSync(outputDirectory,{recursive:true,force:true}));
 const source={site:'douyin',contentId:'123',canonicalUrl:'https://www.douyin.com/video/123'};
 const registry=createExtractorRegistry([{id:'douyin',collectComments:async()=>{throw Error('private network details')},browserCapability:'visible-required',matches:()=>true,async extract(){return {schemaVersion:1,source,content:{kind:'video'},assets:[{id:'a',kind:'video',isCurrent:true,tracks:{video:true,audio:true},access:{mode:'browser-page',url:'https://media.example/a'}}]}}}]);
 const executor=createDownloadExecutor({registry,outputDirectory,browserPageFetcher:{async fetch({partialPath}){writeFileSync(partialPath,'media')}},inspect:async()=>({bytes:5,duration:1,video:{width:10,height:10},audio:{}}),digest:async()=>'hash'});
 const result=await executor.executeDownload({job:{url:source.canonicalUrl,commentsLimit:40},page:{}});
 assert.equal(JSON.parse(readFileSync(result.commentsPath,'utf8')).reason,'comment_collection_failed');assert.equal(result.commentsStatus,'unavailable');assert.equal(result.commentsCount,0);assert.equal(existsSync(result.outputPath),true);assert.equal(JSON.parse(readFileSync(result.commentsPath,'utf8')).source.contentId,'123');assert.equal(JSON.parse(readFileSync(result.sourcePath,'utf8')).schemaVersion,2);
});

test('执行器只在媒体检查通过后提交正式文件和无敏感 URL 的来源记录', async (t) => {
  const outputDirectory = mkdtempSync(join(tmpdir(), 'download-executor-'));
  const jobOutputDirectory = join(outputDirectory, 'per-job-output');
  t.after(() => rmSync(outputDirectory, { recursive: true, force: true }));
  const signedUrl = 'https://media.example/target.mp4?token=private';
  const extractor = {
    id: 'fixture',
    browserCapability: 'visible-required',
    matches: (url) => new URL(url).hostname === 'example.test',
    async extract() {
      return {
        schemaVersion: 1,
        source: { site: 'fixture', contentId: 'one', canonicalUrl: 'https://example.test/video/one' },
        author: {
          id: 'author-one',
          nickname: '目标作者',
          url: 'https://example.test/author/author-one',
        },
        content: {
          kind: 'video',
          title: '目标作品',
          description: '完整文案',
          tags: ['标签一', '标签二'],
        },
        engagement: {
          likeCount: 120,
          favoriteCount: 30,
          playCount: 1234,
          downloadCount: 0,
        },
        assets: [{
          id: 'combined-current',
          kind: 'video',
          width: 1080,
          height: 1920,
          isCurrent: true,
          tracks: { video: true, audio: true },
          access: { mode: 'browser-page', url: signedUrl },
        }],
      };
    },
  };
  const browserPageFetcher = {
    async fetch({ partialPath }) {
      writeFileSync(partialPath, Buffer.from('verified-media'));
      return { partialPath, bytes: 14 };
    },
  };
  const inspect = async ({ filePath }) => ({
    path: filePath,
    bytes: 14,
    duration: 12,
    video: { width: 1080, height: 1920, codec_name: 'hevc' },
    audio: { codec_name: 'aac' },
  });
  const executor = createDownloadExecutor({
    registry: createExtractorRegistry([extractor]),
    outputDirectory,
    browserPageFetcher,
    inspect,
    digest: async () => 'digest',
    clock: () => 0,
  });
  const result = await executor.executeDownload({
    job: {
      url: 'https://example.test/video/one',
      expectedVideo: { width: 1080, height: 1920 },
      outputDirectory: jobOutputDirectory,
    },
    page: {},
  });

  assert.equal(existsSync(result.outputPath), true);
  assert.equal(dirname(result.outputPath), jobOutputDirectory);
  assert.equal(existsSync(`${result.outputPath}.partial`), false);
  const sourceText = readFileSync(result.sourcePath, 'utf8');
  assert.equal(sourceText.includes('private'), false);
  assert.equal(sourceText.includes(signedUrl), false);
  const source = JSON.parse(sourceText);
  assert.equal(source.schemaVersion, 2);
  assert.equal(source.downloadedAt, '1970-01-01T00:00:00.000Z');
  assert.deepEqual(source.author, {
    id: 'author-one',
    nickname: '目标作者',
    url: 'https://example.test/author/author-one',
  });
  assert.deepEqual(source.content, {
    kind: 'video',
    title: '目标作品',
    description: '完整文案',
    tags: ['标签一', '标签二'],
  });
  assert.deepEqual(source.engagement, {
    likeCount: 120,
    favoriteCount: 30,
    playCount: 1234,
    downloadCount: 0,
  });
  assert.deepEqual(source.access.transports, ['browser-page-stream']);
});

test('来源记录提交失败时回滚已经改名的媒体文件', async (t) => {
  const outputDirectory = mkdtempSync(join(tmpdir(), 'download-executor-rollback-'));
  t.after(() => rmSync(outputDirectory, { recursive: true, force: true }));
  const extractor = {
    id: 'fixture',
    browserCapability: 'visible-required',
    matches: () => true,
    async extract() {
      return {
        schemaVersion: 1,
        source: { site: 'fixture', contentId: 'rollback', canonicalUrl: 'https://example.test/video/rollback' },
        content: { kind: 'video' },
        assets: [{
          id: 'combined-current',
          kind: 'video',
          width: 1080,
          height: 1920,
          isCurrent: true,
          tracks: { video: true, audio: true },
          access: { mode: 'browser-page', url: 'https://media.example/rollback.mp4' },
        }],
      };
    },
  };
  const executor = createDownloadExecutor({
    registry: createExtractorRegistry([extractor]),
    outputDirectory,
    browserPageFetcher: {
      async fetch({ partialPath }) {
        writeFileSync(partialPath, Buffer.from('verified-media'));
      },
    },
    inspect: async () => ({
      bytes: 14,
      duration: 12,
      video: { width: 1080, height: 1920, codec_name: 'hevc' },
      audio: { codec_name: 'aac' },
    }),
    digest: async () => 'digest',
    rename(from, to) {
      if (to.endsWith('.source.json')) throw new Error('source rename failed');
      renameSync(from, to);
    },
  });

  await assert.rejects(
    executor.executeDownload({ job: { url: 'https://example.test/video/rollback' }, page: {} }),
    /source rename failed/,
  );
  assert.deepEqual(readdirSync(outputDirectory), []);
});
