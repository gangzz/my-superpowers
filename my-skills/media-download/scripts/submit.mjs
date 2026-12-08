#!/usr/bin/env node
import {resolve} from 'node:path';
import {createDefaultMediaDownloadRuntime} from '../src/runtime/default-runtime.mjs';
const args=process.argv.slice(2);let url=null,outputDirectory=null,commentsLimit=null,selectionPolicy=null,invalid=false;
for(let i=0;i<args.length;i++){
 const a=args[i];
 if(a==='--subtitles-only'){selectionPolicy={...(selectionPolicy??{}),subtitles:true,omitVideo:true};}
 else if(a==='--subtitles'){selectionPolicy={...(selectionPolicy??{}),subtitles:true};}
 else if(a==='--subtitle-languages'&&args[i+1]&&!args[i+1].startsWith('--')){selectionPolicy={...(selectionPolicy??{}),subtitles:true,subtitleLanguages:args[++i].split(',')};}
 else if(a==='--no-auto-subtitles'){selectionPolicy={...(selectionPolicy??{}),subtitles:true,allowAutomaticSubtitles:false};}
 else if(a==='--output'&&outputDirectory===null&&args[i+1]&&!args[i+1].startsWith('--'))outputDirectory=resolve(args[++i]);
 else if(a==='--comments'&&commentsLimit===null&&/^\d+$/.test(args[i+1]??''))commentsLimit=Number(args[++i]);
 else if(!a.startsWith('--')&&url===null)url=a;
 else invalid=true;
}
if(invalid||!url||(commentsLimit!==null&&(commentsLimit<1||commentsLimit>40))){
 console.error('Usage: node scripts/submit.mjs <url> [--output /absolute/path] [--comments 1..40] [--subtitles|--subtitles-only] [--subtitle-languages en,zh-Hans] [--no-auto-subtitles]');process.exitCode=2;
}else{
 const runtime=createDefaultMediaDownloadRuntime();
 try{console.log(JSON.stringify(runtime.store.submitDownload({url,outputDirectory,commentsLimit,selectionPolicy}),null,2))}finally{runtime.store.close()}
}
