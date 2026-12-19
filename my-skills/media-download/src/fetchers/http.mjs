import { createRangeFetch } from './ranges.mjs';

export class HttpFetcher {
  constructor(options) {
    this.fetchRanges = createRangeFetch(options);
  }

  async fetch({access, partialPath} = {}) {
    if (access?.mode !== 'direct-http') throw new TypeError('access.mode must be direct-http');
    return this.fetchRanges({access, partialPath});
  }
}
