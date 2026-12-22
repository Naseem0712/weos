(() => {
  'use strict';
  const form = document.querySelector('[data-demo]');
  const fmt = new Intl.NumberFormat('en-IN',{maximumFractionDigits:2});
  const cash = n => '₹'+fmt.format(n);
  const num = id => Math.max(0,Number(form.elements[id]?.value)||0);
  const out = (id,v) => {const el=form.querySelector('[data-output="'+id+'"]'); if(el)el.textContent=v;};
  if(form){
    const run=()=>{
      const mode=form.dataset.demo;
      if(mode==='cost'){
        const cost=num('material')+num('hardware')+num('labour'),sale=cost*(1+num('markup')/100);
        out('cost',cash(cost));out('sale',cash(sale));out('profit',cash(sale-cost));out('margin',sale?fmt.format((sale-cost)/sale*100)+'%':'0%');
      }else if(mode==='design'){
        const w=num('width'),h=num('height'),q=Math.max(1,Math.floor(num('quantity')));
        out('area',fmt.format(w*h*q/92903.04)+' sq ft');out('size',fmt.format(w)+' × '+fmt.format(h)+' mm');out('quantity',q+' '+(q===1?'unit':'units'));out('panels',q*2+' example panels');
        const dw=form.querySelector('[data-width]'),dh=form.querySelector('[data-height]');if(dw)dw.textContent=fmt.format(w)+' mm';if(dh)dh.textContent=fmt.format(h)+' mm';
      }else if(mode==='cut'){
        const length=num('length'),stock=num('stock'),qty=Math.floor(num('quantity')),kerf=num('kerf');
        const per=length>0?Math.floor((stock+kerf)/(length+kerf)):0,bars=per>0?Math.ceil(qty/per):0,used=bars?Math.min(qty,per):0;
        out('per',per+' '+(per===1?'piece':'pieces'));out('bars',per?bars+' '+(bars===1?'bar':'bars'):'Cannot fit');out('remaining',per?fmt.format(Math.max(0,stock-used*length-Math.max(0,used-1)*kerf))+' mm':'—');out('qty',qty+' pieces');
      }else if(mode==='stock'){
        const need=num('need'),offcut=num('offcut'),stock=num('stock');
        const reused=form.elements.approved.checked&&form.elements.match.checked&&offcut>=need&&need>0;
        out('decision',reused?'Reuse eligible':'New stock');out('remaining',reused?fmt.format(offcut-need)+' mm':'—');out('purchase',reused?'0 bars':(need<=stock&&need>0?'1 bar':'Check size'));out('quote','Unchanged');
      }else if(mode==='ledger'){
        const deal=num('deal'),advance=num('advance'),expense=num('expense');
        out('balance',cash(deal-advance));out('paid',cash(advance));out('profit',cash(deal-expense));out('margin',deal?fmt.format((deal-expense)/deal*100)+'%':'—');
      }else if(mode==='qr'){
        const deal=num('deal'),paid=num('advance'),status=form.elements.status.value;
        out('status',status==='approved'?'Approved':'Awaiting approval');out('deal',cash(deal));out('paid',cash(paid));out('balance',status==='approved'?cash(deal-paid):'Not approved');
      }else if(mode==='panel'){
        const w=num('width'),h=num('height'),n=Math.max(1,Math.floor(num('panels'))),q=Math.max(1,Math.floor(num('quantity')));
        out('panel',fmt.format(w/n)+' mm');out('area',fmt.format(w*h*q/92903.04)+' sq ft');out('panels',fmt.format(n*q));out('size',fmt.format(w)+' × '+fmt.format(h)+' mm');
      }else if(mode==='domal'){
        const w=num('width')-5,h=num('height')-5,sw=Math.floor((w-6)/2),sh=h-69,gw=sw-110,gh=sh-110,ok=gw>0&&gh>0;
        const size=(a,b)=>fmt.format(a)+' × '+fmt.format(b)+' mm';
        out('track',w>0&&h>0?size(w,h):'Check opening');out('shutter',sw>0&&sh>0?size(sw,sh):'Check opening');out('glass',ok?size(gw,gh):'Check opening');out('interlock',ok?fmt.format(sh)+' mm each':'—');
      }else if(mode==='rail'){
        const len=num('length'),h=num('height'),n=Math.max(1,Math.floor(num('panels')));
        out('panel',fmt.format(len/n)+' mm');out('area',fmt.format(len*h/92903.04)+' sq ft');out('run',fmt.format(len)+' mm');out('supports',n+' panels');
      }else if(mode==='stairs'){
        const run=num('run'),rise=num('rise'),n=Math.max(1,Math.floor(num('panels'))),l=Math.hypot(run,rise);
        out('length',fmt.format(l)+' mm');out('angle',fmt.format(Math.atan2(rise,run)*180/Math.PI)+'°');out('panel',fmt.format(l/n)+' mm');out('review','Verify geometry');
      }else if(mode==='louvers'){
        const n=Math.floor(num('count')),occupied=n*num('blade'),left=num('width')-occupied;
        out('gap',left>=0?fmt.format(left/(n+1))+' mm':'Does not fit');out('occupied',fmt.format(occupied)+' mm');out('balance',fmt.format(left)+' mm');out('status',left>=0?'Fits illustration':'Increase opening or reduce blades');
      }else if(mode==='area'){
        const w=num('width'),h=num('height'),area=w*h/92903.04;
        out('area',fmt.format(area)+' sq ft');out('amount',cash(area*num('rate')));out('size',fmt.format(w)+' × '+fmt.format(h)+' mm');out('review','Independent review');
      }else if(mode==='material'){
        const mat=num('qty')*num('rate'),cost=mat+num('labour'),sale=cost*(1+num('markup')/100);
        out('material',cash(mat));out('cost',cash(cost));out('sale',cash(sale));out('profit',cash(sale-cost));
      }else if(mode==='estimate'){
        const a=num('qty1')*num('rate1'),b=num('qty2')*num('rate2');
        out('line1',cash(a));out('line2',cash(b));out('subtotal',cash(a+b));out('total',cash(a+b-num('discount')));
      }else if(mode==='revision'){
        const a=num('cost1'),b=num('cost2'),mult=1+num('markup')/100,total=(a+b)*mult;
        out('line1',cash(a*mult));out('line2',cash(b*mult));out('total',cash(total));out('margin',total?fmt.format((total-a-b)/total*100)+'%':'0%');
      }else if(mode==='share'){
        out('summary','Review sample '+form.elements.format.value+' for '+cash(num('amount'))+'.');out('status','Not sent');
      }else if(mode==='customer'){
        const a=Math.floor(num('first')),b=Math.floor(num('second'));
        out('primary','DEMO-'+a);out('secondary',a===b?'Choose a different reference':'DEMO-'+b);out('quotes',fmt.format(num('quotes')));out('status','Illustrative only');
      }else if(mode==='glass'){
        const w=num('width')-num('deductw'),h=num('height')-num('deducth'),ok=w>0&&h>0;
        out('size',ok?fmt.format(w)+' × '+fmt.format(h)+' mm':'Check deductions');out('area',ok?fmt.format(w*h/92903.04)+' sq ft':'—');out('status',ok?'Positive dimensions':'Invalid dimensions');out('review','Verify system rules');
      }else if(mode==='receipt'){
        const paid=num('advance')+num('payment');
        out('receipt',cash(num('payment')));out('paid',cash(paid));out('balance',cash(num('deal')-paid));out('status','Illustrative only');
      }else if(mode==='customerledger'){
        const a=num('deal1')-num('paid1'),b=num('deal2')-num('paid2');
        out('balance1',cash(a));out('balance2',cash(b));out('paid',cash(num('paid1')+num('paid2')));out('balance',cash(a+b));
      }else if(mode==='expenses'){
        const cost=num('material')+num('labour')+num('other'),sale=num('deal');
        out('expense',cash(cost));out('profit',cash(sale-cost));out('margin',sale?fmt.format((sale-cost)/sale*100)+'%':'—');out('review','Check missing costs');
      }else if(mode==='labour'){
        const deal=num('qty')*num('rate'),paid=num('paid');
        out('deal',cash(deal));out('paid',cash(paid));out('balance',cash(deal-paid));out('status','Example only');
      }else if(mode==='rates'){
        const unit=form.elements.unit.value;
        out('unit',unit);out('amount',cash(num('quantity')*num('rate')));out('quantity',fmt.format(num('quantity'))+' '+unit);out('review','Verify your local rate');
      }else if(mode==='install'){
        const device=form.elements.device.value;
        out('instructions',device==='iPhone / iPad'?'Open app in Safari; Share → Add to Home Screen.':device==='Android'?'Open app; browser menu → Install app or Add to Home Screen.':'Open app; use browser install option if supported.');
        out('status','Use Open WEOS app below');
      }else if(mode==='setup'){
        const type=form.elements.product.value,currency=form.elements.currency.value;
        out('workspace',type);out('money',new Intl.NumberFormat('en',{style:'currency',currency}).format(1000));out('tax','Review company rate');out('rate','Vendor enters local rate');
      }
    };
    form.addEventListener('submit',e=>e.preventDefault());form.addEventListener('input',run);form.addEventListener('change',run);run();
  }
  let prompt;
  window.addEventListener('beforeinstallprompt',e=>{if(window.location.origin==='https://weos.allukraft.com'){e.preventDefault();prompt=e;}});
  document.querySelectorAll('[data-install]').forEach(btn=>btn.addEventListener('click',async()=>{
    if(prompt){const p=prompt;prompt=null;try{await p.prompt();return;}catch(_) {}}
    const help=document.getElementById('install-help');if(help){help.open=true;help.scrollIntoView({behavior:'smooth',block:'center'});help.querySelector('summary')?.focus();}
  }));
})();
