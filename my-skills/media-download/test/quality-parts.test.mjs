import assert from 'node:assert/strict';
import { mkdtempSync, rmSync, readFileSync, writeFileSync, readdirSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { runInNewContext } from 'node:vm';
import test from 'node:test';

import { selectAssets } from '../src/core/selector.mjs';
import { parseSubmissions, parseQuality } from '../src/runtime/options.mjs';
import { createJobStore } from '../src/runtime/job-store.mjs';
import { createDownloadExecutor } from '../src/runtime/download-executor.mjs';
import { createExtractorRegistry } from '../src/core/registry.mjs';
import { bilibiliExtractor } from '../src/extractors/bilibili.mjs';
import { resolvePart, requestQuality } from '../src/extractors/bilibili-parts.mjs';
import { createChromeSession, isMediaUrl } from '../src/extractors/bilibili-chrome.mjs';
import { BrowserSessionFetcher } from '../src/fetchers/browser-session.mjs';

import { createSessionSelector } from '../src/runtime/browser-session.mjs';
import { BrowserHost } from '../src/runtime/browser-host.mjs';
const parseSubmission = args => parseSubmissions(args)[0];
const bvid = 'BV1nLYh6uEH8';
const url = 'https://www.bilibili.com/video/' + bvid + '/';
const view = {bvid,title:'Sample',pages:Array.from({length:20},(_,i)=>({
  page:i+1,cid:100+i,part:String(i+2),duration:2,
}))};
const video = (id,width,height) => ({id,width,height,codecs:'hvc1',bandwidth:100,
  baseUrl:'https://edge.bilivideo.com/' + id + '?signed=private'});
const data = {quality:120,timelength:2000,dash:{video:[
  video(120,4096,1716),video(16,640,268),video(80,1920,804)],
  audio:[{...video(30280,0,0),codecs:'mp4a'}]}};
function temp(t) {
  const root = mkdtempSync(join(tmpdir(),'parts-test-'));
  t.after(()=>rmSync(root,{recursive:true,force:true}));
  return root;
}
function pageFixture(requests) {
  return {async goto(address) {this.address=address;}, url(){return this.address;},
    async evaluate(fn,arg) {
      if (arg === bvid) return view;
      if (arg?.cid) {
        requests.push(arg);
        return {code:0,data};
      }
      return {};
    }};
}

test('defaults, strict CLI parsing and scope survive SQLite close/reopen', t=>{
  const simple=parseSubmission([url]);
  assert.equal(simple.profile,'skill');
  assert(!('parts' in simple));
  assert.equal(simple.selectionPolicy.videoQuality,'lowest');
  const job=parseSubmission([url+'?p=12','--profile','chrome','--quality','4K']);
  const databasePath=join(temp(t),'jobs.sqlite');
  const db=createJobStore({databasePath});
  const {id}=db.submitDownload(job);
  db.close();
  const again=createJobStore({databasePath});
  t.after(()=>again.close());
  const restored=again.getDownload(id);
  assert.equal(restored.url,url+'?p=12');
  assert.equal(restored.profile,'chrome');
  assert.equal(restored.selectionPolicy.targetHeight,2160);
  for(const params of [['--quality','hi'],['--quality','4K','--quality','720p'],
    ['--parts','0'],['--parts','1,1'],['--parts','10-2'],['--parts','all','--subtitles'],
    ['--profile','../../Default'],['--quality','4k','--subtitles-only'],['--merge']]){
    assert.throws(()=>parseSubmission([url,...params]));
  }
  assert.throws(()=>parseSubmission([url+'?p=1','--parts','all']));
  assert.throws(()=>parseSubmission(['https://example.org/','--parts','all']));
  assert.throws(()=>bilibiliExtractor.validateRequest({url:url+'?p=0'}));
  assert.throws(()=>parseSubmission([url,'--parts','all']));
  assert.throws(()=>again.submitDownload({url,parts:'all'}),/one URL/);
  assert.equal(requestQuality(parseQuality('1080p')),80);
  assert.equal(requestQuality(parseQuality('4K')),120);
});

test('lowest and highest consider playable split streams, ignore unknown sizes, never approximate',()=>{
  const asset=(id,height,audio)=>({id,kind:'video',width:height,height,tracks:{video:true,audio},access:{mode:'direct-http'}});
  const manifest={schemaVersion:1,source:{site:'fixture',contentId:'x',canonicalUrl:url},
    content:{kind:'video'},assets:[asset('unknown',null,true),asset('low',360,false),
      {...asset('mid',720,true),isCurrent:true},asset('high',1080,false),
      {id:'audio',kind:'audio',access:{mode:'direct-http'}}]};
  assert.deepEqual(selectAssets(manifest).assets.map(a=>a.id),['low','audio']);
  assert.equal(selectAssets(manifest,parseQuality('highest')).assets[0].id,'high');
  assert.equal(selectAssets(manifest,parseQuality('current')).assets[0].id,'mid');
  assert.equal(selectAssets(manifest,parseQuality('720p')).assets[0].id,'mid');
  assert.throws(()=>selectAssets(manifest,parseQuality('480p')),{code:'quality_unavailable'});
});

test('p=10 through 19 are distinct; wide 4K is identified by tier, not vertical pixels',async()=>{
  for(const n of [10,11,19,20]){
    const queries=[];
    const page=pageFixture(queries);
    const job=parseSubmission([url+'?p='+n,'--quality','4k']);
    const m=await bilibiliExtractor.extract({url:job.url,job,page});
    assert.equal(page.address,job.url);
    assert.equal(queries[0].cid,String(99+n));
    assert.equal(queries[0].qn,'120');
    assert.equal(m.source.cid,99+n);
    assert.equal(selectAssets(m).assets[0].height,268);
    assert.equal(selectAssets(m,job.selectionPolicy).assets[0].height,1716);
    assert.equal(selectAssets(m,parseQuality('1080p')).assets[0].width,1920);
    assert.throws(()=>selectAssets(m,parseQuality('720p')),{code:'quality_unavailable'});
  }
  assert.throws(()=>resolvePart(view,'BVwrong',1),{code:'content_identity_mismatch'});
  assert.throws(()=>resolvePart(view,bvid,21),{code:'part_not_found'});
  assert.throws(()=>resolvePart({...view,pages:[view.pages[0],{...view.pages[0],page:2}]},bvid,1),
    {code:'content_identity_mismatch'});
});

function executor(root,transfer,options={}) {
  const registry = createExtractorRegistry([bilibiliExtractor]);
  return createDownloadExecutor({
    registry, resolveRequest:createSessionSelector(registry,options.chromeSessions), outputDirectory:root,
    httpFetcher:{fetch:transfer},browserSessionFetcher:{fetch:transfer},
    inspect:async()=>({bytes:5,duration:2,video:{width:4096,height:1716,codec_name:'hevc'},audio:{codec_name:'aac'}}),
    mux:async({outputPath})=>writeFileSync(outputPath,'movie'), ...options,
  });
}
test('47 independent URLs retain request order and isolate failure in the existing host',async t=>{
  const root=temp(t);
  const store=createJobStore({databasePath:join(root,'jobs.sqlite')});
  t.after(()=>store.close());
  const urls=Array.from({length:47},(_,i)=>url+'?p='+(47-i));
  const jobs=store.submitDownloads(parseSubmissions([...urls,'--quality','4k']));
  assert.equal(new Set(jobs.map(j=>j.id)).size,47);
  assert.throws(()=>store.submitDownloads([{url},{url:'file:///bad'}]));
  assert.equal(store.listDownloads().length,47);
  const calls=[];
  const exec=executor(root,async({partialPath})=>{
    const n=Number(/-p(\d+)/.exec(partialPath)[1]);
    if(n===10)throw Object.assign(Error('offline'),{code:'offline'});
    writeFileSync(partialPath,'track');
  });
  const session={async close(){},async newJobPage(){
    const page=pageFixture(calls);
    const evaluate=page.evaluate;
    page.evaluate=async (fn,arg)=>arg===bvid?{...view,pages:Array.from({length:47},
      (_,i)=>({page:i+1,cid:100+i,duration:2}))}:evaluate(fn,arg);
    page.close=async()=>{};
    return page;
  }};
  const host=new BrowserHost({store,session,...exec,acquireLock:()=>({release(){}})});
  await host.serve();
  const results=store.listDownloads();
  assert.deepEqual(results.map(job=>job.url),urls);
  assert.deepEqual(calls.map(q=>q.cid),urls.map((_,i)=>String(146-i)));
  assert.equal(results.filter(job=>job.status==='succeeded').length,46);
  assert.equal(results[37].errorCode,'offline');
  assert.equal(results[38].status,'succeeded');
  const record=readFileSync(results[0].result.sourcePath,'utf8');
  assert(!record.includes('signed=private'));
  assert.equal(JSON.parse(record).source.cid,146);
  assert(!results.some(job=>job.result?.parts));
  store.submitDownload({url:url+'?p=9',selectionPolicy:parseQuality('4k')});
  await host.serve();
  assert.notEqual(store.listDownloads().at(-1).result.outputPath,results[38].result.outputPath);
});
test('actual quality mismatch leaves no output',async t=>{
  const root=temp(t);
  const job=parseSubmission([url+'?p=1','--quality','4k']);
  const exec=executor(root,async({partialPath})=>writeFileSync(partialPath,'media'),{
    inspect:async()=>({bytes:5,duration:2,video:{width:640,height:268},audio:{}})});
  await assert.rejects(exec.executeDownload({job,page:pageFixture([])}),{code:'quality_not_applied'});
  assert.deepEqual(readdirSync(root),[]);
});
test('one Chrome handoff uses exact BV and CID, no cookies, no user profile launch',async t=>{
  const root=temp(t);
  const [job,missing,next]=parseSubmissions([url+'?p=10',url+'?p=3',url+'?p=1','--profile','chrome','--quality','4K'])
    .map((j,i)=>({...j,id:String(i)}));
  const request=Promise.withResolvers();
  let transfers=0,events=0;
  const connect=createChromeSession({queued:()=>[missing,next],onEvent:e=>{events++;request.resolve(e)}});
  t.after(connect.close);
  const exec=executor(root,async({access,partialPath})=>{
    assert.equal(access.mode,'direct-http');
    assert.equal(access.rejectRedirects,true);
    assert.equal(access.requestHeaders.cookie,undefined);
    writeFileSync(partialPath,'track');
    transfers++;
  },{chromeSessions:new Map([['bilibili',connect]])});
  assert.equal(exec.requiresBrowser({job}),false);
  const finished=exec.executeDownload({job});
  const event=await request.promise;
  const receiver=new URL(event.receiver);
  const bad=await fetch(receiver,{method:'POST',body:'{}'});
  assert.equal(bad.status,403);
  const control=(location,fetch)=>({capabilities:{get:async()=>({send:async(method,{expression})=>{
    assert.equal(method,'Runtime.evaluate');
    const value=await runInNewContext(expression,{location,fetch,URLSearchParams,document:{querySelector:()=>null}});
    return {result:{value:JSON.parse(JSON.stringify(value))}};
  }})}});
  const ids=[];
  const chrome=control(new URL(url),async (path,options)=>{
    assert.equal(options.credentials,'include');
    const u=new URL(path);
    assert.equal(u.hostname,'api.bilibili.com');
    if(u.pathname.endsWith('/view'))return Response.json({data:view});
    ids.push(u.searchParams.get('cid'));
    assert.equal(u.searchParams.get('qn'),'120');
    if (u.searchParams.get('cid') === '102') return Response.json({code:0,data:{}});
    return Response.json({code:0,data});
  });
  const local=control(receiver,(path,init)=>fetch(new URL(path,receiver),{
    ...init,headers:{...init.headers,Origin:receiver.origin}}));
  const source=readFileSync(new URL('../scripts/chrome-agent.mjs',import.meta.url),'utf8');
  const supply=runInNewContext(source+'; supplyBilibiliRequests',{URL});
  assert.equal((await supply(event,chrome,local)).submitted,3);
  assert.match((await finished).outputPath,/-p010/);
  await assert.rejects(exec.executeDownload({job:{...missing}}),{code:'target_media_missing'});
  assert.match((await exec.executeDownload({job:{...next}})).outputPath,/-p001/);
  assert.equal(events,1);
  assert.deepEqual(ids,['109','102','100']);
  assert.equal(transfers,4);
  for(const value of ['http://127.0.0.1/a','https://bilivideo.com.evil.test/a','https://edge.bilivideo.com:9000/'])assert(!isMediaUrl(value));
});
test('missing personal Chrome never silently launches a different identity',async()=>{
  const connect=createChromeSession({timeoutMs:20});
  try {await assert.rejects(connect({url}),{code:'chrome_timeout'});} finally {connect.close();}
});
test('transient failure retries just the failed range',async t=>{
  const calls=[];
  const fetcher=new BrowserSessionFetcher({requestBytes:2,fetchImpl:async(url,opts)=>{
    calls.push(opts.headers.range);
    if(calls.length===2)return new Response(null,{status:503});
    const i=calls.length===1?0:2;
    return new Response('ab',{status:206,headers:{'content-range':'bytes '+i+'-'+(i+1)+'/4'}});
  }});
  await fetcher.fetch({context:{cookies:async()=>[]},access:{mode:'browser-session',url,retryRanges:true},
    partialPath:join(temp(t),'test.partial')});
  assert.deepEqual(calls,['bytes=0-1','bytes=2-3','bytes=2-3']);
});

test('session selection rejects unsupported profiles and legacy requests before opening a page',()=>{
  const registry=createExtractorRegistry([bilibiliExtractor]);
  const resolve=createSessionSelector(registry);
  assert.equal(resolve({url}).requiresBrowser,true);
  assert.throws(()=>resolve({url,profile:'chrome'}),{code:'unsupported_profile'});
  assert.throws(()=>resolve({url,requiresResubmit:true}),{code:'resubmit_urls'});
  assert.throws(()=>resolve({url:url+'?p=0'}),{code:'part_not_found'});
  assert.throws(()=>resolve({url:url+'?p=1&p=2'}),{code:'part_not_found'});
});

test('common execution, planning and delivery have no platform or profile branches',()=>{
  for(const file of ['runtime/download-executor','runtime/media-delivery','runtime/subtitle-delivery',
    'core/selector','core/download-plan','core/contracts']){
    const code=readFileSync(new URL('../src/'+file+'.mjs',import.meta.url),'utf8');
    assert.doesNotMatch(code,/bilibili|douyin|youtube|\.profile\b|from ['"].*extractors\//i,file);
  }
});

test('one extractor can supply media, captions and optional comments without registering site logic in delivery',async t=>{
  const root=temp(t);
  const source={site:'fixture',contentId:'mixed',canonicalUrl:'https://example.org/mixed'};
  let extracts=0, snapshots=0;
  const registry=createExtractorRegistry([{
    id:'fixture',browserCapability:'no-browser',matches:u=>u===source.canonicalUrl,
    async extract(){
      extracts++;
      return {schemaVersion:1,source,content:{kind:'video',duration:2},assets:[
        {id:'clip',kind:'video',width:640,height:360,tracks:{audio:true,video:true},access:{mode:'direct-http'}},
        {id:'cc',kind:'subtitle',format:'vtt',language:'en',automatic:false,isOriginal:true,access:{mode:'direct-http'}}]};
    },
    async collectComments({limit}) {
      snapshots++;
      assert.equal(limit,1);
      return {status:'limit_reached',items:[{text:'one'}]};
    },
  }]);
  const executor=createDownloadExecutor({registry,outputDirectory:root,
    httpFetcher:{fetch:({partialPath})=>writeFileSync(partialPath,'media')},
    subtitleHttpFetcher:{fetch:({partialPath})=>writeFileSync(partialPath,'WEBVTT\n\n00:00:00.000 --> 00:00:01.000\nHello\n\n')},
    inspect:async()=>({bytes:5,duration:2,video:{width:640,height:360},audio:{}})});
  const result=await executor.executeDownload({job:{url:source.canonicalUrl,selectionPolicy:{subtitles:true},commentsLimit:1}});
  assert.equal(extracts,1);
  assert.equal(snapshots,1);
  assert.equal(result.commentsCount,1);
  assert.equal(JSON.parse(readFileSync(result.commentsPath)).items[0].text,'one');
  assert.deepEqual(JSON.parse(readFileSync(result.sourcePath)).selection.assetIds,['clip']);
  assert.match(result.subtitles[0].path,/\.vtt$/);
  assert.equal(readdirSync(root).length,5);
});
