/* Illustrative room view: exact native panel geometry and travel, cloned only.
   No quote/cost/engineering mutation. Material appearance is sample-inspired,
   not a calibrated optical-transmission or color-matching guarantee. */
(()=>{
'use strict';
const NS='http://www.w3.org/2000/svg';
const S=(tag,attrs={})=>{const el=document.createElementNS(NS,tag);for(const [k,v] of Object.entries(attrs))el.setAttribute(k,String(v));return el};
const H=(tag,attrs={},txt='')=>{const el=document.createElement(tag);for(const [k,v] of Object.entries(attrs))el.setAttribute(k,String(v));el.textContent=txt;return el};
const SWATCH={
 'metalam-gold':{label:'Metalam Gold',atlas:1,col:0,row:0,tile:90,opacity:.69},
 'metalam-bronze':{label:'Metalam Bronze',atlas:1,col:1,row:0,tile:105,opacity:.73},
 'bronze-desert-fgw14':{label:'Bronze Desert · FGW-14',atlas:1,col:0,row:1,tile:88,opacity:.77},
 'black-gold-soundwaves-fgw15':{label:'Black-Gold Sound Waves · FGW-15',atlas:1,col:1,row:1,tile:230,opacity:.8},
 'black-rain-fgw09':{label:'Black Rain · FGW-09',atlas:2,col:0,row:0,tile:115,opacity:.48},
 'metalam-black':{label:'Metalam Black',atlas:2,col:1,row:0,tile:150,opacity:.72},
 'vertical-black-thread-sample':{label:'Vertical Fine Black Thread · sample',atlas:2,col:0,row:1,tile:145,opacity:.43},
};
const glassPalette={extra_clear:'#f7fbfa',clear:'#d6eef1',grey:'#78838b',brown:'#aa8065',black:'#242a30',blue:'#77a9ce',green:'#80ad8c',bronze:'#b68964',white:'#f0f0eb',frosted:'#e4e8e6'};
const finishes={
 'matt_black':['#454546','#101113','#37383b'],
 'brush_gold':['#e1cea0','#9c7a3c','#c9aa65'],
 'rose_gold':['#e3ba9d','#a06757','#bf8d75'],
};
const arr=x=>String(x||'').trim().split(/[\s,]+/).map(Number);
const normalize=x=>String(x||'').trim().toLowerCase().replaceAll(' ','_');
const clamp=x=>Math.max(0,Math.min(1,x));
function svgSource(source){
 const parsed=typeof source==='string'?new DOMParser().parseFromString(source,'image/svg+xml').documentElement:source;
 if(!parsed||parsed.localName!=='svg'||!parsed.getAttribute('data-sliding-demo')?.startsWith('telescopic '))throw new Error('Open a completed telescopic design first.');
 return document.importNode(parsed,true);
}
function baseURL(base){
 const u=new URL(base||'/static/',location.href);
 if(!['https:','http:'].includes(u.protocol)||!(u.origin===location.origin||u.origin==='https://weos.allukraft.com'))throw new Error('Room assets unavailable.');
 return u.href.endsWith('/')?u.href:u.href+'/';
}
function paintRing(rect,glass){
 const b=['x','y','width','height'].map(k=>Number(rect.getAttribute(k)));
 const a=['x','y','width','height'].map(k=>Number(glass.getAttribute(k)));
 const path=([x,y,w,h])=>'M'+x+' '+y+'h'+w+'v'+h+'h'+(-w)+'Z';
 const ring=S('path',{d:path(b)+' '+path(a),'fill-rule':'evenodd'});
 for(const attr of rect.attributes)if(!['x','y','width','height'].includes(attr.name))ring.setAttribute(attr.name,attr.value);
 rect.replaceWith(ring);
}
// The actual displayed native SVG is frozen at the instant Download is
// tapped. Embed only our known same-origin room assets so Safari/Chrome can
// rasterise it without dropping the scenery or fabric swatches.
async function exportPhoto(source,wMm,hMm,scene,progress,meta={}){
 const copy=source.cloneNode(true);
 copy.querySelectorAll('[display="none"]').forEach(n=>n.remove());
 copy.querySelectorAll('title,desc').forEach(n=>n.remove());
 const images=[...copy.querySelectorAll('image[href]')],urls=new Map();
 async function embed(href){
  const u=new URL(href,location.href);
  if(u.origin!==location.origin||!/^\/static\/room-assets\/[a-z0-9-]+\.webp$/.test(u.pathname))throw new Error('The room photo contains an unavailable image.');
  if(!urls.has(u.href))urls.set(u.href,(async()=>{
   const r=await fetch(u.href,{credentials:'same-origin'});
   if(!r.ok)throw new Error('Could not load '+u.pathname.split('/').pop()+' (HTTP '+r.status+').');
   const blob=await r.blob();if(!blob.size||!blob.type.startsWith('image/'))throw new Error('Room asset was not an image.');
   return await new Promise((resolve,reject)=>{const read=new FileReader();read.onload=()=>resolve(read.result);read.onerror=()=>reject(Error('Could not read room image.'));read.readAsDataURL(blob);});
  })());
  return urls.get(u.href);
 }
 await Promise.all(images.map(async image=>image.setAttribute('href',await embed(image.getAttribute('href')))));
 const aspect=wMm/hMm,long=3200,width=Math.max(1,Math.round(long*Math.min(1,aspect))),height=Math.max(1,Math.round(long*Math.min(1,1/aspect)));
 copy.setAttribute('width',width);copy.setAttribute('height',height);
 copy.removeAttribute('style');copy.removeAttribute('role');copy.removeAttribute('aria-label');
 const raw=new XMLSerializer().serializeToString(copy);
 const xmlURL=URL.createObjectURL(new Blob([raw],{type:'image/svg+xml;charset=utf-8'}));
 try{
  const image=await new Promise((resolve,reject)=>{const img=new Image();img.onload=()=>resolve(img);img.onerror=()=>reject(Error('Room photo rendering failed.'));img.src=xmlURL;});
  const canvas=document.createElement('canvas'),paperW=Math.max(1800,width),photoX=Math.round((paperW-width)/2),
   pad=Math.round(paperW*.024),font=Math.round(paperW*.015),lineHeight=Math.round(font*1.42),headHeight=pad*2+Math.round(font*1.4);
  const ctx=canvas.getContext('2d',{alpha:false});if(!ctx)throw Error('Photo export is unavailable in this browser.');
  const num=v=>Number(v).toLocaleString('en-IN',{maximumFractionDigits:2});
  const pose=progress===0?'Closed':progress===1?'Fully open':Math.round(progress*100)+'% open';
  const rows=[
   'Width / length '+num(wMm)+' mm · Height '+num(hMm)+' mm'+(meta.qty?' · Quantity: '+num(meta.qty):''),
   'Finish: '+(meta.finish||'As selected')+' · '+(scene==='privacy'?'Private lounge':'Kitchen & dining')+' · '+pose,
   meta.glass?'Glass: '+meta.glass:'',
   meta.details||'',meta.weight||'Weight not available for this drawing',
   meta.visualNote||'',
   'Illustrative room visualisation · physical glass shade and transparency may vary.'
  ].filter(Boolean);
  function wrap(text){const lines=[];let line='';for(const word of String(text).split(/\s+/)){
    const next=line?line+' '+word:word;if(line&&ctx.measureText(next).width>paperW-pad*2){lines.push(line);line=word;}else line=next;
   }if(line)lines.push(line);return lines;}
  ctx.font=font+'px Arial, sans-serif';const lines=rows.flatMap(wrap);
  const footHeight=pad*2+lines.length*lineHeight,photoY=headHeight;
  canvas.width=paperW;canvas.height=headHeight+height+footHeight;
  ctx.fillStyle='#fff';ctx.fillRect(0,0,canvas.width,canvas.height);
  ctx.fillStyle='#14634f';ctx.fillRect(pad,pad*.6,Math.max(5,pad*.09),font*1.5);
  ctx.font='700 '+Math.round(font*1.35)+'px Arial, sans-serif';ctx.fillStyle='#17382e';
  ctx.fillText(String(meta.title||'Telescopic glass partition')+' · Room photo',pad*1.3,pad*.6+font*1.18);
  ctx.drawImage(image,photoX,photoY,width,height);
  // Embed the watermark in raster pixels across the photograph, not in a
  // removable SVG/text layer. Subtle repetition discourages simple cropping;
  // it is intentionally not represented as impossible to remove.
  ctx.save();ctx.beginPath();ctx.rect(photoX,photoY,width,height);ctx.clip();ctx.textAlign='center';ctx.textBaseline='middle';
  const basis=Math.min(width,height),small=Math.max(16,Math.round(basis*.052)),large=Math.max(28,Math.round(basis*.15));
  for(const fx of [.17,.5,.83])for(const fy of [.18,.5,.82]){
   if(fx===.5&&fy===.5)continue;
   ctx.save();ctx.translate(photoX+width*fx,photoY+height*fy);ctx.rotate(-Math.PI/9);ctx.font='700 '+small+'px Arial, sans-serif';
   ctx.lineWidth=Math.max(1,small*.045);ctx.strokeStyle='rgba(18,55,42,.15)';ctx.fillStyle='rgba(255,255,255,.18)';
   ctx.strokeText('WEOS',0,0);ctx.fillText('WEOS',0,0);ctx.restore();
  }
  ctx.save();ctx.translate(photoX+width/2,photoY+height/2);ctx.rotate(-Math.PI/9);ctx.font='700 '+large+'px Arial, sans-serif';
  ctx.lineWidth=Math.max(1,large*.035);ctx.strokeStyle='rgba(18,55,42,.17)';ctx.fillStyle='rgba(255,255,255,.20)';
  ctx.strokeText('WEOS',0,0);ctx.fillText('WEOS',0,0);ctx.restore();ctx.restore();
  ctx.strokeStyle='#c3d2ca';ctx.lineWidth=2;ctx.beginPath();ctx.moveTo(pad,headHeight+height+pad*.4);ctx.lineTo(paperW-pad,headHeight+height+pad*.4);ctx.stroke();
  ctx.font=font+'px Arial, sans-serif';ctx.fillStyle='#23353b';ctx.textBaseline='alphabetic';
  lines.forEach((line,i)=>ctx.fillText(line,pad,headHeight+height+pad+font+i*lineHeight));
  const jpeg=await new Promise((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(Error('Photo export returned an empty file.')),'image/jpeg',.95));
  const link=document.createElement('a'),download=URL.createObjectURL(jpeg);
  link.href=download;link.download='WEOS-room-'+wMm+'x'+hMm+'-'+scene+'-'+Math.round(progress*100)+'pct.jpg';
  document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(download),30000);
 }finally{URL.revokeObjectURL(xmlURL);}
}
function open(source,opts={}){
 const svg=svgSource(opts.closedSvg||source);
 svg.querySelectorAll('script,foreignObject,iframe,animate,animateTransform,animateMotion,a').forEach(x=>x.remove());
 for(const el of [svg,...svg.querySelectorAll('*')])for(const a of Array.from(el.attributes)){
  if(a.name.toLowerCase().startsWith('on')||((a.name==='href'||a.name.endsWith(':href'))&&!a.value.startsWith('#')))el.removeAttribute(a.name);
 }
 const [kind,origin,scale,zero,width,floor]=svg.getAttribute('data-sliding-demo').split(/\s+/);
 const s=Number(scale),x=Number(origin),yBottom=Number(floor),wMm=Number(opts.widthMm)||Number(width),hMm=Number(opts.heightMm);
 if(!(s>0&&wMm>0&&hMm>0&&Number.isFinite(x)&&Number.isFinite(yBottom)))throw new Error('Opening size unavailable.');
 const W=wMm*s,Hh=hMm*s,y=yBottom-Hh,base=baseURL(opts.sceneBase),serial='room-'+Math.random().toString(36).slice(2,12);
 svg.setAttribute('viewBox',[x,y,W,Hh].join(' '));svg.removeAttribute('width');svg.removeAttribute('height');svg.setAttribute('preserveAspectRatio','xMidYMid meet');
 svg.setAttribute('role','img');svg.setAttribute('aria-label','Room visualisation of actual telescopic design');svg.style.setProperty('--room-aspect',String(wMm/hMm));
 // Remove only CAD annotations, never leaf geometry, hardware or the track.
 svg.querySelectorAll('[data-partition-plan],text,[data-arrow],path[fill="#0b3d7a"],[data-dimension],[data-dim]').forEach(n=>n.remove());
 const defs=svg.querySelector('defs')||svg.insertBefore(S('defs'),svg.firstChild);
 const makeImage=(url,attrs={})=>S('image',{href:url,x,y,width:W,height:Hh,preserveAspectRatio:'xMidYMid slice',...attrs});
 const background=makeImage(base+'room-assets/kitchen.webp',{'data-room-scene':'1'});
 svg.insertBefore(background,defs.nextSibling);
 // Clip the product to the actual overall opening; the scene never moves.
 const clip=S('clipPath',{id:serial+'-opening'});clip.append(S('rect',{x,y,width:W,height:Hh}));defs.append(clip);
 const assembly=S('g',{'clip-path':'url(#'+serial+'-opening)','data-room-product':'1'});
 for(const child of [...svg.children])if(child!==defs&&child!==background&&child.localName!=='title')assembly.append(child);
 svg.append(assembly);
 const metal=finishes[normalize(opts.finish)];
 if(metal){
  const gradient=S('linearGradient',{id:serial+'-metal',x1:'0%',y1:'0%',x2:'100%',y2:'100%'});
  for(const [offset,colour] of [['0%',metal[0]],['45%',metal[1]],['100%',metal[2]]])gradient.append(S('stop',{offset,'stop-color':colour}));
  defs.append(gradient);
  for(const el of assembly.querySelectorAll('[data-profile-coat],[data-collar-angle],[data-track]'))if(el.hasAttribute('fill')&&el.getAttribute('fill')!=='none')el.setAttribute('fill','url(#'+serial+'-metal)');
  for(const el of assembly.querySelectorAll('[data-divider-metal]'))el.setAttribute('stroke',metal[2]);
 }
 // Restrained distortion layer in selected textured glazing, with the sampled
 // background kept fixed to the opening during each leaf's native translation.
 // The optical scenes are baked from our original room illustrations.
 // Mobile browsers no longer run turbulence or blur filters on every sash
 // during animation. The stable scene is sampled through the moving aperture.
 const flutes=S('pattern',{id:serial+'-rib',patternUnits:'userSpaceOnUse',width:Math.max(1.3,s*10),height:10});
 const ribW=Math.max(1.3,s*10);
 flutes.append(S('rect',{x:0,y:0,width:ribW*.31,height:10,fill:'#ffffff','fill-opacity':.24}),
   S('rect',{x:ribW*.7,y:0,width:ribW*.20,height:10,fill:'#293b45','fill-opacity':.18}));
 defs.append(flutes);
 let activeScene='kitchen';
 function sceneAsset(style){return base+'room-assets/'+activeScene+(style==='cloud'||style==='fluted'||style==='frosted'?'-'+style:'')+'.webp';}
 for(const [id,t] of Object.entries(SWATCH)){
  const size=Math.max(3,t.tile*s),p=S('pattern',{id:serial+'-'+id,patternUnits:'userSpaceOnUse',width:size,height:size,viewBox:(t.col*512+8)+' '+(t.row*512+8)+' 496 496',preserveAspectRatio:'none'});
  p.append(S('image',{href:base+'room-assets/fabric-atlas-'+t.atlas+'.webp',width:1024,height:1024,preserveAspectRatio:'none'}));defs.append(p);
 }
 function renderMaterial(p,style,tone,fabricId){
  const fabric=!!fabricId,isCloud=style==='cloud',isFluted=style==='fluted',frozen=style==='frosted';
  p.holder.setAttribute('display',!fabric&&(isCloud||isFluted||frozen)?'inline':'none');
  if(!fabric&&(isCloud||isFluted||frozen))p.optical.setAttribute('href',sceneAsset(style));
  p.rib.setAttribute('display',!fabric&&isFluted?'inline':'none');
  const shade=glassPalette[tone]||glassPalette.clear,baseOpacity=tone==='extra_clear'?.025:tone==='clear'?.08:tone==='black'?.60:.39;
  p.pane.setAttribute('fill',SWATCH[fabricId]?'url(#'+serial+'-'+fabricId+')':fabric?p.nativeFill:shade);
  p.pane.setAttribute('fill-opacity',String(fabric?(SWATCH[fabricId]?.opacity??.75):frozen?.56:isCloud?Math.max(.12,baseOpacity):isFluted?Math.max(.12,baseOpacity):baseOpacity));
  p.pane.setAttribute('data-room-glass-look',fabric?'fabric':style);
  p.pane.setAttribute('data-room-glass-tone',tone);
 }
 const panes=[],motion=new Map();
 const groups=[...assembly.querySelectorAll('[data-partition-panel]')];
 for(const group of groups){
  const children=[...group.children],frame=children.find(e=>e.localName==='rect'&&e.hasAttribute('data-profile-coat')),basePane=children.find(e=>e.localName==='rect'&&e.hasAttribute('data-glass-zone'));
  if(frame&&basePane)paintRing(frame,basePane);
  const defined=[...group.querySelectorAll('path[data-glass-zone]')];
  if(defined.length&&basePane)basePane.setAttribute('fill','none');
  const actual=defined.length?defined:(basePane?[basePane]:[]);
  const leaf=group.getAttribute('data-motion-leaf')?.split(/\s+/),id=leaf?.[0],delta=Number(leaf?.[3]||0)*s;
  if(id&&group.hasAttribute('data-motion-part'))motion.set(id,{delta,parts:[...assembly.querySelectorAll('[data-motion-part="'+id+'"]')],samples:[]});
  for(const pane of actual){
   const nativeFill=pane.getAttribute('fill')||'#ecf6fc',fabricId=pane.getAttribute('data-fabric-pattern'),fabric=pane.hasAttribute('data-fabric-glass');
   const colour=pane.getAttribute('data-glass-colour')||'clear',style=pane.getAttribute('data-glass-style')||'plain';
   const finish=pane.getAttribute('data-glass-finish')||'none';
   const next=pane.nextElementSibling,texture=style==='fluted'||style==='custom'||!!next?.hasAttribute('data-zone-texture');
   const frosted=style==='frosted'||colour==='frosted'||(['#d7e0e4','#d4e9ec'].includes(nativeFill.toLowerCase())&&!texture);
   const originalStyle=style==='cloud'?'cloud':frosted?'frosted':texture?'fluted':'clear';
   const originalTone=finish==='extra_clear'&&colour==='clear'?'extra_clear':colour;
   const cid=serial+'-pane-'+(panes.length+1),mask=S('clipPath',{id:cid}),shape=pane.cloneNode();
   for(const attr of [...shape.attributes])if(!['d','x','y','width','height','rx','ry','fill-rule'].includes(attr.name))shape.removeAttribute(attr.name);
   mask.append(shape);defs.append(mask);
   const holder=S('g',{'clip-path':'url(#'+cid+')','data-room-refraction':'1'});
   const optical=makeImage(base+'room-assets/kitchen.webp',{'data-room-scene':'1'});
   holder.append(optical);pane.before(holder);motion.get(id)?.samples.push({holder,optical});
   const rib=pane.cloneNode();for(const attr of [...rib.attributes])if(!['d','x','y','width','height','rx','ry','fill-rule'].includes(attr.name))rib.removeAttribute(attr.name);
   rib.setAttribute('fill','url(#'+serial+'-rib)');rib.setAttribute('pointer-events','none');rib.setAttribute('data-room-ribs','1');pane.after(rib);
   if(next?.hasAttribute('data-zone-texture'))next.setAttribute('display','none');
   const state={pane,holder,optical,rib,nativeFill,originalStyle,originalTone,fabric,fabricId,zone:pane.getAttribute('data-glass-zone')||''};panes.push(state);
   renderMaterial(state,originalStyle,originalTone,fabric?fabricId||'existing':null);

  }
 }
 // Decorative outlines from the CAD drawing stay crisp, but avoid dimension strokes.
 assembly.querySelectorAll('[data-zone-texture]').forEach(e=>e.setAttribute('stroke-opacity','.68'));
 let dialog=document.querySelector('dialog.weos-room-view');if(dialog?.open)dialog.close();dialog?.remove();
 dialog=H('dialog',{class:'weos-room-view','aria-label':'Interactive room view'});
 const header=H('header');header.append(H('strong',{},'Room view · '+wMm+' × '+hMm+' mm'));
 const close=H('button',{type:'button','aria-label':'Close room view'},'×');
 const actions=H('div',{class:'weos-room-header-actions'});
 const photo=H('button',{type:'button','data-room-photo':'1','aria-label':'Download room photo'},'Download photo');
 if(opts.allowExport===true)actions.append(photo);actions.append(close);header.append(actions);
 const controls=H('div',{class:'weos-room-controls'});
 const scene=H('select',{'aria-label':'Interior scene'});scene.append(new Option('Kitchen & dining','kitchen'),new Option('Private lounge','privacy'));
 const sceneLabel=H('label',{},'Scene ');sceneLabel.append(scene);
 const play=H('button',{type:'button','data-room-play':'1'},'Slide open');
 const range=H('input',{type:'range',min:0,max:100,value:0,'aria-label':'Opening amount'});
 const amount=H('span',{class:'weos-room-label'},'Closed');
 controls.append(sceneLabel,play,range,amount);
 const sampleControls=H('div',{class:'weos-room-controls weos-room-sample'});
 const sample=H('select',{'aria-label':'Fabric visual sample'});sample.append(new Option('As selected in design',''),...Object.entries(SWATCH).map(([k,v])=>new Option(v.label,k)));
 const target=H('select',{'aria-label':'Fabric sample region'});target.append(new Option('All glass zones','all'),new Option('Pattern zone A','A'),new Option('Pattern zone B','B'));
 const sl=H('label',{},'Preview sample ');sl.append(sample);const tl=H('label',{},'Apply to ');tl.append(target);sampleControls.append(sl,tl,H('span',{class:'weos-room-label'},'Visual comparison only'));
 const glassDetails=H('details',{class:'weos-room-glass-options'});
 glassDetails.append(H('summary',{},'Compare glass appearance'));
 const glassControls=H('div',{class:'weos-room-controls'});
 const glassStyle=H('select',{'aria-label':'Glass optical style'});glassStyle.append(new Option('As selected',''),new Option('Clear smooth glass','clear'),new Option('Vertical fluted glass','fluted'),new Option('Cloud / hammered glass','cloud'));
 const glassTone=H('select',{'aria-label':'Glass tint'});glassTone.append(new Option('As selected',''),new Option('Clear','clear'),new Option('Extra clear','extra_clear'),new Option('Grey','grey'),new Option('Brown','brown'));
 const glassTarget=H('select',{'aria-label':'Glass comparison region'});glassTarget.append(new Option('All glass zones','all'),new Option('Pattern zone A','A'),new Option('Pattern zone B','B'));
 const label=(t,el)=>{const l=H('label',{},t+' ');l.append(el);return l;};
 glassControls.append(label('Style',glassStyle),label('Colour',glassTone),label('Apply to',glassTarget),
  H('span',{class:'weos-room-label'},'Appearance only · select catalogue glass to calculate its price'));
 glassDetails.append(glassControls);
 const stage=H('div',{class:'weos-room-stage'});stage.append(svg);
 const note=H('footer',{},'Illustrative interior and sample-inspired texture. Actual shade, pattern scale and light transmission vary; verify physical glass before order. CAD, dimensions, prices and cutting data remain unchanged.');
 const exportStatus=H('p',{class:'weos-room-export-status',role:'status'});exportStatus.hidden=true;
 dialog.append(header,controls,stage,glassDetails,sampleControls,exportStatus,note);document.body.append(dialog);
 let progress=opts.initialOpen?1:0,raf=0,destination=progress,lastUI=0;
 function setProgress(t,forceUI=false){
  progress=clamp(t);
  for(const m of motion.values()){const dx=m.delta*progress;
   for(const part of m.parts){
    part.setAttribute('transform','translate('+dx+' 0)');
    if(forceUI)part.setAttribute('data-room-travel',String(dx));
   }
   // The optical background remains fixed in room coordinates even though
   // its clipping mask travels with the sash. Hidden optical layers do not
   // incur per-frame transform updates.
   for(const item of m.samples)if(item.holder.getAttribute('display')!=='none')
    item.optical.setAttribute('transform','translate('+(-dx)+' 0)');
  }
  const now=performance.now();
  if(forceUI||now-lastUI>=80){
   lastUI=now;const pct=String(Math.round(progress*100));if(range.value!==pct)range.value=pct;
   const label=progress===0?'Closed':progress===1?'Fully open':pct+'% open';
   if(amount.textContent!==label)amount.textContent=label;
  }
 }
 function animate(end){
  cancelAnimationFrame(raf);destination=end;play.textContent=end===1?'Slide closed':'Slide open';
  const from=progress,started=performance.now(),duration=matchMedia('(prefers-reduced-motion: reduce)').matches?0:
     1900*Math.max(.28,Math.abs(end-from));
  const frame=now=>{
   const t=duration?clamp((now-started)/duration):1;
   // Quintic smoothstep has zero velocity and acceleration at both ends.
   // This is a visual soft-close/soft-open, not a hardware specification.
   const eased=t*t*t*(t*(6*t-15)+10);
   setProgress(from+(end-from)*eased,t===1);
   if(t<1)raf=requestAnimationFrame(frame);else raf=0;
  };
  raf=requestAnimationFrame(frame);
 }
 scene.addEventListener('change',()=>{
  activeScene=scene.value==='privacy'?'privacy':'kitchen';
  background.setAttribute('href',sceneAsset('clear'));sampleView();
 });
 function sampleView(){for(const p of panes){
  const glassOverride=(glassStyle.value||glassTone.value)&&(glassTarget.value==='all'||p.zone.endsWith(glassTarget.value));
  const fabricOverride=SWATCH[sample.value]&&(target.value==='all'||p.zone.endsWith(target.value));
  // Glass and fabric may occupy different adjacent zones. Explicit material
  // selection wins only in the selected preview region, never in the quote.
  const chosenFabric=fabricOverride?sample.value:glassOverride?null:p.fabric?p.fabricId||'existing':null;
  const style=glassOverride?(glassStyle.value||p.originalStyle):p.originalStyle;
  const tone=glassOverride?(glassTone.value||p.originalTone):p.originalTone;
  renderMaterial(p,style,tone,chosenFabric);
 }setProgress(progress,true);}
 for(const el of [sample,target,glassStyle,glassTone,glassTarget])el.addEventListener('change',sampleView);
 photo.addEventListener('click',async()=>{
  if(photo.disabled)return;photo.disabled=true;exportStatus.hidden=false;exportStatus.textContent='Preparing room photo…';
  const visual=[glassStyle.value?glassStyle.selectedOptions[0].textContent:'',glassTone.value?glassTone.selectedOptions[0].textContent:'',sample.value?SWATCH[sample.value]?.label:''].filter(Boolean);
  try{await exportPhoto(svg,wMm,hMm,activeScene,progress,{...opts.exportMeta,finish:String(opts.finish||'').replaceAll('_',' '),visualNote:visual.length?'Visual comparisons: '+visual.join(' · ')+' (quote selections unchanged)':''});exportStatus.textContent='HD room photo ready.';}
  catch(e){exportStatus.textContent=e.message||'Room photo could not be downloaded.';}finally{photo.disabled=false;}
 });
 play.addEventListener('click',()=>animate(destination===1?0:1));range.addEventListener('input',()=>{cancelAnimationFrame(raf);raf=0;setProgress(Number(range.value)/100,true);destination=progress>.5?1:0;play.textContent=destination?'Slide closed':'Slide open';});
 const cleanup=()=>{cancelAnimationFrame(raf);document.documentElement.classList.remove('weos-room-open');dialog.remove();};
 close.addEventListener('click',()=>dialog.close());dialog.addEventListener('close',cleanup,{once:true});
 document.documentElement.classList.add('weos-room-open');dialog.showModal();setProgress(progress,true);play.textContent=destination?'Slide closed':'Slide open';return {dialog,panelCount:groups.length};
}
window.WeosRoomPreview={open,swatches:Object.keys(SWATCH)};
})();
