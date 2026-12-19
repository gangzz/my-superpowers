import { resolve } from 'node:path';
import { parseArgs } from 'node:util';

export function parseQuality(value) {
  const text = value.toLowerCase();
  if (['lowest', 'highest', 'current'].includes(text)) return { videoQuality: text };
  const height = text === '4k' ? 2160 : text === '8k' ? 4320
    : /^[1-9]\d{1,4}p?$/.test(text) ? Number.parseInt(text, 10) : null;
  if (!height) throw new TypeError('Invalid --quality. Use lowest, highest, current, 1080p or 4k');
  return { videoQuality: 'target', targetHeight: height };
}

export function parseSubmissions(args) {
  const options = Object.fromEntries(['output','comments','quality','profile','subtitle-languages']
    .map(name => [name, {type:'string'}]));
  for (const name of ['subtitles','subtitles-only','no-auto-subtitles']) options[name] = {type:'boolean'};
  const { values, positionals, tokens } = parseArgs({args, options, allowPositionals:true, tokens:true});
  const names = tokens.filter(t => t.kind === 'option').map(t => t.name);
  if (new Set(names).size !== names.length || !positionals.length || values.output === '') throw new TypeError('Expected URLs and unique options');
  const commentsLimit = values.comments === undefined ? null : Number(values.comments);
  if (commentsLimit !== null && !/^(?:[1-9]|[1-3]\d|40)$/.test(values.comments)) throw new TypeError('Invalid --comments');
  const selectionPolicy = parseQuality(values.quality ?? 'lowest');
  if (values['subtitles-only'] && values.quality) throw new TypeError('Cannot choose video quality for subtitles only');
  if (values.subtitles || values['subtitles-only'] || values['no-auto-subtitles'] || values['subtitle-languages'] !== undefined) {
    Object.assign(selectionPolicy, { subtitles:true, omitVideo:Boolean(values['subtitles-only']),
      allowAutomaticSubtitles:!values['no-auto-subtitles'],
      subtitleLanguages:values['subtitle-languages']?.split(',') ?? ['original'] });
  }
  const profile = values.profile ?? 'skill';
  if (!['skill','chrome'].includes(profile)) throw new TypeError('Invalid --profile');
  return positionals.map(url => ({url, profile, commentsLimit, selectionPolicy,
    outputDirectory: values.output ? resolve(values.output) : null}));
}
