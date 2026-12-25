(() => {
  'use strict';
  const form=document.querySelector('[data-enquiry]');
  if(!form)return;
  const status=form.querySelector('[data-enquiry-status]');
  const button=form.querySelector('button[type="submit"]');
  const preview=form.querySelector('[data-enquiry-preview]');
  const LIVE='https://weos.allukraft.com';
  const setStatus=(text,type)=>{status.textContent=text;status.dataset.status=type;status.focus();};
  if(window.location.origin!==LIVE){
    preview.hidden=false;
    return; // No personal information is collected on a preview origin.
  }
  // Optional product preset only. Contact details and consent remain empty until explicitly entered.
  const f=new URLSearchParams(location.hash.slice(1));
  const keys=['intent','product','width_mm','height_mm','qty','layout','glass','finish','vent_series','divider_width_mm','top_height_mm','fan_diameter_mm','orientation','exhaust','fan_placement','fan_bay_mm'];
  const products={c40:'40 mm casement',c50:'50 mm casement',s25:'25 mm Prestige sliding',domal27:'27 mm Domal',s29:'29 mm Premium sliding',gulf35:'35 mm Gulf',minimal:'MINIMUL',telescopic:'Telescopic sliding',shower16x45:'16×45 shower',shower_frameless:'Frameless shower',iron_gate:'Iron gate',iron_grill:'Iron grill',aluminium_louver:'Aluminium louvers',glass_partition:'Glass partition',folding:'Folding door',railing:'Glass railing',staircase:'Staircase railing',cladding:'Cladding',pergola:'Pergola',skylight:'Skylight',ventilator:'Ventilator'};
  const intent=f.get('intent'), product=f.get('product');
  if(location.hash.length<=450&&(intent==='quote'||intent==='measurement')&&Object.hasOwn(products,product)&&[...f.keys()].every(k=>keys.includes(k)&&f.getAll(k).length===1)){
    const number=(key,min,max,whole=false)=>{const v=f.get(key);return /^\d+(?:\.\d+)?$/.test(v||'')&&Number(v)>=min&&Number(v)<=max&&(!whole||Number.isInteger(Number(v)))?v:null;};
    const w=number('width_mm',1,10000),h=number('height_mm',1,10000),qty=number('qty',1,50,true);
    const lines=[(intent==='quote'?'Request quotation for ':'Request site measurement for ')+products[product]+'.'];
    if(w&&h)lines.push('Opening size: '+w+' × '+h+' mm.');if(qty)lines.push('Quantity: '+qty+'.');
    const optionPatterns={layout:/^(?:\d-\d-\d|\d\+\d|auto|side_hung_left|side_hung_right|fixed|split|fixed_full|full_cutout|side_louver|top_hung_fan_bottom_fixed|top_hung|hinged|sliding|2|4|(?:sliding|swing|folding|fold-slide):[vh]:(?:uniform|mixed))$/,glass:/^\d{1,2}mm_[a-z0-9_]{1,22}$/,finish:/^(?:black|white|black_texture|oak|teak|walnut|matt_black|brush_gold|rose_gold|gold|mill_finish)$/};
    for(const [k,re] of Object.entries(optionPatterns)){const v=f.get(k);if(v&&re.test(v))lines.push(k[0].toUpperCase()+k.slice(1)+': '+v+'.');}
    if(product==='ventilator'){
      for(const k of ['divider_width_mm','top_height_mm','fan_diameter_mm','fan_bay_mm']){const v=number(k,1,2399,k!=='fan_bay_mm');if(v)lines.push(k.replaceAll('_',' ')+': '+v+' mm.');}
      for(const [k,values] of Object.entries({vent_series:['40mm_casement_standard','50mm_casement_prestige'],orientation:['left','right'],exhaust:['true','false'],fan_placement:['below_louvers','above_louvers','left_of_louvers','right_of_louvers','glass_cutout']})){const v=f.get(k);if(values.includes(v))lines.push(k.replaceAll('_',' ')+': '+v+'.');}
    }
    lines.push('Please confirm actual site dimensions, suitability, applicable taxes, delivery and fitting scope before finalising.');
    if(form.elements.purpose&&!form.elements.purpose.value)form.elements.purpose.value=intent==='quote'?'Quotation and costing':'Setup or installation';
    if(form.elements.message&&!form.elements.message.value)form.elements.message.value=lines.join('\n');
  }
  button.disabled=false;
  form.addEventListener('submit',async event=>{
    event.preventDefault();
    if(!form.reportValidity()||button.disabled)return;
    const d=new FormData(form);
    const payload={};
    for(const k of ['name','email','phone','city','country','purpose','message','website'])payload[k]=String(d.get(k)||'');
    payload.source=window.location.pathname.replace(/\/$/,'');
    payload.consent=d.get('consent')==='yes';
    payload.channel=location.search==='?source=weos_mcp'?'weos_mcp':'other';
    payload.intent=intent==='quote'&&payload.purpose==='Quotation and costing'?'quote':intent==='measurement'&&payload.purpose==='Setup or installation'?'measurement':'other';
    button.disabled=true;
    status.textContent='Sending enquiry…';
    status.dataset.status='pending';
    try{
      const response=await fetch('/software/enquiry',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),credentials:'omit',cache:'no-store'});
      let result;
      try{result=await response.json();}catch(_){result=null;}
      if(response.status===201&&result?.ok===true&&typeof result.reference==='string'){
        form.reset();
        setStatus(result.message,'success');
      }else{
        setStatus(typeof result?.message==='string'?result.message:'Could not confirm submission. Your details remain in the form; please try again later.','error');
      }
    }catch(_){
      setStatus('Could not confirm submission because the connection failed. Your details remain in this form; please try again later.','error');
    }finally{button.disabled=false;}
  });
})();
