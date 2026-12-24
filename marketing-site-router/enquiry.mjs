import {pageLabel,queueMarketing} from './marketing-usage.mjs';
// Public marketing enquiry intake. No app/database sessions are read or forwarded.
// All records remain in the independent D1 ENQUIRIES database.
const CANONICAL_ORIGIN = 'https://weos.allukraft.com';
const MAX_BODY = 8192;
const MAX_PER_HOUR = 5;
const RETENTION_DAYS = 90;
const PURPOSES = new Set(['Product or design workflow','Quotation and costing','Cutting lists and production','Project accounts and payments','Setup or installation','Technical support','Other']);
const allowedKeys = new Set(['name','email','phone','city','country','purpose','message','source','consent','website','channel','intent']);
function reply(status, message, extra={}) {
  return new Response(JSON.stringify({ok:status===201,message,...extra}), {
    status, headers:{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}
  });
}
async function readLimitedJSON(request) {
  const declared = request.headers.get('content-length');
  if (declared !== null && (!/^\d+$/.test(declared) || Number(declared)>MAX_BODY)) throw new Error('too-large');
  if (!request.body) throw new Error('invalid');
  const reader=request.body.getReader(); const decoder=new TextDecoder('utf-8',{fatal:true});
  let total=0, str='';
  try {
    while(true) {
      const {done,value}=await reader.read();if(done)break;
      total+=value.byteLength;if(total>MAX_BODY){await reader.cancel();throw new Error('too-large');}
      str+=decoder.decode(value,{stream:true});
    }
    str+=decoder.decode();
    return JSON.parse(str);
  } finally {reader.releaseLock();}
}
function string(v,min,max,multi=false) {
  if(typeof v!=='string')return null;
  const s=v.trim();
  if(s.length<min||s.length>max||(!multi&&/[\x00-\x1f\x7f]/.test(s))||(multi&&/[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]/.test(s)))return null;
  return s;
}
function validation(data) {
  if(!data||typeof data!=='object'||Array.isArray(data)||Object.keys(data).some(k=>!allowedKeys.has(k)))return null;
  const name=string(data.name,2,100),email=string(data.email,3,254),phone=string(data.phone,7,35),city=string(data.city,2,100),country=string(data.country,2,100),purpose=string(data.purpose,2,80),message=string(data.message,10,1500,true);
  const source=string(data.source,1,100);
  if(!name||!email||!phone||!city||!country||!purpose||!message||!source||data.consent!==true)return null;
  if(!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email))return null;
  if(!/^\+?[\d ()-]+$/.test(phone)||phone.replace(/\D/g,'').length<7||phone.replace(/\D/g,'').length>15)return null;
  if(!PURPOSES.has(purpose)||!/^\/software(?:\/[a-z0-9-]+)?$/.test(source))return null;
  if(typeof data.website!=='string'||data.website.trim()!=='')return null; // Honeypot; never return a false success.
  const channel=data.channel===undefined?'other':data.channel, intent=data.intent===undefined?'other':data.intent;
  if(!['weos_mcp','other'].includes(channel)||!['quote','measurement','other'].includes(intent))return null;
  return {name,email,phone,city,country,purpose,message,source,channel,intent};
}
async function rateKey(ip,salt) {
  const encoder=new TextEncoder();
  const key=await crypto.subtle.importKey('raw',encoder.encode(salt),{name:'HMAC',hash:'SHA-256'},false,['sign']);
  const signed=new Uint8Array(await crypto.subtle.sign('HMAC',key,encoder.encode(ip)));
  return Array.from(signed,b=>b.toString(16).padStart(2,'0')).join('');
}
export async function pruneEnquiries(env, now=Date.now()) {
  if(!env.ENQUIRIES)return;
  // The scheduler expires contact details after 90 days; rate-limit keys are cleared daily.
  await env.ENQUIRIES.batch([
    env.ENQUIRIES.prepare('DELETE FROM enquiries WHERE expires_at <= ?').bind(now),
    env.ENQUIRIES.prepare("UPDATE enquiries SET rate_key = '' WHERE created_at < ? AND rate_key <> ''").bind(now-86400000)
  ]);
}
// Owner-only notifications: recipient and sender come exclusively from Worker configuration.
const MAX_NOTIFICATION_ATTEMPTS = 4;
const RETRY_COOLDOWN_MS=3600000;
export async function notifyEnquiry(env,id,now=Date.now()) {
  if(!env.EMAIL || typeof env.EMAIL.send !== 'function' || !env.ENQUIRY_FROM || !env.ENQUIRY_TO)return;
  if(!env.ENQUIRIES)return;
  let claimed;
  try {
    claimed=await env.ENQUIRIES.prepare(
      "UPDATE enquiries SET notification_state='SENDING', notification_attempts=notification_attempts+1, notification_attempt_at=? WHERE id=? AND expires_at>? AND notification_attempts<? AND (notification_state='PENDING' OR (notification_state IN ('FAILED','SENDING') AND notification_attempt_at<=?))"
    ).bind(now,id,now,MAX_NOTIFICATION_ATTEMPTS,now-RETRY_COOLDOWN_MS).run();
    if(claimed?.success!==true||claimed.meta?.changes!==1)return;
    const row=await env.ENQUIRIES.prepare('SELECT id,created_at,name,email,phone,city,country,purpose,message,source FROM enquiries WHERE id=? AND expires_at>?').bind(id,now).first();
    if(!row)return;
    const text=[
      'A new WEOS software enquiry has been saved. Review and respond as appropriate.',
      'Reference: '+row.id,'Received: '+new Date(row.created_at).toISOString(),
      'Name: '+row.name,'Email: '+row.email,'Phone: '+row.phone,'City: '+row.city,
      'Country: '+row.country,'Purpose: '+row.purpose,'Page: '+row.source,'',
      'Message (as submitted):',row.message,'',
      'This is an enquiry record, not an account or order.'
    ].join('\n');
    let state='SENT';
    try {
      await env.EMAIL.send({from:env.ENQUIRY_FROM,to:env.ENQUIRY_TO,subject:'WEOS — New enquiry '+row.id,text});
    } catch (_) {state='FAILED';}
    await env.ENQUIRIES.prepare("UPDATE enquiries SET notification_state=? WHERE id=? AND notification_state='SENDING' AND notification_attempt_at=?").bind(state,id,now).run();
  } catch (_) {
    // Data was already saved; scheduler can retry a stale SENDING state.
    // Never expose notification configuration or raw errors to the visitor.
  }
}
export async function retryEnquiryNotifications(env,now=Date.now()) {
  if(!env.ENQUIRIES||!env.EMAIL||!env.ENQUIRY_FROM||!env.ENQUIRY_TO)return;
  const r=await env.ENQUIRIES.prepare(
    "SELECT id FROM enquiries WHERE expires_at>? AND notification_attempts<? AND (notification_state='PENDING' OR (notification_state IN ('FAILED','SENDING') AND notification_attempt_at<=?)) ORDER BY created_at ASC LIMIT 20"
  ).bind(now,MAX_NOTIFICATION_ATTEMPTS,now-RETRY_COOLDOWN_MS).all();
  for(const row of r.results||[])await notifyEnquiry(env,row.id,now);
}
export async function handleEnquiry(request,env,ctx) {
  if(request.method!=='POST')return reply(405,'Use the website enquiry form.');
  if(new URL(request.url).origin!==CANONICAL_ORIGIN || request.headers.get('origin')!==CANONICAL_ORIGIN) {
    return reply(403,'Open the live WEOS website to send an enquiry.');
  }
  const fetchSite=request.headers.get('sec-fetch-site');
  if(fetchSite && fetchSite!=='same-origin')return reply(403,'Open the live WEOS website to send an enquiry.');
  const contentType=request.headers.get('content-type')||'';
  if(contentType.split(';',1)[0].trim().toLowerCase()!=='application/json')return reply(415,'Use the website enquiry form.');
  if(!env.ENQUIRIES||typeof env.ENQUIRY_RATE_SALT!=='string'||env.ENQUIRY_RATE_SALT.length<32)return reply(503,'Enquiry service is not available right now. Nothing was submitted; please try again later.');
  const ip=request.headers.get('cf-connecting-ip');
  if(!ip)return reply(503,'Enquiry service is not available right now. Please try again later.');
  let data;
  try {data=await readLimitedJSON(request);}
  catch(e){return reply(e.message==='too-large'?413:400,'The enquiry is invalid or too long. Please check the form.');}
  const row=validation(data);
  if(!row)return reply(400,'Please check all required details, enter a valid email and phone number, and agree to the privacy notice.');
  const now=Date.now(),id=crypto.randomUUID();
  let result;
  try {
    const key=await rateKey(ip,env.ENQUIRY_RATE_SALT);
    // Single atomic INSERT ... SELECT protects against concurrent rate-limit races.
    // No raw IP is saved; no existing WEOS accounts are read. Values are bound, never interpolated.
    result=await env.ENQUIRIES.prepare(
      "INSERT INTO enquiries (id,created_at,expires_at,rate_key,name,email,phone,city,country,purpose,message,source) SELECT ?,?,?,?,?,?,?,?,?,?,?,? WHERE (SELECT COUNT(*) FROM enquiries WHERE rate_key=? AND created_at >= ?) < ?"
    ).bind(id,now,now+RETENTION_DAYS*86400000,key,row.name,row.email,row.phone,row.city,row.country,row.purpose,row.message,row.source,key,now-3600000,MAX_PER_HOUR).run();
    if(result?.success!==true)return reply(503,'Could not save the enquiry. Nothing was confirmed; please try again later.');
  } catch (_) {return reply(503,'Could not save the enquiry. Nothing was confirmed; please try again later.');}
  if(result.meta?.changes===0)return reply(429,'Too many enquiries in a short time. Please wait an hour and try again.');
  if(result.meta?.changes!==1)return reply(503,'Could not confirm the enquiry was saved. Please try again later.');
  // Only a confirmed consented insert counts. No identifier, contact or message enters aggregate.
  const analyticsIntent=row.intent==='quote'&&row.purpose==='Quotation and costing'?'quote':row.intent==='measurement'&&row.purpose==='Setup or installation'?'measurement':'other';
  queueMarketing(ctx,env,'enquiry',pageLabel(row.source)||'/software/enquiry',row.channel,analyticsIntent);
  if(ctx?.waitUntil)ctx.waitUntil(notifyEnquiry(env,id));else await notifyEnquiry(env,id);
  return reply(201,'Your enquiry has been saved for the WEOS team to review. Reference: '+id,{reference:id});
}
