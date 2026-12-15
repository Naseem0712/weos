/* Run with WEOS_TEST_CHROMIUM pointing to Chromium and playwright on NODE_PATH. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { chromium } = require('playwright');
const source = fs.readFileSync(__dirname + '/website/index.html', 'utf8');
const start = source.indexOf('<div id="gateTools"');
const end = source.indexOf('<div id="ventTools"', start);
const styles = [...source.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map(x => x[1]).join('\n');
const controls = source.slice(start, end).replace('class="rail-tools hidden"', 'class="rail-tools"');
const startSync = source.indexOf('function syncGateUiRows()');
const sync = source.slice(startSync, source.indexOf('function gateCfgFromUi()', startSync));
const legacyStyle = styles.replace(/\/\* Gate, grill and louver controls[\s\S]*?#gateTools \.gate-size-qty\{order:1\}/, '#gateTools .rt-row input{font-size:16px}');
assert.notEqual(styles, legacyStyle);
const fixture = (css) => `<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
<style>${css}</style><section id="view-cart"><div class="panel cart-tools cart-inspector">${controls}</div></section>
<script>(()=>{
const $ = id => document.getElementById(id), state = {};
function syncGateUnitLabels(){}
${sync}
for (const id of ['gtFrameSec','gtWallPostSec','gtLeafSec','gtLouverSec','gtSupportSec','gtGrillSec','gtTrackChSec','gtTrackBarSec']) {
  const select = $(id);
  const wrap = document.createElement('div'); wrap.className = 'sec-picker';
  select.before(wrap); wrap.append(select);
  select.style.cssText = 'position:absolute;opacity:0;pointer-events:none;width:1px;height:1px';
  const btn = document.createElement('button'); btn.className = 'sec-picker-btn';
  btn.textContent = 'MS SHS 75x75 × 3 · MS-SHS-75x75-T3 · 75×75×3 mm · Iron / MS · Square hollow';
  wrap.append(btn);
}
document.addEventListener('change', syncGateUiRows);
syncGateUiRows();
})();</script>`;
(async()=>{
  const browser = await chromium.launch({executablePath:process.env.WEOS_TEST_CHROMIUM,args:['--no-sandbox']});
  try {
    const compact = fixture(styles), legacy = fixture(legacyStyle);
    for (const width of [320,390,430,1180]) {
      const page = await browser.newPage({viewport:{width,height:900}});
      page.on("pageerror", error=>console.log("PAGE",error.message));
      await page.setContent(legacy);
      const old = (await page.locator('#gateTools').boundingBox()).height;
      await page.setContent(compact);
      const panel = page.locator('#gateTools');
      const fit = async () => assert.ok(await panel.evaluate(g=>g.scrollWidth<=g.clientWidth+1));
      const pair = async (s1,s2) => {
        const [a,b] = await Promise.all([page.locator(s1).boundingBox(),page.locator(s2).boundingBox()]);
        assert.ok(a && b && a.x + a.width <= b.x+1 && Math.abs(a.y-b.y)<8, `${width}: ${s1} and ${s2}`);
      };
      await fit();
      if(width<=800){
        await pair('#gtWidth','#gtHeight');
        await pair('#gtSizeUnit','#gtQty');
        await pair('#gtFoldLeft','#gtFoldRight');
        await pair('#gtMsRate','#gtMsBarKg');
        await pair('#gtMsStock','#gtAlRate');
        await pair('#gtCoat','#gtFab');
        assert.equal(await page.locator('#gtWidth').evaluate(x=>getComputedStyle(x).fontSize),'16px');
        assert.ok((await panel.boundingBox()).height < old*.8);
      } else assert.equal((await panel.boundingBox()).height,old,'desktop height unchanged');
      await page.selectOption('#gtBayType','fixed_grill');
      assert.equal(await page.locator('#gtHinges').isVisible(),false);
      assert.equal(await page.locator('#gtGrillRow').isVisible(),true);
      await page.selectOption('#gtGrillStyle','diagonal');
      assert.equal(await page.locator('#gtDirection').isVisible(),false);
      await fit();
      await page.selectOption('#gtBayType','sliding_swing_gate');
      assert.equal(await page.locator('#gtTrackRow').isVisible(),true);
      assert.equal(await page.locator('#gtMixedSwingSide').isVisible(),true);
      await fit();
      console.log(width, 'px: layout fits; old height', Math.round(old), "new", Math.round((await panel.boundingBox()).height));
      await page.close();
    }
  } finally {await browser.close();}
})().catch(err=>{console.error(err);process.exitCode=1});
