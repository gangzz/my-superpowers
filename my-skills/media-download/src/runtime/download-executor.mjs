import { createSessionSelector } from './browser-session.mjs';
import { renameSync } from 'node:fs';
import { resolve } from 'node:path';
import { createDownloadPlan } from '../core/download-plan.mjs';
import { selectAssets } from '../core/selector.mjs';
import { HttpFetcher } from '../fetchers/http.mjs';
import { BrowserPageFetcher } from '../fetchers/browser-page.mjs';
import { BrowserSessionFetcher } from '../fetchers/browser-session.mjs';
import { inspectMediaFile, muxMediaFiles, sha256File } from './media-files.mjs';
import { deliverMedia } from './media-delivery.mjs';
import { deliverSubtitles, removeSubtitleOutputs } from './subtitle-delivery.mjs';

function fail(code, message) {
  throw Object.assign(new Error(message), {code});
}

// Comments are an optional page snapshot. They never become media transfers.
async function snapshot(collect, {page, source, limit, clock}) {
  if (!limit) return null;
  if (collect) {
    try { return await collect({page, source, limit, clock}); }
    catch { /* Keep the verified media. Never persist raw browser errors. */ }
  }
  return {
    schemaVersion:1, source:{...source}, capturedAt:new Date(clock()).toISOString(),
    requestedLimit:limit, sortLabel:'平台默认（未切换排序）', includesReplies:false,
    status:'unavailable', reason:collect ? 'comment_collection_failed' : 'unsupported_site', items:[],
  };
}

export function createDownloadExecutor({
  registry, outputDirectory, resolveRequest = createSessionSelector(registry),
  browserPageFetcher = new BrowserPageFetcher(),
  httpFetcher = new HttpFetcher(),
  subtitleHttpFetcher = new HttpFetcher({maxBytes:5*1024*1024}),
  browserSessionFetcher = new BrowserSessionFetcher(),
  playbackFetcher,
  inspect = inspectMediaFile, mux = muxMediaFiles, digest = sha256File,
  clock = Date.now, rename = renameSync,
} = {}) {
  if (!registry || typeof registry.match !== 'function') throw new TypeError('registry is required');
  if (!outputDirectory) throw new TypeError('outputDirectory is required');
  const defaultOutputRoot = resolve(outputDirectory);
  const fetchers = {
    'direct-http': httpFetcher,
    'browser-page': browserPageFetcher,
    'browser-session': browserSessionFetcher,
    'browser-playback': playbackFetcher,
  };

  return Object.freeze({
    validateRequest(job) { resolveRequest(job); },
    requiresBrowser({job}) { return resolveRequest(job).requiresBrowser; },
    prefersHeadless({job}) { return registry.match(job.url).browserCapability === 'headless-verified'; },
    resolveManualEntry({job}) { return registry.match(job.url).manualEntryUrl?.({job}) ?? job.url; },

    async executeDownload({job, page, context}) {
      const {extractor, connect} = resolveRequest(job);
      const connection = connect ? await connect(job) : null;
      const manifest = await extractor.extract({url:job.url, job, page, connection});
      const policy = job.selectionPolicy ?? (job.expectedVideo ? {videoQuality:'current'} : {});
      const selection = selectAssets(manifest, policy);
      const plan = createDownloadPlan({manifest, selection});
      const outputRoot = resolve(job.outputDirectory ?? defaultOutputRoot);
      const fetchAsset = ({kind, access}, partialPath) => {
        const fetcher = kind === 'subtitle' && access.mode === 'direct-http'
          ? subtitleHttpFetcher : fetchers[access.mode];
        if (!fetcher) fail('fetcher_unavailable', 'No fetcher for ' + access.mode);
        return fetcher.fetch({
          access, partialPath,
          ...(access.mode === 'direct-http' ? {} : {page}),
          ...(access.mode === 'browser-session' ? {context} : {}),
        });
      };

      const subtitles = selection.policy.subtitles
        ? await deliverSubtitles({manifest, plan, outputDirectory:outputRoot, fetchAsset, digest, clock}) : [];
      if (selection.policy.omitVideo) {
        return Object.freeze({contentId:manifest.source.contentId, outputPaths:subtitles.map(s=>s.path),
          subtitles, videoOmitted:true, commentsStatus:job.commentsLimit ? 'unsupported_mode' : undefined});
      }
      try {
        const comments = await snapshot(extractor.collectComments, {
          page, source:manifest.source, limit:job.commentsLimit, clock,
        });
        const media = await deliverMedia({
          manifest, outputRoot, expectedVideo:job.expectedVideo, fetchAsset,
          attachments:comments ? {'.comments.json':comments} : {},
          selection:{...selection, assets:selection.assets.filter(a=>a.kind !== 'subtitle')},
          plan:{...plan, transfers:plan.transfers.filter(t=>t.kind !== 'subtitle')},
          inspect, mux, digest, clock, rename, playbackLabel:extractor.playbackLabel,
        });
        return Object.freeze({
          ...media,
          ...(comments ? {commentsPath:media.outputPath+'.comments.json',
            commentsStatus:comments.status, commentsCount:comments.items.length} : {}),
          ...(subtitles.length ? {subtitles, videoOmitted:false} : {}),
        });
      } catch (error) {
        removeSubtitleOutputs(subtitles);
        throw error;
      }
    },
  });
}
