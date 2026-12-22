import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {DatabaseSync} from 'node:sqlite';
import worker from './worker.mjs';
import {pruneEnquiries,notifyEnquiry,retryEnquiryNotifications} from './enquiry.mjs';
const db=new DatabaseSync(':memory:');
db.exec(readFileSync(new URL('./enquiry-schema.sql',import.meta.url),'utf8'));
const D1={
 prepare(sql){return {bind(...args){return {run:async()=>({success:true,meta:{changes:Number(db.prepare(sql).run(...args).changes)}}),first:async()=>db.prepare(sql).get(...args),all:async()=>({results:db.prepare(sql).all(...args)})};}};},
 async batch(statements){return await Promise.all(statements.map(s=>s.run()));}
};
const env={ENQUIRIES:D1,ENQUIRY_RATE_SALT:'synthetic-local-test-salt-not-a-deployment-secret-123456'};
const url='https://weos.allukraft.com/software/enquiry';
const example={name:'Sample Person',email:'example@example.test',phone:'+91 90000 00000',city:'Example City',country:'India',purpose:'Technical support',message:'Synthetic technical enquiry for local testing only.',source:'/software/window-quotation',consent:true,website:''};
function req(payload=example,options={}){
 const headers=new Headers({'origin':'https://weos.allukraft.com','content-type':'application/json','cf-connecting-ip':'192.0.2.1','sec-fetch-site':'same-origin',...options.headers});
 return new Request(options.url||url,{method:'POST',headers,body:typeof payload==='string'?payload:JSON.stringify(payload)});
}
const count=()=>Number(db.prepare('SELECT COUNT(*) n FROM enquiries').get().n);
async function check(request,status,bindings=env){const r=await worker.fetch(request,bindings);assert.equal(r.status,status,await r.clone().text());return r.json();}
assert.equal((await check(req(),201)).ok,true);
let row=db.prepare('SELECT * FROM enquiries').get();
assert.equal(row.name,example.name);assert.equal(row.email,example.email);assert.equal(row.message,example.message);assert.equal(row.source,example.source);
assert.equal(row.expires_at-row.created_at,90*86400000);assert.equal(row.rate_key.length,64);assert.notEqual(row.rate_key,'192.0.2.1');
assert.equal(count(),1);
for(const [k,v] of [['name',''],['email','not-an-email'],['phone','123'],['city','a'],['country',''],['purpose','invalid'],['message','short'],['message','x'.repeat(1501)],['consent',false],['website','bot'],['source','/api/projects'],['phone','+91 x9000000000'],['name','hello\nworld']]){
 await check(req({...example,[k]:v}),400);assert.equal(count(),1,k);
}
await check(req({...example,unexpected:'blocked'}),400);
await check(req('not JSON'),400);
await check(req('x'.repeat(9000)),413);
await check(req(example,{headers:{'Content-Type':'text/plain'}}),415);
await check(req(example,{headers:{'Origin':'https://attacker.example'}}),403);
await check(req(example,{headers:{'Sec-Fetch-Site':'cross-site'}}),403);
await check(req(example,{url:'https://preview.example/software/enquiry'}),403);
await check(req(),503,{});
assert.equal(count(),1);
for(let i=0;i<4;i++)await check(req(),201);
await check(req(),429);assert.equal(count(),5);
await check(req(example,{headers:{'cf-connecting-ip':'192.0.2.2'}}),201);assert.equal(count(),6);
const failed={...env,ENQUIRIES:{prepare(){throw new Error('db failure');}}};
assert.equal((await check(req(),503,failed)).ok,false);
assert.equal(count(),6);
db.prepare('UPDATE enquiries SET expires_at=? WHERE id=?').run(Date.now()-1,row.id);
await pruneEnquiries(env);assert.equal(count(),5);
db.exec("UPDATE enquiries SET created_at=0 WHERE id=(SELECT id FROM enquiries LIMIT 1)");
await pruneEnquiries(env);assert.equal(db.prepare("SELECT COUNT(*) n FROM enquiries WHERE rate_key=''").get().n,1);
console.log('PASS valid durable SQL insert, malformed/oversize/field/origin failures, 5-per-hour limit, second network, D1 failure, 90-day retention and key expiry');

const sent=[];
const emailEnv={...env,ENQUIRY_FROM:'notify@example.test',ENQUIRY_TO:'owner@example.test',EMAIL:{send:async payload=>sent.push(payload)}};
const good=await check(req(example,{headers:{'cf-connecting-ip':'192.0.2.5'}}),201,emailEnv);
assert.equal(db.prepare('SELECT notification_state FROM enquiries WHERE id=?').get(good.reference).notification_state,'SENT');
assert.equal(sent.length,1);assert.equal(sent[0].to,'owner@example.test');assert.equal(sent[0].from,'notify@example.test');assert(sent[0].text.includes(example.message));assert(!sent[0].subject.includes(example.email));
const failEnv={...emailEnv,EMAIL:{send:async()=>{throw Error('synthetic failure');}}};
const fail=await check(req(example,{headers:{'cf-connecting-ip':'192.0.2.6'}}),201,failEnv);
let state=db.prepare('SELECT notification_state,notification_attempts,notification_attempt_at FROM enquiries WHERE id=?').get(fail.reference);
assert.equal(state.notification_state,'FAILED');assert.equal(state.notification_attempts,1);
await notifyEnquiry(emailEnv,fail.reference,state.notification_attempt_at+60000);assert.equal(sent.length,1);
await notifyEnquiry(emailEnv,fail.reference,state.notification_attempt_at+3600001);assert.equal(sent.length,2);
assert.equal(db.prepare('SELECT notification_state FROM enquiries WHERE id=?').get(fail.reference).notification_state,'SENT');
assert(db.prepare("SELECT COUNT(*) n FROM enquiries WHERE notification_state='PENDING'").get().n>0);
await retryEnquiryNotifications(emailEnv,Date.now()+7200000);
assert.equal(db.prepare("SELECT COUNT(*) n FROM enquiries WHERE notification_state='PENDING'").get().n,0);
console.log('PASS owner-only notification accepted, provider failure persisted, cooldown/retry, saved enquiry survives email failure; no visitor-controlled headers');
