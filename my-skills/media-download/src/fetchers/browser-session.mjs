import { createRangeFetch } from './ranges.mjs';

export class BrowserSessionFetcher {
  constructor(options) {
    this.fetchRanges = createRangeFetch(options);
  }

  async fetch({context, page, access, partialPath} = {}) {
    if (!context || typeof context.cookies !== 'function') throw new TypeError('browser context is required');
    if (access?.mode !== 'browser-session') throw new TypeError('access.mode must be browser-session');
    return this.fetchRanges({
      access, partialPath,
      cookiesFor: url => context.cookies(url),
      pageUrl: typeof page?.url === 'function' ? page.url() : null,
    });
  }
}
