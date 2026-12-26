'use strict';
const RELEASE='measure-v51-20261226', CACHE='weos-'+RELEASE, BASE=new URL('./',self.location.href), at=p=>new URL(p,BASE).href, SHELL=at('index.html');
const ASSETS=[
 ['index.html','text/html'],['style.css?v=51','text/css'],['core.js?v=51','javascript'],['app.js?v=51','javascript'],['connection.js?v=51','javascript'],
 ['manifest.webmanifest?v=51','json'],['icon-192.png?v=51','image/png'],['icon-512.png?v=51','image/png'],['icon-maskable.png?v=51','image/png']
];
const urls=new Set(ASSETS.map(([p])=>at(p)));const owned=u=>u.origin===BASE.origin&&u.pathname.startsWith(BASE.pathname);
async function installShell(){const c=await caches.open(CACHE);try{await Promise.all(ASSETS.map(async ([p,type])=>{const url=at(p),r=await fetch(new Request(url,{cache:'reload',credentials:'same-origin'}));if(!r.ok||!String(r.headers.get('content-type')||'').includes(type))throw Error('Measure asset unavailable: '+p);if(p==='index.html'){const html=await r.clone().text();if(!html.includes('data-measure-release="measure-v51-20261226"')||!html.includes('app.js?v=51'))throw Error('Measure shell version mismatch');}await c.put(url,r);}));await self.skipWaiting();}catch(e){await caches.delete(CACHE);throw e;}}
self.addEventListener('install',e=>e.waitUntil(installShell()));
self.addEventListener('activate',e=>e.waitUntil((async()=>{const keys=await caches.keys();await Promise.all(keys.filter(k=>k.startsWith('weos-measure-')&&k!==CACHE).map(k=>caches.delete(k)));await self.clients.claim();})()));
self.addEventListener('fetch',e=>{const req=e.request,u=new URL(req.url);if(req.method!=='GET'||!owned(u))return;
 if(req.mode==='navigate'&&(u.pathname===BASE.pathname||u.pathname===new URL(SHELL).pathname)){e.respondWith((async()=>{const c=await caches.open(CACHE);const shell=await c.match(SHELL);return shell||fetch(req);})());return;}
 if(urls.has(u.href)){e.respondWith((async()=>{const c=await caches.open(CACHE);const cached=await c.match(req);return cached||fetch(req);})());}
});
self.addEventListener('message',e=>{if(e.data?.type!=='MEASURE_OFFLINE_CHECK'||!e.ports?.[0])return;e.waitUntil((async()=>{const c=await caches.open(CACHE);const results=await Promise.all(ASSETS.map(async ([p])=>({p,found:!!(await c.match(at(p)))})));e.ports[0].postMessage({type:'MEASURE_OFFLINE_STATUS',release:RELEASE,ready:results.every(r=>r.found),cached:results.filter(r=>r.found).length,total:results.length});})());});
