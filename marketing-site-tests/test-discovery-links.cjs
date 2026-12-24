const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm'),path=require('node:path');
const assets=path.join(__dirname,'../marketing-site/software/assets');
class E{
 constructor(value=''){this.value=value;this.hidden=false;this.disabled=false;this.dataset={};this.options=[];this.events={};this.children=[];this.parentElement={hidden:false};this.textContent='';}
 replaceChildren(...items){this.children=items;this.options=items;this.value=items.length?items[0].value:'';}
 append(...items){this.children.push(...items);} addEventListener(name,fn){this.events[name]=fn;} setAttribute(){} removeAttribute(){this.src=undefined;} remove(){} focus(){}
}
const opt=(text,value)=>({text,value});
const sleep=()=>new Promise(r=>setImmediate(r));
async function native(product, preset, options, expected, returned){
 const productField=new E(product);productField.options=[opt(product,product)];
 const fields={product:productField,layout:new E(),glass:new E(),finish:new E(),width:new E('1000'),height:new E('1000'),quantity:new E('1')};
 const form=new E(),elements={'[role=status]':new E(),'[data-native-image]':new E(),'[data-native-price]':new E(),'[data-native-specs]':new E(),'button[type=submit]':new E()};
 form.elements=fields;form.querySelector=(q)=>elements[q];const calls=[];
 const location={hash:'#'+new URLSearchParams({preview:'1',product,width_mm:'1800',height_mm:'1500',qty:'2',...preset}),origin:'https://weos.allukraft.com'};
 const document={querySelector:()=>form,createElement:()=>new E()};
 const fetch=async(url,req={})=>{calls.push([url,req]);if(url.startsWith('/api/public/v1/configurations'))return {ok:true,json:async()=>options};return {ok:true,json:async()=>returned};};
 vm.runInNewContext(fs.readFileSync(path.join(assets,'native-demo.js'),'utf8'),{document,location,URLSearchParams,URL,Blob,Intl,Number,Set,Option:function(t,v){return opt(t,v)},fetch});await sleep();await sleep();
 assert.equal(calls.filter(x=>x[1].method==='POST').length,0,'no auto estimate');
 assert.equal(fields.width.value,'1800');assert.equal(fields.height.value,'1500');assert.equal(fields.quantity.value,'2');
 await form.events.submit({preventDefault(){}});
 const post=calls.find(x=>x[1].method==='POST');assert.deepEqual(JSON.parse(post[1].body),expected);
 assert.equal(post[1].credentials,'omit');
 assert.equal(elements['[data-native-image]'].hidden,returned.svg?false:true);
 const links=form.children.find(x=>x.className==='buttons');assert.equal(links.children.length,2);assert.match(links.children[0].href,/\/software\/enquiry#intent=quote/);assert.match(links.children[1].href,/intent=measurement/);
}
function enquiry(fragment, expected){
 const form=new E();form.elements={purpose:new E(),message:new E(),name:new E(),email:new E(),phone:new E(),consent:new E()};
 const status=new E(),button=new E(),preview=new E();form.querySelector=q=>({'[data-enquiry-status]':status,'button[type="submit"]':button,'[data-enquiry-preview]':preview}[q]);
 let network=0;vm.runInNewContext(fs.readFileSync(path.join(assets,'enquiry.js'),'utf8'),{document:{querySelector:()=>form},location:{hash:fragment},window:{location:{origin:'https://weos.allukraft.com'}},URLSearchParams,Object,Number,fetch:()=>{network++;throw Error('No calls permitted');}});
 assert.equal(network,0);assert.equal(form.elements.email.value,'');assert.equal(form.elements.phone.value,'');assert.equal(form.elements.consent.value,'');
 if(expected){assert.match(form.elements.message.value,/1800 × 1500 mm/);assert.match(form.elements.message.value,/Quantity: 2/);assert.equal(form.elements.purpose.value,'Quotation and costing');}else assert.equal(form.elements.message.value,'');
}
(async()=>{
 const dimensions={width_mm:1800,height_mm:1500,qty:2};
 const result=(product,extra={})=>({product,size_mm:[1800,1500],qty:2,svg:'<svg xmlns="http://www.w3.org/2000/svg"/>',status:'HOLD',...extra});
 await native('s25',{layout:'2-2-0',glass:'6mm_toughened',finish:'white'},{layouts:['2-2-0','2-2-1'],glass:['6mm_toughened','8mm_toughened'],finishes:['black','white'],defaultGlass:'6mm_toughened'},{product:'s25',...dimensions,layout:'2-2-0',glass:'6mm_toughened',finish:'white'},result('s25',{layout:'2-2-0',glass:'6mm_toughened',finish:'white'}));
 for(const product of ['iron_grill','aluminium_louver'])await native(product,{layout:'fixed'},null,{product,...dimensions},result(product));
 await native('glass_partition',{layout:'1+1',glass:'8mm_toughened',finish:'matt_black'},null,{product:'glass_partition',...dimensions},result('glass_partition',{layout:'1+1',glass:'8mm_toughened',finish:'matt_black'}));
 await native('iron_gate',{layout:'sliding:v:uniform',finish:'matt_black'},{layouts:['sliding:v:uniform','swing:h:mixed'],glass:[],finishes:['matt_black']},{product:'iron_gate',...dimensions,layout:'sliding:v:uniform',finish:'matt_black'},result('iron_gate',{layout:'sliding:v:uniform',finish:'matt_black'}));
 enquiry('#intent=quote&product=s25&width_mm=1800&height_mm=1500&qty=2&layout=2-2-0&glass=6mm_toughened&finish=white',true);
 enquiry('#intent=quote&product=s25&width_mm=1800&height_mm=1500&qty=2&email=private%40example.com',false);
 console.log('PASS 5 exact prefilled manual native form requests, no automatic estimate, 2 consent-only enquiry cases');
})().catch(e=>{console.error(e);process.exitCode=1;});
