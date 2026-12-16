// Synthetic contract check, no browser or external request.
import {readFileSync} from 'node:fs'
import {stripTypeScriptTypes} from 'node:module'
import assert from 'node:assert/strict'
const js = stripTypeScriptTypes(readFileSync(new URL('feishu.ts',import.meta.url),'utf8'))
const app = await import('data:text/javascript;base64,'+Buffer.from(js).toString('base64'))
let mode='ok', completed=0, requests=0
globalThis.window={h5sdk:{ready:fn=>fn()},tt:{requestAccess(opts){
  assert.equal(opts.appID,'cli_synthetic')
  assert.deepEqual(opts.scopeList,mode==='wiki'?['wiki:node:retrieve']:[])
  if(mode==='denied')return opts.fail()
  opts.success({code:'test',state:mode==='bad-state'?'different':opts.state})
}}}
globalThis.fetch=async(path,options)=>{
  requests++
  assert.equal(options.headers['X-Feishu-App'],'1')
  if(path==='/auth/finish'){
    completed++
    assert.deepEqual(JSON.parse(options.body),{code:'test',state:'fake-state'})
    return Response.json(mode==='wiki'?{verified:'wiki-nodes'}:{open_id:'demo'})
  }
  assert.equal(path,mode==='wiki'?'/auth/start?cap=wiki-nodes':'/auth/start')
  return Response.json({appID:'cli_synthetic',scopeList:mode==='wiki'?['wiki:node:retrieve']:[],state:'fake-state'})
}
assert.equal((await app.enterFeishu()).open_id,'demo')
mode='wiki';assert.equal((await app.checkAccess('wiki-nodes')).verified,'wiki-nodes')
for(mode of ['bad-state','denied']) await assert.rejects(app.enterFeishu)
assert.equal(completed,2);assert.equal(requests,6)
console.log('Bridge OK: login, incremental, state mismatch, refusal')
