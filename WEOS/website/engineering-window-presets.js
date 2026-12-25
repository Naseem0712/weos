/* Shared read-only layout recipes. No customer, price, quote or stock data. */
(function(root){
  const panel=(widthMm,role,handleSide='right')=>({widthMm,role,handleSide});
  const band=(heightMm,panels)=>({heightMm,panels});
  const casement=(product,width,height,glass,colour,bands)=>({product,sectionSeries:product,system:'casement',width,height,glass,colour,casementLayout:{bands},glassShutters:bands[0].panels.length});
  const slider=(product,width,height,glass,colour,trackCount,glassShutters,extra={})=>({product,sectionSeries:product,system:'sliding',width,height,glass,colour,trackCount,glassShutters,opening:'side',openingExplicit:true,...extra});
  const designs=[
    {id:'W01',name:'50 mm · fixed top / four-panel combination',details:'2400 × 2100 · top 450; 600 + 1200 + 600 · bottom 4 × 600 · 22 mm DGU · Matt Black',entry:casement('50mm_casement_prestige',2400,2100,'dgu_5_12_5','matt_black',[
      band(450,[panel(600,'fix'),panel(1200,'fix'),panel(600,'fix')]),
      band(1650,[panel(600,'fix'),panel(600,'openable','right'),panel(600,'openable','left'),panel(600,'fix')])]),
      note:'Exterior view: verify outward handing and selected DGU glass makeup before manufacture.'},
    {id:'W02',name:'40 mm · independently split centre bay',details:'1850 × 1575 · 535 / 810 / 505 · centre upper fixed 1075, lower top hung 500 · 6 mm toughened · Wood grain',entry:casement('40mm_casement_standard',1850,1575,'6mm_toughened','wood_oak',[
      band(1575,[panel(535,'openable','right'),{...panel(810,'fix'),subdivision:{axis:'horizontal',firstRatio:1075/1575,children:[{role:'fix'},{role:'top_hung'}]}},panel(505,'openable','left')])]),
      note:'Editable unequal local split. Verify actual side-swing handing and top-hung stay capacity.'},
    {id:'W03',name:'29 mm · three tracks / three glass',details:'2875 × 1935 · 3 tracks / 3 glass · dual centre interlock · 8 mm clear toughened · Matt Black · SS304 rail',entry:slider('29mm_premium',2875,1935,'8mm_toughened','matt_black',3,3,{trackRailMaterial:'ss'}),note:'Centre gets slim + reinforced interlocks from the engine; confirm SS304 grade of selected rail and exact series cutting rules.'},
    {id:'W04',name:'27 mm Domal · sliding + external fixed',details:'2235 × 1487 · left fixed 785, right sliding 1450 · tube 25 × 50 · 2 tracks / 2 glass · 5 mm toughened · Matt Black',entry:slider('27mm_domal',2235,1487,'5mm_clear_toughened','matt_black',2,2,{partitions:[{side:'left',sizeMm:785,role:'fix',connector:{faceMm:25,depthMm:50}}]}),note:'Choose the fixed frame series and actual 25 × 50 tube wall thickness, rate, kg/m and stock length; engine will mark incomplete inputs HOLD.'},
    {id:'W05',name:'35 mm Prestige · sliding + integrated mesh',details:'2645 × 1765 · 3 tracks / 2 glass / 1 mesh · 10 mm clear toughened · Dark Grey · SS304 mesh',entry:slider('35mm_prestige',2645,1765,'10mm_toughened','dark_grey',3,2,{mesh:true,meshShutters:1,meshType:'standard',meshName:'SS304 mesh — confirm catalogue grade'}),note:'Select exact Dark Grey finish from the workspace and verify SS304 mesh grade and fabric deductions.'},
    {id:'W06',family:'sliding',name:'16×45 Minimal · one fixed + two sliding',details:'3275 × 2450 · 1 fixed / 2 sliding · 12 mm clear toughened · Matt Black · SS304 rail',blocked:'HOLD: choose the actual three-leaf track/profile system. Existing MINIMUL only supports its verified 2/4 glass recipe; 16×45 telescopic has different glass/hardware limits. No substitution.',requested:{width:3275,height:2450,fixed:1,sliding:2,glass:'12mm_toughened',colour:'matt_black',trackRail:'SS304'}},
    {id:'W07',name:'50 mm · top and bottom fixed / two opening',details:'1675 × 2750 · 800 / 875 · top 550, middle 1600, bottom 600 · 8 mm toughened · Texture Black',entry:casement('50mm_casement_prestige',1675,2750,'8mm_toughened','black_texture',[
      band(550,[panel(800,'fix'),panel(875,'fix')]),band(1600,[panel(800,'openable','right'),panel(875,'openable','left')]),band(600,[panel(800,'fix'),panel(875,'fix')])]),
      note:'Exterior view: verify outward handing before fabrication.'}
  ];
  root.WEOS_ENGINEERING_WINDOW_PRESETS=designs;
  if(typeof module!=='undefined' && module.exports) module.exports=designs;
})(typeof window!=='undefined'?window:globalThis);
