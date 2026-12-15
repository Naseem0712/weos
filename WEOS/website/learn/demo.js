(() => {
  'use strict';
  const get = id => document.getElementById(id);
  const form = get('trial'), svg = get('drawing');
  const currency = new Intl.NumberFormat('en-IN', {style:'currency',currency:'INR',maximumFractionDigits:2});
  const indian = new Intl.NumberFormat('en-IN',{maximumFractionDigits:2});
  const frameColours = {black:'#273632',white:'#879891',bronze:'#6c503e'};
  const glasses = {clear:'#d4e8ed',grey:'#9faeb6',brown:'#d2b3a1'};
  const svgNS = 'http://www.w3.org/2000/svg';
  function node(tag, attrs, content) {
    const n = document.createElementNS(svgNS,tag);
    for (const [key,val] of Object.entries(attrs)) n.setAttribute(key,val);
    if (content != null) n.textContent = content;
    return n;
  }
  function draw(w,h,layout,finish,glass) {
    const s=Math.min(350/w,190/h), W=w*s,H=h*s,X=(540-W)/2,Y=(265-H)/2;
    const n=layout==='fixed'?1:Number(layout), rim=Math.min(8,W/20,H/20);
    const frame=frameColours[finish] || frameColours.black, fill=glasses[glass] || glasses.clear;
    const title=node('title',{id:'drawing-title'},w+' by '+h+' millimetres; '+(n===1?'fixed glass':n+' sliding shutters')+'; not a fabrication drawing');
    const parts=[title,node('rect',{x:X,y:Y,width:W,height:H,rx:1,fill:frame})];
    const pw=(W-rim)/n;
    for(let i=0;i<n;i++){
      const x=X+rim+i*pw;
      parts.push(node('rect',{x,y:Y+rim,width:pw-rim,height:H-2*rim,fill}));
      if(n>1) parts.push(node('line',{x1:x+rim,x2:x+rim,y1:Y+H*.43,y2:Y+H*.57,stroke:frame,'stroke-width':2.2}));
    }
    const lines=[[X,Y+H+16,X+W,Y+H+16],[X,Y+H+9,X,Y+H+22],[X+W,Y+H+9,X+W,Y+H+22],[X-19,Y,X-19,Y+H],[X-24,Y,X-13,Y],[X-24,Y+H,X-13,Y+H]];
    for(const [x1,y1,x2,y2] of lines)parts.push(node('line',{x1,y1,x2,y2,stroke:'#49665a','stroke-width':.9}));
    parts.push(node('text',{x:270,y:Y+H+33,'text-anchor':'middle',fill:'#172e27','font-size':12},w+' mm'));
    const hx=X-31,hy=Y+H/2;
    parts.push(node('text',{x:hx,y:hy,'text-anchor':'middle',fill:'#172e27','font-size':12,transform:'rotate(-90 '+hx+' '+hy+')'},h+' mm'));
    svg.replaceChildren(...parts);
  }
  function recalc() {
    const supply=get('supply').checked;
    get('fitting').disabled=supply;
    const status=get('demoStatus');
    if(!form.checkValidity()){
      for(const id of ['area','cost','sell','total']) get(id).textContent='—';
      svg.replaceChildren(node('title',{id:'drawing-title'},'Enter valid dimensions and rates'));
      status.textContent='Enter valid dimensions, rates and quantity.';
      return;
    }
    const number=id=>get(id).valueAsNumber;
    const w=number('width'), h=number('height'), sqft=w*h/(304.8**2);
    const round=n=>Math.round((n+Number.EPSILON)*100)/100;
    const cost=round(sqft*(number('material')+number('glassrate')+number('making')+(supply?0:number('fitting'))));
    const sell=round(cost*(1+number('markup')/100));
    get('area').textContent=indian.format(sqft)+' sq ft';
    get('cost').textContent=currency.format(cost);
    get('sell').textContent=currency.format(sell);
    get('total').textContent=currency.format(round(sell*number('qty')));
    status.textContent=supply?'Supply only: installation is excluded.':'Change the glass rate separately if you switch glass type.';
    draw(w,h,get('layout').value,get('finish').value,get('glass').value);
  }
  form.addEventListener('submit', e=>e.preventDefault());
  form.addEventListener('input',recalc);
  form.addEventListener('change',recalc);
  recalc();
})();
