import { existsSync, mkdirSync, renameSync, unlinkSync, writeFileSync } from 'node:fs';
import { basename, join } from 'node:path';
import { inspectSubtitleFile } from '../core/subtitle-verification.mjs';

export function removeSubtitleOutputs(outputs) {
  for (const output of outputs) for (const path of [output.path,output.sourcePath]) {
    try { unlinkSync(path); } catch(error) { if(error.code!=='ENOENT') throw error; }
  }
}
export async function deliverSubtitles({manifest,plan,outputDirectory,transfer,digest,clock=Date.now}) {
  mkdirSync(outputDirectory,{recursive:true});
  const owned=[];const outputs=[];
  try {
    for (const item of plan.transfers) {
      const asset=manifest.assets.find(a=>a.id===item.assetId);
      if (asset.kind!=='subtitle') continue;
      const base=`${manifest.source.site}-${manifest.source.contentId}.${asset.language}.${asset.automatic?'auto':'author'}`.replace(/[^A-Za-z0-9._-]/g,'_');
      let file;
      for(let i=0;i<10000;i++) {
        const candidate=join(outputDirectory,base+(i?`-${i}`:'')+'.vtt');
        if ([candidate,candidate+'.partial',candidate+'.source.json',candidate+'.source.json.partial'].every(p=>!existsSync(p))) {file=candidate;break;}
      }
      if(!file)throw Object.assign(new Error('Unable to allocate subtitle filename'),{code:'output_name_exhausted'});
      const partial=file+'.partial',sourcePath=file+'.source.json',sourcePartial=sourcePath+'.partial';
      owned.push(partial,sourcePartial);
      try { await transfer({transfer:item,partialPath:partial}); }
      catch { throw Object.assign(new Error('Subtitle transfer failed; resource may be unavailable or expired'),{code:'subtitle_transfer_failed'}); }
      const report=inspectSubtitleFile({filePath:partial});
      const sha256=await digest(partial);
      const output={kind:'subtitle',path:file,sourcePath,language:asset.language,automatic:asset.automatic,isOriginal:asset.isOriginal,sha256,...report};
      const record={schemaVersion:3,source:{...manifest.source},...(manifest.author?{author:manifest.author}:{}),
        content:{...manifest.content},downloadedAt:new Date(clock()).toISOString(),
        outputFile:basename(file),asset:{kind:'subtitle',language:asset.language,format:asset.format,automatic:asset.automatic,isOriginal:asset.isOriginal},
        verification:{...report,sha256},selection:{assetId:asset.id,omitVideo:plan.selectionPolicy.omitVideo??false},
        access:{discovery:manifest.evidence?.discovery??null,transport:item.transport}};
      writeFileSync(sourcePartial,JSON.stringify(record,null,2)+'\n',{flag:'wx',mode:0o600});
      renameSync(partial,file);owned.push(file);renameSync(sourcePartial,sourcePath);owned.push(sourcePath);
      outputs.push(output);
    }
    return outputs;
  } catch(error) {
    for(const path of owned) {try{unlinkSync(path)}catch(e){if(e.code!=='ENOENT')throw e;}}
    throw error;
  }
}
