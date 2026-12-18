// Preview only: all travel comes from the SVG drawing's physical bounds.
(function (root) {
  'use strict';
  const part = '[data-motion-part]';
  const ns = 'http://www.w3.org/2000/svg';
  let revealSerial = 0;
  let clipSerial = 0;

  function gaps(leaves, offsets, l, r) {
    const covered = leaves.map(p => [p.a + (offsets.get(p.id) || 0), p.b + (offsets.get(p.id) || 0)])
      .map(([a,b]) => [Math.max(l,a), Math.min(r,b)]).filter(([a,b]) => b>a).sort((a,b)=>a[0]-b[0]);
    const out = [];
    let cursor = l;
    covered.forEach(([a,b]) => { if (a-cursor > 1) out.push([cursor,a]); cursor = Math.max(cursor,b); });
    if (r-cursor > 1) out.push([cursor,r]);
    return out;
  }

  function scrub(svg) {
    if (!svg?.hasAttribute('data-sliding-demo') && !svg?.hasAttribute('data-pivot-layout')) return svg;
    svg.querySelectorAll('[data-motion-tape],[data-motion-thickness]').forEach(n=>n.remove());
    svg.querySelectorAll('[data-motion-recessed]').forEach(n=>{
      n.removeAttribute('clip-path');
      n.removeAttribute('transform');
      n.removeAttribute('data-motion-recessed');
    });
    svg.querySelectorAll('[data-motion-reveal]').forEach(n=>{
      n.setAttribute('visibility','hidden');
      n.removeAttribute('mask');
      n.removeAttribute('data-mask-key');
    });
    svg.querySelectorAll('[data-motion-fold-static]').forEach(n=>n.removeAttribute("visibility"));
    svg.querySelectorAll('[data-motion-offset]').forEach(n=>{
      n.removeAttribute('data-motion-offset');
      n.removeAttribute('transform');
    });
    return svg;
  }

  function read(svg) {
    if (!svg) return null;
    const [system,...params] = (svg.dataset.slidingDemo || '').split(/\s+/);
    const [x,scale,l,r,y] = params.map(Number);
    const groups = new Map();
    svg.querySelectorAll(part).forEach(n=>{
      const id = n.dataset.motionPart;
      if (!groups.has(id)) groups.set(id, []);
      groups.get(id).push(n);
    });
    // Leaf profile depth is a section dimension, not the face width nor track index.
    const profiles = new Map((svg.dataset.motionProfiles || '').split('|').map(row => {
      const [id,depth,top,bottom]=row.trim().split(/\s+/);
      return [id,{depth:+depth,top:+top,bottom:+bottom}];
    }));
    const apertures = new Map((svg.dataset.motionApertures || '').split('|').map(row=>{
      const [id,...bounds]=row.trim().split(/\s+/);
      return [id,bounds.map(Number)];
    }));
    function frame(id) {
      const group=groups.get(id)?.find(n=>n.hasAttribute('data-motion-depth'));
      const [top,bottom]=(group?.dataset.motionBounds||'').split(/\s+/).map(Number);
      const aperture=group?.dataset.motionAperture?.trim().split(/\s+/).map(Number) || apertures.get(id);
      const infill=(groups.get(id)||[]).flatMap(n=>Array.from(n.querySelectorAll('[data-motion-infill]')))
        .filter(n=>!n.hasAttribute('transform')&&!n.hasAttribute('clip-path'));
      const colour=group?.dataset.motionFrame || svg.dataset.motionFrame ||
        groups.get(id)?.map(n=>(n.querySelector('[data-powder-face="sash"],[data-role="moving_leaf_frame"][fill]:not([fill="none"]):not([fill="#fff"]),[data-coated-part][fill]:not([fill="none"])')?.getAttribute('fill'))).find(Boolean);
      return {...(group ? {depth:Number(group.dataset.motionDepth),top,bottom} : profiles.get(id)),
        aperture,infill,colour:/^#[\da-f]{6}$/i.test(colour||'') ? colour : '#a7b1b5'};
    }
    const [xScale,yScale]=(svg.dataset.pivotScale||'').split(/\s+/).map(Number);
    const pivotY=Number(svg.dataset.pivotPlanY);
    const pivots=Number.isFinite(pivotY) && xScale>0 && yScale>0 ?
      (svg.dataset.pivotLayout||'').split('|').map(row=>{
        const [id,a,b,top,bottom,side]=row.split(/\s+/);
        return {id,a:+a,b:+b,top:+top,bottom:+bottom,side,nodes:groups.get(id)||[],frame:frame(id)};
      }).filter(p=>['L','R','T'].includes(p.side) && [p.a,p.b,p.top,p.bottom].every(Number.isFinite) &&
        p.b>p.a && p.bottom>p.top && p.nodes.length) : [];
    const pivotOnly=pivots.length ? {system:'pivot',pivots,pivotY,xScale,yScale} : null;
    if (!['telescopic','gate','window','fold'].includes(system) || params.length!==5 ||
        ![x,scale,l,r,y].every(Number.isFinite) || scale<=0 || l>=r) return pivotOnly;
    const rows = svg.dataset.motionLayout?.split('|') ||
      Array.from(svg.querySelectorAll('[data-motion-leaf]'), n=>n.dataset.motionLeaf);
    if (system==='fold') {
      const planY=Number(svg.dataset.foldPlanY);
      const moving=(svg.dataset.foldLayout||'').split('|').map(row=>{
        const [id,a,b,bank]=row.split(/\s+/);
        return {id,a:Number(a),b:Number(b),bank,nodes:groups.get(id)||[],frame:frame(id)};
      }).filter(p=>['L','R'].includes(p.bank) && Number.isFinite(p.a) && Number.isFinite(p.b) && p.b>p.a && p.nodes.length);
      return moving.length && Number.isFinite(planY) ? {system,x,scale,l,r,y,planY,moving} : null;
    }
    const leaves = rows.map(row=>{
      const [id,...raw] = row.split(/\s+/);
      const [a,b,travel,rank] = raw.map(Number);
      return {id,a,b,travel,rank,nodes:groups.get(id)||[]};
    }).filter(p=>[p.a,p.b,p.travel,p.rank].every(Number.isFinite) && p.b>p.a);
    const moving = leaves.filter(p=>Math.abs(p.travel)>1 && p.nodes.length);
    if (!moving.length) return pivotOnly;
    return {system,x,scale,l,r,y,leaves,moving,pivots,pivotY,xScale,yScale};
  }

  function foldingPose(info, progress) {
    const p = Math.max(0, Math.min(1, progress));
    // A schematic stop: installed hinge/guide clearance varies with the hardware.
    // It is not a manufacturing or fitting angle.
    const theta = p * Math.acos(0.05), factor = Math.cos(theta);
    const poses = [], plans = [];
    let leftEdge=info.l, rightEdge=info.r;
    for (const bank of ['L','R']) {
      const dir=bank==='L'?1:-1;
      const bankLeaves=info.moving.filter(leaf=>leaf.bank===bank).sort((a,b)=>(a.a-b.a)*dir);
      if (!bankLeaves.length) continue;
      const pivot=dir>0?bankLeaves[0].a:bankLeaves[0].b;
      let end=pivot, depth=0;
      const nodes=[[pivot,0]];
      bankLeaves.forEach((leaf,j)=>{
        const a=pivot+(leaf.a-pivot)*factor, b=pivot+(leaf.b-pivot)*factor;
        const fromDepth=depth;
        end=dir>0?b:a;
        depth+=(j%2===0?1:-1)*(leaf.b-leaf.a)*Math.sin(theta);
        poses.push({leaf,a,factor,leftDepth:dir>0?fromDepth:depth,rightDepth:dir>0?depth:fromDepth});
        nodes.push([end,depth]);
      });
      plans.push(nodes);
      if (dir>0) leftEdge=end; else rightEdge=end;
    }
    return {poses,plans,leftEdge,rightEdge};
  }

  function foldingElevationMatrix({leaf,a,factor,leftDepth,rightDepth}, x, scale) {
    // Same hinge coordinates as the plan view. An oblique projection of
    // depth makes the leaves read as a zigzag rather than a sliding stack.
    const vertical=.16;
    const skew=-(rightDepth-leftDepth)/(leaf.b-leaf.a)*vertical;
    const source=x+leaf.a*scale;
    return [factor,skew,0,1,x+a*scale-source*factor,-leftDepth*scale*vertical-skew*source];
  }

  function pivotPose(p, theta) {
    const c=Math.cos(theta), sin=Math.sin(theta);
    const right=p.side==='R', top=p.side==='T', x=right?p.b:p.a;
    // Oblique elevation: the hinge stays pinned; the free edge also moves
    // vertically (or sideways for top-hung), so the sash reads as swinging out.
    const skew=sin*.18;
    const project=top ? (x,y)=>[x+(y-p.top)*skew,p.top+(y-p.top)*c] :
      (u,y)=>[x+(u-x)*c,y-(u-x)*(right?-1:1)*skew];
    return {c, project, transform: top ? `matrix(1 0 ${skew} ${c} ${-p.top*skew} ${p.top*(1-c)})` :
      `matrix(${c} ${right?skew:-skew} 0 1 ${x*(1-c)} ${x*(right?-skew:skew)})`};
  }

  function thicknessFaces(corners, dx, dy) {
    const [tl,tr,br,bl]=corners;
    const cap=(a,b)=>[a,b,[b[0]+dx,b[1]+dy],[a[0]+dx,a[1]+dy]];
    return [
      ...(Math.abs(dx)>.01 ? [{points:dx>0?cap(tr,br):cap(bl,tl),shade:.76}] : []),
      ...(Math.abs(dy)>.01 ? [{points:dy>0?cap(br,bl):cap(tl,tr),shade:.92}] : [])
    ];
  }

  function recessedFaces(corners, dx, dy) {
    const [tl,tr,br,bl]=corners;
    const cap=(a,b)=>[a,b,[b[0]+dx,b[1]+dy],[a[0]+dx,a[1]+dy]];
    return [
      ...(Math.abs(dx)>.01 ? [{points:dx>0?cap(tl,bl):cap(br,tr),shade:.68}] : []),
      ...(Math.abs(dy)>.01 ? [{points:dy>0?cap(tl,tr):cap(br,bl),shade:.84}] : [])
    ];
  }

  function drawThickness(leaf,corners,dx,dy,m) {
    const parent=leaf.nodes.at(-1);
    if (!parent?.parentNode || !corners.flat().every(Number.isFinite)) return;
    let edge=leaf.thickness;
    if (!edge?.parentNode) {
      edge=document.createElementNS(ns,'g');
      edge.setAttribute('data-motion-thickness','1');
      edge.setAttribute('aria-hidden','true');edge.setAttribute('pointer-events','none');
      parent.after(edge);
      leaf.thickness=edge;
      leaf.recessClip=null;
    }
    const rgb=leaf.frame.colour.slice(1).match(/../g).map(s=>parseInt(s,16));
    const faces=thicknessFaces(corners,dx,dy);
    const [l,t,r,b]=leaf.frame.aperture || [];
    if (l<r && t<b && [l,t,r,b].every(Number.isFinite) && m?.every(Number.isFinite)) {
      const [a,k,c,d,e,f]=m, det=a*d-k*c;
      // A schematic inset of the existing artwork. No fabricated infill gauge.
      // Inside walls stop at the inset; the outer tube still uses full depth.
      const shiftX=.5*dx, shiftY=.5*dy;
      if (Math.abs(det)>.005 && leaf.frame.infill?.length) {
        const u=(d*shiftX-c*shiftY)/det, v=(a*shiftY-k*shiftX)/det;
        if (!leaf.recessClip) {
          const clip=document.createElementNS(ns,'clipPath');
          clip.id='motion-aperture-'+(++clipSerial);
          clip.setAttribute('clipPathUnits','userSpaceOnUse');
          const rect=document.createElementNS(ns,'rect');
          rect.setAttribute('width', r-l);rect.setAttribute('height',b-t);
          clip.append(rect);edge.prepend(clip);leaf.recessClip=clip;
        }
        const rect=leaf.recessClip.firstElementChild;
        rect.setAttribute('x',l-u);rect.setAttribute('y',t-v);
        for(const n of leaf.frame.infill) {
          n.setAttribute('transform', `translate(${u.toFixed(5)} ${v.toFixed(5)})`);
          n.setAttribute('clip-path',`url(#${leaf.recessClip.id})`);
          n.setAttribute('data-motion-recessed','1');
        }
        const aperture=[[l,t],[r,t],[r,b],[l,b]].map(([x,y])=>[a*x+c*y+e,k*x+d*y+f]);
        faces.push(...recessedFaces(aperture,shiftX,shiftY));
      }
    }
    const polygons=Array.from(edge.children).filter(el=>el.localName==='polygon');
    while(polygons.length<faces.length) {
      const face=document.createElementNS(ns,'polygon');
      edge.append(face);polygons.push(face);
    }
    while(polygons.length>faces.length) polygons.pop().remove();
    faces.forEach(({points,shade},i)=>{
      const face=polygons[i];
      face.setAttribute('points',points.map(pt=>pt.map(n=>n.toFixed(3)).join(',')).join(' '));
      face.setAttribute('fill','#'+rgb.map(c=>Math.round(c*shade).toString(16).padStart(2,'0')).join(''));
      face.setAttribute('stroke', '#343939');
      face.setAttribute('stroke-width','.55');
      face.setAttribute('vector-effect','non-scaling-stroke');
    });
  }

  const validDepth = leaf => Number.isFinite(leaf.frame?.depth) && leaf.frame.depth>0;

  function bind(box, button, status, canPlay) {
    if (!box || !button || !status) return;
    let svg, info, tape, raf, press, suppressed = 0, opened = false, active = [], foldProgress = 0, pivotProgress=0, phase='';
    const pointers = new Set();
    const reduce = () => root.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;
    const setStatus = (value) => { if (status.textContent !== value) status.textContent=value; };
    const controls = () => {
      const enabled = !!info && canPlay();
      button.parentNode.hidden = !enabled;
      button.textContent = opened ? 'Close' : info?.system==='fold' ? 'Fold open' : info?.system==='pivot' ? 'Open' : 'Slide open';
      button.setAttribute('aria-pressed', String(opened));
      box.classList.toggle('slide-demo-ready', enabled);
    };
    const reset = () => {
      cancelAnimationFrame(raf);
      scrub(svg);
      tape = null; opened=false; active=[]; foldProgress=0; pivotProgress=0; phase='';
      setStatus(''); controls();
    };
    const refresh = () => {
      const drawing = box.querySelector('svg');
      if (svg !== drawing) {
        svg = drawing; info = read(svg); reset();
      } else if (info && !canPlay() && (opened || active.length)) reset();
      else controls();
    };
    const motionNode = e => e.target?.closest?.(part);
    function select(e) {
      if (info.system!=='window') return info.moving;
      const id = motionNode(e)?.dataset.motionPart;
      // Tapping glass selects that sash; a tap elsewhere uses the first movable sash.
      const hit = info.moving.find(p=>p.id===id);
      if (hit) return [hit];
      // Four-panel centre openings have one moving pair, travelling apart.
      const [first, second] = info.moving;
      if (info.leaves.length===4 && info.moving.length===2 &&
          first.travel<0 && second.travel>0) return info.moving;
      return [[...info.moving].sort((a,b)=>b.nodes.length-a.nodes.length)[0]];
    }
    function render(offsets, measuring) {
      for (const p of active) {
        const dx = (offsets.get(p.id)||0)*info.scale;
        for (const n of p.nodes) {
          if (Math.abs(dx)>.0001) {
            n.setAttribute('transform', `translate(${dx.toFixed(4)} 0)`);
            n.setAttribute('data-motion-offset','1');
          } else if (n.hasAttribute('data-motion-offset')) {
            n.removeAttribute('transform'); n.removeAttribute('data-motion-offset');
          }
        }
      }
      if (!measuring) { tape?.remove(); tape=null; setStatus(''); return; }
      const {x,scale,l,r,y,leaves,system} = info;
      const openings = gaps(leaves,offsets,l,r);
      if (!openings.length) { tape?.remove(); tape=null; setStatus(''); return; }
      if (!tape) {
        tape = document.createElementNS(ns,'path');
        tape.setAttribute('data-motion-tape','1');
        tape.setAttribute('fill','none');
        tape.setAttribute('stroke','#0b6193');
        tape.setAttribute('stroke-width','2');
        tape.setAttribute('vector-effect','non-scaling-stroke');
        tape.setAttribute('pointer-events','none');
        tape.setAttribute('aria-hidden','true');
        svg.append(tape);
      }
      const tick = (r-l)*scale*.008;
      const sy = y-tick*1.5;
      tape.setAttribute('d', openings.map(([a,b])=>{
        const x1=x+a*scale, x2=x+b*scale;
        return `M${x1},${sy-tick}v${tick*2} M${x1},${sy}H${x2} M${x2},${sy-tick}v${tick*2}`;
      }).join(' '));
      const sum = openings.reduce((n,[a,b])=>n+b-a,0);
      const fixed = system==='telescopic' ? leaves.filter(p=>!p.travel).reduce((n,p)=>n+Math.max(0,Math.min(r,p.b)-Math.max(l,p.a)),0):0;
      const total=Math.max(1,r-l-fixed);
      const fmt=n=>Math.round(n).toLocaleString('en-IN');
      const widths=openings.map(([a,b])=>fmt(b-a)).join(' + ');
      setStatus(`${widths} mm · ${Math.min(100,Math.round(sum/total*100))}% ${system==='window'?'glass opening':system==='telescopic'?'of movable width':'open'}`);
    }
    function drawFold(progress) {
      foldProgress=progress;
      if (progress<=0.0001) {
        scrub(svg); tape=null; setStatus(''); return;
      }
      const {x,scale,l,r,y,planY}=info;
      const {poses,plans,leftEdge,rightEdge}=foldingPose(info,progress);
      const sx = mm => x+mm*scale;
      let clearLeft=leftEdge, clearRight=rightEdge;
      for (const pose of poses) {
        const m=foldingElevationMatrix(pose,x,scale);
        const matrix=m.map(n=>n.toFixed(6)).join(' ');
        for (const n of pose.leaf.nodes) {
          n.setAttribute('transform', `matrix(${matrix})`);
          n.setAttribute('data-motion-offset','1');
        }
        const {leaf,factor,leftDepth,rightDepth}=pose;
        if (validDepth(leaf) && leaf.frame.bottom>leaf.frame.top) {
          const [a,b,,,e,f]=m;
          const left=sx(leaf.a),right=sx(leaf.b),{depth,top,bottom}=leaf.frame;
          const project=(u,v)=>[a*u+e,b*u+v+f];
          const corners=[[left,top],[right,top],[right,bottom],[left,bottom]].map(([u,v])=>project(u,v));
          const sin=(rightDepth-leftDepth)/(leaf.b-leaf.a);
          const dx=sin*depth;
          drawThickness(leaf,corners,dx,-.16*factor*depth,m);
          if(leaf.bank==='L') clearLeft=Math.max(clearLeft,pose.a+(leaf.b-leaf.a)*factor+Math.max(0,dx/scale));
          else clearRight=Math.min(clearRight,pose.a+Math.min(0,dx/scale));
        }
      }
      if (!tape) {
        tape=document.createElementNS(ns,'g');
        tape.setAttribute('data-motion-tape','1');
        tape.setAttribute('pointer-events','none');
        tape.setAttribute('aria-hidden','true');
        for (const [color,w] of [['#17537b',2.2],['#0b6193',1.6]]) {
          const path=document.createElementNS(ns,'path');
          path.setAttribute('fill','none');path.setAttribute('stroke',color);
          path.setAttribute('stroke-width',String(w));path.setAttribute('stroke-linejoin','round');
          path.setAttribute('vector-effect','non-scaling-stroke');
          tape.append(path);
        }
        const label=document.createElementNS(ns,'text');
        label.textContent='PLAN · preview';
        label.setAttribute('text-anchor','middle');
        label.setAttribute('fill','#334155');
        label.setAttribute('font-family','system-ui, sans-serif');
        label.setAttribute('font-size',String(Math.max(7,(r-l)*scale*.019)));
        label.setAttribute('x',String(sx((l+r)/2)));
        label.setAttribute('y',String(planY-(r-l)*scale*.01));
        tape.append(label);
        svg.append(tape);
        svg.querySelectorAll('[data-motion-fold-static]').forEach(n=>n.setAttribute('visibility','hidden'));
      }
      const tick = Math.max(1,(r-l)*scale*.010);
      const depthScale = .060 * (r-l)/(Math.max(...info.moving.map(p=>p.b-p.a),1));
      const planPath=(depth=0)=>planY-Math.min(.085*(r-l)*scale,depth*depthScale*scale);
      tape.firstElementChild.setAttribute('d',plans.map(points=>points.map(([a,d],j)=>
        `${j?'L':'M'}${sx(a).toFixed(3)},${planPath(d).toFixed(3)}`).join(' ')).join(' '));
      const a=sx(clearLeft), b=sx(clearRight), yy=y-2*tick;
      tape.children[1].setAttribute('d', b>a+tick ? `M${a},${yy-tick}v${2*tick} M${a},${yy}H${b} M${b},${yy-tick}v${2*tick}` : '');
      const opening=clearRight-clearLeft;
      setStatus(opening>1 ? `Preview: ≈ ${Math.round(opening).toLocaleString('en-IN')} mm · ${Math.round(opening/(r-l)*100)}% open` : '');
    }
    function drawPivot(progress) {
      pivotProgress=progress;
      if (progress<=.0001) {
        scrub(svg); tape=null; setStatus(''); return;
      }
      const {xScale,yScale,pivotY}=info;
      if (!tape) {
        tape=document.createElementNS(ns,'g');
        tape.setAttribute('data-motion-tape','1');
        tape.setAttribute('pointer-events','none');
        tape.setAttribute('aria-hidden','true');
        svg.append(tape);
        svg.querySelectorAll('[data-motion-fold-static]').forEach(n=>n.setAttribute('visibility','hidden'));
      }
      tape.replaceChildren();
      const vb=svg.viewBox.baseVal;
      const w=vb.width || Math.max(...active.map(p=>p.b))*1.2;
      const size=Math.max(6,w*.014);
      const draw=(d,colour,dashed=false)=>{
        const path=document.createElementNS(ns,'path');
        path.setAttribute('d',d);
        path.setAttribute('stroke',colour); path.setAttribute('fill','none');
        path.setAttribute('stroke-width',dashed?'1':'1.8');
        if(dashed)path.setAttribute('stroke-dasharray',`${size*.25} ${size*.2}`);
        path.setAttribute('vector-effect','non-scaling-stroke');
        tape.append(path);
      };
      const label=(x,y,t)=>{
        const node=document.createElementNS(ns,'text');
        node.setAttribute('text-anchor','middle');
        node.setAttribute('font-size',String(size));
        node.setAttribute('font-family','system-ui, sans-serif');
        node.setAttribute('fill','#334155');
        node.setAttribute('x',String(x));node.setAttribute('y',String(y));
        node.textContent=t;
        tape.append(node);
      };
      const reveal=svg.querySelector('[data-motion-reveal]');
      const poses=new Map();
      const summaries = [];
      const topOnly=active.every(p=>p.side==='T');
      for (const p of active) {
        const top=p.side==='T', right=p.side==='R';
        // Demonstration angle, deliberately not reported as a hardware limit.
        const theta=(top ? Math.PI/6 : Math.PI*.44)*progress;
        const pose=pivotPose(p,theta);
        const {c,transform}=pose;
        poses.set(p.id,pose);
        const x=right ? p.b : p.a;
        p.nodes.forEach(n=>{
          n.setAttribute('data-motion-offset','1');n.setAttribute('transform',transform);
        });
        if(validDepth(p)) {
          const depth=p.frame.depth;
          const corners=[[p.a,p.top],[p.b,p.top],[p.b,p.bottom],[p.a,p.bottom]].map(([u,v])=>pose.project(u,v));
          const m=transform.slice(7,-1).split(/\s+/).map(Number);
          if(top) {
            const size=depth*yScale/xScale;
            drawThickness(p,corners,-Math.cos(theta)*size*.18,Math.sin(theta)*size,m);
          } else {
            drawThickness(p,corners,(right?-1:1)*Math.sin(theta)*depth,-.18*Math.cos(theta)*depth,m);
          }
        }
        const free = top ? (p.bottom-p.top) : (p.b-p.a);
        const viewSpan=Math.min(free,top?w*.062:w*.11);
        if(top){
          const tx=(p.a+p.b)/2-viewSpan*.35, ty=pivotY-viewSpan*.46;
          draw(`M${tx},${ty}v${viewSpan}`,'#94a3b8',true);
          draw(`M${tx},${ty}l${viewSpan*Math.sin(theta)},${viewSpan*c}`,'#17537b');
          summaries.push(`bottom out ≈ ${Math.round(free/yScale*Math.sin(theta)).toLocaleString('en-IN')} mm`);
        }else{
          const dir=right?-1:1, end=x+dir*viewSpan,
            px=x+dir*viewSpan*c, py=pivotY-viewSpan*Math.sin(theta);
          draw(`M${p.a},${pivotY}H${p.b} M${end},${pivotY} Q${end},${py} ${px},${py}`,'#94a3b8',true);
          draw(`M${x},${pivotY}L${px},${py}`,'#17537b');
          summaries.push(`clear ≈ ${Math.round(free/xScale*(1-c)).toLocaleString('en-IN')} mm`);
        }
      }
      if (reveal) {
        const mask=document.createElementNS(ns,'mask');
        mask.id=reveal.dataset.maskKey || (reveal.dataset.maskKey='casement-reveal-'+(++revealSerial));
        mask.setAttribute('maskUnits','userSpaceOnUse');
        mask.setAttribute('x',vb.x); mask.setAttribute('y',vb.y);
        mask.setAttribute('width',vb.width); mask.setAttribute('height',vb.height);
        const clear=document.createElementNS(ns,'rect');
        clear.setAttribute('x',vb.x); clear.setAttribute('y',vb.y);
        clear.setAttribute('width',vb.width); clear.setAttribute('height',vb.height);
        clear.setAttribute('fill','white'); mask.append(clear);
        for (const p of info.pivots) {
          const project=poses.get(p.id)?.project || ((x,y)=>[x,y]);
          const poly=document.createElementNS(ns,'polygon');
          poly.setAttribute('points',[[p.a,p.top],[p.b,p.top],[p.b,p.bottom],[p.a,p.bottom]]
            .map(([x,y])=>project(x,y).join(',')).join(' '));
          poly.setAttribute('fill','black'); mask.append(poly);
        }
        tape.append(mask);
        reveal.setAttribute('mask','url(#'+mask.id+')');
        reveal.setAttribute('visibility','visible');
      }
      const cx=(Math.min(...active.map(p=>p.a))+Math.max(...active.map(p=>p.b)))/2;
      label(cx,pivotY+size*(topOnly?2.6:1.18),topOnly?'SIDE · preview':'PLAN · preview');
      setStatus(`Preview: ${summaries.join(' · ')}`);
    }
    function toggle(e) {
      refresh();
      if (!info || !canPlay()) return false;
      const wasOpen = opened;
      if (!wasOpen && !active.length) {
        const element=e?.target?.closest?.(part);
        const chosen=info.pivots?.find(p=>p.id===element?.dataset.motionPart);
        phase=chosen ? 'pivot' : info.system;
        active=chosen ? [chosen] : phase==='pivot' ? (info.pivots.every(p=>p.side!=='T') ? info.pivots : [info.pivots[0]]) : select(e);
      }
      opened=!opened; controls();
      cancelAnimationFrame(raf);
      const initiator=svg, on=opened, instant=reduce();
      const foldFrom=foldProgress, pivotFrom=pivotProgress;
      const starts = new Map(active.map(p=>[p.id,Number(p.nodes[0]?.getAttribute('transform')?.match(/^translate\(([-.\d]+)/)?.[1] || 0)/info.scale]));
      const start=performance.now();
      const frame=(now)=>{
        if (initiator!==box.querySelector('svg') || !canPlay()) { reset(); return; }
        const elapsed=now-start;
        let finished=true;
        if (phase==='fold' || phase==='pivot') {
          const t=instant?1:Math.min(1,Math.max(0,elapsed/720));
          const ease=t*t*(3-2*t);
          if(phase==='fold')drawFold(foldFrom+((on?1:0)-foldFrom)*ease);
          else drawPivot(pivotFrom+((on?1:0)-pivotFrom)*ease);
          if (t<1) { raf=requestAnimationFrame(frame); return; }
          if (!on) active=[];
          if (!instant && !document.hidden) { try { navigator.vibrate?.(12); } catch (_) {} }
          return;
        }
        const offsets=new Map(active.map(p=>{
          const delay=info.system==='telescopic' ? Math.min(120,Math.max(0,(on ? 6-p.rank : p.rank-1)*24)) : 0;
          const t=instant?1:Math.min(1,Math.max(0,(elapsed-delay)/610));
          if (t<1) finished=false;
          const eased=t*t*(3-2*t); // slow into both end stops
          const from=starts.get(p.id)||0, to=on?p.travel:0;
          return [p.id, from+(to-from)*eased];
        }));
        render(offsets,on || !finished);
        if (!finished) { raf=requestAnimationFrame(frame); return; }
        if (!on) active=[];
        if (!instant && !document.hidden) { try { navigator.vibrate?.(12); } catch (_) {} }
      };
      if (instant) frame(start); else raf=requestAnimationFrame(frame);
      return true;
    }
    button.addEventListener('click',toggle);
    box.addEventListener('pointerdown',e=>{
      pointers.add(e.pointerId);
      press=pointers.size===1 ? {id:e.pointerId,x:e.clientX,y:e.clientY}:null;
      if (pointers.size>1) suppressed=performance.now()+400;
    },true);
    box.addEventListener('pointermove',e=>{
      if (press?.id===e.pointerId && Math.hypot(e.clientX-press.x,e.clientY-press.y)>6) {
        press=null; suppressed=performance.now()+400;
      }
    },true);
    const end=e=>{ if (!pointers.has(e.pointerId)) return;
      if (pointers.size>1 || !press || e.type==='pointercancel') suppressed=performance.now()+400;
      pointers.delete(e.pointerId); press=null; };
    root.addEventListener('pointerup',end,true);
    root.addEventListener('pointercancel',end,true);
    root.addEventListener('blur',()=>{ pointers.clear(); press=null; });
    box.addEventListener('click',e=>{
      if (performance.now()<suppressed || e.defaultPrevented ||
          e.target.closest?.('[data-handle],button,a,input,select,textarea,label')) return;
      if (toggle(e)) { e.preventDefault(); e.stopImmediatePropagation(); }
    },true);
    new MutationObserver(refresh).observe(box,{childList:true,subtree:true,attributes:true,attributeFilter:['data-lens-active']});
    const editor=document.getElementById('partitionCanvasTools');
    editor?.addEventListener('toggle',refresh);
    refresh();
  }
  const api = {bind,scrub,gaps,read,foldingPose,foldingElevationMatrix,pivotPose,thicknessFaces};
  if (typeof module==='object') module.exports=api;
  else root.CutListSlideDemo=api;
})(typeof window==='object'?window:globalThis);
