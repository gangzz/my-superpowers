import { createWriteStream, mkdirSync, unlinkSync } from 'node:fs';
import { once } from 'node:events';
import { dirname } from 'node:path';
import { finished } from 'node:stream/promises';

function codedError(code, message, details = {}) {
  const error = new Error(message);
  error.code = code;
  Object.assign(error, details);
  return error;
}

function positiveInteger(value, name) {
  if (!Number.isInteger(value) || value <= 0) throw new TypeError(`${name} must be a positive integer`);
  return value;
}

function httpUrl(value) {
  const url = new URL(value);
  if (!['http:', 'https:'].includes(url.protocol)) throw new TypeError('access.url must use http or https');
  return url.toString();
}

function parseContentRange(value) {
  const match = /^bytes (\d+)-(\d+)\/(\d+)$/u.exec(value ?? '');
  if (!match) return null;
  const start = Number(match[1]);
  const end = Number(match[2]);
  const total = Number(match[3]);
  if (![start, end, total].every(Number.isSafeInteger) || start < 0 || end < start || total <= end) return null;
  return { start, end, total };
}

async function openExclusiveWriteStream(path) {
  mkdirSync(dirname(path), { recursive: true, mode: 0o700 });
  const writer = createWriteStream(path, { flags: 'wx', mode: 0o600 });
  await new Promise((resolve, reject) => {
    const onOpen = () => {
      writer.off('error', onError);
      resolve();
    };
    const onError = (error) => {
      writer.off('open', onOpen);
      reject(error);
    };
    writer.once('open', onOpen);
    writer.once('error', onError);
  });
  return writer;
}

function safeSessionHeaders(requestHeaders, { cookie, referer, range }) {
  const headers = {};
  for (const name of ['accept', 'accept-language', 'user-agent']) {
    if (requestHeaders?.[name]) headers[name] = String(requestHeaders[name]);
  }
  headers.range = range;
  if (referer) headers.referer = referer;
  if (cookie) headers.cookie = cookie;
  return headers;
}

async function streamResponse({ response, writer, maximumBytes, bytesWritten }) {
  if (!response.body) throw codedError('media_body_missing', 'Media response has no readable body');
  const reader = response.body.getReader();
  let received = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      if (!(value instanceof Uint8Array) || value.byteLength === 0) continue;
      if (bytesWritten + received + value.byteLength > maximumBytes) {
        throw codedError('media_too_large', `Media exceeds ${maximumBytes} bytes`);
      }
      received += value.byteLength;
      if (!writer.write(value)) await once(writer, 'drain');
    }
  } finally {
    reader.releaseLock();
  }
  return received;
}

async function fetchFromUrl({
  cookiesFor,
  pageUrl,
  access,
  mediaUrl,
  partialPath,
  fetchImpl,
  maxBytes,
  requestBytes,
}) {
  const cookies = cookiesFor ? await cookiesFor(mediaUrl) : [];
  const cookie = cookies.map(({ name, value }) => `${name}=${value}`).join('; ');
  const referer = access.requestHeaders?.referer
    ?? pageUrl;
  const writer = await openExclusiveWriteStream(partialPath);
  let writerFailure = null;
  let completed = false;
  let bytesWritten = 0;
  let offset = 0;
  let requests = 0;
  let totalBytes;
  writer.on('error', (error) => { writerFailure = error; });

  try {
    while (true) {
      const rangeEnd = Math.min(offset + requestBytes - 1, maxBytes - 1);
      const range = `bytes=${offset}-${rangeEnd}`;
      let response;
      const attempts = access.retryRanges ? 3 : 1;
      for (let attempt = 1; attempt <= attempts; attempt++) {
        requests += 1;
        try {
          response = await fetchImpl(mediaUrl, {
            method: 'GET',
            redirect: access.rejectRedirects ? 'error' : 'follow',
            headers: safeSessionHeaders(access.requestHeaders, { cookie, referer, range }),
            ...(access.retryRanges ? {signal:AbortSignal.timeout(60000)} : {}),
          });
          if (response.status < 500 || attempt === attempts) break;
          await response.body?.cancel();
        } catch (err) {
          if (attempt === attempts) throw err;
        }
        await new Promise(resolve => setTimeout(resolve, 250 * attempt));
      }
      if (response.status !== 200 && response.status !== 206) {
        throw codedError('media_http_error', `Media fetch returned HTTP ${response.status}`, { status: response.status });
      }
      if (writerFailure) throw writerFailure;

      if (response.status === 200) {
        if (offset !== 0) throw codedError('media_range_ignored', 'Media server stopped honoring Range requests');
        const declared = Number(response.headers.get('content-length') ?? 0) || null;
        if (declared != null && declared > maxBytes) {
          throw codedError('media_too_large', `Media exceeds ${maxBytes} bytes`);
        }
        const received = await streamResponse({ response, writer, maximumBytes: maxBytes, bytesWritten });
        bytesWritten += received;
        if (declared != null && received !== declared) {
          throw codedError('media_size_mismatch', `Expected ${declared} bytes, received ${received}`);
        }
        break;
      }

      const contentRange = parseContentRange(response.headers.get('content-range'));
      if (!contentRange || contentRange.start !== offset || contentRange.total > maxBytes ||
          (totalBytes !== undefined && totalBytes !== contentRange.total)) {
        throw codedError('media_range_invalid', 'Media server returned an invalid Content-Range');
      }
      totalBytes = contentRange.total;
      const expected = contentRange.end - contentRange.start + 1;
      const received = await streamResponse({ response, writer, maximumBytes: maxBytes, bytesWritten });
      if (received !== expected) {
        throw codedError('media_size_mismatch', `Expected range of ${expected} bytes, received ${received}`);
      }
      bytesWritten += received;
      offset = contentRange.end + 1;
      if (offset >= contentRange.total) break;
    }

    writer.end();
    await finished(writer);
    if (writerFailure) throw writerFailure;
    if (bytesWritten === 0) throw codedError('media_empty', 'Media response was empty');
    completed = true;
    return Object.freeze({ partialPath, bytes: bytesWritten, requests });
  } catch (error) {
    error.requests = requests;
    if (!writer.destroyed) writer.destroy();
    await finished(writer).catch(() => {});
    throw error;
  } finally {
    if (!completed) {
      try { unlinkSync(partialPath); } catch (error) { if (error?.code !== 'ENOENT') throw error; }
    }
  }
}

export function createRangeFetch({
  maxBytes = 2 * 1024 * 1024 * 1024,
  requestBytes = 8 * 1024 * 1024,
  fetchImpl = globalThis.fetch,
} = {}) {
  positiveInteger(maxBytes, 'maxBytes');
  positiveInteger(requestBytes, 'requestBytes');
  if (typeof fetchImpl !== 'function') throw new TypeError('fetchImpl must be a function');

  return async function fetchRanges({access, partialPath, cookiesFor, pageUrl}) {
    if (typeof partialPath !== 'string' || partialPath.trim() === '') throw new TypeError('partialPath is required');

    const mediaUrls = [...new Set([access.url, ...(access.fallbackUrls ?? [])].map(httpUrl))];
    let totalRequests = 0;
    let lastError = null;
    for (const mediaUrl of mediaUrls) {
      try {
        const result = await fetchFromUrl({
          cookiesFor,
          pageUrl,
          access,
          mediaUrl,
          partialPath,
          fetchImpl,
          maxBytes,
          requestBytes,
        });
        return Object.freeze({ ...result, requests: totalRequests + result.requests });
      } catch (error) {
        totalRequests += error?.requests ?? 0;
        lastError = error;
      }
    }
    throw lastError ?? codedError('media_sources_empty', 'Media access has no usable URL');
  };
}
