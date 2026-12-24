(() => {
  'use strict';
  const get = id => document.getElementById(id);
  const form = get('trial'), img = get('drawing'), add = get('guestAdd');
  const money = new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:2});
  const amount = new Intl.NumberFormat('en-IN',{maximumFractionDigits:3});
  const maxItems = 5;
  const defaults = {width:1500,height:1200,tallHeight:2100};
  const windowLabels = {'2':'2-track · 2 glass shutters','3':'3-track · 3 glass shutters'};
  const partitionLabels = {'1+1':'1 fixed + 1 sliding','1+2':'1 fixed + 2 sliding','1+3':'1 fixed + 3 sliding','2+2':'2+2 centre opening'};
  const layouts = {
    '25':['2','3'],'29':['2','3'],'35':['2','3'],'16x45':['1+1','1+2','1+3','2+2']
  };
  let timer, pending, requestId = 0, current, previewURL, reading = null, serial = 1;
  const lines=[];
  const cache=new Map();
  const num=x=>x!=null && x!=='' && Number.isFinite(Number(x));
  const format=(x,suffix='')=>num(x)?amount.format(Number(x))+suffix:'—';
  const price=x=>num(x)?money.format(Number(x)):'Review required';
  const priced=d=>d?.priceStatus==='indicative'&&num(d.unitSale)&&num(d.totalSale);
  const label=x=>String(x??'—');
  const pngBlob=svg=>URL.createObjectURL(new Blob([svg],{type:'image/svg+xml'}));
  const element=(tag,text)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;return n;};
  function table(target,caption,head,rows){
    target.replaceChildren();
    if(!rows.length){target.append(element('p','No entries for this design.'));return;}
    const t=element('table');t.className='guest-table';
    if(target.id==='guestQuoteRows')t.classList.add('guest-quote-table');
    t.append(element('caption',caption));
    const h=element('thead'), tr=element('tr');
    for(const key of head){const th=element('th',key);th.scope='col';tr.append(th);}
    h.append(tr);t.append(h);
    const body=element('tbody');
    for(const row of rows){
      const item=element('tr');
      for(const [index,val] of row.entries()){
        const cell=element('td');
        if(head[index])cell.dataset.label=head[index];
        cell.append(val instanceof Node?val:document.createTextNode(label(val)));
        item.append(cell);
      }
      body.append(item);
    }
    t.append(body);target.append(t);
  }
  function action(txt,fn){const n=element('button',txt);n.type='button';n.className='guest-action';n.onclick=fn;return n;}
  function setSeries(keep){
    const val=get('series').value, part=val==='16x45';
    const prior=get('layout').value;
    get('layout').replaceChildren(...layouts[val].map(key=>new Option(part?partitionLabels[key]:windowLabels[key],key)));
    if(keep && layouts[val].includes(prior))get('layout').value=prior;
    const chosen=get('finish').value;
    const finishes=part?{black:'Matt black',bronze:'Brushed gold'}:{black:'Matt black',white:'White',bronze:'Bronze'};
    get('finish').replaceChildren(...Object.entries(finishes).map(([id,text])=>new Option(text,id)));
    if(finishes[chosen])get('finish').value=chosen;
  }
  function makeConfig(){
    const n=id=>get(id).valueAsNumber;
    return {series:get('series').value,layout:get('layout').value,widthMm:n('width'),heightMm:n('height'),
      glass:get('glass').value,finish:get('finish').value,qty:n('qty'),supplyOnly:get('supply').checked};
  }
  function updateFields(cfg){
    get('series').value=cfg.series;setSeries(false);
    for(const id of ['layout','glass','finish','qty'])get(id).value=cfg[id];
    get('width').value=cfg.widthMm;get('height').value=cfg.heightMm;get('supply').checked=cfg.supplyOnly;
  }
  function clearCanvas(resetImage){
    if(resetImage){
      img.hidden=true;img.removeAttribute('src');
      if(previewURL)URL.revokeObjectURL(previewURL);previewURL=null;
    }
    for(const id of ['area','sell','total'])get(id).textContent='—';
    get('guestDetails').hidden=true;add.disabled=true;
  }
  function draw(d,cfg){
    clearCanvas(true);
    if (typeof d.svg!=='string' || !d.svg.trim())throw Error('The engine did not return a drawing.');
    previewURL=pngBlob(d.svg);img.src=previewURL;img.alt=(d.label||'CutList design')+' · '+cfg.widthMm+' × '+cfg.heightMm+' mm';img.hidden=false;
    get('area').textContent=format(d.areaSqft,' sq ft');
    get('sell').textContent=priced(d)?price(d.unitSale):'Review required';get('total').textContent=priced(d)?price(d.totalSale):'HOLD';
    table(get('guestCuts'),'Profile cuts per opening',['Profile','Position','Cut length','Pieces','Joint'],(d.cuts||[]).map(x=>[x.name,x.position,format(x.lengthMm,' mm'),format(x.qty),x.joint]));
    table(get('guestGlass'),'Glass cut sizes per opening',['Glass','Position','Cut size (W × H)','Pieces'],(d.glassCuts||[]).map(x=>[x.name,x.position,format(x.widthMm)+' × '+format(x.heightMm,' mm'),format(x.qty)]));
    table(get('guestMaterials'),'Materials per opening',['Material','Quantity','Unit'],(d.materials||[]).map(x=>[x.name,format(x.qty),x.unit]));
    get('guestWarnings').replaceChildren(...(d.warnings||[]).map(x=>element('li',x)));
    get('guestDetails').hidden=false;
    get('guestDraftLabel').textContent=reading!==null?'REVIEWING W'+reading:'CURRENT DESIGN · '+(d.label||'CutList');
    get('demoStatus').textContent='Drawing ready. '+(d.priceNote||'Public selling estimate requires review.');
    add.disabled=reading!==null||lines.length>=maxItems;
  }
  function cancel(){clearTimeout(timer);if(pending)pending.abort();pending=null;requestId++;}
  function schedule(delay=220){
    cancel();current=null;reading=null;renderRail();
    clearCanvas(true);
    get('guestDraftLabel').textContent='CURRENT DESIGN';
    get('guestRetry').hidden=true;
    if(!form.checkValidity()){get('demoStatus').textContent='Check the opening dimensions and quantity.';return;}
    const cfg=makeConfig(), key=JSON.stringify(cfg), id=requestId;
    if(cache.has(key)){current={cfg,data:cache.get(key)};draw(current.data,cfg);return;}
    get('demoStatus').textContent='Calculating the CutList drawing…';
    timer=setTimeout(async()=>{
      const ctl=new AbortController();pending=ctl;
      const limit=setTimeout(()=>ctl.abort('timeout'),14000);
      try{
        const res=await fetch('/api/cutlist/demo',{method:'POST',headers:{'Content-Type':'application/json'},
          body:key,signal:ctl.signal,credentials:'omit',cache:'no-store'});
        let d; try{d=await res.json();}catch(_){}
        if(id!==requestId)return;
        if(!res.ok)throw Error(typeof d?.detail==='string'?d.detail:res.status===429?'Too many requests. Please wait and try again.':'The design could not be calculated. Check the dimensions and try again.');
        draw(d,cfg);
        current={cfg,data:d};
        if(cache.size>=15)cache.delete(cache.keys().next().value);
        cache.set(key,d);
      }catch(e){
        if(id!==requestId)return;
        clearCanvas(true);
        get('demoStatus').textContent=ctl.signal.aborted?'The calculation timed out. Your settings are unchanged.':(e.message||'Could not calculate this design.');
        get('guestRetry').hidden=false;
      }finally{clearTimeout(limit);if(pending===ctl)pending=null;}
    },delay);
  }
  function renderRail(){
    const rail=get('guestRail'), left=rail.scrollLeft;rail.replaceChildren();
    get('guestCount').textContent=lines.length+' / '+maxItems+' designs added';
    get('guestQuoteLink').hidden=lines.length===0;
    for(const line of lines){
      const b=element('button');b.type='button';b.className='guest-thumb';
      b.setAttribute('aria-label','Review W'+line.id+' '+line.data.label);b.setAttribute('aria-current',String(reading===line.id));
      const thumb=element('img');thumb.alt='';thumb.src=line.url;
      const text=element('span','W'+line.id);text.append(element('br'),document.createTextNode(line.cfg.widthMm+' × '+line.cfg.heightMm+' mm'));
      b.append(thumb,text);b.onclick=()=>review(line);rail.append(b);
    }
    rail.scrollLeft=left;
  }
  function review(line){
    cancel();current=null;reading=line.id;get('guestRetry').hidden=true;
    updateFields(line.cfg);draw(line.data,line.cfg);renderRail();
    get('demoStatus').textContent='Reviewing an added design. Change an input to create a new variation.';
  }
  function renderQuote(){
    get('guestQuote').hidden=lines.length===0;
    const combine=new Map();
    let totalCents=0,realArea=0,heldItems=0;
    const rows=lines.map(line=>{
      const {id,data,cfg}=line;
      if(priced(data))totalCents+=Math.round(Number(data.totalSale)*100);else heldItems++;
      const lineArea=Number(data.areaSqft)*cfg.qty;realArea+=lineArea;
      for(const row of data.materials||[]){
        if(!num(row.qty))continue;
        const key=JSON.stringify([row.name,row.unit]);const prev=combine.get(key)||{name:row.name,unit:row.unit,qty:0};
        prev.qty+=Number(row.qty)*cfg.qty;combine.set(key,prev);
      }
      return [action('W'+id+' · '+data.label,()=>review(line)),cfg.widthMm+' × '+cfg.heightMm+' mm',
        cfg.qty,format(lineArea,' sq ft'),priced(data)?price(data.totalSale):'HOLD · Review',
        action('Remove W'+id,()=>{
          const index=lines.findIndex(r=>r.id===id);if(index<0)return;
          URL.revokeObjectURL(lines[index].url);lines.splice(index,1);
          if(reading===id)schedule(0);else add.disabled=!current||reading!==null;
          renderRail();renderQuote();
        })];
    });
    table(get('guestQuoteRows'),'Sample quote lines',['Item','Opening','Qty','Total area','Amount',''],rows);
    table(get('guestCombined'),'Combined material quantities',['Material','Quantity','Unit'],Array.from(combine.values(),r=>[r.name,format(r.qty),r.unit]));
    get('guestTotalArea').textContent='Total area: '+format(realArea,' sq ft');
    get('guestTotalSale').textContent=heldItems?'Estimate incomplete · '+heldItems+' design(s) need review'+(heldItems<lines.length?' · Priced subtotal: '+price(totalCents/100):''):'Indicative total before GST: '+price(totalCents/100);
  }
  function next(reset){
    reading=null;
    if(reset){get('width').value=defaults.width;get('height').value=get('series').value==='16x45'?defaults.tallHeight:defaults.height;get('qty').value=1;}
    schedule(0);
  }
  add.addEventListener('click',()=>{
    if(!current||reading!==null||lines.length>=maxItems)return;
    if (JSON.stringify(makeConfig())!==JSON.stringify(current.cfg))return;
    lines.push({id:serial++,data:current.data,cfg:current.cfg,url:pngBlob(current.data.svg)});
    renderRail();renderQuote();next(true);get('guestRail').scrollLeft=get('guestRail').scrollWidth;
  });
  get('guestNew').addEventListener('click',()=>next(true));
  get('guestRetry').addEventListener('click',()=>schedule(0));
  form.addEventListener('submit',e=>e.preventDefault());
  get('series').addEventListener('change',()=>{
    const part=get('series').value==='16x45';
    setSeries(false);get('height').value=part?defaults.tallHeight:defaults.height;schedule();
  });
  form.addEventListener('input',e=>{if(e.target.tagName!=='SELECT')schedule();});
  form.addEventListener('change',e=>{if(e.target.tagName==='SELECT' && e.target!==get('series'))schedule();});
  setSeries(false);schedule(0);
})();
