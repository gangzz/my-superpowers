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
import {resolveYouTubeUrl,createYouTubeExtractor} from '../src/extractors/youtube.mjs';
import {captionsToVtt, matchesCaption, fetchCaptions} from '../src/fetchers/youtube-captions.mjs';
import {EventEmitter} from 'node:events';
import {createExtractorRegistry} from '../src/core/registry.mjs';
import {createDownloadExecutor} from '../src/runtime/download-executor.mjs';
import {createJobStore} from '../src/runtime/job-store.mjs';

const id='abcdefghijk',url=`https://www.youtube.com/watch?v=${id}`;
const source={contentId:id,canonicalUrl:url};
const vtt='WEBVTT\n\n00:00:00.000 --> 00:00:02.000\nHello, world.\n\n00:00:01.000 --> 00:00:03.000\nOverlapping captions are valid.\n';
const caption=(automatic=false)=>({id:automatic?'auto-en':'author-en',kind:'subtitle',format:'vtt',language:'en',automatic,isOriginal:true,access:{mode:'direct-http',url:'https://www.youtube.com/api/timedtext?sig=private'}});
const video={id:'video',kind:'video',width:640,height:360,tracks:{video:true,audio:true},access:{mode:'direct-http',url:'https://v.googlevideo.com/video'}};
const manifest=(assets=[video,caption(),caption(true)])=>({schemaVersion:1,engagement:{playCount:0},source:{site:'youtube',...source},content:{kind:'video',title:'Fixture'},assets});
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
const track = (languageCode, kind = '') => ({
  languageCode, kind, vssId: (kind ? 'a.' : '.') + languageCode,
  baseUrl: 'https://www.youtube.com/api/timedtext?v=' + id + '&lang=' + languageCode
    + (kind ? '&kind=' + kind : '') + '&sig=SECRET',
});
const player = {
  playabilityStatus: {status:'OK'}, videoDetails: {videoId:id,lengthSeconds:'123'},
  captions: {playerCaptionsTracklistRenderer:{
    audioTracks: [{audioTrackId:'ja.10'},{audioTrackId:'en-US.4'}],
    captionTracks: [track('ja','asr'),track('en','asr'),track('en'),track('fr'),
      {...track('es'),baseUrl:track('es').baseUrl+'&tlang=es'},
      {...track('it'),baseUrl:track('it').baseUrl.replace(id,'wrong-video')}],
  }},
};
const policy = {subtitles:true,omitVideo:true};
const extract = data => createYouTubeExtractor({getPlayer:async()=>data}).extract({url,job:{selectionPolicy:policy}});

test('YouTube chooses the original authored track, excluding dubs, translations and unrelated works',async()=>{
  const m=validateManifest(await extract(player));
  assert.deepEqual(m.assets.slice(1).map(a=>a.language),['en','en','fr']);
  assert.ok(!JSON.stringify(m).includes('SECRET'));
  const choice=selectAssets(m,policy);
  assert.equal(choice.assets.at(-1).access.caption.id,'.en');
  assert.equal(choice.assets.at(-1).access.mode,'browser-playback');
  assert.equal(selectAssets(m,{...policy,subtitleLanguages:['fr']}).assets.at(-1).isOriginal,false);
  const noCaptions=await extract({...player,captions:null});
  assert.throws(()=>selectAssets(noCaptions,policy),{code:'subtitles_unavailable'});
  m.assets[1].access.caption.language='fr';
  assert.throws(()=>validateManifest(m),/browser playback/);
});

test('automatic fallback must be original and explicitly allowed by policy',async()=>{
  const list={captionTracks:[track('en','asr')]};
  const m=await extract({...player,captions:{playerCaptionsTracklistRenderer:list}});
  const choice=selectAssets(m,policy).assets.at(-1);
  assert.equal(choice.automatic,true);
  assert.equal(matchesCaption(track('en','asr').baseUrl,choice.access),true);
  assert.throws(()=>selectAssets(m,{...policy,allowAutomaticSubtitles:false}),{code:'subtitles_unavailable'});
});

test('YouTube combined delivery uses one metadata read and the same page for both resources',async t=>{
  let reads=0;
  const page={};
  const fetched=[];
  const extractor=createYouTubeExtractor({getPlayer:async()=>{reads++;return player}});
  const runtime=createDownloadExecutor({
    registry:createExtractorRegistry([extractor]),outputDirectory:folder(t),
    playbackFetcher:{async fetch({page:actual,access,partialPath}){
      assert.equal(actual,page);
      fetched.push(access.caption?.id??'video');
      writeFileSync(partialPath,access.caption?vtt:'video');
    }},
    inspect:async()=>({bytes:5,duration:123,video:{width:640,height:360},audio:{}}),
  });
  const result=await runtime.executeDownload({page,job:{url,selectionPolicy:{subtitles:true}}});
  assert.equal(reads,1);
  assert.deepEqual(fetched,['.en','video']);
  assert.equal(result.subtitles.length,1);
  assert.equal(result.videoOmitted,false);
});

const json3 = {events:[{id:1},{tStartMs:500,dDurationMs:1800,segs:[{utf8:'A & '},{utf8:'<B>'}]},
  {segs:[{utf8:'\n'}]}, {tStartMs:3600000,dDurationMs:500,segs:[{utf8:'End'}]}]};
test('player captions preserve text and timestamps and reject empty or invalid tracks',()=>{
  const text=captionsToVtt(json3);
  assert.match(text,/00:00:00.500 --> 00:00:02.300\nA &amp; &lt;B&gt;/);
  assert.match(text,/01:00:00.000 --> 01:00:00.500\nEnd/);
  assert.throws(()=>captionsToVtt({events:[]}));
  assert.throws(()=>captionsToVtt({events:[{segs:[{utf8:'No timing'}]}]}));
});

test('caption capture matches the selected response even during navigation and always removes its listener',async t=>{
  const access=(await extract(player)).assets.find(a=>a.access.caption?.id==='.en').access;
  const target=track('en').baseUrl;
  for(const invalid of [track('en','asr').baseUrl,track('fr').baseUrl,target+'&tlang=es',target+'&name=other',
    target.replace(id,'ad-video-id'),target.replace('www.youtube.com','evil.test')]){
    assert.equal(matchesCaption(invalid,access),false);
  }
  const page=new EventEmitter();
  page.url=()=>url;
  const partialPath=join(folder(t),'test.partial');
  page.goto=async()=>page.emit('response',{status:()=>200,url:()=>target,body:async()=>Buffer.from(JSON.stringify(json3))});
  await fetchCaptions({page,access,partialPath});
  assert.equal(inspectSubtitleFile({filePath:partialPath}).cueCount,2);
  assert.equal(page.listenerCount('response'),0);
  page.goto=async()=>{throw Error('failed')};
  await assert.rejects(fetchCaptions({page,access,partialPath}));
  assert.equal(page.listenerCount('response'),0);
});

test('caption sign-in and wrong-page redirects propagate structured codes and clean up',async t=>{
  const access=(await extract(player)).assets.find(a=>a.access.caption?.id==='.en').access;
  for(const [redirectUrl,expectedCode] of [
    ['https://accounts.google.com/ServiceLogin','login_required'],
    ['https://www.youtube.com/watch?v=othervideo1','content_identity_mismatch'],
  ]){
    const dir=folder(t);
    const page=new EventEmitter();
    page.url=()=>redirectUrl;
    page.goto=async()=>{};
    const runtime=createDownloadExecutor({
      registry:createExtractorRegistry([createYouTubeExtractor({getPlayer:async()=>player})]),
      outputDirectory:dir,
      playbackFetcher:{fetch:({page:p,access:a,partialPath})=>fetchCaptions({page:p,access:a,partialPath})},
    });
    await assert.rejects(
      runtime.executeDownload({page,job:{url,selectionPolicy:{subtitles:true,omitVideo:true}}}),
      {code:expectedCode},
    );
    assert.equal(page.listenerCount('response'),0);
    assert.deepEqual(readdirSync(dir),[]);
  }
});

function executor(t,{text=vtt,mediaFails=false,assets}={}){
 const path=folder(t),seen=[];
 const fetcher={async fetch({access,partialPath}){seen.push(access.url);if(mediaFails&&!access.url.includes('timedtext'))throw Error('media failure');writeFileSync(partialPath,access.url.includes('timedtext')?text:'media');}};
 const registry=createExtractorRegistry([{id:'fixture',browserCapability:'no-browser',matches:()=>true,extract:async()=>manifest(assets)}]);
 return {path,seen,runtime:createDownloadExecutor({registry,outputDirectory:path,httpFetcher:fetcher,subtitleHttpFetcher:fetcher,
  inspect:async()=>({bytes:5,duration:3,video:{width:640,height:360},audio:{}}),digest:async file=>createHash('sha256').update(readFileSync(file)).digest('hex')})};
}
test('subtitle-only delivery makes no video requests and writes verified provenance',async t=>{
 const {runtime,path,seen}=executor(t);const result=await runtime.executeDownload({job:{url,selectionPolicy:{subtitles:true,omitVideo:true}}});
 assert.equal(result.videoOmitted,true);assert.equal(seen.length,1);assert.ok(seen[0].includes('timedtext'));
 assert.ok(readdirSync(path).every(name=>name.endsWith('.vtt')||name.endsWith('.vtt.source.json')));
 const record=JSON.parse(readFileSync(result.subtitles[0].sourcePath));assert.equal(record.source.contentId,id);assert.equal(record.verification.cueCount,2);assert.equal(record.engagement.playCount,0);assert.equal(record.access.transport,'NodeHttpTransport');assert.ok(!JSON.stringify(record).includes('private'));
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
