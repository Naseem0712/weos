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
// Layout in logical pixels before allocating the canvas. Keep a high-resolution
// vector render, but respect mobile canvas dimension and total pixel limits.
function roomOpeningBounds(x,y,w,h){
 if(![x,y,w,h].every(Number.isFinite)||w<=0||h<=0)throw Error('Invalid opening geometry.');
 const reveal=Math.max(4,Math.min(w,h)*.055);
 return {x:x-reveal,y:y-reveal,width:w+2*reveal,height:h+2*reveal,reveal};
}
function roomPhotoLayout(aspect,wMm,hMm,scene,progress,meta,measure){
 if(!(Number.isFinite(aspect)&&aspect>0))throw Error('Invalid room proportions.');
 const long=3800,width=Math.max(1,Math.round(long*Math.min(1,aspect))),height=Math.max(1,Math.round(long*Math.min(1,1/aspect)));
 // White paper gutters are kept outside the complete scene, not cropped
 // from the native opening. Use equal left/right edges and at least 6%
 // of the sheet on each side, matching the vertical breathing room.
 let paperW=Math.max(2048,Math.ceil(width/.88));
 if((paperW-width)%2)paperW++;
 const pad=Math.floor(paperW*.06),
  font=Math.max(36,Math.round(paperW*.018)),rowHeight=Math.ceil(font*1.34),titleFont=Math.round(font*1.55),
  maxWidth=paperW-2*pad,labelColumn=Math.ceil(maxWidth*.29),valueWidth=maxWidth-labelColumn;
 const num=v=>Number(v).toLocaleString('en-IN',{maximumFractionDigits:2});
 const qty=Number(meta.qty)>0?Number(meta.qty):1;
 const area=Number(meta.areaSqft)>0?Number(meta.areaSqft):wMm*hMm/(304.8**2);
 const pose=progress===0?'Closed':progress===1?'Fully open':Math.round(progress*100)+'% open';
 const wrap=(value,size,bold=false,limit=maxWidth)=>{
  const lines=[];let line='';
  for(const word of String(value||'').split(/\s+/).filter(Boolean)){
   const next=line?line+' '+word:word;
   if(measure(next,size,bold)<=limit){line=next;continue;}
   if(line){lines.push(line);line='';}
   // Even an unusually long material/model code cannot clip.
   for(const ch of word){if(line&&measure(line+ch,size,bold)>limit){lines.push(line);line='';}line+=ch;}
  }
  if(line)lines.push(line);return lines;
 };
 const title=wrap(meta.title||'Telescopic glass partition',titleFont,true);
 const summary=wrap(num(wMm)+' × '+num(hMm)+' mm  ·  '+num(area)+' sq.ft / opening  ·  Qty '+num(qty),font,true);
 const rows=[
  ['Configuration',meta.configuration],
  ['Profile',meta.profile],
  ['Glass',meta.glass],
  ['Finish',meta.finish||'As selected'],
  ['Hardware / track',meta.hardware],
  ['Area and quantity',num(area*qty)+' sq.ft total · '+num(qty)+(qty===1?' opening':' openings')],
  ['Weight',meta.weight||'Weight not available for this drawing'],
  ['Scene / position',(scene==='privacy'?'Private lounge':'Kitchen & dining')+' · '+pose],
  ['Additional specifications',meta.details],
  ['Preview-only comparison',meta.visualNote],
 ].filter(([,v])=>String(v||'').trim()).map(([label,value])=>({label,lines:wrap(value,font,false,valueWidth)}));
 const note=wrap('Illustrative room visualisation. Confirm physical shade, glass specification and fabrication details before ordering.',Math.round(font*.88));
 const headerH=pad+Math.round(font*.95)+title.length*Math.ceil(titleFont*1.20)+summary.length*rowHeight+pad;
 const photoY=headerH,photoX=(paperW-width)/2,footerY=photoY+height+pad;
 const sectionHeight=Math.ceil(font*1.55),rowGap=Math.ceil(font*.45);
 const footH=sectionHeight+rows.reduce((h,r)=>h+r.lines.length*rowHeight+rowGap,0)+note.length*rowHeight+pad;
 const paperH=footerY+footH;
 // HD output with a strict 14-megapixel allocation budget; portrait sheets may
 // extend to 4800px so the specification footer does not shrink the product.
 const factor=Math.min(1,4800/Math.max(paperW,paperH),Math.sqrt(14*1024*1024/(paperW*paperH)));
 return {width,height,paperW,paperH,pad,font,rowHeight,titleFont,headerH,photoX,photoY,footerY,title,summary,rows,note,sectionHeight,labelColumn,valueWidth,rowGap,factor};
}
async function exportPhoto(source,wMm,hMm,scene,progress,meta={}){
 const copy=source.cloneNode(true);
 copy.querySelectorAll('[display="none"]').forEach(n=>n.remove());
 copy.querySelectorAll('title,desc,[data-room-slide-hint],[data-motion-direction]').forEach(n=>n.remove());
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
 const [, ,vw,vh]=arr(copy.getAttribute('viewBox')),aspect=vw/vh;
 const canvas=document.createElement('canvas'),ctx=canvas.getContext('2d',{alpha:false});
 if(!ctx)throw Error('Photo export is unavailable in this browser.');
 const fontStyle=(size,bold=false)=>(bold?'700 ':'')+size+'px Arial, sans-serif';
 const layout=roomPhotoLayout(aspect,wMm,hMm,scene,progress,meta,(text,size,bold)=>{ctx.font=fontStyle(size,bold);return ctx.measureText(text).width;});
 const {width,height,paperW,paperH,pad,font,rowHeight,titleFont,photoX,photoY,footerY,title,summary,rows,note,sectionHeight,labelColumn,valueWidth,rowGap,factor}=layout;
 // Rasterise the native vector at final device-independent photo resolution.
 copy.setAttribute('width',Math.ceil(width*factor));copy.setAttribute('height',Math.ceil(height*factor));
 copy.removeAttribute('style');copy.removeAttribute('role');copy.removeAttribute('aria-label');
 const raw=new XMLSerializer().serializeToString(copy);
 const xmlURL=URL.createObjectURL(new Blob([raw],{type:'image/svg+xml;charset=utf-8'}));
 try{
  const image=await new Promise((resolve,reject)=>{const img=new Image();img.onload=()=>resolve(img);img.onerror=()=>reject(Error('Room photo rendering failed.'));img.src=xmlURL;});
  canvas.width=Math.ceil(paperW*factor);canvas.height=Math.ceil(paperH*factor);
  ctx.scale(factor,factor);ctx.imageSmoothingEnabled=true;ctx.imageSmoothingQuality='high';
  ctx.fillStyle='#fff';ctx.fillRect(0,0,paperW+1,paperH+1);
  ctx.textBaseline='top';
  function txt(value,x,y,size,bold,colour){ctx.font=fontStyle(size,bold);ctx.fillStyle=colour;ctx.fillText(value,x,y);}
  let top=pad;
  txt('WEOS  |  DESIGN VISUAL',pad,top,Math.round(font*.74),true,'#14634f');
  top+=Math.round(font*.95);
  for(const line of title){txt(line,pad,top,titleFont,true,'#17382e');top+=Math.ceil(titleFont*1.20);}
  for(const line of summary){txt(line,pad,top,font,true,'#23353b');top+=rowHeight;}
  ctx.drawImage(image,photoX,photoY,width,height);
  // Raster watermarks remain part of the delivered pixels, only over the photo.
  ctx.save();ctx.beginPath();ctx.rect(photoX,photoY,width,height);ctx.clip();ctx.textAlign='center';ctx.textBaseline='middle';
  const basis=Math.min(width,height),small=Math.max(16,Math.round(basis*.052)),large=Math.max(28,Math.round(basis*.15));
  for(const fx of [.17,.5,.83])for(const fy of [.18,.5,.82]){
   if(fx===.5&&fy===.5)continue;
   ctx.save();ctx.translate(photoX+width*fx,photoY+height*fy);ctx.rotate(-Math.PI/9);ctx.font=fontStyle(small,true);
   ctx.lineWidth=Math.max(1,small*.045);ctx.strokeStyle='rgba(18,55,42,.15)';ctx.fillStyle='rgba(255,255,255,.18)';
   ctx.strokeText('WEOS',0,0);ctx.fillText('WEOS',0,0);ctx.restore();
  }
  ctx.save();ctx.translate(photoX+width/2,photoY+height/2);ctx.rotate(-Math.PI/9);ctx.font=fontStyle(large,true);
  ctx.lineWidth=Math.max(1,large*.035);ctx.strokeStyle='rgba(18,55,42,.17)';ctx.fillStyle='rgba(255,255,255,.20)';
  ctx.strokeText('WEOS',0,0);ctx.fillText('WEOS',0,0);ctx.restore();ctx.restore();
  ctx.strokeStyle='#c3d2ca';ctx.lineWidth=2;ctx.beginPath();ctx.moveTo(pad,footerY-pad*.38);ctx.lineTo(paperW-pad,footerY-pad*.38);ctx.stroke();
  txt('PRODUCT SPECIFICATIONS',pad,footerY,Math.round(font*1.05),true,'#14634f');
  let y=footerY+sectionHeight;
  for(const row of rows){
   txt(row.label.toUpperCase(),pad,y+Math.round(font*.08),Math.round(font*.72),true,'#536658');
   for(const line of row.lines){txt(line,pad+labelColumn,y,font,false,'#23353b');y+=rowHeight;}
   y+=rowGap;
  }
  for(const line of note){txt(line,pad,y,Math.round(font*.88),false,'#636a66');y+=rowHeight;}
  const jpeg=await new Promise((resolve,reject)=>canvas.toBlob(b=>b?resolve(b):reject(Error('Photo export returned an empty file.')),'image/jpeg',.98));
  const link=document.createElement('a'),download=URL.createObjectURL(jpeg);
  link.href=download;link.download='WEOS-room-'+wMm+'x'+hMm+'-'+scene+'-'+Math.round(progress*100)+'pct.jpg';
  document.body.append(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(download),30000);
 }finally{URL.revokeObjectURL(xmlURL);}
}
function open(source,opts={}){
 const svg=svgSource(opts.closedSvg||source);
 svg.querySelectorAll('script,foreignObject,iframe,animate,animateTransform,animateMotion,a,[data-motion-direction],[data-room-slide-hint]').forEach(x=>x.remove());
 for(const el of [svg,...svg.querySelectorAll('*')])for(const a of Array.from(el.attributes)){
  if(a.name.toLowerCase().startsWith('on')||((a.name==='href'||a.name.endsWith(':href'))&&!a.value.startsWith('#')))el.removeAttribute(a.name);
 }
 const [kind,origin,scale,zero,width,floor]=svg.getAttribute('data-sliding-demo').split(/\s+/);
 const s=Number(scale),x=Number(origin),yBottom=Number(floor),wMm=Number(opts.widthMm)||Number(width),hMm=Number(opts.heightMm);
 if(!(s>0&&wMm>0&&hMm>0&&Number.isFinite(x)&&Number.isFinite(yBottom)))throw new Error('Opening size unavailable.');
 const W=wMm*s,Hh=hMm*s,y=yBottom-Hh,base=baseURL(opts.sceneBase),serial='room-'+Math.random().toString(36).slice(2,12);
 // Show a narrow surrounding wall/reveal. The full native outlines and
 // fitted hardware now have breathing room instead of ending on the crop.
 const {x:vx,y:vy,width:VW,height:VH}=roomOpeningBounds(x,y,W,Hh);
 svg.setAttribute('viewBox',[vx,vy,VW,VH].join(' '));svg.removeAttribute('width');svg.removeAttribute('height');svg.setAttribute('preserveAspectRatio','xMidYMid meet');
 svg.setAttribute('role','button');svg.setAttribute('tabindex','0');svg.setAttribute('aria-label','Room visualisation: tap the doors to slide open');svg.style.setProperty('--room-aspect',String(VW/VH));
 // All CAD dimensions must disappear, including native shower and marked
 // fabrication axes; their former clipping must not hide product strokes.
 svg.querySelectorAll('[data-partition-plan],text,[data-arrow],path[fill="#0b3d7a"],[data-dimension],[data-dim],[data-shower-dimension],[data-cad-dimension]').forEach(n=>n.remove());
 const defs=svg.querySelector('defs')||svg.insertBefore(S('defs'),svg.firstChild);
 const nativeChildren=[...svg.children].filter(child=>child!==defs&&child.localName!=='title');
 const makeImage=(url,attrs={})=>S('image',{href:url,x,y,width:W,height:Hh,preserveAspectRatio:'xMidYMid slice',...attrs});
 const wall=S('rect',{x:vx,y:vy,width:VW,height:VH,fill:'#e9e4da','data-room-surround':'1'});
 const background=makeImage(base+'room-assets/kitchen.webp',{'data-room-scene':'1'});
 svg.append(wall,background);
 // No global opening crop: the isolated glass optical masks remain clipped
 // to their panes; the true metal outlines, rollers and brackets stay intact.
 const assembly=S('g',{'data-room-product':'1'});
 for(const child of nativeChildren)assembly.append(child);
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
  if(id&&group.hasAttribute('data-motion-part')){
   const [a,b]=[Number(leaf[1]),Number(leaf[2])], span=(b-a)*s;
   const cx=x+(a+b)*s/2, cy=y+Math.min(Hh*.16,Math.max(10,span*.22));
   const len=Math.min(span*.29,VW*.060), head=len*.25;
   const hint=S('g',{'data-room-slide-hint':id,'pointer-events':'none','aria-hidden':'true'});
   const end=cx+len/2;
   const arrow=S('path',{d:`M${cx-len/2} ${cy}H${end}M${end-head} ${cy-head}L${end} ${cy}L${end-head} ${cy+head}`,fill:'none',stroke:'#16483b','stroke-width':Math.max(.7,len*.065),'stroke-linecap':'round','stroke-linejoin':'round'});
   arrow.style.transformBox='fill-box';arrow.style.transformOrigin='center';
   arrow.style.transform=delta<0?'scaleX(-1)':'scaleX(1)';
   arrow.style.transition=matchMedia('(prefers-reduced-motion: reduce)').matches?'none':'transform 240ms ease-in-out';
   hint.style.transition=matchMedia('(prefers-reduced-motion: reduce)').matches?'none':'opacity 180ms ease';
   hint.append(arrow);
   motion.set(id,{delta,parts:[...assembly.querySelectorAll('[data-motion-part="'+id+'"]')],samples:[],hint,arrow,cx,cy,len,head});
  }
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
 for(const m of motion.values())if(Math.abs(m.delta)>.001)svg.append(m.hint);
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
 const range=H('input',{type:'range',min:0,max:100,value:0,'aria-label':'Opening amount'});
 const amount=H('span',{class:'weos-room-label'},'Closed');
 controls.append(sceneLabel,range,amount);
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
 let progress=opts.initialOpen?1:0,raf=0,destination=progress,lastUI=0,travelDirection=0;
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
   m.hint.setAttribute('transform','translate('+dx+' 0)');
   for(const item of m.samples)if(item.holder.getAttribute('display')!=='none')
    item.optical.setAttribute('transform','translate('+(-dx)+' 0)');
  }
  updateDirectionHints();
  const now=performance.now();
  if(forceUI||now-lastUI>=80){
   lastUI=now;const pct=String(Math.round(progress*100));if(range.value!==pct)range.value=pct;
   const label=progress===0?'Closed':progress===1?'Fully open':pct+'% open';
   if(amount.textContent!==label)amount.textContent=label;
  }
 }
 function updateDirectionHints(){
  const seen=[];
  const closing=destination===1;
  const pressed=String(closing);
  if(svg.getAttribute('aria-pressed')!==pressed){svg.setAttribute('aria-label','Room visualisation: tap the doors to slide '+(closing?'closed':'open'));svg.setAttribute('aria-pressed',pressed);}
  for(const m of motion.values()){
   const dir=Math.sign(m.delta)*(travelDirection||(closing?-1:1)), center=m.cx+m.delta*progress;
   // Stacked doors can share one visible arrow; do not muddy the preview.
   const duplicate=seen.some(v=>Math.abs(v-center)<m.len*.65);
   m.hint.style.opacity=duplicate?'0':'1';
   if(!duplicate)seen.push(center);
   const side=dir<0?'left':'right';if(m.hint.getAttribute('data-slide-direction')===side)continue;
   m.arrow.style.transform=dir<0?'scaleX(-1)':'scaleX(1)';
   m.hint.setAttribute('data-slide-direction',side);
  }
 }
 function animate(end){
  cancelAnimationFrame(raf);destination=end;travelDirection=Math.sign(end-progress);updateDirectionHints();
  const from=progress,started=performance.now(),duration=matchMedia('(prefers-reduced-motion: reduce)').matches?0:
     1900*Math.max(.28,Math.abs(end-from));
  const frame=now=>{
   const t=duration?clamp((now-started)/duration):1;
   // Quintic smoothstep has zero velocity and acceleration at both ends.
   // This is a visual soft-close/soft-open, not a hardware specification.
   const eased=t*t*t*(t*(6*t-15)+10);
   setProgress(from+(end-from)*eased,t===1);
   if(t<1)raf=requestAnimationFrame(frame);else {raf=0;travelDirection=0;updateDirectionHints();}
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
  const visual=[];
  if(glassStyle.value||glassTone.value)visual.push([glassStyle.value?glassStyle.selectedOptions[0].textContent:'',glassTone.value?glassTone.selectedOptions[0].textContent:'',glassTarget.selectedOptions[0].textContent].filter(Boolean).join(' · '));
  if(sample.value)visual.push((SWATCH[sample.value]?.label||'Fabric')+' · '+target.selectedOptions[0].textContent);
  try{await exportPhoto(svg,wMm,hMm,activeScene,progress,{...opts.exportMeta,finish:String(opts.finish||'').replaceAll('_',' '),visualNote:visual.length?visual.join(' / ')+' (actual quote selections unchanged)':''});exportStatus.textContent='HD room photo ready.';}
  catch(e){exportStatus.textContent=e.message||'Room photo could not be downloaded.';}finally{photo.disabled=false;}
 });
 const toggleDoors=()=>animate(destination===1?0:1);
 svg.addEventListener('click',toggleDoors);
 svg.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();toggleDoors();}});
 range.addEventListener('input',()=>{cancelAnimationFrame(raf);raf=0;const p=Number(range.value)/100;travelDirection=Math.sign(p-progress)||travelDirection;destination=p>.5?1:0;setProgress(p,true);});
 range.addEventListener('change',()=>{travelDirection=0;updateDirectionHints();});
 const cleanup=()=>{cancelAnimationFrame(raf);document.documentElement.classList.remove('weos-room-open');dialog.remove();};
 close.addEventListener('click',()=>dialog.close());dialog.addEventListener('close',cleanup,{once:true});
 document.documentElement.classList.add('weos-room-open');dialog.showModal();setProgress(progress,true);return {dialog,panelCount:groups.length};
}
window.WeosRoomPreview={open,swatches:Object.keys(SWATCH)};
})();
