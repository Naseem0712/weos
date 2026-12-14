'use strict';
const fs=require('node:fs'); const vm=require('node:vm'); const assert=require('node:assert/strict');
const origin='https://weos.example';
const listeners={}; const notices=[], badges=[], focused=[], opened=[], messages=[], refreshes=[];
const capture = data => (data.type==='cutlist-notifications-changed' ? refreshes : messages).push(JSON.parse(JSON.stringify(data)));
let windows=[{url:origin+'/',focus:()=>focused.push(true),postMessage:capture}];
const self={
 location:{origin},
 navigator:{setAppBadge:n=>badges.push(n), clearAppBadge:()=>badges.push(0)},
 registration:{showNotification:(title,opts)=>notices.push([title,opts])},
 clients:{matchAll:async()=>windows,openWindow:async url=>opened.push(url),claim:async()=>{}},
 skipWaiting:async()=>{},
 addEventListener:(e,fn)=>{listeners[e]=fn;},
};
const net=[], cacheWrites=[], entries=new Map();
let online=true, cachedShell;
const asPath=url=>new URL(url,origin).pathname;
const cache={
 async put(req,value){entries.set(asPath(req.url),value);cacheWrites.push(req.url)},
 async match(input){return entries.get(asPath(input.url||input))},
 async delete(input){return entries.delete(asPath(input.url||input))},
};
const request=async req=>{
 net.push(req);
 if(!online) throw new Error('Synthetic network down');
 const path=asPath(req.url);
 const contentType=path.endsWith('.js')?'text/javascript':'text/html';
 return {url:req.url,ok:true,headers:new Headers({'content-type':contentType}),'fixture':path};
};
vm.runInNewContext(fs.readFileSync(__dirname+'/website/cutlist-push-sw.js','utf8'),{
 self,URL,Promise,Request,Response,Headers,AbortController,fetch:request,
 setTimeout,clearTimeout,caches:{open:async()=>cache,keys:async()=>[],delete:async()=>true},
});
async function dispatch(type,data){
 let done;
 listeners[type]({...data,waitUntil:p=>done=p});
 if(done)await done;
}
async function navigate(path,method='GET',mode='navigate'){
 let response;
 listeners.fetch({request:{url:origin+path,method,mode},
   respondWith:value=>{response=value;},waitUntil:()=>{}});
 return await response;
}
(async()=>{
 await dispatch('push',{data:{json:()=>({type:'new-customer-proposal',count:3,privateAmount:185000})}});
 assert.deepEqual(badges,[3]);
 assert.equal(notices.length,1);
 assert.deepEqual(refreshes,[{type:'cutlist-notifications-changed'}]);
 await dispatch('push',{data:{json:()=>({type:'new-customer-proposal',event:'test'})}});
 assert.equal(refreshes.length,1); // A device test must not prompt an in-app unread update.
 assert.match(notices.at(-1)[0],/Test notification/);
 assert.doesNotMatch(JSON.stringify(notices),/185000/);
 await dispatch('notificationclick',{notification:{close(){}}});
 assert.deepEqual(focused,[true]);assert.deepEqual(messages,[{type:'cutlist-open-notifications'}]);
 windows=[];
 await dispatch('notificationclick',{notification:{close(){}}});
 assert.deepEqual(opened,['/?notifications=1']);
 await dispatch('push',{data:{json:()=>({type:'new-customer-proposal',count:0})}});
 assert.deepEqual(badges,[3,0]);
 const id='a'.repeat(32);
 await dispatch('push',{data:{json:()=>({type:'new-customer-proposal',event:'approved',count:1,noticeId:id,customer:'Private'})}});
 const payload=notices.at(-1)[1].data;
 assert.equal(payload.noticeId,id);
 assert.doesNotMatch(JSON.stringify(notices),/Private/);
 windows=[{url:origin+'/?scan=no',focus:()=>{throw Error('Should not focus public quote');}},
          {url:origin+'/',focus:()=>focused.push(true),postMessage:capture}];
 await dispatch('notificationclick',{notification:{data:payload,close(){}}});
 assert.deepEqual(messages.at(-1),{type:'cutlist-open-notifications',noticeId:id});
 windows.length=1;
 await dispatch('notificationclick',{notification:{data:payload,close(){}}});
 assert.equal(opened.at(-1),'/?notifications=1&notice='+id);
 await dispatch('notificationclick',{notification:{data:{noticeId:'//example.org'},close(){}}});
 assert.equal(opened.at(-1),'/?notifications=1');

 await dispatch('install',{});
 assert.equal(cacheWrites.length,3);
 assert.ok(cacheWrites.every(x=>new URL(x).origin===origin && (asPath(x).startsWith('/static/cutlist-offline-') || asPath(x)==='/static/cutlist-touch-feedback-v2.js')));
 assert.ok(net.every(x=>x.credentials==='omit'));
 cachedShell=[...entries.values()].find(x=>x.fixture.endsWith('.html'));
 assert.ok(cachedShell);
 const initialNetwork=net.length;
 for(const p of ['/api/projects/P','/q/opaque','/scan/opaque','/api/notifications/customer-proposals','/cutlist-push-sw.js'])
   assert.equal(await navigate(p),undefined,p);
 assert.equal(await navigate('/','POST'),undefined);
 assert.equal(net.length,initialNetwork);
 online=false;
 const fallback=await navigate('/');
 assert.equal(fallback,cachedShell);
 assert.equal(await navigate('/api/projects/P'),undefined);
 assert.equal(cacheWrites.length,3);
 console.log('PASS: generic push and badge unchanged; offline fallback caches only public files, never API or customer link data.');
})().catch(e=>{console.error(e);process.exitCode=1});
