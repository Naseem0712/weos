'use strict';
(function(root){
const units={mm:1,cm:10,m:1000,ft:304.8,in:25.4};
const sq={sqft:92903.04,sqm:1000000};const lin={rft:304.8,rm:1000};
function number(str){const t=String(str??'').trim(); if(!t)return NaN;if(/^\d+(?:\.\d+)?$/.test(t))return Number(t);const f=t.match(/^(?:(\d+)\s+)?(\d+)\/(\d+)$/);if(f&&Number(f[3])>0)return Number(f[1]||0)+Number(f[2])/Number(f[3]);return NaN;}
function dimension(str,unit){let t=String(str??'').trim().replace(/[′‘]/g,"'").replace(/[″“”]/g,'"');const match=t.match(/^(\d+(?:\.\d+)?)\s*(?:ft|')\s*(?:(\d+(?:\.\d+)?(?:\s+\d+\/\d+)?|\d+\/\d+)\s*(?:in|")?)?$/i);if(match){const inches=match[2]?number(match[2]):0;return Number(match[1])*304.8+inches*25.4;}const explicit=t.match(/^(.+?)\s*(mm|cm|m|ft|in|")$/i);if(explicit)return number(explicit[1])*units[explicit[2]==='"'?'in':explicit[2].toLowerCase()];return number(t)*units[unit];}
function round(value,step,mode){if(!(step>0)||mode==='none')return value;const k=value/step;return (mode==='up'?Math.ceil(k-1e-9):mode==='down'?Math.floor(k+1e-9):Math.round(k))*step;}
function cents(x){return Math.round((x+Number.EPSILON)*100)/100;}
function calc(row,defaults){const p={...defaults,...row.rule},qty=Number(row.qty),kind=row.kind||'area',rate=row.rate===''||row.rate==null?Number(p.rate||0):Number(row.rate);if(!Number.isInteger(qty)||qty<1||qty>100000||!Number.isFinite(rate)||rate<0)throw Error('Enter a positive whole quantity and a valid non-negative rate.');
 const rawW=kind==='count'?0:dimension(row.w,row.unit),rawH=kind==='area'?dimension(row.h,row.unit):0;
 const mw=Number(p.marginW||0),mh=Number(p.marginH||0),st=Number(p.dimStep||0),billStep=Number(p.billStep||0);
 if([mw,mh,st,billStep].some(v=>!Number.isFinite(v))||st<0||billStep<0)throw Error('Invalid margin or rounding settings.');
 let w=kind==='count'?0:round(rawW+mw,st,p.dimRound),h=kind==='area'?round(rawH+mh,st,p.dimRound):0;
 if(kind!=='count'&&(!(rawW>0)||!(w>0)||!Number.isFinite(w))||kind==='area'&&(!(rawH>0)||!(h>0)||!Number.isFinite(h)))throw Error('Enter valid dimensions. Margin must leave a positive size.');
 const measureUnit=kind==='area'?(p.areaUnit||'sqft'):kind==='length'?(p.lengthUnit||'rft'):'pc';
 const actual=kind==='area'?rawW*rawH/sq[measureUnit]:kind==='length'?rawW/lin[measureUnit]:1;
 const adjusted=kind==='area'?w*h/sq[measureUnit]:kind==='length'?w/lin[measureUnit]:1;
 const billed=round(adjusted,billStep,p.billRound);if(!(billed>0)||!Number.isFinite(billed))throw Error('Billing rounding must leave a positive measurement.');
 return {rawW,rawH,w,h,qty,rate,kind,unit:measureUnit,actual,adjusted,billed,total:billed*qty,amount:cents(billed*qty*rate)};
}
function sum(rows){return cents(rows.reduce((a,r)=>a+r.amount,0));}
const api={units,dimension,round,calc,sum,cents};if(typeof module!=='undefined')module.exports=api;else root.MeasureCore=api;
})(typeof window!=='undefined'?window:globalThis);
