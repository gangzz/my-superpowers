// Bilibili tier labels describe a rendition. Its encoded height may be
// smaller than the label for a wide aspect ratio.
const tiers = new Map([[16,360],[32,480],[64,720],[74,720],[80,1080],[112,1080],
  [116,1080],[120,2160],[127,4320]]);

export function tierHeight(id) {
  return tiers.get(Number(id)) ?? null;
}

export function requestQuality(policy) {
  if (policy?.videoQuality === 'target') {
    const entry = [...tiers].find(([, height]) => height === policy.targetHeight);
    if (!entry) throw problem('quality_unavailable', 'Unknown Bilibili quality tier');
    return entry[0];
  }
  return policy?.videoQuality === 'highest' ? 127 : 0;
}

function problem(code, message) {
  return Object.assign(new Error(message), { code });
}

export function resolvePart(view, bvid, number) {
  if (view?.bvid !== bvid || !Array.isArray(view.pages) || !view.pages.length) {
    throw problem('content_identity_mismatch', 'Missing Bilibili page list or different BV');
  }
  const target = view.pages[number - 1];
  if (!target) throw problem('part_not_found', 'No such Bilibili page: ' + number);
  const {page, cid, part, duration} = target;
  if (page !== number || !Number.isSafeInteger(cid) || cid < 1 ||
      view.pages.some((other, i) => i !== number - 1 && (other?.cid === cid || other?.page === page))) {
    throw problem('content_identity_mismatch', 'Invalid Bilibili page or duplicate CID');
  }
  return {page, cid, label:String(part ?? page), duration:Number(duration) || null};
}

export async function loadIndex(page, bvid) {
  return page.evaluate(async id => {
    const response = await fetch('https://api.bilibili.com/x/web-interface/view?bvid=' + id, {credentials:'include'});
    if (!response.ok) throw new Error('Bilibili view HTTP ' + response.status);
    const {data} = await response.json();
    return {bvid:data?.bvid, pages:data?.pages, title:data?.title, desc:data?.desc};
  }, bvid);
}

export async function loadTrack(page, bvid, cid, qn) {
  return page.evaluate(async params => {
    const response = await fetch('https://api.bilibili.com/x/player/playurl?' + new URLSearchParams(params),
      {credentials:'include'});
    if (!response.ok) throw new Error('Bilibili playurl HTTP ' + response.status);
    return response.json();
  }, { bvid, cid:String(cid), qn:String(qn), fnval:'4048', fourk:'1' });
}
