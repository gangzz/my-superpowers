import { readFileSync, statSync } from 'node:fs';

function time(value) {
  const match=/^(?:(\d{2,}):)?(\d{2}):(\d{2})\.(\d{3})$/.exec(value);
  if (!match || Number(match[2])>=60 || Number(match[3])>=60) return NaN;
  return Number(match[1]??0)*3600+Number(match[2])*60+Number(match[3])+Number(match[4])/1000;
}
export function inspectSubtitleFile({filePath,maxBytes=5*1024*1024}={}) {
  const bytes=statSync(filePath).size;
  const invalid=message=>Object.assign(new Error(message),{code:'subtitle_invalid'});
  if (!bytes || bytes>maxBytes) throw invalid('Subtitle size is invalid');
  const text=new TextDecoder('utf-8',{fatal:true}).decode(readFileSync(filePath)).replace(/^\uFEFF/,'').replace(/\r\n/g,'\n');
  if (!/^WEBVTT(?:[ \t].*)?\n/.test(text)) throw invalid('Expected a WebVTT file');
  let cues=0,lastStart=-1,lastEnd=0;
  for (const block of text.split(/\n[ \t]*\n/)) {
    if (/^(WEBVTT|NOTE(?:\s|$)|STYLE(?:\s|$)|REGION(?:\s|$))/.test(block)) continue;
    const lines=block.split('\n');
    const index=lines.findIndex(line=>line.includes('-->'));
    if (index<0) continue;
    const match=/^(\S+)\s+-->\s+(\S+)(?:\s+.*)?$/.exec(lines[index]);
    if (!match) throw invalid('Malformed subtitle cue');
    const start=time(match[1]),end=time(match[2]);
    if (!Number.isFinite(start)||!Number.isFinite(end)||start<lastStart||end<=start) throw invalid('Invalid subtitle timing');
    if (!lines.slice(index+1).join('').replace(/<[^>]*>/g,'').trim()) throw invalid('Empty subtitle cue');
    cues++;lastStart=start;lastEnd=Math.max(lastEnd,end);
  }
  if (!cues) throw invalid('Subtitle has no timed text');
  return {bytes,cueCount:cues,duration:lastEnd,format:'vtt'};
}
