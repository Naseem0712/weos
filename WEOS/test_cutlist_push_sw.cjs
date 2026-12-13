'use strict';
const fs=require('node:fs');const vm=require('node:vm');const assert=require('node:assert/strict');
const listeners={};let notices=[],badges=[],focused=[],opened=[],messages=[];
let windows=[{url:'https://weos.example/',focus:()=>focused.push(true),postMessage:data=>messages.push(data.type)}];
const self={
 location:{origin:'https://weos.example'},
 navigator:{setAppBadge:n=>badges.push(n),clearAppBadge:()=>badges.push(0)},
 registration:{showNotification:(title,opts)=>notices.push([title,opts])},
 clients:{matchAll:async()=>windows,openWindow:async url=>opened.push(url)},
 addEventListener:(e,fn)=>{listeners[e]=fn;},
};
vm.runInNewContext(fs.readFileSync(__dirname+'/website/cutlist-push-sw.js','utf8'),{self,URL,Promise});
assert.equal(listeners.fetch,undefined);
async function dispatch(type,data){
 let done;
 listeners[type]({...data, waitUntil:p=>done=p});
 if(done) await done;
}
(async()=>{
 await dispatch('push',{data:{json:()=>({type:'new-customer-proposal',count:3,privateAmount:185000})}});
 assert.deepEqual(badges,[3]);
 assert.equal(notices.length,1);
 assert.doesNotMatch(JSON.stringify(notices),/185000/);
 await dispatch('notificationclick',{notification:{close(){}}});
 assert.deepEqual(focused,[true]);assert.deepEqual(messages,['cutlist-open-notifications']);
 windows=[];
 await dispatch('notificationclick',{notification:{close(){}}});
 assert.deepEqual(opened,['/?notifications=1']);
 await dispatch('push',{data:{json:()=>({type:'new-customer-proposal',count:0})}});
 assert.deepEqual(badges,[3,0]);
 console.log('PASS: worker shows generic alert, updates icon badge, focuses or opens app, and caches nothing.');
})().catch(e=>{console.error(e);process.exitCode=1});
