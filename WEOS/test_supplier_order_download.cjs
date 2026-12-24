const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const { test } = require('node:test');
const source = fs.readFileSync(__dirname + '/factory/workshop_export.py','utf8');
const start = source.indexOf("(function(){\n  const download=document.getElementById('native-order-download');");
const end = source.indexOf('</script>',start);
assert.ok(start >= 0 && end > start);
const script = source.slice(start,end);

test('download and viewer reference the exact same original PDF Blob', async () => {
  const pdf = Buffer.from([37,80,68,70,45,49,46,52,10,0,255,128,13,35]);
  let result;
  const download={ removeAttribute:()=>{} }, view={ removeAttribute:()=>{} };
  const nodes = {'native-order-download':download,'native-order-view':view,
    'native-order-status':{},'native-order-bytes':{textContent:pdf.toString('base64')}};
  vm.runInNewContext(script,{
    document:{getElementById:id=>nodes[id]},
    atob, Uint8Array, Blob, URL:{createObjectURL:b=>{result=b; return 'blob:original-pdf';}}
  });
  assert.equal(download.href,'blob:original-pdf');
  assert.equal(view.href,download.href);
  assert.equal(result.type,'application/pdf');
  assert.deepEqual(Buffer.from(await result.arrayBuffer()),pdf);
});
test('Blob preparation failure shows explicit instruction, no bogus download',()=>{
  const nodes={'native-order-download':{},'native-order-view':{},
    'native-order-status':{},'native-order-bytes':{textContent:'not valid base64!!'}};
  vm.runInNewContext(script,{document:{getElementById:id=>nodes[id]},atob,Uint8Array,Blob,URL});
  assert.match(nodes['native-order-status'].textContent,/could not be prepared/i);
  assert.equal(nodes['native-order-download'].href,undefined);
});
