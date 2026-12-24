const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const {chromium}=require('playwright');
const src=fs.readFileSync(__dirname+'/website/index.html','utf8');
const ctx=vm.createContext({money:(n)=>'₹ '+Number(n).toLocaleString('en-IN',{minimumFractionDigits:2,maximumFractionDigits:2}),esc:x=>String(x??'').replace(/[&<>"']/g,'_'),projectTotalDisplay:p=>String(p.totalGrand),isQuoteApprovedStatus:s=>s==='approved',quoteCanBeDecided:s=>s==='draft',formatTenure:()=> '3d'});
vm.runInContext(src.slice(src.indexOf('function savedProjectFinancialDisplay('),src.indexOf('async function loadProjects(offset'))+';this.row=renderSavedProjectRow;this.profit=savedProjectProfitDisplay;',ctx);
const p={projectId:'PRJ-001',quotationId:'Q-001',name:'A long fictional sample manufacturing project with decorative panels',customer:'Fixture Buyer',status:'approved',totalGrand:265000,version:1,lineCount:2,financial:{state:'approved',currency:'INR',payable:240000,received:150000,balance:90000,handedOver:'2026-12-24'}};
const actual=ctx.row(p);
assert.match(actual,/90,000.00/);assert.match(actual,/1,50,000.00/);assert.doesNotMatch(actual,/2,65,000/);assert.doesNotMatch(actual,/<details[^>]+open/);
assert.match(ctx.row({...p,financial:{state:'unverified'}}),/unverified/);
const privateHTML=ctx.profit({approved:true,currency:'INR',profitState:'provisional',revenue:240000,expenses:100000,labourPaid:40000,labourDue:0,cashCost:140000,runningProfit:100000,totalCost:140000,profit:100000,workers:[{name:'Fixture Worker',agreed:40000,paid:40000,due:0,roles:[]}]});
assert.match(privateHTML,/1,00,000.00/);assert.match(privateHTML,/Labour still payable/);
if(process.env.WEOS_SKIP_BROWSER==='1'){console.log('PASS: Saved Quotes rendering assertions; browser viewport test skipped.');process.exit(0);}
const styles=Array.from(src.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g),m=>m[1]).join('\n');
(async()=>{
  const browser=await chromium.launch({executablePath:process.env.CHROMIUM_BIN||'/usr/bin/chromium',args:['--no-sandbox']});
  try{
    for(const width of [320,390,768,1280]){
      const page=await browser.newPage({viewport:{width,height:850}});
      const section=src.slice(src.indexOf('<section id="view-projects"'),src.indexOf('<!-- PROJECT SETUP')).replace('class="grid hidden"','class="grid"').replace('<tbody id="projBody"></tbody>','<tbody id="projBody">'+actual+'</tbody>');
      await page.setContent('<style>'+styles+'</style><main class="main">'+section+'</main>');
      const labels=await page.locator('.weos-project-row').innerText();
      assert.match(labels,/90,000.00/);
      const bounds=await page.evaluate(()=>{const list=document.querySelector('.weos-project-list'),r=document.querySelector('.weos-project-row');return {list:list.clientWidth,scroll:list.scrollWidth,row:r.getBoundingClientRect().right,viewport:innerWidth,closed:!document.querySelector('.weos-project-profit').open};});
      assert(bounds.closed);
      assert(bounds.scroll<=bounds.list+2,JSON.stringify({width,...bounds}));
      assert(bounds.row<=bounds.viewport+2,JSON.stringify({width,...bounds}));
      await page.locator('.weos-project-profit summary').click();
      await page.locator('[data-profit-content]').evaluate((el,html)=>{el.innerHTML=html;},privateHTML);
      assert(await page.getByText('Fixture Worker',{exact:true}).isVisible());
      assert(await page.locator('.weos-project-list').evaluate(el=>el.scrollWidth<=el.clientWidth+2));
      await page.close();
    }
  }finally{await browser.close()}
  console.log('PASS: approved ledger and collapsed profit, 320/390/768/1280px fixture widths, worker detail without overflow.');
})().catch(e=>{console.error(e);process.exit(1)});
