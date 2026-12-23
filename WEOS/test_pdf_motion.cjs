const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const src = fs.readFileSync(process.argv[2] || __dirname+'/website/index.html','utf8');
const between=(start,end)=>src.slice(src.indexOf(start),src.indexOf(end,src.indexOf(start)));
const nodes=new Map();
class Classes { constructor(){this.s=new Set()} add(...c){c.forEach(x=>this.s.add(x))} remove(...c){c.forEach(x=>this.s.delete(x))} contains(c){return this.s.has(c)} toggle(c,on){if(on===undefined)on=!this.contains(c);on?this.add(c):this.remove(c)} }
class E {
  constructor(tag='div') {this.tagName=tag;this.children=[];this.classList=new Classes;this.attrs={};this.hidden=false;this._id='';this._html='';this.textContent=''}
  set id(v){this._id=v;nodes.set(v,this)} get id(){return this._id}
  set className(v){this.classList=new Classes;this.classList.add(...v.split(' '))} get className(){return [...this.classList.s].join(' ')}
  set innerHTML(html){this._html=html;for(const match of html.matchAll(/id="([^"]+)"/g)){const c=new E();c.id=match[1];this.children.push(c)}} get innerHTML(){return this._html}
  append(...e){this.children.push(...e)} appendChild(e){this.children.push(e)} replaceChildren(...e){this.children=e}
  addEventListener(){} focus(){} querySelectorAll(){return []} setAttribute(k,v){this.attrs[k]=v} getAttribute(k){return this.attrs[k]||this[k]||null} removeAttribute(k){delete this.attrs[k];if(k==='href')this.href=undefined}
  remove(){} click(){this.clicked=true;this.onclick?.()}
}
const $=id=>nodes.get(id);
const pending=[];
let session='token';
const state={lines:[{lineId:'one'}],_custPdfCache:{},_exportBusy:false,projectId:'TEST'};
const feedback=[];
const ctx=vm.createContext({$,state,globalThis:null,document:{createElement:tag=>new E(tag),body:new E('body'),activeElement:new E('button')},
  navigator:{userAgent:'iPhone'},CutListTouchFeedback:{ready:(...x)=>feedback.push(x)},
  setTimeout:()=>0,clearTimeout:()=>{},savedSessionToken:()=>session,
  isLineCancelled:()=>false,currentQuotePdfBody:kind=>({kind}),exportPartyName:()=> 'Test project',
  fetchCustomerQuotePdf:()=>new Promise((res,rej)=>pending.push({res,rej})),
  fetchProjectExport:()=>new Promise((res,rej)=>pending.push({res,rej})),
  showQuoteProfileWarnings:()=>{},URL:{createObjectURL:()=> 'blob:pdf-'+Math.random(),revokeObjectURL:()=>{}},
  toast:()=>{},safeExportNamePart:()=> '',console});
ctx.globalThis=ctx;
const logic=between('let pdfMachineRevision = 0;','const COMPANY_GREETING_KEY')+
  between('function showPdfExportError(error, revision, retry)','function currentQuotePdfBody')+
  between('async function openProjectPdf(kind, opts = {})',"$('btnEmailQuote')?.addEventListener");
vm.runInContext(logic+'\npdfPreviewModule = Promise.resolve({mountPdfPreview:()=>()=>{}}); globalThis.testFns={showPdfMachine,finishPdfMachine,hidePdfMachine,openProjectPdf,showPdfExportError,paintPdfExportProgress,revision:()=>pdfMachineRevision};',ctx);
const f=ctx.testFns;
const has=c=>$('pdfMachine').classList.contains(c);
const success=()=>({headers:{get:()=>''},blob:{size:128,type:'application/pdf'}});
(async()=>{
  const quote=f.openProjectPdf('customer');
  assert.equal(has('processing'),true);assert.equal(has('ready'),false);
  assert.match($('pdfMachine').innerHTML,/pdf-motion-pixel/);
  assert.equal(($('pdfMachine').innerHTML.match(/class="pdf-motion-pixel"/g)||[]).length,18);
  assert.equal($('pdfMachineDownload').getAttribute('aria-disabled'),'true');
  assert.equal($('pdfMachineDownload').href,undefined);
  pending[0].res(success());await quote;await Promise.resolve();
  assert.equal(has('ready'),true);assert.equal(has('processing'),false);
  assert.match($('pdfMachineDownload').href,/^blob:pdf-/);assert.equal($('pdfMachineDownload').getAttribute('aria-disabled'),null);
  assert.equal($('pdfMachinePrint').disabled,false);assert.equal(feedback.length,1);
  const cached=await f.openProjectPdf('customer');assert.equal(cached,$('pdfMachineDownload').href);assert.equal(pending.length,1);assert.equal(has('ready'),true);
  f.hidePdfMachine();assert.equal(has('active'),false);
  const factory=f.openProjectPdf('factory',{retry:()=>{}});
  assert.equal(has('processing'),true);assert.equal(has('ready'),false);
  pending[1].rej(new Error('File generation timed out.'));await factory;
  assert.equal(has('failed'),true);assert.equal(has('processing'),false);assert.equal($('pdfMachineDownload').href,undefined);
  assert.equal($('pdfMachineView').children[0].children[2].textContent,'Retry PDF');
  const second=f.openProjectPdf('factory');assert.equal(has('failed'),false);assert.equal(has('processing'),true);
  pending[2].res(success());await second;assert.equal(has('ready'),true);assert.equal(has('failed'),false);
  const late=f.openProjectPdf('factory');f.hidePdfMachine();pending[3].res(success());await late;assert.equal(has('ready'),false);assert.equal(has('active'),false);
  assert.match(src,/prefers-reduced-motion:reduce\)\{\.pdf-machine-motion/);
  assert.match(src,/\.pdf-machine\.processing \.pdf-motion-pixel\{animation:/);
  assert.match(src,/\.pdf-machine\.ready \.pdf-motion-ready\{display:flex/);
  assert.match(src,/\.pdf-machine\.failed \.pdf-motion-error\{display:grid/);
  console.log('PASS: native quote loading -> actual PDF ready, cached quote, factory timeout+retry, actual factory ready, stale result after close, CSS motion gates, reduced motion.');
})().catch(e=>{console.error(e);process.exitCode=1});
