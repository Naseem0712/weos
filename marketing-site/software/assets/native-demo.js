(() => {
  'use strict';
  const form=document.querySelector('[data-native-demo]'); if(!form)return;
  const product=form.elements.product, layout=form.elements.layout, glass=form.elements.glass, finish=form.elements.finish;
  const status=form.querySelector('[role=status]'), drawing=form.querySelector('[data-native-image]'), total=form.querySelector('[data-native-price]'), specs=form.querySelector('[data-native-specs]');
  const priced=new Set(['c40','c50','s25','domal27','s29','gulf35','minimal','telescopic','shower16x45','shower_frameless','iron_gate']);
  let serial=0, url=null, finishesByLayout=null; const submit=form.querySelector('button[type=submit]');
  const reset=()=>{if(url)URL.revokeObjectURL(url);url=null;drawing.removeAttribute('src');drawing.hidden=true;total.textContent='—';specs.replaceChildren();};
  const opts=(input,values=[])=>{input.replaceChildren(...values.map(v=>new Option(v.replaceAll('_',' '),v)));input.disabled=!values.length;input.parentElement.hidden=!values.length;};
  async function configure(){
    const id=++serial;reset();finishesByLayout=null;submit.disabled=true;for(const select of [layout,glass,finish])opts(select);
    if(!priced.has(product.value)){status.textContent='Ready for a native design preview. A published budget or measured-quote requirement will be shown.';submit.disabled=false;return;}
    const selected=product.value;status.textContent='Loading supported configuration options…';
    try {const res=await fetch('/api/public/v1/configurations?product='+encodeURIComponent(selected),{credentials:'omit',cache:'no-store'});if(!res.ok)throw Error();const data=await res.json();if(id!==serial)return;
      opts(layout,data.layouts);opts(glass,data.glass);finishesByLayout=data.finishesByLayout||null;opts(finish,finishesByLayout?.[layout.value]||data.finishes);if(data.defaultGlass&&data.glass.includes(data.defaultGlass))glass.value=data.defaultGlass;status.textContent='Choose options and generate a native preview.';submit.disabled=false;
    }catch(_){if(id===serial)status.textContent='Configuration options unavailable. Please refresh or open WEOS.';}
  }
  function add(text){const item=document.createElement('li');item.textContent=text;specs.append(item);}
  form.addEventListener('submit',async e=>{
    e.preventDefault();const id=++serial;reset();status.textContent='Generating with the native WEOS engine…';
    const body={product:product.value,width_mm:Number(form.elements.width.value),height_mm:Number(form.elements.height.value),qty:Number(form.elements.quantity.value)};
    if(!layout.disabled)body.layout=layout.value;if(!glass.disabled)body.glass=glass.value;if(!finish.disabled)body.finish=finish.value;
    try {const res=await fetch('/api/public/v1/marketing-preview',{method:'POST',credentials:'omit',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});if(!res.ok)throw Error('HTTP '+res.status);const result=await res.json();if(id!==serial)return;
      if(result.svg){url=URL.createObjectURL(new Blob([result.svg],{type:'image/svg+xml'}));drawing.src=url;drawing.hidden=false;}
      if(result.size_mm)add(result.size_mm.join(' × ')+' mm · '+result.qty+' unit(s)');if(Number.isFinite(result.area_sqft))add('Gross area: '+result.area_sqft+' sq ft');
      if(result.layout)add('Layout: '+result.layout);if(result.glass)add('Glass: '+result.glass.replaceAll('_',' '));if(result.finish)add('Finish: '+result.finish.replaceAll('_',' '));
      for(const material of result.materials||[])add(material);
      if(result.status==='indicative'&&Number.isFinite(result.total_before_gst)&&result.currency==='INR')total.textContent=new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'}).format(result.total_before_gst)+' before GST';
      else if(result.status==='indicative_range'&&Number.isFinite(result.budget_min_before_gst)&&Number.isFinite(result.budget_max_before_gst)&&result.budget_min_before_gst>0&&result.budget_max_before_gst>=result.budget_min_before_gst&&result.currency==='INR'){
        const fmt=n=>new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:0}).format(n);
        total.textContent=fmt(result.budget_min_before_gst)+' – '+fmt(result.budget_max_before_gst)+' before GST (category planning range)';
      }
      else total.textContent='Measured selling quote required';
      status.textContent=result.note||'Native preview unavailable. Review in WEOS.';
    }catch(err){if(id!==serial)return;status.textContent='Native preview request failed. '+(String(err.message).startsWith('HTTP ')?err.message+'. ':'')+'Retry or open WEOS.';total.textContent='Unavailable';}
  });
  form.addEventListener('input',e=>{if(e.target===product||submit.disabled)return;if(e.target===layout&&finishesByLayout){const before=finish.value;opts(finish,finishesByLayout[layout.value]||[]);if([...finish.options].some(o=>o.value===before))finish.value=before;}++serial;reset();status.textContent='Input changed. Generate a new native preview.';}); product.addEventListener('change',configure);configure();
})();
