"""Bounded anonymous native product demos. Never serialize complete engine responses."""
from typing import Literal
import re
from xml.etree import ElementTree as ET
from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool
from WEOS.api.public_mcp import Request, PRODUCTS, get_configurations, slots, rest_call, VENT_FIELDS, vent_kwargs, check_choices, selection_hold, check_public_size, telescopic_gallery_args
from WEOS.factory.tenant_catalogue import vendor_gst, memoize_export_catalogue_reads
from WEOS.factory.public_reference_pricing import shower_preview, category_budget, MISSING
from WEOS.factory.sliding_size_rules import PUBLIC_SERIES, ONLINE_WIDTH_MM

router = APIRouter(prefix='/api/public/v1')
Extra = Literal['folding','glass_partition','railing','staircase','aluminium_louver','iron_gate','iron_grill','pergola','skylight','ventilator']
class Demo(BaseModel):
    model_config=ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)
    product: Literal['c40','c50','s25','domal27','s29','gulf35','minimal','telescopic','shower16x45','shower_frameless','folding','glass_partition','railing','staircase','aluminium_louver','iron_gate','iron_grill','pergola','skylight','ventilator']
    width_mm: float = Field(ge=300,le=ONLINE_WIDTH_MM)
    height_mm: float = Field(ge=300,le=10000)
    qty: int = Field(default=1, ge=1,le=20)
    layout: str|None = Field(default=None,max_length=25)
    glass: str|None = Field(default=None,max_length=36,pattern=r'^[a-z0-9_]+$')
    finish: str|None = Field(default=None,max_length=24)
    design_preset: str|None = Field(default=None,max_length=32,pattern=r'^[a-z0-9-]+$')
    accent_glass: str|None = Field(default=None,max_length=36,pattern=r'^[a-z0-9_]+$')
    service_area: Literal['hyderabad','telangana','outside_telangana']|None = None

    vent_series: Literal["40mm_casement_standard","50mm_casement_prestige"] | None = None
    fan_diameter_mm: float | None = Field(default=None, gt=0, le=2400)
    fan_placement: Literal["below_louvers","above_louvers","left_of_louvers","right_of_louvers","glass_cutout"] | None = None
    fan_bay_mm: float | None = Field(default=None, gt=0, le=2400)
    divider_width_mm: float | None = Field(default=None, gt=0, le=2400)
    top_height_mm: float | None = Field(default=None, gt=0, le=2400)
    orientation: Literal["left","right"] | None = None
    exhaust: bool | None = None

    @model_validator(mode="after")
    def validate_vent_only(self):
        if self.product not in ("telescopic","glass_partition") and any(v is not None for v in (self.design_preset,self.accent_glass,self.service_area)):
            raise ValueError("Gallery options apply to glass partitions only")
        if self.product not in PUBLIC_SERIES and (self.width_mm>6500 or self.height_mm>3500):
            raise ValueError("Size exceeds the existing native preview bounds for this product.")
        if self.product != "ventilator" and (any(getattr(self,k,None) is not None for k in VENT_FIELDS) or self.layout is not None and len(self.layout)>24):
            raise ValueError("Ventilator-specific options require the ventilator product")
        return self

EXTRAS={'folding','glass_partition','railing','staircase','aluminium_louver','iron_gate','iron_grill','pergola','skylight','ventilator'}

def _image(svg):
    # Public native renderers emit their own SVG. Reject, never strip, unexpected content.
    if not isinstance(svg,str) or len(svg)>500_000: return None
    if re.search(r'<!DOCTYPE|<!ENTITY|<\?xml-stylesheet|₹|\b(?:INR|cost|profit|margin|markup|price|purchase|gst)\b',svg,re.I): return None
    root=ET.fromstring(svg)
    if root.tag.split('}')[-1]!='svg': return None
    for el in root.iter():
        if el.tag.split('}')[-1].lower() in {'script','style','foreignobject','iframe','image','a','metadata','animate','animatecolor','animatemotion','animatetransform','set'}: return None
        for key,val in el.attrib.items():
            local=key.split('}')[-1].lower()
            if local.startswith('on') or local=='href' and not val.startswith('#'): return None
            if re.search(r'price|cost|markup|profit|rate|margin|purchase|gst|customer|vendor|account',local,re.I): return None
            if local=='style' and re.search(r'@import|expression\s*\(|javascript:|data:|\\',val,re.I): return None
            if re.search(r'url\s*\(',val,re.I):
                targets=re.findall(r'url\s*\(([^)]*)\)',val,re.I)
                if not targets or any(not re.fullmatch(r'#[A-Za-z0-9_.:-]+',x.strip().strip("\"'")) for x in targets): return None
    return svg

@memoize_export_catalogue_reads
def build(req):
    p,w,h,n=req.product,req.width_mm,req.height_mm,req.qty
    response={'product':p,'size_mm':[w,h],'qty':n,'area_sqft':round(w*h*n/92903.04,2),'status':'HOLD','note':'Native design preview only. Final rates, deductions, structural suitability and hardware capacity require review. No production release.'}
    svg=None; materials=[]; price=None
    if p in PRODUCTS and p not in EXTRAS:
        r=Request(product=p,width_mm=w,height_mm=h,qty=n,layout=req.layout,glass=req.glass,finish=req.finish,design_preset=req.design_preset,accent_glass=req.accent_glass,service_area=req.service_area)
        f,_,series=PRODUCTS[p]; options=get_configurations(p)
        layout=r.layout or options['layouts'][0]; glass=r.glass or options.get('defaultGlass',options['glass'][0]); finish=r.finish or options.get('finishes',[None])[0]
        check_choices(options,layout,glass,finish)
        check_public_size(p,w,h,layout)
        response.update(layout=layout,glass=glass,finish=finish)
        if f=='shower':
            from WEOS.factory.shower_engine import shower_svg,compute_shower
            try: cfg,q,price=shower_preview(p,w,h,n,layout,glass,finish)
            except ValueError:
                # Preserve the geometry-only workflow for nonstandard sizes/finishes;
                # a price hold never becomes a fabricated selling amount.
                if not 600<=w<=3000 or not 1000<=h<=3000: raise
                cfg=dict(widthMm=w,heightMm=h,operation=layout,shape='straight',frameKind='profile' if p=='shower16x45' else 'frameless',glassThicknessMm=int(glass.split('mm')[0]),glassKind='plain',glassColour='clear',colour=finish)
                q=compute_shower(cfg);response['price_review_note']='This shower is outside the published straight one-door tariff dimensions or hardware-finish selection. Confirm a measured quotation.'
            svg=shower_svg(cfg,quote=q); materials=['Clear toughened glass panels','One compatible door hardware package','16 × 45 mm frame' if p=='shower16x45' else 'Frameless glass fittings','Seals and handle']
            response['panel_counts']={k:q[k] for k in ('fixCount','slideCount','openableCount')}
            response['scope']='Supply only; transport and fitting separate'
        elif f=='telescopic':
            from WEOS.factory.woodenmax_telescopic import WoodenMaxTelescopicPreviewBody,telescopic_public_preview
            q=telescopic_public_preview(WoodenMaxTelescopicPreviewBody(width=w,height=h,qty=n,configuration=layout,glass=glass,finish=finish,**telescopic_gallery_args(r,options,glass))); svg=q['svg']; price=q.get('priceBeforeGst'); materials=['16 × 45 mm frame',q['hardwareSummary'],'Glass panels']; response.update(layout=q['configuration'],scope=q['serviceNote'],design_preset=q['designPreset'],accent_glass=q['accentGlass'],service_area=q['serviceArea'])
        elif p=='minimal':
            from WEOS.factory.woodenmax_minimul import minimul_public_preview
            q=minimul_public_preview(width=w,height=h,qty=n,glass=glass,colour=finish,glassShutters=int(layout)); svg=q['svg']; price=q.get('priceBeforeGst'); materials=['MINIMUL profiles','Glass shutters','Recessed bottom track','Compatible operating hardware']; response['scope']=q.get('serviceScope')
        else:
            from WEOS.factory.woodenmax_window_preview import FINDER_PAGE,locked_window_preview
            args=dict(opening=layout) if f=='casement' else dict(zip(('tracks','glass_count','mesh_count'),map(int,layout.split('-'))))
            q=locked_window_preview(FINDER_PAGE,w,h,glass,finish,n,series=series,**args); svg=q.get('previewSvg'); price=q.get('priceBeforeGst'); response['scope']=q.get('serviceScope'); response.update(reason=q['publicPriceReason']) if q.get('publicPriceReason') else None; materials=['Aluminium outer frame','Glass','Compatible opening hardware'] if f=='casement' else ['Aluminium track and sash','Glass shutters','Interlock and operating hardware']
        if 'q' in locals() and isinstance(q,dict) and q.get("glazingValidation"):
            response["glazingValidation"]=q["glazingValidation"]
    elif p in EXTRAS:
        if p in {'ventilator','skylight','folding'}:
            from WEOS.api.public_mcp import compute, _get_configurations
            opt=_get_configurations(p); layout=req.layout or opt['layouts'][0]; glass=req.glass or opt.get('defaultGlass'); finish=req.finish or next(iter(opt.get('finishes',[])),None)
            if p=='ventilator':
                from WEOS.factory.ventilator_public import estimate
                q=estimate(w,h,n,layout,glass,finish,include_svg=True,**vent_kwargs(req));image=_image(q.pop('svg',None));hold_code=q.pop('hold_code','no_public_price')
                return response|q|{'svg':image,'materials':[('50mm' if q.get('series')=='50mm_casement_prestige' else '40mm')+' casement profile system','Selected glass and fittings'],'note':q.get('note') or q.get('reason'),'reason':hold_code} if q['status']=='HOLD' else response|q|{'svg':image,'materials':[('50mm' if q.get('series')=='50mm_casement_prestige' else '40mm')+' casement profile system','Selected glass and fittings']}
            if p=='skylight':
                from WEOS.factory.public_skylight import skylight_public_preview
                q=skylight_public_preview(w,h,n,layout,glass,finish); response.update(layout=layout,glass=glass,finish=finish,design=q.get('design'),scope=q['serviceScope'],price_review_note=q.get('reason') or q['notice']);out=_finish(response,q.get('svg'),['MS roof frame and grid','Selected laminated glass','Pressure-plate fixing system'],q.get('priceBeforeGst'));
                if out['status']=='indicative': out.pop('price_review_note',None);out['note']=q['notice']
                return out
            q=compute(Request(product=p,width_mm=w,height_mm=h,qty=n,layout=layout,glass=glass,finish=finish));return response|q
        if p!='iron_gate' and any((req.layout,req.glass,req.finish)): raise ValueError('Extra options unavailable in this demo')
        if p=='iron_gate':
            from WEOS.factory.public_reference_pricing import gate_preview,gate_svg,gate_options,gate_public_geometry
            if req.glass or req.finish not in (None,'matt_black'): raise ValueError('Unsupported gate finish/glazing')
            layout=req.layout or gate_options()['layouts'][0]
            q,price=gate_preview(w,h,n,layout)
            if q is not None:
                design=gate_public_geometry(q);svg=gate_svg(q);materials=[str(design['frame_mm'])+' mm MS frame',str(design['infill_sections_mm'])+' mm MS infill','Compatible operating hardware']
                response.update(layout=layout,finish='matt_black',design=design,scope=gate_options()['priceScope'])
                return _finish(response,svg,materials,price)
            response['price_review_note']='Published gate tariff unavailable; the fallback drawing has different sections and is not priced.'
        if p in {'iron_gate','iron_grill'}:
            from WEOS.factory.gate_engine import compute_gate,gate_svg
            cfg=dict(widthMm=w,heightMm=h,bayType='sliding_gate' if p=='iron_gate' else 'fixed_grill',frameSectionId='ms_shs_75x75_3_0',leafFrameSectionId='ms_shs_75x75_3_0',louverSectionId='ms_shs_25x25_2_0',louverGapMm=25,louverSpacingMode='fixed_gap')
            q=compute_gate(cfg); svg=gate_svg(cfg,quote=q); materials=['MS hollow frame','MS hollow infill','Compatible fixing or moving hardware']
        elif p in {'railing','staircase'}:
            from WEOS.factory.railing_engine import compute_railing,railing_svg
            cfg=dict(shape='straight',lengthMm=w,heightMm=h,panels=2,handrail=False,supportSystem='block') if p=='railing' else dict(shape='staircase',stairSteps=6,stairRunMm=w/6,stairRiseMm=h/6,panels=2,glassHeightMm=900,stairMountType='side')
            q=compute_railing(cfg); svg=railing_svg(cfg,quote=q); materials=['Glass panels','Compatible base support or block system','Anchors']; response['note']+=' Stair height/width inputs represent gross rise and run.' if p=='staircase' else ''
        elif p=='ventilator':
            from WEOS.factory.ventilator_engine import compute_ventilator,ventilator_svg
            cfg=dict(widthMm=w,heightMm=h,mode='split'); q=compute_ventilator(cfg); svg=ventilator_svg(cfg,quote=q); materials=['Aluminium frame','Glazing','Compatible ventilator fittings']
        elif p in {'aluminium_louver','cladding','pergola','skylight'}:
            product={'aluminium_louver':'louvers_stub','cladding':'acp_stub','pergola':'pergola_stub','skylight':'pergola_stub'}[p]
            line=dict(product=product,productType=product,width=w,height=h,qty=n)
            if p=='aluminium_louver':
                from WEOS.factory.gate_engine import compute_gate,gate_svg
                cfg=dict(bayType='fixed_louvers',widthMm=w,heightMm=h,frameSectionId='al_rect_63x38x1_2',louverSectionId='al_sil_150420_2_0',louverOrientation='horizontal',louverGapMm=45,louverSpacingMode='fixed_gap')
                q=compute_gate(cfg); svg=gate_svg(cfg,quote=q); materials=['63×38×1.2 mm aluminium outer frame','60×40×2 mm aluminium blades','Compatible supports and fixing']; return _finish(response,svg,materials,price)
            if p in {'pergola','skylight'}: line.update(system='pergola',productType='pergolas',options={'pergola':{'postHeightMm':2700,'roof':'glass' if p=='skylight' else 'louvers','rafterMaxPitchMm':800,'kerfMm':3,'louverGapMm':40,'coverThicknessMm':8,'coverSetbackMm':5,'sections':{'post':{'id':'al_sil_170277_4_0'},'front':{'id':'al_sil_150379_2_0'},'side':{'id':'al_sil_150379_2_0'},'rafter':{'id':'al_sil_150420_2_0'},'louver':{'id':'al_sil_150367_1_2'}}}})
            if p=='cladding':
                from WEOS.factory.special_schematics import surface_svg
                svg=surface_svg(line)
            else:
                from WEOS.factory.pergola_engine import calculate,drawing
                q=calculate(line); svg=drawing(q); response['note']+=' Geometry draft: check spans, roof slope, anchors and section selection.'
            materials={'aluminium_louver':['Aluminium blades','Frame/support sections'],'cladding':['Surface panel','Support framing and fixings'],'pergola':['Posts and beams','Rafters','Louver roof'],'skylight':['Glazed roof','Support framing','Compatible glazing fixings']}[p]
        elif p=='folding':
            from WEOS.factory.pipeline import generate_job
            from WEOS.factory.svg_export import render_svg_string
            job=generate_job(w,h,'29mm_premium',system='bifold',fold_left=2,fold_right=2,glass='5mm_clear_toughened',colour='black_matt',drawing_only=True,public_quote=True); svg=render_svg_string(job.drawing,annotations=True,include_plan=True); materials=['Aluminium leaf frames','Glass','Compatible folding hardware']
        elif p=='glass_partition':
            from WEOS.factory.woodenmax_telescopic import WoodenMaxTelescopicPreviewBody,telescopic_public_preview
            materials=['16×45 mm aluminium profile','8 mm clear toughened glass panels','Sliding track and compatible partition fittings']
            try:
                q=telescopic_public_preview(WoodenMaxTelescopicPreviewBody(width=w,height=h,qty=n,
                    configuration='1+1',glass='8mm_toughened',finish='matt_black',**telescopic_gallery_args(req,get_configurations('glass_partition'),'8mm_toughened')))
                svg=q['svg'];price=q.get('priceBeforeGst')
            except ValueError:
                if req.design_preset not in (None,'plain') or req.accent_glass is not None: raise
                from WEOS.factory.glass_partition_engine import compute_partition,partition_svg
                cfg=dict(widthMm=w,heightMm=h,partitionConfig='1+1',glassThicknessMm=8,glassId='8mm_clear_toughened',colour='black_matt',qty=n);q=compute_partition(cfg,geometry_only=True);svg=partition_svg(q)
                response['price_review_note']='Selected opening is outside the verified 1+1 public selling package. Select a supported configuration in WEOS.'
            response.update(layout='1+1',glass='8mm_toughened',finish='matt_black',scope='Supply only; transport and fitting separate')
    else: raise ValueError('Unsupported product')
    return _finish(response,svg,materials,price)

def _finish(response,svg,materials,price):
    image=_image(svg)
    if not image:
        response.pop('price_review_note',None)
        return response|{'reason':'native_preview_unavailable','note':'Native preview unavailable for this selection; use the signed-in product workflow.'}
    response.update(svg=image,materials=materials)
    if price and all(isinstance(price.get(k),(int,float)) and price[k]>0 for k in ('unitPrice','lineTotal')):
        response.update(status='indicative',currency='INR',unit_before_gst=price['unitPrice'],total_before_gst=price['lineTotal'],note='Indicative selling estimate before GST. '+str(response.get('scope') or 'Confirm fitting and delivery separately')+'. Not a final offer or fabrication release.')
    if response['status']=='HOLD':
        w,h=response['size_mm'];budget=category_budget(response['product'],w,h,response['qty'])
        if budget:
            response.update(budget,status='indicative_range',note=budget['budget_basis']+' Verify site and structural suitability before fabrication.')
        else:
            response.setdefault('reason','no_public_price')
            response['note']=response.pop('price_review_note',MISSING.get(response['product'],'No verified public tariff for this selection. Request a measured quote.'))+' Native design remains available.'
    review=response.get("glazingValidation") or {}
    if review.get("status")=="HOLD":
        response["note"] += " Fabrication HOLD: " + " ".join(review.get("checks",[]))
    return response

async def _marketing_preview(req: Demo):
    async with slots:
        token=vendor_gst.set(None)
        try: return await run_in_threadpool(build,req)
        except ValueError as exc: return selection_hold(req.product,exc)
        except Exception: return {'product':req.product,'status':'HOLD','note':'Native engine preview did not complete. Retry or contact WEOS support.','reason':'native_engine_error'}
        finally: vendor_gst.reset(token)

@router.post('/marketing-preview')
async def marketing_preview(req: Demo):
    return await rest_call('marketing_preview', _marketing_preview, req, product=req.product)
