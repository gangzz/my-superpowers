#!/usr/bin/env node
import { createDefaultMediaDownloadRuntime } from '../src/runtime/default-runtime.mjs';
import { parseSubmissions } from '../src/runtime/options.mjs';

try {
  const requests = parseSubmissions(process.argv.slice(2));
  const runtime = createDefaultMediaDownloadRuntime();
  try {
    for (const job of requests) runtime.executor.validateRequest(job);
    const jobs = runtime.store.submitDownloads(requests);
    console.log(JSON.stringify(jobs.length === 1 ? jobs[0] : jobs, null, 2));
  } finally {
    runtime.store.close();
  }
} catch (error) {
  console.error(error.message);
  console.error('Usage: node scripts/submit.mjs <url> [url ...] [--output path] [--quality lowest|highest|current|1080p|4k] [--profile skill|chrome] [--comments 1..40] [--subtitles|--subtitles-only] [--subtitle-languages en,zh-Hans] [--no-auto-subtitles]');
  process.exitCode = 2;
}
