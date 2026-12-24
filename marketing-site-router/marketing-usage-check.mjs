import assert from 'node:assert/strict';
import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import worker from './worker.mjs';
import {sourceChannel,pruneMarketing,pageLabel,recordMarketing} from './marketing-usage.mjs';
const db=new DatabaseSync(':memory:');
for(const x of ['enquiry-schema.sql','marketing-usage-schema.sql'])db.exec(readFileSync(new URL(x,import.meta.url),'utf8'));
const D1={prepare(sql){return {bind(...args){return {run:async()=>({success:true,meta:{changes:Number(db.prepare(sql).run(...args).changes)}}),first:async()=>db.prepare(sql).get(...args),all:async()=>({results:db.prepare(sql).all(...args)})}}}},async batch(arr){return Promise.all(arr.map(x=>x.run()))}};
const live='https://weos.allukraft.com',env={PAGES_ORIGIN:'https://example.pages.dev',ENQUIRIES:D1,ENQUIRY_RATE_SALT:'synthetic-test-secret-at-least-32-characters'};
let jobs=[];const ctx={waitUntil(p){jobs.push(p)}};async function flush(){await Promise.all(jobs);jobs=[];}
let upstreamStatus=200,ctype='text/html; charset=utf-8',received;
globalThis.fetch=async(input,opts)=>{received={input,opts};return new Response(upstreamStatus===304||upstreamStatus===308?null:'test',{status:upstreamStatus,headers:{'content-type':ctype,...(upstreamStatus===308?{location:env.PAGES_ORIGIN+'/software/'}:{})}})};
const rows=()=>db.prepare('SELECT * FROM marketing_daily ORDER BY kind,page,channel,intent').all();
async function get(path,method='GET',bindings=env){let r=await worker.fetch(new Request(live+path,{method,headers:{cookie:'private=1',authorization:'not-forwarded'}}),bindings,ctx);await flush();return r;}
assert.equal((await get('/software/sliding-window?source=weos_mcp')).status,200);assert.equal(received.input.toString(),env.PAGES_ORIGIN+'/software/sliding-window');assert.equal(received.opts.headers.get('cookie'),null);
assert.equal((await get('/software/sliding-window?source=weos_mcp&email=private%40example.test')).status,200);
assert.equal((await get('/software/sliding-window?source=weos_mcp&source=weos_mcp')).status,200);
assert.equal((await get('/software/sliding-window')).status,200);
assert.equal((await get('/software/assets/demo.js')).status,200);
assert.equal((await get('/software/sliding-window','HEAD')).status,200);
upstreamStatus=304;await get('/software/sliding-window');upstreamStatus=404;await get('/software/sliding-window');upstreamStatus=308;const redirect=await get('/software?source=weos_mcp');assert.equal(redirect.headers.get('location'),live+'/software/?source=weos_mcp');
upstreamStatus=200;ctype='application/json';await get('/software/sliding-window');ctype='text/html';
assert.equal(rows().length,2);assert.equal(rows().find(x=>x.channel==='weos_mcp').request_count,1);assert.equal(rows().find(x=>x.channel==='other').request_count,3);
const example={name:'Synthetic Contact',email:'private@example.test',phone:'+91 90000 00000',city:'Test City',country:'India',purpose:'Quotation and costing',message:'Offline test enquiry only; never sent.',source:'/software/enquiry',consent:true,website:'',channel:'weos_mcp',intent:'quote'};
async function enquiry(payload,bindings=env){const r=await worker.fetch(new Request(live+'/software/enquiry',{method:'POST',headers:{origin:live,'content-type':'application/json','cf-connecting-ip':'192.0.2.1','sec-fetch-site':'same-origin'},body:JSON.stringify(payload)}),bindings,ctx);await flush();return r;}
assert.equal((await enquiry(example)).status,201);assert.equal((await enquiry({...example,consent:false})).status,400);assert.equal((await enquiry({...example,channel:'private@example.test'})).status,400);assert.equal((await enquiry({...example,intent:'measurement',purpose:'Setup or installation'})).status,201);
assert.equal((await enquiry({...example,channel:'other',intent:'measurement',purpose:'Technical support'})).status,201);
assert.equal(rows().filter(x=>x.kind==='enquiry').reduce((n,x)=>n+x.request_count,0),3);assert.equal(rows().find(x=>x.kind==='enquiry'&&x.intent==='measurement').request_count,1);
assert(!JSON.stringify(rows()).includes('private@example.test'));assert(!JSON.stringify(rows()).includes('Synthetic Contact'));assert(!JSON.stringify(rows()).includes('192.0.2.1'));assert.deepEqual(Object.keys(rows()[0]).sort(),['channel','day','intent','kind','page','request_count']);
const before=JSON.stringify(rows());await recordMarketing(env,'html_view','/software/private@example.test','weos_mcp','none');await recordMarketing(env,'html_view','/software','private@example.test','none');assert.equal(JSON.stringify(rows()),before);
const fail={...env,ENQUIRIES:{...D1,prepare(sql){if(sql.includes('marketing_daily'))throw Error('aggregate disabled');return D1.prepare(sql)}}};assert.equal((await get('/software/sliding-window?source=weos_mcp','GET',fail)).status,200);assert.equal((await enquiry({...example,source:'/software/window-design'},fail)).status,201);assert.equal(JSON.stringify(rows()),before);
await recordMarketing(env,'html_view','/software','other','none',Date.now()-91*86400000);assert.equal(rows().length,6);await pruneMarketing(env);assert.equal(rows().length,5);
console.log('PASS marker/query isolation, page/method/status/type guards, consented inserts/intent, no PII aggregate fields, fail open, 90-day retention');
