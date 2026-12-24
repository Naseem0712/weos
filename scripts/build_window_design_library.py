"""Create a compact, versioned WEOS design library from tested native layouts.

Inputs must be native preset JSON and native-generated SVGs. Cropping removes
non-elevation annotation/plan margin for cards; actual canvas and quotation
continue to use the native calculator and its independent exact profile rules.
"""
from pathlib import Path
from xml.etree import ElementTree as ET
import argparse,json,math,re
ET.register_namespace('', 'http://www.w3.org/2000/svg')

def compact_svg(path):
    root=ET.fromstring(path.read_text())
    if root.tag.split('}')[-1]!='svg':raise ValueError(path)
    original=root.get('data-elevation-box')
    if original:
        nums=list(map(float,original.split()))
        if len(nums)==4 and all(math.isfinite(n) for n in nums) and min(nums[2:])>0:
            x,y,w,h=nums;margin=max(w,h)*.035
            root.set('viewBox',f'{x-margin:.3f} {y-margin:.3f} {w+2*margin:.3f} {h+2*margin:.3f}')
            root.set('width',str(round(w+2*margin,3)));root.set('height',str(round(h+2*margin,3)))
    # SVG 1.1-compatible representation of the native rgba paint; identical
    # intended colors in browsers and offline vector/PDF renderers.
    for parent in list(root.iter()):
        for child in list(parent):
            if child.get("data-dim")=="1":parent.remove(child)
    for el in root.iter():
        for paint in ("fill","stroke"):
            match=re.fullmatch(r"rgba\(\s*(\d+),\s*(\d+),\s*(\d+),\s*([0-9.]+)\s*\)",el.get(paint,""))
            if match:
                rgb=tuple(map(int,match.groups()[:3]));alpha=float(match.group(4))
                if max(rgb)<=255 and 0<=alpha<=1:
                    existing=float(el.get(paint+"-opacity","1"));el.set(paint,"#%02x%02x%02x"%rgb)
                    el.set(paint+"-opacity",f"{alpha*existing:g}")
        if el.tag.split('}')[-1].lower() in {'script','foreignobject','iframe','image','a','animate','set','metadata'}:raise ValueError(f'Unsafe native SVG tag in {path.name}')
        for k,v in list(el.attrib.items()):
            if k.startswith('data-'):del el.attrib[k]
            elif k.split('}')[-1].lower().startswith('on') or (k.split('}')[-1].lower()=='href' and not v.startswith('#')):raise ValueError(f'Unexpected active SVG attribute in {path.name}')
    # Keep every geometrical line and fill; the viewport crops only the card.
    # No regenerated art or copied product photographs.
    return ET.tostring(root,encoding='unicode',short_empty_elements=True)

def write_library(cas,sliding,cas_svg,slide_svg,output):
    ca=json.loads(cas.read_text());sl=json.loads(sliding.read_text())
    output.mkdir(parents=True,exist_ok=True)
    records=ca+sl
    for i,r in enumerate(records):
        r['geometryState']='HOLD' if r.get('config',{}).get('partitions') else 'native_layout'
        r['review']=r.get('review') or r.pop('note','')
    chunk_index=0
    def write_chunks(rows, resolver, assign):
        nonlocal chunk_index
        for idx in range(0,len(rows),10):
            chunk_index+=1
            asset=f'window-design-thumbs-{chunk_index}.json'
            group=rows[idx:idx+10];chunk={}
            for r in group:
                p=resolver(r)
                chunk[r['id']]=compact_svg(p)
                assign(r,asset)
            (output/asset).write_text(json.dumps(chunk,separators=(',',':'),ensure_ascii=False))
    for series,suffix in [('40mm_casement_standard','C40'),('50mm_casement_prestige','C50')]:
        write_chunks(ca,lambda r:cas_svg/f'{r["id"]}-{suffix}.svg',lambda r,asset:r.setdefault('thumbAssetBySeries',{}).__setitem__(series,asset))
    write_chunks(sl,lambda r:slide_svg/f'{r["id"]}.svg',lambda r,asset:r.__setitem__('thumbAsset',asset))
    (output/'window-design-presets.json').write_text(json.dumps(records,separators=(',',':'),ensure_ascii=False))
    print(f'{len(records)} patterns: {len(ca)} casement, {len(sl)} sliding; {chunk_index} lazy native SVG chunks')
if __name__=='__main__':
    p=argparse.ArgumentParser()
    for n in ('cas','sliding','cas_svg','slide_svg','output'):p.add_argument(n,type=Path)
    a=p.parse_args();write_library(a.cas,a.sliding,a.cas_svg,a.slide_svg,a.output)
