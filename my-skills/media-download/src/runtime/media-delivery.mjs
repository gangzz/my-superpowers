import {
  existsSync,
  mkdirSync,
  unlinkSync,
  writeFileSync,
} from 'node:fs';
import { basename, join } from 'node:path';

import { verifyExpectedVideo } from '../core/video-verification.mjs';

function codedError(code, message, details = {}) {
  const error = new Error(message);
  error.code = code;
  Object.assign(error, details);
  return error;
}

function removeOwnedFile(path) {
  try { unlinkSync(path); } catch (error) { if (error?.code !== 'ENOENT') throw error; }
}

function allocateOutputPath(outputDirectory, { site, contentId, page }, attachments) {
  const safeSite = String(site).replace(/[^A-Za-z0-9._-]/gu, '_');
  const safeId = String(contentId).replace(/[^A-Za-z0-9._-]/gu, '_');
  const part = Number.isSafeInteger(page) ? '-p' + String(page).padStart(3,'0') : '';
  for (let sequence = 0; sequence < 10_000; sequence += 1) {
    const suffix = sequence === 0 ? '' : `-${sequence}`;
    const finalPath = join(outputDirectory, `${safeSite}-${safeId}${part}${suffix}.mp4`);
    const sourcePath = `${finalPath}.source.json`;
    const related = [finalPath, finalPath+'.video.partial', finalPath+'.audio.partial',
      ...['.source.json', ...Object.keys(attachments)].map(suffix => finalPath + suffix)];
    if (related.every(path => !existsSync(path) && !existsSync(path+'.partial'))) return {finalPath, sourcePath};
  }
  throw codedError('output_name_exhausted', 'Unable to allocate an output filename');
}

function verifyDeliveredMedia(report, { requireAudio, expectedVideo }) {
  if (!report.video) throw codedError('video_track_missing', 'Downloaded media has no video track');
  if (requireAudio && !report.audio) throw codedError('audio_track_missing', 'Downloaded media has no audio track');
  verifyExpectedVideo({
    expectedVideo,
    actualVideo: { width: report.video.width, height: report.video.height },
  });
  return report;
}

export async function deliverMedia({
  manifest, selection, plan, outputRoot, expectedVideo, attachments, fetchAsset,
  inspect, mux, digest, clock, rename, playbackLabel,
}) {
  const video = selection.assets.find(a => a.kind === 'video');
  const audio = selection.assets.find(a => a.kind === 'audio');
  const selectedSize = video?.width && video.height ? {width:video.width,height:video.height} : null;
  if (selection.policy.videoQuality === 'target' && !selectedSize) {
    throw codedError('quality_unavailable', 'The selected media has no verifiable video dimensions');
  }
  if (selectedSize && expectedVideo && selection.policy.videoQuality === 'target') {
    verifyExpectedVideo({expectedVideo, actualVideo:selectedSize});
  }
  mkdirSync(outputRoot, { recursive: true });
  const { finalPath, sourcePath } = allocateOutputPath(outputRoot, manifest.source, attachments);
  const finalPartialPath = `${finalPath}.partial`;
  const temporaryPaths = [];
  let committed = false;
  const renamed = [];

  try {
    if (plan.postprocess.includes('mux')) {
      const videoTransfer = plan.transfers.find(t => t.kind === 'video');
      const audioTransfer = plan.transfers.find(t => t.kind === 'audio');
      if (!videoTransfer || !audioTransfer) throw codedError('mux_input_missing', 'Mux plan is missing video or audio input');
      const videoPartialPath = `${finalPath}.video.partial`;
      const audioPartialPath = `${finalPath}.audio.partial`;
      temporaryPaths.push(videoPartialPath, audioPartialPath);
      await fetchAsset(videoTransfer, videoPartialPath);
      await fetchAsset(audioTransfer, audioPartialPath);
      const [videoReport, audioReport] = await Promise.all([
        inspect({ filePath: videoPartialPath }),
        inspect({ filePath: audioPartialPath }),
      ]);
      if (!videoReport.video) throw codedError('video_track_missing', 'Selected video input has no video track');
      if (!audioReport.audio) throw codedError('audio_track_missing', 'Selected audio input has no audio track');
      await mux({ videoPath: videoPartialPath, audioPath: audioPartialPath, outputPath: finalPartialPath });
    } else {
      if (plan.transfers.length !== 1) throw codedError('invalid_transfer_plan', 'Non-mux plan must contain exactly one transfer');
      await fetchAsset(plan.transfers[0], finalPartialPath);
    }

    const media = verifyDeliveredMedia(await inspect({ filePath: finalPartialPath }), {
      requireAudio: selection.policy.requireAudio,
      expectedVideo: expectedVideo ?? (manifest.verification?.dimensions ||
        selection.policy.videoQuality === 'target' ? selectedSize : null),
    });
    if (manifest.verification?.durationTolerance != null && manifest.content.duration &&
        (!media.duration || Math.abs(media.duration - manifest.content.duration) > manifest.verification.durationTolerance)) {
      throw codedError('duration_mismatch', 'File duration does not match the selected media');
    }
    const sha256 = await digest(finalPartialPath);
    const labels = {
      'browser-page': 'browser-page-stream',
      'browser-playback': playbackLabel ?? 'browser-playback',
      'browser-session': 'browser-session-range-stream',
      'direct-http': 'direct-http-stream',
    };
    const transportNames = [...new Set(plan.transfers.map(({access}) => labels[access.mode]))];
    const { duration: _manifestDuration, ...contentMetadata } = manifest.content;
    const sourceRecord = {
      schemaVersion: 2,
      source: { ...manifest.source },
      ...(manifest.author ? { author: { ...manifest.author } } : {}),
      content: contentMetadata,
      ...(manifest.engagement ? { engagement: { ...manifest.engagement } } : {}),
      downloadedAt: new Date(clock()).toISOString(),
      outputFile: basename(finalPath),
      sha256,
      bytes: media.bytes,
      duration: media.duration,
      media: {
        width: media.video.width,
        height: media.video.height,
        videoCodec: media.video.codec_name ?? null,
        audioCodec: media.audio?.codec_name ?? null,
      },
      selection: {
        ...(video?.qualityId ? {qualityId:video.qualityId,videoCodec:video.codec,
          audioBitrate:audio?.bitrate} : {}),
        assetIds: selection.assets.map(({ id }) => id),
        postprocess: [...selection.postprocess],
        policy: { ...selection.policy },
      },
      access: {
        discovery: manifest.evidence?.discovery ?? 'browser-page',
        transports: transportNames,
      },
    };
    const outputs = [finalPath];
    for (const [suffix, data] of Object.entries({'.source.json':sourceRecord, ...attachments})) {
      const path = finalPath + suffix;
      writeFileSync(path + '.partial', JSON.stringify(data, null, 2) + '\n', {flag:'wx', mode:0o600});
      temporaryPaths.push(path + '.partial');
      outputs.push(path);
    }
    for (const path of outputs) {
      rename(path + '.partial', path);
      renamed.push(path);
    }
    for (const path of temporaryPaths) removeOwnedFile(path);
    committed = true;
    return Object.freeze({
      outputPath: finalPath,
      sourcePath,
      contentId: manifest.source.contentId,
      bytes: media.bytes,
      duration: media.duration,
      width: media.video.width,
      height: media.video.height,
      hasAudio: Boolean(media.audio),
      sha256,
    });
  } finally {
    if (!committed) {
      for (const path of [...renamed, finalPartialPath, ...temporaryPaths]) removeOwnedFile(path);
    }
  }
}
