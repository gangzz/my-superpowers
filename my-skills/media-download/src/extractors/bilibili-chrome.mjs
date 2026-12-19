// Only the caller's Chrome tab talks to the site. The loopback page accepts
// one work's public metadata and short-lived DASH locations, never cookies.
import { createServer } from 'node:http';
import { randomUUID } from 'node:crypto';
import { once } from 'node:events';
import { extractBilibiliContentId } from './bilibili.mjs';
import { resolvePart, requestQuality } from './bilibili-parts.mjs';

const invalid = () => Object.assign(new Error('Invalid Chrome media response'), {code:'invalid_chrome_response'});

export function isMediaUrl(value) {
  try {
    const url = new URL(value);
    return url.protocol === 'https:' && !url.username && !url.password && !url.port &&
      /\.bilivideo\.(com|cn)$/.test(url.hostname);
  } catch { return false; }
}

function cleanTracks(values) {
  if (!Array.isArray(values) || values.length > 128) throw invalid();
  return values.flatMap(t => {
    const urls = [t.baseUrl, ...(t.backupUrl ?? [])].filter(isMediaUrl);
    if (!urls.length) return [];
    return [{id:Number(t.id),width:Number(t.width),height:Number(t.height),bandwidth:Number(t.bandwidth),
      codecs:String(t.codecs ?? ''),baseUrl:urls[0],backupUrl:urls.slice(1)}];
  });
}

// Reuse a single browser handoff for consecutive, explicitly queued URLs.
// This adapter cannot add, reorder, complete or fail queue entries.
export function createChromeSession({queued = () => [], onEvent = () => {}, timeoutMs = 120000}) {
  let handoff;
  async function connect(job) {
    if (!handoff?.pending.has(job.id ?? job)) {
      const bvid = extractBilibiliContentId(job.url);
      if (!bvid) throw invalid();
      const requests = [job];
      for (const next of queued()) {
        if (next.profile !== 'chrome' || next.requiresResubmit || extractBilibiliContentId(next.url) !== bvid) break;
        requests.push(next);
      }
      handoff?.close();
      handoff = await openReceiver({bvid, requests, onEvent, timeoutMs});
    }
    const result = await handoff.pending.get(job.id ?? job).promise;
    handoff.pending.delete(job.id ?? job);
    if (result.error) throw result.error;
    return result;
  }
  connect.close = () => { handoff?.close(); handoff = null; };
  return connect;
}

async function openReceiver({bvid, requests, onEvent, timeoutMs}) {
  const token = randomUUID();
  const pending = new Map(requests.map(job => [job.id ?? job, Promise.withResolvers()]));
  let timer, origin, closed = false, acceptedBytes = 0;
  let view;
  const expected = new Map();
  function close() {
    if (closed) return;
    closed = true;
    clearTimeout(timer);
    server.close();
    const error = Object.assign(new Error('Chrome did not supply the requested media in time'), {code:'chrome_timeout'});
    for (const entry of pending.values()) entry.resolve({error});
  }
  function timeout() {
    clearTimeout(timer);
    timer = setTimeout(close, timeoutMs);
  }
  function accept(input) {
    if (input.bvid !== bvid) throw invalid();
    if (!view && Array.isArray(input.pages)) {
      view = {bvid, title:String(input.title ?? ''), desc:String(input.desc ?? ''),
        pages:input.pages.map(({page,cid,part,duration}) => ({page,cid,part,duration}))};
      const queries = [];
      requests.forEach((job, key) => {
        const entry = pending.get(job.id ?? job);
        try {
          const number = Number(new URL(job.url).searchParams.get('p') ?? 1);
          const {page,cid} = resolvePart(view, bvid, number);
          const qn = requestQuality(job.selectionPolicy);
          expected.set(key,{entry, page, cid, qn});
          queries.push({key, page, cid, qn});
        } catch (error) { entry.resolve({error}); }
      });
      return {queries};
    }
    const request = expected.get(input.key);
    if (!request || request.page !== input.page || request.cid !== input.cid) throw invalid();
    const {entry,cid,qn} = request;
    if (input.unavailable === true) {
      expected.delete(input.key);
      entry.resolve({error:Object.assign(new Error('No playable tracks for this URL'),{code:'target_media_missing'})});
      return {accepted:input.key};
    }
    const {quality,timelength,dash} = input.data;
    const data = {quality:Number(quality),timelength:Number(timelength),
      dash:{video:cleanTracks(dash.video),audio:cleanTracks(dash.audio)}};
    if (!data.dash.video.length || !data.dash.audio.length) throw invalid();
    expected.delete(input.key);
    entry.resolve({view,cid,qn,payload:{code:0,data}});
    return {accepted:input.key};
  }
  const server = createServer(async (req,res) => {
    const reply = (status, data) => {
      res.writeHead(status, {'Cache-Control':'no-store','Content-Type':'application/json'});
      res.end(JSON.stringify(data));
    };
    if (closed || req.url !== '/' || 'http://' + req.headers.host !== origin) return reply(404,{});
    if (req.method === 'GET') {
      res.writeHead(200, {'Content-Type':'text/html;charset=utf-8','Cache-Control':'no-store',
        'Referrer-Policy':'no-referrer','Content-Security-Policy':"default-src 'none'; connect-src 'self'; frame-ancestors 'none'"});
      return res.end('<title>media-download</title><h1>本机媒体下载</h1><p>' + bvid + '</p>');
    }
    if (req.method !== 'POST' || req.headers.origin !== origin || req.headers['x-media-job'] !== token ||
        req.headers['content-type'] !== 'application/json') return reply(403,{});
    try {
      const chunks = [];
      let size = 0;
      for await (const chunk of req) {
        size += chunk.length;
        if (size > 2**20 || acceptedBytes + size > 64 * 2**20) throw invalid();
        chunks.push(chunk);
      }
      const result = accept(JSON.parse(Buffer.concat(chunks).toString()));
      acceptedBytes += size;
      reply(200,result);
      if (expected.size) timeout();
      else close();
    } catch { reply(400,{error:'invalid_chrome_response'}); }
  });
  server.listen(0,'127.0.0.1');
  await once(server,'listening');
  origin = 'http://127.0.0.1:' + server.address().port;
  timeout();
  try {
    onEvent({type:'chrome_request', page:'https://www.bilibili.com/video/' + bvid + '/',
      receiver:origin + '/#' + token});
  } catch (error) { close(); throw error; }
  return {pending,close};
}
