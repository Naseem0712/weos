/* One compact, accessible side drawer for each related design gallery. */
window.weosGalleryDrawer=(()=>{
  let active=null;
  const dialog=document.createElement('dialog');dialog.className='weos-gallery-drawer';
  dialog.setAttribute('aria-labelledby','weosGalleryTitle');
  const head=document.createElement('header');
  const title=document.createElement('strong');title.id='weosGalleryTitle';
  const closeButton=document.createElement('button');closeButton.type='button';closeButton.className='btn ghost sm';closeButton.textContent='×';closeButton.setAttribute('aria-label','Close design gallery');
  head.append(title,closeButton);
  const body=document.createElement('div');body.className='weos-gallery-drawer-body';dialog.append(head,body);document.body.append(dialog);
  function restore(){
    if(!active)return;
    const a=active;active=null;
    for(const {node,marker} of a.nodes)marker.replaceWith(node);
    if(a.details)a.details.open=false;
    a.trigger?.setAttribute('aria-expanded','false');
    document.documentElement.classList.remove('weos-gallery-open');
    a.onClose?.();
    if(a.trigger?.isConnected&&!a.trigger.closest('[hidden]'))a.trigger.focus({preventScroll:true});
  }
  function close(){if(dialog.open)dialog.close();restore();}
  dialog.addEventListener('close',()=>{if(!dialog.open)restore();});
  closeButton.addEventListener('click',close);
  dialog.addEventListener('click',e=>{if(e.target===dialog)close();});
  function open(label,nodes,trigger,{details=null,onClose=null}={}){
    if(active)close();
    title.textContent=label;active={nodes:[],trigger,details,onClose};
    for(const node of nodes){const marker=document.createComment('gallery content');node.before(marker);body.append(node);active.nodes.push({node,marker});}
    trigger?.setAttribute('aria-expanded','true');
    document.documentElement.classList.add('weos-gallery-open');dialog.showModal();body.scrollTop=0;closeButton.focus({preventScroll:true});
  }
  function bindDetails(id,label){
    const details=document.getElementById(id),summary=details?.querySelector(':scope > summary');if(!summary)return;
    summary.classList.add('weos-gallery-button');summary.setAttribute('aria-haspopup','dialog');summary.setAttribute('aria-expanded','false');
    summary.addEventListener('click',e=>{
      e.preventDefault();if(details.hidden)return;
      const nodes=[...details.children].filter(n=>n!==summary);
      details.open=true;open(label,nodes,summary,{details});
    });
  }
  for(const [id,label] of [['wmTelescopicGallery','Telescopic designs'],['engineeringWindowLibrary','Engineering window designs'],['wmWindowGallery','Sliding window designs']])bindDetails(id,label);
  const vent=document.getElementById('vtPresetBtns');
  if(vent){
    const b=document.createElement('button');b.type='button';b.className='btn ghost sm weos-gallery-button';b.textContent='▦ Ventilator designs';b.setAttribute('aria-haspopup','dialog');b.setAttribute('aria-expanded','false');
    vent.before(b);vent.hidden=true;b.addEventListener('click',()=>{vent.hidden=false;open('Ventilator designs',[vent],b,{onClose:()=>{vent.hidden=true;}});});
  }
  return {open,close,isOpen:()=>dialog.open};
})();
/* Versioned native engineering layout catalogue. No automatic apply, no saved
   quote mutation, no commercial data or native-engine requests until selection. */
(() => {
  'use strict';
  const byId=id=>document.getElementById(id);
  const toggle=byId('nativeWindowLibraryToggle'),panel=byId('nativeWindowLibraryPanel');
  if(!toggle||!panel)return;
  const seriesPicker=byId('nativeWindowLibrarySeries'), search=byId('nativeWindowLibrarySearch');
  const status=byId('nativeWindowLibraryStatus'),grid=byId('nativeWindowLibraryCards'),pager=byId('nativeWindowLibraryPager');
  const prev=byId('nativeWindowLibraryPrev'),next=byId('nativeWindowLibraryNext'),pageText=byId('nativeWindowLibraryPage');
  const perPage=18; let page=0, presets=null, pending=null, applying=false, urls=[],renderEpoch=0,displayedFamily=null;const thumbCache=new Map();
  const clone=x=>JSON.parse(JSON.stringify(x));
  const actualSeries=p=>p?.sectionSeries||p?.catalogue?.sectionSeries||p?.id||'';
  const currentSeries=()=>byId('lineSeries')?.value||actualSeries(selectedProductMeta());
  function activeFamily(){
    const p=selectedProductMeta(), family=cartProductFamily(p);
    return ['sliding','casement'].includes(family)&&systemForProduct(p)===family?family:null;
  }
  function availableProducts(){
    const family=activeFamily();
    return family?cartProductChoices().filter(p=>!p.savedOnly&&quoteWorkTypeAllows(p)&&
      cartProductFamily(p)===family&&systemForProduct(p)===family):[];
  }
  function productFor(sid,family){
    return availableProducts().find(p=>actualSeries(p)===sid&&systemForProduct(p)===family);
  }
  function activeChoices(){
    const ids=new Set(presets.flatMap(p=>p.series));
    return availableProducts().filter(p=>ids.has(actualSeries(p)));
  }
  function rebuildSeries(){
    const old=seriesPicker.value||currentSeries();
    const options=new Map(activeChoices().map(p=>[actualSeries(p),p.displayName||actualSeries(p)]));
    seriesPicker.replaceChildren(new Option('Choose profile series',''),...Array.from(options,([k,v])=>new Option(v,k)));
    if(options.has(old))seriesPicker.value=old;
    else if(options.has(currentSeries()))seriesPicker.value=currentSeries();
    else seriesPicker.value='';
  }
  function cleanImages(){++renderEpoch;for(const u of urls)URL.revokeObjectURL(u);urls=[];}
  async function thumbnailFor(record,sid){
    if(typeof record.thumbnail==='string')return record.thumbnail;
    const asset=record.thumbAssetBySeries?.[sid]||record.thumbAsset||Object.values(record.thumbAssetBySeries||{})[0];
    if(!/^window-design-thumbs-[0-9]+\.json$/.test(asset||''))return null;
    if(!thumbCache.has(asset)){
      const request=fetch('/static/'+asset,{credentials:'same-origin',cache:'force-cache'}).then(r=>{if(!r.ok)throw Error();return r.json();});
      thumbCache.set(asset,request);
      request.catch(()=>{if(thumbCache.get(asset)===request)thumbCache.delete(asset);});
    }
    try{const chunk=await thumbCache.get(asset);return chunk?.[record.id]||null;}catch(_){return null;}
  }
  // The actual native drawing's paths/positions remain unchanged. Minimum
  // thumbnail stroke width keeps white and slim profiles readable on mobile.
  function readableThumbnail(svg){
    if(typeof DOMParser==='undefined'||typeof XMLSerializer==='undefined')return svg;
    const doc=new DOMParser().parseFromString(svg,'image/svg+xml'), root=doc.documentElement;
    if(root.localName!=='svg'||doc.querySelector('parsererror'))return svg;
    for(const el of root.querySelectorAll('[stroke][stroke-width]')){
      if(el.closest('defs')||el.getAttribute('stroke')==='none')continue;
      el.setAttribute('vector-effect','non-scaling-stroke');
      el.setAttribute('stroke-width','0.65');
      const stroke=el.getAttribute('stroke');
      if(/^#(?:6a7274|737b80|596163|949ba0|b8bcc0)$/i.test(stroke||''))el.setAttribute('stroke','#39484f');
    }
    return new XMLSerializer().serializeToString(root);
  }
  function sameConfiguration(expected,actual){
    if(actual.system!==expected.system||actual.sectionSeries!==expected.sectionSeries||Number(actual.width)!==Number(expected.width)||Number(actual.height)!==Number(expected.height))return false;
    const near=(a,b)=>Math.abs(Number(a)-Number(b))<1;
    if(expected.system==='casement'){
      const e=expected.casementLayout?.bands||[],a=actual.casementLayout?.bands||[];
      return a.length===e.length&&e.every((b,i)=>near(b.heightMm,a[i].heightMm)&&b.panels.length===a[i].panels.length&&b.panels.every((p,j)=>p.role===a[i].panels[j].role&&near(p.widthMm,a[i].panels[j].widthMm)&&(p.role!=='openable'||!p.handleSide||p.handleSide===a[i].panels[j].handleSide)));
    }
    const fixes=v=>(Array.isArray(v)?v:String(v||'').split(',')).map(Number).filter(n=>n>0).sort((a,b)=>a-b).join(',');
    const parts=v=>(v||[]).map(p=>[p.side,Number(p.sizeMm),p.role||'fix',p.profileSeries||''].join(':')).sort().join('|');
    return Number(expected.trackCount)===Number(actual.trackCount)&&Number(expected.glassShutters)===Number(actual.glassShutters)&&Number(expected.meshShutters||0)===Number(actual.meshShutters||0)&&expected.opening===actual.opening&&fixes(expected.fixShutters)===fixes(actual.fixShutters)&&parts(expected.partitions)===parts(actual.partitions);
  }
  function render(){
    if(!presets)return;
    cleanImages();const epoch=renderEpoch;grid.replaceChildren();
    const sid=seriesPicker.value, q=search.value.toLowerCase().trim();
    const family=activeFamily();
    const records=presets.filter(p=>p.family===family&&(!sid||p.series.includes(sid))&&p.series.some(s=>productFor(s,p.family))&&
      (!q||[p.id,p.name,p.family,p.notes||p.review||''].join(' ').toLowerCase().includes(q)));
    const pages=Math.max(1,Math.ceil(records.length/perPage));page=Math.min(page,pages-1);
    status.textContent=records.length+' compatible design'+(records.length===1?'':'s')+(sid?' · '+seriesPicker.selectedOptions[0].textContent:' · select a series before applying');
    for(const record of records.slice(page*perPage,(page+1)*perPage)){
      const card=document.createElement('button');card.type='button';card.className='native-window-library-card';
      card.title='Load '+record.name+' as a new editable draft';card.setAttribute('aria-label',card.title);
      const visual=document.createElement('span');visual.className='native-window-library-visual';card.append(visual);
      const loading=document.createElement('span');loading.className='preset-preview-status';loading.textContent='Loading design…';visual.append(loading);
      const img=document.createElement('img');img.alt='';img.decoding='async';img.hidden=true;
      thumbnailFor(record,sid).then(svg=>{if(epoch!==renderEpoch||!card.isConnected)return;
        if(typeof svg==='string'&&svg.startsWith('<svg')&&svg.length<200000){
          const src=URL.createObjectURL(new Blob([readableThumbnail(svg)],{type:'image/svg+xml'}));urls.push(src);
          img.onload=()=>{if(epoch===renderEpoch){img.hidden=false;loading.remove();}};
          img.onerror=()=>{loading.textContent='Preview unavailable · reopen to retry';img.remove();};
          img.src=src;visual.append(img);
        }else loading.textContent='Preview unavailable · reopen to retry';
      });
      const name=document.createElement('span');name.textContent=record.name;card.append(name);
      const note=document.createElement('small');note.textContent=(record.geometryState==='HOLD'||record.config?.partitions?.length)?'Fabrication review':record.family==='casement'?'Casement layout':'Sliding layout';card.append(note);
      card.addEventListener('click',()=>apply(record));grid.append(card);
    }
    pager.hidden=pages===1;prev.disabled=page===0;next.disabled=page+1>=pages;pageText.textContent=(page+1)+' / '+pages;
  }
  async function load(){
    if(presets)return;
    if(!pending)pending=fetch('/static/window-design-presets.json',{credentials:'same-origin',cache:'no-cache'}).then(r=>{if(!r.ok)throw Error('HTTP '+r.status);return r.json();}).then(data=>{
      if(!Array.isArray(data)||!data.length||data.some(p=>typeof p.id!=='string'||typeof p.name!=='string'||!Array.isArray(p.series)||!['casement','sliding'].includes(p.family)||!(Number(p.width)>0&&Number(p.height)>0)))throw Error('Native catalogue unavailable');
      presets=data;
    }).finally(()=>{pending=null});
    await pending;
  }
  async function apply(record){
    if(applying)return;
    const sid=seriesPicker.value;
    if(!sid){status.textContent='Choose an exact profile series before selecting the design.';seriesPicker.focus();return;}
    const product=productFor(sid,record.family);
    if(!product||!record.series.includes(sid)){status.textContent='This configuration is not verified for the selected series.';return;}
    if(record.family!==activeFamily())return;
    applying=true;
    try{
      const oldGlass=byId('lineGlass')?.value;
      const colour=byId('lineColour')?.value;
      const config=record.family==='casement'?{casementLayout:clone(record.layout),glassShutters:record.layout.bands.reduce((n,b)=>n+b.panels.length,0),mesh:false,meshShutters:0,fixShutters:null,partitions:[]} :clone(record.config||{});
      // Product selection is explicit; no fabricated product/series fallback.
      state.selectedLine=null;clearLineEdit();state._previewLineId=null;state._previewKey=null;
      resetIndependentItemOverrides();clearDraftSellingPrice();
      if(typeof setDrawingFinish==='function')setDrawingFinish(false);
      renderCartProductOptions(cartProductFamily(product),product.id);
      if(byId('lineProduct')?.value!==product.id)throw Error('Product unavailable in this workspace');
      renderCartSeriesOptions(sid);
      if(byId('lineSeries')&&[...byId('lineSeries').options].some(o=>o.value===sid))byId('lineSeries').value=sid;
      applyProductWorld({rebuildPreview:false,rebindSeries:true});
      resetWindowGeometryDraft({system:record.family,resetFill:true});
      if(byId('lineSeries')&&[...byId('lineSeries').options].some(o=>o.value===sid))byId('lineSeries').value=sid;
      if(byId('lineW'))byId('lineW').value=record.width;
      if(byId('lineH'))byId('lineH').value=record.height;
      if(byId('lineQty'))byId('lineQty').value=1;
      for(const id of ['lineLocation','lineDesc','lineSellRate'])if(byId(id))byId(id).value='';
      if(colour&&[...byId('lineColour').options].some(o=>o.value===colour))byId('lineColour').value=colour;
      const draft={product:product.id,productId:product.id,sectionSeries:sid,system:record.family,nativeWindowPresetId:record.id,width:record.width,height:record.height,qty:1, ...config};
      if(record.family==='sliding'){
        const a=validateSlidingFixedDraft(draft);
        if(!a.valid||a.allFixed)throw Error('The preset contains an unsupported fixed shutter selection.');
      }
      syncDraftFromLine(draft);
      clearSeriesDesignSelection();
      // Native catalogue selection remains editable and cannot inherit a glass
      // from a different incompatible series. No manual selling value applied.
      await loadCartGlassOptions(oldGlass);
      if(activeFamily()!==record.family||byId('lineProduct')?.value!==product.id)return;
      applySystemUiRules();
      const actual=currentLineDraft({pricingOnly:true,forceNew:true});
      if(!sameConfiguration(draft,actual))throw Error('This workspace did not reproduce the exact native layout. Review series and options; no automatic quote item was saved.');
      forceCanvasRebuild('saved-design');
      scheduleLivePrice();
      status.textContent=record.name+' loaded as a new draft. Enter actual sizes; review the native drawing and cost.';
      window.weosGalleryDrawer.close();
      byId('lineW')?.focus();
    }catch(e){status.textContent='Unable to load exact design: '+(e.message||'Please review the selected series.');}
    finally{applying=false;}
  }
  window.syncNativeWindowDesignLibrary=()=>{
    const family=activeFamily();
    if(!family){const shell=byId('nativeWindowLibraryShell');if(shell)shell.hidden=true;if(!panel.hidden)window.weosGalleryDrawer.close();panel.hidden=true;toggle.setAttribute('aria-expanded','false');cleanImages();displayedFamily=null;return;}
    const shell=byId('nativeWindowLibraryShell');if(shell)shell.hidden=false;
    toggle.textContent='▦ '+(family==='casement'?'Casement':'Sliding')+' design library';
    if(displayedFamily!==family){
      displayedFamily=family;search.value='';page=0;seriesPicker.value='';
      if(presets&&!panel.hidden){rebuildSeries();render();}
    }
  };
  toggle.addEventListener('click',async()=>{
    window.syncNativeWindowDesignLibrary();
    if(!activeFamily())return;
    if(!panel.hidden){window.weosGalleryDrawer.close();return;}
    panel.hidden=false;window.weosGalleryDrawer.open((activeFamily()==='casement'?'Casement':'Sliding')+' design library',[panel],toggle,{onClose:()=>{panel.hidden=true;cleanImages();}});status.textContent='Loading native window layouts…';
    try{await load();if(!activeFamily()||panel.hidden)return;rebuildSeries();page=0;render();}catch(e){status.textContent='Design library unavailable. Retry without modifying your quote.';}
  });
  seriesPicker.addEventListener('change',()=>{page=0;render()});search.addEventListener('input',()=>{page=0;render()});
  prev.addEventListener('click',()=>{page=Math.max(0,page-1);render();grid.scrollTop=0});next.addEventListener('click',()=>{page++;render();grid.scrollTop=0});
})();
