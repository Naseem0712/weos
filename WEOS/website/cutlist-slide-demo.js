// Preview only: all travel comes from the SVG drawing's physical bounds.
(function (root) {
  'use strict';
  const part = '[data-motion-part]';
  const ns = 'http://www.w3.org/2000/svg';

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
    if (!svg?.hasAttribute('data-sliding-demo')) return svg;
    svg.querySelectorAll('[data-motion-tape]').forEach(n=>n.remove());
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
    if (!['telescopic','gate','window'].includes(system) || params.length!==5 ||
        ![x,scale,l,r,y].every(Number.isFinite) || scale<=0 || l>=r) return null;
    const rows = svg.dataset.motionLayout?.split('|') ||
      Array.from(svg.querySelectorAll('[data-motion-leaf]'), n=>n.dataset.motionLeaf);
    const groups = new Map();
    svg.querySelectorAll(part).forEach(n=>{
      const id = n.dataset.motionPart;
      if (!groups.has(id)) groups.set(id, []);
      groups.get(id).push(n);
    });
    const leaves = rows.map(row=>{
      const [id,...raw] = row.split(/\s+/);
      const [a,b,travel,rank] = raw.map(Number);
      return {id,a,b,travel,rank,nodes:groups.get(id)||[]};
    }).filter(p=>[p.a,p.b,p.travel,p.rank].every(Number.isFinite) && p.b>p.a);
    const moving = leaves.filter(p=>Math.abs(p.travel)>1 && p.nodes.length);
    if (!moving.length) return null;
    return {system,x,scale,l,r,y,leaves,moving};
  }

  function bind(box, button, status, canPlay) {
    if (!box || !button || !status) return;
    let svg, info, tape, raf, press, suppressed = 0, opened = false, active = [];
    const pointers = new Set();
    const reduce = () => root.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;
    const setStatus = (value) => { if (status.textContent !== value) status.textContent=value; };
    const controls = () => {
      const enabled = !!info && canPlay();
      button.parentNode.hidden = !enabled;
      button.textContent = opened ? 'Close' : 'Slide open';
      button.setAttribute('aria-pressed', String(opened));
      box.classList.toggle('slide-demo-ready', enabled);
    };
    const reset = () => {
      cancelAnimationFrame(raf);
      scrub(svg);
      tape = null; opened=false; active=[];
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
    function toggle(e) {
      refresh();
      if (!info || !canPlay()) return false;
      const wasOpen = opened;
      if (!wasOpen && !active.length) active=select(e);
      opened=!opened; controls();
      cancelAnimationFrame(raf);
      const initiator=svg, on=opened, instant=reduce();
      const starts = new Map(active.map(p=>[p.id,Number(p.nodes[0]?.getAttribute('transform')?.match(/^translate\(([-.\d]+)/)?.[1] || 0)/info.scale]));
      const start=performance.now();
      const frame=(now)=>{
        if (initiator!==box.querySelector('svg') || !canPlay()) { reset(); return; }
        const elapsed=now-start;
        let finished=true;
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
  const api = {bind,scrub,gaps,read};
  if (typeof module==='object') module.exports=api;
  else root.CutListSlideDemo=api;
})(typeof window==='object'?window:globalThis);
