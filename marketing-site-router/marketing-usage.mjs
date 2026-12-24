// Aggregate only. No individual requests, user identifiers, contact values or raw URLs.
const CANONICAL='https://weos.allukraft.com';
export const PAGES=new Set(['/software','/software/window-quotation','/software/fabrication-costing','/software/cutting-list','/software/stock-offcuts','/software/pdf-qr-quotes','/software/project-accounts','/software/glass-metal-fabrication','/software/company-setup','/software/shower-partition','/software/telescopic-sliding','/software/window-design','/software/sliding-window','/software/casement-window','/software/domal-window','/software/folding-door','/software/glass-partition','/software/glass-railing','/software/staircase-railing','/software/aluminium-louvers','/software/pergola-skylight','/software/iron-gate','/software/iron-grill','/software/iron-fabrication','/software/fabrication-estimator','/software/quote-markup-revision','/software/quote-sharing','/software/customer-management','/software/approved-orders','/software/glass-cut-sizes','/software/profile-cutting','/software/supplier-order','/software/factory-production','/software/advance-receipts','/software/customer-ledger','/software/project-expenses','/software/labour-vendor-accounts','/software/outside-quote-import','/software/materials-hardware-library','/software/currency-settings','/software/install-weos','/software/cladding-design','/software/ventilator-design','/software/enquiry']);
const CHANNELS=new Set(['weos_mcp','other']);
const INTENTS=new Set(['none','quote','measurement','other']);
export function sourceChannel(url){
  if(url.origin!==CANONICAL)return 'other';
  const entries=[...url.searchParams.entries()];
  return entries.length===1&&entries[0][0]==='source'&&entries[0][1]==='weos_mcp'?'weos_mcp':'other';
}
export function pageLabel(path){const p=path.replace(/\/$/,'');return PAGES.has(p)?p:null;}
function day(now){return new Date(now+19800000).toISOString().slice(0,10);}
export async function recordMarketing(env,kind,page,channel,intent,now=Date.now()){
  if(!env.ENQUIRIES||!PAGES.has(page)||!CHANNELS.has(channel)||!INTENTS.has(intent)||!['html_view','enquiry'].includes(kind)||
    (kind==='html_view'&&intent!=='none')||(kind==='enquiry'&&intent==='none'))return;
  try{await env.ENQUIRIES.prepare(`INSERT INTO marketing_daily(day,kind,page,channel,intent,request_count) VALUES(?,?,?,?,?,1) ON CONFLICT(day,kind,page,channel,intent) DO UPDATE SET request_count=request_count+1`).bind(day(now),kind,page,channel,intent).run();}catch(_){/* Fail open: page/form is never blocked by aggregate quota/migration. */}
}
let lastPruneDay=null;
export function queueMarketing(ctx,env,kind,page,channel,intent){
  if(!ctx?.waitUntil)return;
  const now=Date.now(),today=day(now);
  ctx.waitUntil(recordMarketing(env,kind,page,channel,intent,now));
  // Best-effort bounded aggregate-only retention. Never touches old enquiry records or needs a new cron.
  if(lastPruneDay!==today){lastPruneDay=today;ctx.waitUntil(pruneMarketing(env,now));}
}
export async function pruneMarketing(env,now=Date.now()){if(!env.ENQUIRIES)return;try{await env.ENQUIRIES.prepare('DELETE FROM marketing_daily WHERE rowid IN (SELECT rowid FROM marketing_daily WHERE day < ? ORDER BY day LIMIT 500)').bind(day(now-89*86400000)).run();}catch(_){}}
