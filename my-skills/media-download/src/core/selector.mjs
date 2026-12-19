import { validateManifest } from './contracts.mjs';

export const DEFAULT_SELECTION_POLICY = Object.freeze({
  videoQuality: 'lowest',
  targetHeight: null,
  preferCombined: true,
  requireAudio: true,
  allowMux: true,
});

const QUALITY_MODES = new Set(['current', 'lowest', 'highest', 'target']);

export function normalizeSelectionPolicy(overrides = {}) {
  const policy = { ...DEFAULT_SELECTION_POLICY, ...overrides };
  if (!QUALITY_MODES.has(policy.videoQuality)) throw new TypeError('videoQuality is invalid');
  if (policy.videoQuality === 'target') {
    if (!Number.isInteger(policy.targetHeight) || policy.targetHeight <= 0) {
      throw new TypeError('targetHeight is required for target video quality');
    }
  } else {
    policy.targetHeight = null;
  }
  for (const name of ['preferCombined', 'requireAudio', 'allowMux']) {
    if (typeof policy[name] !== 'boolean') throw new TypeError(`${name} must be boolean`);
  }
  if (overrides.subtitles != null || overrides.omitVideo != null) {
    policy.subtitles = overrides.subtitles ?? false;
    policy.omitVideo = overrides.omitVideo ?? false;
    policy.allowAutomaticSubtitles = overrides.allowAutomaticSubtitles ?? true;
    policy.subtitleLanguages = overrides.subtitleLanguages ?? ['original'];
    for (const name of ['subtitles', 'omitVideo', 'allowAutomaticSubtitles']) {
      if (typeof policy[name] !== 'boolean') throw new TypeError(name + ' must be boolean');
    }
    if (!Array.isArray(policy.subtitleLanguages) || !policy.subtitleLanguages.length || policy.subtitleLanguages.some(x => typeof x !== 'string' || !/^(original|[A-Za-z0-9-]+)$/.test(x))) throw new TypeError('subtitleLanguages is invalid');
    if (policy.omitVideo && !policy.subtitles) throw new TypeError('omitVideo requires subtitles');
    policy.subtitleLanguages = Object.freeze([...new Set(policy.subtitleLanguages)]);
  }
  return Object.freeze(policy);
}

function hasVideo(asset) {
  return asset.kind === 'video' && asset.tracks?.video === true;
}

function hasAudio(asset) {
  return asset.tracks?.audio === true || asset.kind === 'audio';
}

function resolution(asset) {
  return (asset.width ?? 0) * (asset.height ?? 0);
}

function rankVideo(candidates, policy) {
  if (policy.videoQuality === 'current') {
    return [...candidates].sort((a, b) => (
      Number(b.isCurrent === true) - Number(a.isCurrent === true)
      || resolution(a) - resolution(b)
      || (a.bitrate ?? 0) - (b.bitrate ?? 0)
      || a.id.localeCompare(b.id)
    ));
  }
  const direction = policy.videoQuality === 'highest' ? -1 : 1;
  return [...candidates].sort((a, b) => (
    Number(resolution(b) > 0) - Number(resolution(a) > 0)
    || direction * (resolution(a) - resolution(b))
    || direction * ((a.bitrate ?? 0) - (b.bitrate ?? 0))
    || a.id.localeCompare(b.id)
  ));
}

function rankAudio(candidates, policy) {
  if (policy.videoQuality === 'current') {
    return [...candidates].sort((a, b) => (
      Number(b.isCurrent === true) - Number(a.isCurrent === true)
      || (a.bitrate ?? 0) - (b.bitrate ?? 0)
      || a.id.localeCompare(b.id)
    ));
  }
  const direction = ['highest','target'].includes(policy.videoQuality) ? -1 : 1;
  return [...candidates].sort((a, b) => (
    direction * ((a.bitrate ?? 0) - (b.bitrate ?? 0)) || a.id.localeCompare(b.id)
  ));
}

function selectPrimaryAssets(manifest, overrides = {}) {
  validateManifest(manifest);
  const policy = normalizeSelectionPolicy(overrides);

  if (manifest.content.kind === 'image-set') {
    const assets = manifest.assets.filter((asset) => asset.kind === 'image')
      .sort((a, b) => a.order - b.order || a.id.localeCompare(b.id));
    if (assets.length === 0) throw new Error('Image post has no image assets');
    return Object.freeze({ assets, postprocess: [], policy });
  }

  if (manifest.content.kind === 'audio') {
    const audio = rankAudio(manifest.assets.filter(hasAudio), policy)[0];
    if (!audio) throw new Error('Audio post has no audio asset');
    return Object.freeze({ assets: [audio], postprocess: [], policy });
  }

  const audio = manifest.assets.filter(a => a.kind === 'audio' && hasAudio(a));
  let candidates = manifest.assets.filter(a => hasVideo(a) &&
    (!policy.requireAudio || hasAudio(a) || (policy.allowMux && audio.length)));
  if (policy.videoQuality === 'target') {
    candidates = candidates.filter(a => (a.qualityHeight ?? a.height) === policy.targetHeight);
    if (!candidates.length) {
      throw Object.assign(new Error('Requested video quality is not available: ' + policy.targetHeight + 'p'),
        { code:'quality_unavailable' });
    }
  }
  const ranked = rankVideo(candidates, policy);
  const best = ranked[0];
  // Prefer a complete stream only within the chosen resolution.
  const selectedVideo = (policy.preferCombined && ranked.find(a =>
    hasAudio(a) && resolution(a) === resolution(best) &&
    (policy.videoQuality !== 'current' || Boolean(a.isCurrent) === Boolean(best.isCurrent)))) || best;
  if (!selectedVideo) throw new Error('Video post has no video asset');
  if (!policy.requireAudio || hasAudio(selectedVideo)) {
    return Object.freeze({ assets: [selectedVideo], postprocess: [], policy });
  }
  if (!policy.allowMux) throw new Error('Video requires audio but muxing is disabled');
  const selectedAudio = rankAudio(audio, policy)[0];
  if (!selectedAudio) throw new Error('Video post has no usable audio asset');
  return Object.freeze({ assets: [selectedVideo, selectedAudio], postprocess: ['mux'], policy });
}

export function selectAssets(manifest, overrides = {}) {
  validateManifest(manifest);
  const policy = normalizeSelectionPolicy(overrides);
  if (!policy.subtitles) return selectPrimaryAssets(manifest, overrides);
  const captions = manifest.assets.filter(a => a.kind === 'subtitle' && (!a.automatic || policy.allowAutomaticSubtitles));
  const chosen = [];
  for (const language of policy.subtitleLanguages) {
    const candidates = captions.filter(a => language === 'original' ? a.isOriginal : a.language === language || a.language.startsWith(language + '-'));
    candidates.sort((a,b) => Number(a.automatic) - Number(b.automatic) || a.id.localeCompare(b.id));
    if (!candidates.length) throw Object.assign(new Error('Requested subtitles are not available: ' + language), {code:'subtitles_unavailable'});
    if (!chosen.some(a => a.id === candidates[0].id)) chosen.push(candidates[0]);
  }
  // Keep ordinary video selection when a video is available. Omission belongs
  // to the frozen transfer plan, not to the source content's actual type.
  const primary = manifest.assets.some(hasVideo) || !policy.omitVideo
    ? selectPrimaryAssets(manifest, policy.omitVideo ? {...overrides, requireAudio:false} : overrides) : {assets:[],postprocess:[]};
  return Object.freeze({assets:[...primary.assets,...chosen],postprocess:primary.postprocess,policy});
}
