const fs = require('node:fs'),vm = require('node:vm'),assert = require('node:assert/strict');
const html = fs.readFileSync(__dirname + '/website/index.html','utf8');
const deviceFn = html.slice(html.indexOf('function cutListDeviceClass'), html.indexOf('function persistCompanyGst'));
const ctx = vm.createContext({});
vm.runInContext(deviceFn,ctx);
for (const [info,expected] of [
  [{userAgent:'iPhone Mobile',platform:'iPhone',maxTouchPoints:5},'phone'],
  [{userAgent:'Mozilla Macintosh Version/18',platform:'MacIntel',maxTouchPoints:5},'tablet'],
  [{userAgent:'Android Linux; Tablet',platform:'Linux armv8'},'tablet'],
  [{userAgent:'Android Mobile',userAgentData:{mobile:true,platform:'Android'}},'phone'],
  [{userAgent:'Windows NT',platform:'Win32',maxTouchPoints:10},'computer'],
  [{userAgent:'Macintosh',platform:'MacIntel',maxTouchPoints:0},'computer'],
  [{userAgent:'Windows Phone Android Mobile'},'phone'],
  [{userAgent:'Android TV'},'other'],
]) assert.equal(ctx.cutListDeviceClass(info),expected);
assert.match(html,/ownerVendorDeviceSymbols\(row.activity\?\.devices\)/);
assert.match(html,/opened in browser/);
assert.match(html,/opened as installed app/);
console.log('PASS: coarse local device signals, browser/installed icons and iPad desktop mode.');
