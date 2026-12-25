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
const glassPalette={clear:'#d6eef1',grey:'#78838b',brown:'#aa8065',black:'#242a30',blue:'#77a9ce',green:'#80ad8c',bronze:'#b68964',white:'#f0f0eb',frosted:'#e4e8e6'};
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
 const ripple=S('filter',{id:serial+'-ripple',x:'-10%',y:'-10%',width:'120%',height:'120%'});
 ripple.append(S('feTurbulence',{type:'fractalNoise',baseFrequency:'.14 .009',numOctaves:1,result:'noise'}),S('feDisplacementMap',{in:'SourceGraphic',in2:'noise',scale:2.8,xChannelSelector:'R',yChannelSelector:'G'}));
 const frost=S('filter',{id:serial+'-frost'});frost.append(S('feGaussianBlur',{stdDeviation:2.5}));
 defs.append(ripple,frost);
 for(const [id,t] of Object.entries(SWATCH)){
  const size=Math.max(3,t.tile*s),p=S('pattern',{id:serial+'-'+id,patternUnits:'userSpaceOnUse',width:size,height:size,viewBox:(t.col*512+8)+' '+(t.row*512+8)+' 496 496',preserveAspectRatio:'none'});
  p.append(S('image',{href:base+'room-assets/fabric-atlas-'+t.atlas+'.webp',width:1024,height:1024,preserveAspectRatio:'none'}));defs.append(p);
 }
 const panes=[],motion=new Map(),sceneSamples=[];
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
   const colour=pane.getAttribute('data-glass-colour')||'',style=pane.getAttribute('data-glass-style')||'';
   const fill=fabric?nativeFill:(glassPalette[colour]||nativeFill);
   const next=pane.nextElementSibling,texture=style==='fluted'||style==='custom'||!!next?.hasAttribute('data-zone-texture');
   const frosted=style==='frosted'||colour==='frosted'||(['#d7e0e4','#d4e9ec'].includes(nativeFill.toLowerCase())&&!texture);
   const clear=colour==='clear'||(!colour&&['#ecf6fc','#e9f5fb','#f3f8fb'].includes(nativeFill.toLowerCase()));
   const opacity=fabric?(SWATCH[fabricId]?.opacity??.75):frosted?.55:colour==='black'?.62:texture?.28:clear?.09:.43;
   const state={pane,fill,opacity,fabricId,texture,zone:pane.getAttribute('data-glass-zone')||''};panes.push(state);
   if(!fabric&&(texture||frosted)){
    const cid=serial+'-pane-'+panes.length,mask=S('clipPath',{id:cid}),shape=pane.cloneNode();
    for(const attr of [...shape.attributes])if(!['d','x','y','width','height','rx','ry','fill-rule'].includes(attr.name))shape.removeAttribute(attr.name);
    mask.append(shape);defs.append(mask);
    const holder=S('g',{'clip-path':'url(#'+cid+')','data-room-refraction':'1'});
    const optical=makeImage(base+'room-assets/kitchen.webp',{filter:'url(#'+serial+(frosted?'-frost':'-ripple')+')','data-room-scene':'1'});
    holder.append(optical);pane.before(holder);sceneSamples.push(optical);
    motion.get(id)?.samples.push(optical);
   }
   pane.setAttribute('fill',fill);pane.setAttribute('fill-opacity',String(opacity));
   if(SWATCH[fabricId])pane.setAttribute('fill','url(#'+serial+'-'+fabricId+')');
  }
 }
 // Decorative outlines from the CAD drawing stay crisp, but avoid dimension strokes.
 assembly.querySelectorAll('[data-zone-texture]').forEach(e=>e.setAttribute('stroke-opacity','.68'));
 let dialog=document.querySelector('dialog.weos-room-view');if(dialog?.open)dialog.close();dialog?.remove();
 dialog=H('dialog',{class:'weos-room-view','aria-label':'Interactive room view'});
 const header=H('header');header.append(H('strong',{},'Room view · '+wMm+' × '+hMm+' mm'));
 const close=H('button',{type:'button','aria-label':'Close room view'},'×');header.append(close);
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
 const stage=H('div',{class:'weos-room-stage'});stage.append(svg);
 const note=H('footer',{},'Illustrative interior and sample-inspired texture. Actual shade, pattern scale and light transmission vary; verify physical glass before order. CAD, dimensions, prices and cutting data remain unchanged.');
 dialog.append(header,controls,stage,sampleControls,note);document.body.append(dialog);
 let progress=opts.initialOpen?1:0,raf=0;
 function setProgress(t){
  progress=clamp(t);
  for(const m of motion.values()){const dx=m.delta*progress;
   for(const part of m.parts){part.setAttribute('transform','translate('+dx+' 0)');part.setAttribute('data-room-travel',String(dx));}
   for(const img of m.samples)img.setAttribute('transform','translate('+(-dx)+' 0)');
  }
  range.value=String(Math.round(progress*100));amount.textContent=progress===0?'Closed':progress===1?'Fully open':Math.round(progress*100)+'% open';
  play.textContent=progress>.5?'Slide closed':'Slide open';
 }
 function animate(end){cancelAnimationFrame(raf);const from=progress,started=performance.now(),duration=matchMedia('(prefers-reduced-motion: reduce)').matches?0:1000*Math.max(.2,Math.abs(end-from));
  const frame=now=>{let t=duration?clamp((now-started)/duration):1;const eased=t<.5?2*t*t:1-Math.pow(-2*t+2,2)/2;setProgress(from+(end-from)*eased);if(t<1)raf=requestAnimationFrame(frame);};raf=requestAnimationFrame(frame);}
 scene.addEventListener('change',()=>{const url=base+'room-assets/'+scene.value+'.webp';background.setAttribute('href',url);for(const img of sceneSamples)img.setAttribute('href',url);});
 function sampleView(){for(const p of panes){
  const chosen=SWATCH[sample.value]&&(target.value==='all'||p.zone.endsWith(target.value))?sample.value:p.fabricId;
  p.pane.setAttribute('fill',SWATCH[chosen]?'url(#'+serial+'-'+chosen+')':p.fill);
  p.pane.setAttribute('fill-opacity',String(SWATCH[chosen]?.opacity??p.opacity));
 }}
 sample.addEventListener('change',sampleView);target.addEventListener('change',sampleView);
 play.addEventListener('click',()=>animate(progress>.5?0:1));range.addEventListener('input',()=>{cancelAnimationFrame(raf);setProgress(Number(range.value)/100)});
 const cleanup=()=>{cancelAnimationFrame(raf);document.documentElement.classList.remove('weos-room-open');dialog.remove();};
 close.addEventListener('click',()=>dialog.close());dialog.addEventListener('close',cleanup,{once:true});
 document.documentElement.classList.add('weos-room-open');dialog.showModal();setProgress(progress);return {dialog,panelCount:groups.length};
}
window.WeosRoomPreview={open,swatches:Object.keys(SWATCH)};
})();
