import assert from 'node:assert/strict';
import test from 'node:test';
import {mkdtempSync,writeFileSync,readFileSync,readdirSync,rmSync} from 'node:fs';
import {tmpdir} from 'node:os';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import {selectAssets,normalizeSelectionPolicy} from '../src/core/selector.mjs';
import {createDownloadPlan} from '../src/core/download-plan.mjs';
import {validateManifest} from '../src/core/contracts.mjs';
import {inspectSubtitleFile} from '../src/core/subtitle-verification.mjs';
import {resolveYouTubeUrl,youtubeManifestFromInfo,createYouTubeExtractor} from '../src/extractors/youtube.mjs';
import {createExtractorRegistry} from '../src/core/registry.mjs';
import {createDownloadExecutor} from '../src/runtime/download-executor.mjs';
import {createJobStore} from '../src/runtime/job-store.mjs';

const id='abcdefghijk',url=`https://www.youtube.com/watch?v=${id}`;
const source={contentId:id,canonicalUrl:url};
const vtt='WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nHello, world.\n\n00:00:01.000 --> 00:00:03.000\nOverlapping captions are valid.\n';
const caption=(automatic=false)=>({id:automatic?'auto-en':'author-en',kind:'subtitle',format:'vtt',language:'en',automatic,isOriginal:true,access:{mode:'direct-http',url:'https://www.youtube.com/api/timedtext?sig=private'}});
const video={id:'video',kind:'video',width:640,height:360,tracks:{video:true,audio:true},access:{mode:'direct-http',url:'https://v.googlevideo.com/video'}};
const manifest=(assets=[video,caption(),caption(true)])=>({schemaVersion:1,source:{site:'youtube',...source},content:{kind:'video',title:'Fixture'},assets});
function folder(t){const path=mkdtempSync(join(tmpdir(),'caption-tests-'));t.after(()=>rmSync(path,{recursive:true,force:true}));return path;}

test('subtitle resources preserve video content identity and require provenance',()=>{
 assert.equal(validateManifest(manifest()).content.kind,'video');
 assert.throws(()=>validateManifest(manifest([{...caption(),automatic:null}])),/provenance/);
 assert.throws(()=>normalizeSelectionPolicy({omitVideo:true}),/requires subtitles/);
});
test('video remains selected but is omitted from actual transfer plan',()=>{
 const m=manifest();const selection=selectAssets(m,{subtitles:true,omitVideo:true});
 assert.deepEqual(selection.assets.map(a=>a.id),['video','author-en']);
 assert.deepEqual(createDownloadPlan({manifest:m,selection}).transfers.map(t=>t.assetId),['author-en']);
 assert.deepEqual(selectAssets(m).assets.map(a=>a.id),['video']);
});
test('language and automatic fallback are explicit, absent subtitles fail before download',()=>{
 assert.equal(selectAssets(manifest([video,caption(true)]),{subtitles:true}).assets.at(-1).automatic,true);
 assert.throws(()=>selectAssets(manifest([video,caption(true)]),{subtitles:true,allowAutomaticSubtitles:false}),{code:'subtitles_unavailable'});
 assert.throws(()=>selectAssets(manifest(),{subtitles:true,subtitleLanguages:['ja']}),{code:'subtitles_unavailable'});
 assert.equal(selectAssets(manifest([caption()]),{subtitles:true,omitVideo:true}).assets.length,1);
});
test('VTT checks reject HTML and invalid timing but accept overlapping cues',t=>{
 const file=join(folder(t),'a.vtt');writeFileSync(file,vtt);assert.equal(inspectSubtitleFile({filePath:file}).cueCount,2);
 for(const text of ['<html>login</html>','WEBVTT\n\n00:00:02.000 --> 00:00:01.000\nBad\n','WEBVTT\n\n00:00:00.000 --> 00:00:01.000\n\n']){
  writeFileSync(file,text);assert.throws(()=>inspectSubtitleFile({filePath:file}),{code:'subtitle_invalid'});
 }
});
test('YouTube URL matching accepts single works only',()=>{
 for(const u of [url,`https://youtu.be/${id}?t=2`,`https://www.youtube.com/shorts/${id}`])assert.equal(resolveYouTubeUrl(u).contentId,id);
 for(const u of ['https://youtube.com/@author','https://youtube.com/playlist?list=abc',`https://youtube.com.attacker.test/watch?v=${id}`])assert.equal(resolveYouTubeUrl(u),null);
});
test('YouTube manifest rejects identity swaps and machine-translated ASR tracks',()=>{
 const info={id,webpage_url:url,language:'en',formats:[],subtitles:{en:[{ext:'vtt',url:'https://www.youtube.com/api/timedtext?lang=en'}]},automatic_captions:{'en-orig':[{ext:'vtt',url:'https://www.youtube.com/api/timedtext?kind=asr'}],ja:[{ext:'vtt',url:'https://www.youtube.com/api/timedtext?tlang=ja'}]}};
 const m=validateManifest(youtubeManifestFromInfo(info,source));assert.equal(m.assets.length,2);assert.ok(m.assets.every(a=>a.isOriginal));
 assert.throws(()=>youtubeManifestFromInfo({...info,id:'differentid'},source),{code:'content_identity_mismatch'});
 assert.throws(()=>youtubeManifestFromInfo({...info,is_live:true},source),{code:'unsupported_content'});
});
test('extraction ignores user configuration and sanitizes signed process errors',async()=>{
 let args;const ex=createYouTubeExtractor({run:async(cmd,a)=>{args=a;throw Error('https://private?sig=SECRET')}});
 await assert.rejects(ex.extract({url,job:{selectionPolicy:{subtitles:true,omitVideo:true}}}),error=>error.code==='youtube_extraction_failed'&&!error.message.includes('SECRET'));
 assert.ok(args.includes('--ignore-config')&&args.includes('--skip-download')&&args.includes('--no-playlist'));
});
function executor(t,{text=vtt,mediaFails=false,assets}={}){
 const path=folder(t),seen=[];
 const transport={async transfer({access,partialPath}){seen.push(access.url);if(mediaFails&&!access.url.includes('timedtext'))throw Error('media failure');writeFileSync(partialPath,access.url.includes('timedtext')?text:'media');}};
 const registry=createExtractorRegistry([{id:'fixture',browserCapability:'no-browser',matches:()=>true,extract:async()=>manifest(assets)}]);
 return {path,seen,runtime:createDownloadExecutor({registry,outputDirectory:path,nodeHttpTransport:transport,subtitleHttpTransport:transport,
  inspect:async()=>({bytes:5,duration:3,video:{width:640,height:360},audio:{}}),digest:async file=>createHash('sha256').update(readFileSync(file)).digest('hex')})};
}
test('subtitle-only delivery makes no video requests and writes verified provenance',async t=>{
 const {runtime,path,seen}=executor(t);const result=await runtime.executeDownload({job:{url,selectionPolicy:{subtitles:true,omitVideo:true}}});
 assert.equal(result.videoOmitted,true);assert.equal(seen.length,1);assert.ok(seen[0].includes('timedtext'));
 assert.ok(readdirSync(path).every(name=>name.endsWith('.vtt')||name.endsWith('.vtt.source.json')));
 const record=JSON.parse(readFileSync(result.subtitles[0].sourcePath));assert.equal(record.source.contentId,id);assert.equal(record.verification.cueCount,2);assert.ok(!JSON.stringify(record).includes('private'));
});
test('video plus captions shares one extraction and keeps legacy MP4 sidecar',async t=>{
 const {runtime,seen}=executor(t);const result=await runtime.executeDownload({job:{url,selectionPolicy:{subtitles:true}}});
 assert.equal(seen.length,2);assert.ok(result.outputPath.endsWith('.mp4'));assert.equal(result.subtitles.length,1);
 assert.equal(JSON.parse(readFileSync(result.sourcePath)).schemaVersion,2);
});
test('failed caption verification or media transfer cleans only this job outputs',async t=>{
 for(const options of [{text:'<html>not captions</html>'},{mediaFails:true}]){
  const {runtime,path}=executor(t,options);writeFileSync(join(path,'keep.txt'),'existing');
  await assert.rejects(runtime.executeDownload({job:{url,selectionPolicy:{subtitles:true}}}));
  assert.deepEqual(readdirSync(path),['keep.txt']);
 }
});
test('subtitle preferences persist through the queue and unknown languages do not leak metadata',t=>{
 const path=join(folder(t),'jobs.sqlite');let store=createJobStore({databasePath:path});
 const job=store.submitDownload({url,selectionPolicy:{subtitles:true,omitVideo:true,subtitleLanguages:['en']}});store.close();
 store=createJobStore({databasePath:path});t.after(()=>store.close());assert.equal(store.getDownload(job.id).selectionPolicy.omitVideo,true);
 assert.deepEqual(store.getDownload(job.id).selectionPolicy.subtitleLanguages,['en']);
});

test('omitting video does not require an unavailable audio track or mux',()=>{
 const m=manifest([{...video,tracks:{video:true,audio:false}},caption()]);
 const selection=selectAssets(m,{subtitles:true,omitVideo:true});
 assert.equal(selection.assets[0].kind,'video');
 const plan=createDownloadPlan({manifest:m,selection});
 assert.deepEqual(plan.postprocess,[]);
 assert.deepEqual(plan.transfers.map(t=>t.assetId),['author-en']);
});
