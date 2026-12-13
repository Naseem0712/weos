import assert from 'node:assert/strict';
import {configureCutListPush} from './website/cutlist-push.mjs';

const prefs=new Map(), requests=[], badges=[];
let token='owner-session-1', browserSub=null, disposition='normal';
const device={
  endpoint:'https://fcm.googleapis.com/fcm/mock',
  toJSON(){return {endpoint:this.endpoint,keys:{p256dh:'mock-public',auth:'mock-auth'}};},
  async unsubscribe(){browserSub=null;return true;}
};
const reg={pushManager:{
  getSubscription:async()=>browserSub,
  subscribe:async(options)=>{
    assert.equal(options.userVisibleOnly,true);assert.equal(options.applicationServerKey.length,65);
    Notification.permission='granted';return (browserSub=device);
  }
}};
Object.defineProperty(globalThis,'navigator',{configurable:true,value:{
  userAgent:'Desktop test', platform:'Linux',
  serviceWorker:{register:async (...args)=>{assert.equal(args[0],'/cutlist-push-sw.js');return reg;},ready:Promise.resolve(reg),getRegistration:async()=>reg},
  async setAppBadge(n){badges.push(n);},async clearAppBadge(){badges.push(0);},
}});
globalThis.Notification={permission:'default',async requestPermission(){return (this.permission='granted');}};
globalThis.window={isSecureContext:true, Notification, PushManager:function(){}, matchMedia:()=>({matches:false})};
globalThis.localStorage={getItem:k=>prefs.get(k),setItem:(k,v)=>prefs.set(k,v),removeItem:k=>prefs.delete(k)};
const api=async(path,options={})=>{
  requests.push([path,options.method,token]);
  if(path.endsWith('vapid-key'))return {publicKey:Buffer.alloc(65).toString('base64url')};
  if(options.method==='POST'&&disposition==='other')throw Object.assign(new Error('Other workspace'),{httpStatus:409});
  return {ok:true};
};
const p=configureCutListPush({api,session:()=>token});
assert.equal((await p.status()).enabled,false);
assert.equal((await p.enable()).enabled,true);
await p.setBadge(3);
assert.equal(badges.at(-1),3);
assert.equal(requests.filter(r=>r[1]==='POST').length,1);
// A new workspace cannot silently inherit the first workspace's subscription.
token='other-owner';disposition='other';
assert.equal((await p.status()).enabled,false);
assert.equal(browserSub,null);
assert.equal(badges.at(-1),0);
disposition='normal';
await p.enable();
assert.equal((await p.status()).enabled,true);
await p.disconnectForLogout();
assert.equal(browserSub,null);
assert.equal(badges.at(-1),0);
assert.equal(requests.filter(r=>r[1]==='DELETE').length,1);
navigator.userAgent='iPhone';
const unsupported=await p.status();
assert.equal(unsupported.available,false);
assert.match(unsupported.message,/Home Screen/);
console.log('PASS: prompt-initiated opt-in, existing device refresh, cross-workspace unsubscribe, iPhone install guidance, logout badge clearing.');
