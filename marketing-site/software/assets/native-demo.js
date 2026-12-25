(() => {
  'use strict';
  const form=document.querySelector('[data-native-demo]'); if(!form)return;
  const product=form.elements.product, layout=form.elements.layout, glass=form.elements.glass, finish=form.elements.finish;
  const status=form.querySelector('[role=status]'), drawing=form.querySelector('[data-native-image]'), total=form.querySelector('[data-native-price]'), specs=form.querySelector('[data-native-specs]');
  // Presets are non-identifying configuration only; fragments are never sent to the server until the user clicks Generate.
  const fragment=new URLSearchParams(location.hash.slice(1));
  const ventKeys=['vent_series','divider_width_mm','top_height_mm','fan_diameter_mm','orientation','exhaust','fan_placement','fan_bay_mm'];
  const allowed=new Set(['preview','product','width_mm','height_mm','qty','layout','glass','finish',...ventKeys]);
  const requested=fragment.get('preview')==='1';
  const validNumeric=(v,min,max,whole=false)=>/^\d+(?:\.\d+)?$/.test(v||'')&&Number.isFinite(Number(v))&&Number(v)>=min&&Number(v)<=max&&(!whole||Number.isInteger(Number(v)));
  const fixedChoices={glass_partition:{layout:'1+1',glass:'8mm_toughened',finish:'matt_black'},iron_grill:{layout:'fixed'},aluminium_louver:{layout:'fixed'}};
  const presets=Object.fromEntries(fragment.entries());
  let preset=requested?presets:null;
  let invalidPreset=requested&&(location.hash.length>450||[...fragment.keys()].some(k=>!allowed.has(k)||fragment.getAll(k).length!==1)||
    ![...product.options].some(o=>o.value===presets.product)||!validNumeric(presets.width_mm,300,100000)||!validNumeric(presets.height_mm,300,10000)||!validNumeric(presets.qty,1,20,true));
  if(requested&&ventKeys.some(k=>presets[k]!==undefined)){
    if(presets.product!=='ventilator'||!form.elements.vent_series)invalidPreset=true;
    else for(const k of ventKeys){const v=presets[k];if(v===undefined)continue;
      const valid=k==='vent_series'?['40mm_casement_standard','50mm_casement_prestige'].includes(v):k==='orientation'?['left','right'].includes(v):k==='exhaust'?['true','false'].includes(v):k==='fan_placement'?['below_louvers','above_louvers','left_of_louvers','right_of_louvers','glass_cutout'].includes(v):validNumeric(v,1,2399,k!=='fan_bay_mm');
      if(!valid||!form.elements[k])invalidPreset=true;else form.elements[k].value=v;
    }
  }
  function syncVent(){
    if(!form.elements.vent_series)return;
    const side=['split','fixed','side_louver','top_hung_fan_bottom_fixed'].includes(layout.value);
    const sideFan=layout.value==='side_louver'&&form.elements.exhaust.value==='true';
    const show={side,fanPlacement:sideFan,fanBay:sideFan&&form.elements.fan_placement?.value!=='glass_cutout',top:layout.value==='top_hung_fan_bottom_fixed',exhaust:layout.value==='side_louver',fan:['full_cutout','top_hung_fan_bottom_fixed'].includes(layout.value)||(layout.value==='side_louver'&&form.elements.exhaust.value==='true')};
    for(const el of form.querySelectorAll('[data-vent-field]')){el.hidden=!show[el.dataset.ventField];for(const f of el.querySelectorAll('input,select'))f.disabled=el.hidden;}
  }
  if(preset&&!invalidPreset){product.value=preset.product;form.elements.width.value=preset.width_mm;form.elements.height.value=preset.height_mm;form.elements.quantity.value=preset.qty;}
  const priced=new Set(['c40','c50','s25','domal27','s29','gulf35','minimal','telescopic','shower16x45','shower_frameless','iron_gate','ventilator','skylight','folding']);
  let serial=0, url=null, finishesByLayout=null, glassBySeries=null, glassSpecsBySeries=null, glassLabels={}, dimensionRules=null, previewLimits=null; const submit=form.querySelector('button[type=submit]');
  const actions=document.createElement('div');actions.className='buttons';actions.hidden=true;actions.setAttribute('aria-label','Request commercial review');form.append(actions);
  const reset=()=>{actions.hidden=true;actions.replaceChildren();if(url)URL.revokeObjectURL(url);url=null;drawing.removeAttribute('src');drawing.hidden=true;total.textContent='—';specs.replaceChildren();};
  const opts=(input,values=[])=>{input.replaceChildren(...values.map(v=>new Option(input===glass&&glassLabels[v]?glassLabels[v]:v.replaceAll('_',' '),v)));input.disabled=!values.length;input.parentElement.hidden=!values.length;};
  let clearLink;
  function clearRequired(message){status.textContent=message;submit.disabled=true;if(!clearLink){clearLink=document.createElement('button');clearLink.type='button';clearLink.className='btn secondary';clearLink.textContent='Clear preset and choose configuration';clearLink.addEventListener('click',()=>{preset=null;invalidPreset=false;clearLink.remove();clearLink=null;configure();});form.append(clearLink);}}
  function syncSizeLimits(){
    const w=form.elements.width,h=form.elements.height;
    const maxWidth=dimensionRules?.maximumWidthByShuttersMm?.[layout.value]||previewLimits?.width_mm?.[1]||6500;
    w.step=h.step=dimensionRules?'0.1':'1';
    w.min=String(previewLimits?.width_mm?.[0]||300);h.min=String(previewLimits?.height_mm?.[0]||300);
    w.max=String(maxWidth);h.max=String(previewLimits?.height_mm?.[1]||3500);
    w.title=dimensionRules?.maximumWidthByShuttersMm?'Maximum width for selected shutter count: '+(maxWidth/304.8).toFixed(1)+' ft':(dimensionRules?'Long openings are estimated; track joins and support require verification.':'');
    h.title=dimensionRules?'Maximum series height: '+(dimensionRules.maximumHeightMm/304.8).toFixed(1)+' ft':'';
  }
  async function configure(){if(clearLink){clearLink.remove();clearLink=null;}
    const id=++serial;reset();finishesByLayout=null;glassBySeries=null;glassSpecsBySeries=null;glassLabels={};dimensionRules=null;previewLimits=null;syncSizeLimits();submit.disabled=true;for(const select of [layout,glass,finish])opts(select);
    if(invalidPreset){clearRequired('This design link contains unsupported or incomplete specifications. Clear the invalid link and select the requirements manually.');return;}
    if(!priced.has(product.value)){
      if(preset){const fixed=fixedChoices[product.value]||{};const bad=['layout','glass','finish'].some(k=>preset[k]!==undefined&&preset[k]!==fixed[k]);preset=null;
        if(bad){clearRequired('The linked layout or finish is unavailable in this native preview. No fallback was generated.');return;}}
      status.textContent='Ready for a native design preview. A published budget or measured-quote requirement will be shown.';submit.disabled=false;return;}

    const selected=product.value;status.textContent='Loading supported configuration options…';
    try {const res=await fetch('/api/public/v1/configurations?product='+encodeURIComponent(selected),{credentials:'omit',cache:'no-store'});if(!res.ok)throw Error();const data=await res.json();if(id!==serial)return;
      dimensionRules=data.dimensionRules||null;previewLimits=data.preview_limits||null;
      opts(layout,data.layouts);
      glassBySeries=data.glassBySeries||null;glassSpecsBySeries=data.glassSpecificationsBySeries||null;
      const gs=form.elements.vent_series?.value||data.series;
      glassLabels=Object.fromEntries((glassSpecsBySeries?.[gs]||data.glassSpecifications||[]).map(g=>[g.id,g.label]));
      opts(glass,glassBySeries?.[gs]||data.glass);finishesByLayout=data.finishesByLayout||null;
      const has=(select,value)=>[...select.options].some(o=>o.value===value);
      if(preset&&has(layout,preset.layout))layout.value=preset.layout;
      syncSizeLimits();
      opts(finish,finishesByLayout?.[layout.value]||data.finishes);
      if(data.defaultGlass&&data.glass.includes(data.defaultGlass))glass.value=data.defaultGlass;
      if(preset){const selectedPreset=preset;preset=null;
        const fields={layout,glass,finish};let bad=false;
        for(const [key,select] of Object.entries(fields)){const value=selectedPreset[key];if(select.disabled){if(value!==undefined)bad=true;}else if(!has(select,value))bad=true;else select.value=value;}
        if(bad){status.textContent='The linked configuration does not match available native options. No drawing generated. Select compatible options to continue.';for(const select of Object.values(fields))if(!select.disabled)select.selectedIndex=-1;submit.disabled=false;return;}
        syncVent();status.textContent='Exact linked configuration loaded. Click Generate native preview when ready.';submit.disabled=false;return;
      }
      syncVent();status.textContent='Choose options and generate a native preview.';submit.disabled=false;
    }catch(_){if(id===serial)status.textContent='Configuration options unavailable. Please refresh or open WEOS.';}
  }
  function add(text){const item=document.createElement('li');item.textContent=text;specs.append(item);}
  form.addEventListener('submit',async e=>{
    e.preventDefault();syncSizeLimits();if(!form.elements.width.checkValidity()||!form.elements.height.checkValidity()){status.textContent='Opening exceeds selected series dimensions. Adjust size or select a compatible layout.';return;}if([layout,glass,finish].some(el=>!el.disabled&&!el.value)){status.textContent='Select the required configuration options before generating.';return;}const id=++serial;reset();status.textContent='Generating with the native WEOS engine…';
    const body={product:product.value,width_mm:Number(form.elements.width.value),height_mm:Number(form.elements.height.value),qty:Number(form.elements.quantity.value)};
    if(!layout.disabled)body.layout=layout.value;if(!glass.disabled)body.glass=glass.value;if(!finish.disabled)body.finish=finish.value;
    if(body.product==='ventilator'&&form.elements.vent_series){syncVent();for(const k of ventKeys){const el=form.elements[k];if(!el||el.disabled||!el.value)continue;body[k]=k==='exhaust'?el.value==='true':['vent_series','orientation','fan_placement'].includes(k)?el.value:Number(el.value);}}
    try {const res=await fetch('/api/public/v1/marketing-preview',{method:'POST',credentials:'omit',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});if(!res.ok)throw Error('HTTP '+res.status);const result=await res.json();if(id!==serial)return;
      const mismatch=result.svg&&(result.product!==body.product||!Array.isArray(result.size_mm)||result.size_mm[0]!==body.width_mm||result.size_mm[1]!==body.height_mm||result.qty!==body.qty||['layout','glass','finish'].some(k=>body[k]!==undefined&&result[k]!==body[k]&&!(k==='layout'&&body[k]==='auto')));
      const vd=result.selected_dimensions||{};
      const ventMismatch=body.product==='ventilator'&&result.svg&&(body.vent_series!==undefined&&result.series!==body.vent_series||[['divider_width_mm','left_divider_nominal_mm'],['top_height_mm','top_nominal_height_mm'],['fan_diameter_mm','fan_diameter_mm'],['orientation','orientation'],['exhaust','exhaust'],['fan_placement','fan_placement'],['fan_bay_mm','fan_bay_mm']].some(([k,v])=>body[k]!==undefined&&body[k]!==vd[v]));
      if(mismatch||ventMismatch){status.textContent='The native drawing did not match the selected specification. No fallback was displayed; request a measured quotation.';total.textContent='HOLD — review required';return;}
      if(result.svg){url=URL.createObjectURL(new Blob([result.svg],{type:'image/svg+xml'}));drawing.src=url;drawing.hidden=false;}
      if(result.size_mm)add(result.size_mm.join(' × ')+' mm · '+result.qty+' unit(s)');if(Number.isFinite(result.area_sqft))add('Actual gross area: '+result.area_sqft+' sq ft');
      if(Number.isFinite(result.billable_sqft))add('Minimum-adjusted billing area: '+result.billable_sqft+' sq ft');
      if(Number.isFinite(result.glass_allowance_sqft))add('Glass allowance: '+result.glass_allowance_sqft+' sq ft (gross planning area, not verified cut sizes)');
      if(Number.isFinite(result.nominal_leaf_width_mm))add('Nominal equal leaf width: '+result.nominal_leaf_width_mm+' mm · '+(result.leaf_count||result.nominal_leaf_count||'')+' leaves');
      if(result.geometry_status==='HOLD')add('Manufacturing / exact fabrication geometry: HOLD, review required');
      if(result.design&&Number.isFinite(result.design.glassThicknessMm))add('Laminated glass thickness: '+result.design.glassThicknessMm+' mm; structural suitability requires review.');
      if(result.layout)add('Layout: '+result.layout);if(result.glass)add('Glass: '+result.glass.replaceAll('_',' '));if(result.finish)add('Finish: '+result.finish.replaceAll('_',' '));
      if(result.series&&body.product==='ventilator')add('Casement series: '+result.series.replaceAll('_',' '));
      for(const [k,v] of Object.entries(vd))add(k.replaceAll('_',' ')+': '+v);
      if(Number.isFinite(result.fan_bay_clear_mm))add('Separate clear fan bay: '+result.fan_bay_clear_mm.toFixed(2)+' mm (housing and mounting to verify)');
      if(result.fabrication_note)add(result.fabrication_note);
      for(const material of result.materials||[])add(material);
      if(result.status==='indicative'&&Number.isFinite(result.total_before_gst)&&result.currency==='INR')total.textContent=new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR'}).format(result.total_before_gst)+' before GST';
      else if(result.status==='indicative_range'&&Number.isFinite(result.budget_min_before_gst)&&Number.isFinite(result.budget_max_before_gst)&&result.budget_min_before_gst>0&&result.budget_max_before_gst>=result.budget_min_before_gst&&result.currency==='INR'){
        const fmt=n=>new Intl.NumberFormat('en-IN',{style:'currency',currency:'INR',maximumFractionDigits:0}).format(n);
        total.textContent=fmt(result.budget_min_before_gst)+' – '+fmt(result.budget_max_before_gst)+' before GST (category planning range)';
      }
      else total.textContent='Measured selling quote required';
      status.textContent=result.note||'Native preview unavailable. Review in WEOS.';
      // Request contact only through the existing consent form; no automatic submission or user tracking.
      const config={product:body.product,width_mm:body.width_mm,height_mm:body.height_mm,qty:body.qty};
      for(const k of ['layout','glass','finish'])if(typeof result[k]==='string')config[k]=result[k];
      if(body.product==='ventilator'&&result.series){config.vent_series=result.series;for(const [key,k] of [['divider_width_mm','left_divider_nominal_mm'],['top_height_mm','top_nominal_height_mm'],['fan_diameter_mm','fan_diameter_mm'],['orientation','orientation'],['exhaust','exhaust'],['fan_placement','fan_placement'],['fan_bay_mm','fan_bay_mm']])if(vd[k]!==undefined)config[key]=String(vd[k]);}
      for(const [intent,label] of [['quote','Request quotation'],['measurement','Request site measurement']]){
        const a=document.createElement('a');a.className='btn secondary';a.href='/software/enquiry'+(location.search==='?source=weos_mcp'?'?source=weos_mcp':'')+'#'+new URLSearchParams({intent,...config});a.textContent=label;actions.append(a);}
      actions.hidden=false;

    }catch(err){if(id!==serial)return;status.textContent='Native preview request failed. '+(String(err.message).startsWith('HTTP ')?err.message+'. ':'')+'Retry or open WEOS.';total.textContent='Unavailable';}
  });
  form.addEventListener('input',e=>{if(e.target===product||submit.disabled)return;syncVent();syncSizeLimits();
  if(e.target===form.elements.vent_series&&glassBySeries){const prev=glass.value,gs=form.elements.vent_series.value;glassLabels=Object.fromEntries((glassSpecsBySeries?.[gs]||[]).map(g=>[g.id,g.label]));opts(glass,glassBySeries[gs]||[]);if([...glass.options].some(o=>o.value===prev))glass.value=prev;else glass.selectedIndex=-1;}if(e.target===layout&&finishesByLayout){const before=finish.value;opts(finish,finishesByLayout[layout.value]||[]);if([...finish.options].some(o=>o.value===before))finish.value=before;}++serial;reset();status.textContent='Input changed. Generate a new native preview.';}); product.addEventListener('change',()=>{preset=null;invalidPreset=false;configure();});configure();
})();
