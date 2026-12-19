// Run inside the authorized browser controller. Both tabs are task-owned.
// Only the host event and the two documented tab handles are needed.
async function supplyBilibiliRequests(event, videoTab, receiverTab) {
  const target = new URL(event.page);
  const receiver = new URL(event.receiver);
  const bvid = /^\/video\/(BV[0-9A-Za-z]+)\/$/.exec(target.pathname)?.[1];
  if (!bvid || target.origin !== 'https://www.bilibili.com' ||
      receiver.hostname !== '127.0.0.1' || receiver.protocol !== 'http:' || !receiver.port ||
      !receiver.hash || receiver.pathname !== '/') throw Error('Unexpected job address');
  const video = await videoTab.capabilities.get('cdp');
  const local = await receiverTab.capabilities.get('cdp');
  const evaluate = async (tab, operation, args) => {
    const reply = await tab.send('Runtime.evaluate', {
      expression:'(' + operation.toString() + ')(' + JSON.stringify(args) + ')',
      returnByValue:true, awaitPromise:true,
    }, {timeoutMs:30000});
    if (reply.exceptionDetails || !reply.result?.value) throw Error('Browser media request failed');
    return reply.result.value;
  };
  const submit = payload => evaluate(local, async ({origin, payload}) => {
    if (location.origin !== origin || !location.hash) throw Error('Wrong receiver');
    const response = await fetch('/', {method:'POST',credentials:'omit',redirect:'error',
      headers:{'Content-Type':'application/json','X-Media-Job':location.hash.slice(1)},
      body:JSON.stringify(payload)});
    if (!response.ok) throw Error('Rejected part');
    return response.json();
  }, {origin:receiver.origin,payload});
  const view = await evaluate(video, async id => {
    if (location.origin !== 'https://www.bilibili.com' || location.pathname !== '/video/' + id + '/') throw Error();
    document.querySelector('video')?.pause();
    const {data} = await (await fetch('https://api.bilibili.com/x/web-interface/view?bvid=' + id,
      {credentials:'include',redirect:'error'})).json();
    if (data?.bvid !== id) throw Error();
    return {bvid:id,title:data.title,desc:data.desc,
      pages:data.pages.map(({page,cid,part,duration})=>({page,cid,part,duration}))};
  }, bvid);
  const {queries} = await submit(view);
  for (const {key,page,cid,qn} of queries) {
    if (view.pages[page-1]?.cid !== cid) throw Error('Unexpected part');
    const data = await evaluate(video, async params => {
      if (location.origin !== 'https://www.bilibili.com' ||
          location.pathname !== '/video/' + params.bvid + '/') throw Error();
      const response = await fetch('https://api.bilibili.com/x/player/playurl?' + new URLSearchParams(params),
        {credentials:'include',redirect:'error'});
      if (!response.ok) throw Error('Playback request failed');
      const {code,data} = await response.json();
      if (code !== 0) throw Error('Browser verification required or playback unavailable');
      if (!data?.dash?.video?.length || !data?.dash?.audio?.length) return {unavailable:true};
      const track = ({baseUrl,backupUrl,id,width,height,codecs,bandwidth}) =>
        ({baseUrl,backupUrl,id,width,height,codecs,bandwidth});
      return {quality:data.quality,timelength:data.timelength,
        dash:{video:data.dash.video.map(track),audio:data.dash.audio.map(track)}};
    }, {bvid,cid,qn,fnval:4048,fourk:1});
    const reply = await submit({bvid,key,page,cid,...(data.unavailable ? {unavailable:true} : {data})});
    if (reply.accepted !== key) throw Error('Wrong part response');
  }
  return {submitted:queries.length};
}
