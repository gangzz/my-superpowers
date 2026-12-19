export function createDownloadPlan({ manifest, selection }) {
  if (!manifest || !selection) throw new TypeError('manifest and selection are required');
  const selected = selection.assets.filter(asset => !selection.policy.omitVideo || asset.kind === 'subtitle');
  if (!selected.length) throw new Error('Download plan has no requested resources');
  return Object.freeze({
    schemaVersion: 1,
    source: { ...manifest.source },
    selectionPolicy: { ...selection.policy },
    transfers: selected.map((asset) => ({
      assetId: asset.id,
      kind: asset.kind,
      access: { ...asset.access },
    })),
    postprocess: selection.policy.omitVideo ? [] : [...selection.postprocess],
  });
}

