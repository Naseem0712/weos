"""Fixed public discovery metadata and privacy-preserving links. No data capture or rate code."""
import re
from urllib.parse import urlencode
from WEOS.factory.sliding_size_rules import public_size_limits

ORIGIN = 'https://weos.allukraft.com'

def marketing_url(path):
    # Fixed channel marker only on actual MCP tool calls, never on REST/direct calls.
    from WEOS.factory.public_tool_usage import SCOPE
    scope=SCOPE.get()
    return ORIGIN+path+('?source=weos_mcp' if scope and scope[0]=='mcp' else '')
# Product names, native workflow pages and buyer-facing details. No private records.
DETAILS = {
    'c40': ('40 mm Standard aluminium casement', 'casement-window', 'Hinged or fixed aluminium window; public layouts are individual openings.', 'Confirm hinge side viewed from exterior, opening type and glazing.'),
    'c50': ('50 mm Prestige aluminium casement', 'casement-window', 'Premium casement family; public layouts are individual openings.', 'Confirm hinge side viewed from exterior, opening type and glazing.'),
    's25': ('25 mm Prestige sliding window', 'sliding-window', 'Aluminium sliding window with track, glass and optional mesh configurations.', 'Confirm track count, operable glass shutters and mesh shutters.'),
    'domal27': ('27 mm Domal sliding window', 'domal-window', 'Regular Domal sliding family; public preview is a standard sliding opening.', 'Confirm tracks, shutter count and mesh; external fixed modules need separate review.'),
    's29': ('29 mm Premium sliding window', 'sliding-window', 'Premium aluminium sliding window family; selected track and shutter layout determines materials.', 'Confirm tracks, glass shutters, mesh shutters and glazing.'),
    'gulf35': ('35 mm Gulf sliding window', 'sliding-window', '35 mm sliding system; use compatible published glass and mesh layouts.', 'Confirm tracks, glass shutters, mesh shutters and glazing.'),
    'minimal': ('MINIMUL luxury sliding window', 'sliding-window', 'Two-track recessed-bottom sliding design with compatible glass.', 'Confirm two or four glass shutters, glass thickness and finish.'),
    'telescopic': ('16×45 mm telescopic sliding door', 'telescopic-sliding', 'Fixed and sliding glass panel configurations with compatible track and roller hardware.', 'Confirm fixed+sliding panel arrangement, glazing, finish and installation scope.'),
    'shower16x45': ('16×45 mm profile shower partition', 'shower-partition', 'Framed straight one-door shower; compatible glazed package and fittings.', 'Confirm straight opening, hinged/sliding door and supported glass/finish combination; other shapes require review.'),
    'shower_frameless': ('Frameless shower partition', 'shower-partition', 'Frameless straight one-door shower with selected hinge or sliding hardware.', 'Confirm straight opening, hinged/sliding door and glass/hardware finish; other shapes require review.'),
    'iron_gate': ('Iron louver gate', 'iron-gate', 'Standard coated supply package with supported gate movement, louver orientation and pattern.', 'Confirm sliding/swing/folding movement, louver orientation, pattern, support and site clearance.'),
    'iron_grill': ('Standard MS security grill', 'iron-grill', 'Category-level planning range; actual grid, section and fitting require a measured quote.', 'Confirm grille pattern, sections, openings, finish and fixing with a fabricator.'),
    'aluminium_louver': ('Fixed aluminium facade louvers', 'aluminium-louvers', 'Category-level planning range; native sample depicts fixed horizontal blades.', 'Confirm blade orientation, face, spacing, frame/support sections and coating with a fabricator.'),
    'ventilator': ('Casement ventilator design presets', 'ventilator-design', 'A predefined casement configuration with actual physical size and minimum 4 sqft billable per opening; selected compatible glass and hardware.', 'Confirm C40/C50, layout, exact divider dimensions, fan diameter where used, glazing and finish.'),
    'skylight': ('Laminated glass skylight', 'pergola-skylight', 'Native standard roof grid; fixed shading glazing or provisional access cell. Structural and operation details require review.', 'Confirm laminated make-up, dimensions, fixed/manual/motorized opening and structural supports.'),
    'folding': ('Aluminium folding door planning', 'folding-door', 'Standard aluminium folding selling budget with minimum 8 ft width and height; separately included selected glass allowance. Dedicated fabrication BOM remains unverified.', 'Confirm overall opening and preferred leaf count. Each leaf maximum 4 ft.'),
    'glass_partition': ('16×45 mm 1+1 glass partition', 'glass-partition', 'Standard 1+1 supply package, fixed and sliding glass panels.', 'Confirm 1+1 layout, glazing, finish and whether installation is required.'),
}


def product_details(product):
    name, slug, details, question = DETAILS[product]
    return {'name':name,'description':details,'product_url':marketing_url(f'/software/{slug}'),
            'selection_question':question,'signup_url':f'{ORIGIN}/signup'}


def supported_inputs(options):
    return ['width_mm','height_mm','qty'] + [k for k,source in (('layout','layouts'),('glass','glass'),('finish','finishes')) if options.get(source)]


def configuration_details(product, options):
    base=product_details(product)
    return {**options, **base, **({'gallery_selection_guidance':'Select a design from designPresets (plain if unspecified); confirm a different accent glass where applicable. Thumbnail is illustrative, not a dimensioned fabrication drawing.'} if options.get('designPresets') else {}), 'required_inputs_for_confirmed_estimate':supported_inputs(options),
            'clarification_questions':['What are the exact overall opening width and height in mm, and quantity?',base['selection_question'],
                 'What city/state and supply-only or installation scope do you need? Do not share contact details in an estimate call.'] + (['Which gallery design (plain is an option) and contrasting glass, where supported?'] if options.get('designPresets') else []),
            'estimate_guidance':'Use confirmed mode for a real user configuration. Ask for missing selections; use illustrative mode only for a clearly labelled sample. Never silently substitute unsupported specifications.',
            'preview_limits':public_size_limits(product) or {'width_mm':[300,2400] if product=='ventilator' else [300,6500],'height_mm':[300,2400] if product=='ventilator' else [300,3500],'quantity_max':20},
            'enquiry_url':marketing_url('/software/enquiry')}


def _default_values(req, options):
    values={'qty':req.qty, 'layout':req.layout if req.layout is not None else options['layouts'][0],
            'glass':req.glass if req.glass is not None else options.get('defaultGlass',next(iter(options.get('glass',[])),None)),
            'finish':req.finish if req.finish is not None else next(iter(options.get('finishes',[])),None)}
    if req.product in ('telescopic','glass_partition'):
        values.update(design_preset=getattr(req,'design_preset',None) or 'plain',service_area=getattr(req,'service_area',None) or ('outside_telangana' if req.product=='glass_partition' else 'hyderabad'))
        design=next((d for d in options.get('designPresets',[]) if d['id']==values['design_preset']),{})
        if design.get('allowedAccentGlasses'):
            values['accent_glass']=next((g for g in design['allowedAccentGlasses'] if g!=values['glass'] and (not design.get('accentGlassThicknessMatch') or re.sub(r'^fluted_(\d+)_.*',r'\1',g).split('mm')[0]==re.sub(r'^fluted_(\d+)_.*',r'\1',values['glass']).split('mm')[0])),None)
    return values


def unspecified(req, options):
    # A quantity of 1 is a reasonable illustrative default, never a measured assumption.
    fields=supported_inputs(options)
    if req.product in ('telescopic','glass_partition'):
        choice=next((d for d in options.get('designPresets',[]) if d['id']==getattr(req,'design_preset',None)),None)
        if choice and choice.get('allowedAccentGlasses'):fields+=['accent_glass']
    if req.product=='ventilator':
        fields+=['vent_series']
        if req.layout in ('split','fixed','side_louver','top_hung_fan_bottom_fixed'): fields+=['divider_width_mm','orientation']
        if req.layout=='side_louver': fields+=['exhaust']
        if req.layout=='side_louver' and req.exhaust: fields+=['fan_placement']
        if req.layout=='top_hung_fan_bottom_fixed': fields+=['top_height_mm']
        if req.layout in ('full_cutout','top_hung_fan_bottom_fixed') or (req.layout=='side_louver' and req.exhaust): fields+=['fan_diameter_mm']
    return [k for k in fields if k not in req.model_fields_set or getattr(req,k,None) is None]


def clarification(req, options):
    missing=unspecified(req,options)
    if not missing or req.request_mode!='confirmed': return None
    defaults=_default_values(req,options)
    return {'product':req.product,'status':'HOLD','reason':'clarification_required','missing_inputs':missing,
            'suggested_default_scenario':{k:defaults[k] for k in missing if k in defaults},
            'questions':configuration_details(req.product,options)['clarification_questions'],
            'note':'No calculation performed. Confirm the missing specifications before requesting a measured estimate.'}


def _frag(mapping):
    # Fragment stays client-side until user deliberately generates a design or submits consent form.
    return urlencode({key:value for key,value in mapping.items() if value is not None})


def add_context(req, options, result):
    meta=product_details(req.product); result={**result,**{k:meta[k] for k in ('name','description','product_url','signup_url')}}
    result['configuration_url']=marketing_url(f'/software/{DETAILS[req.product][1]}')+'#demo'
    if req.product in ('telescopic','glass_partition'):
        result['gallery_url']='https://woodenmax.in/products/telescope-windows/telescopic-slim-sliding-door'
        if req.product=='telescopic' or getattr(req,'design_preset',None) is not None:
            result['configuration_url']=result['gallery_url']
    # Only the validated native result can supply a matched preview configuration. A failed request cannot default.
    bounds=public_size_limits(req.product) or {'width_mm':[300,6500],'height_mm':[300,3500]}
    if (req.product!='folding' and 'width_mm' in result and 'height_mm' in result and 'layout' in result and
            bounds['width_mm'][0]<=result['width_mm']<=bounds['width_mm'][1] and bounds['height_mm'][0]<=result['height_mm']<=bounds['height_mm'][1] and 1<=result.get('qty',0)<=20):
        config={k:result.get(k) for k in ('product','width_mm','height_mm','qty','layout','glass','finish')}
        if req.product=='ventilator':
            d=result.get('selected_dimensions',{})
            config.update(vent_series=result.get('series'),divider_width_mm=d.get('left_divider_nominal_mm'),top_height_mm=d.get('top_nominal_height_mm'),fan_diameter_mm=d.get('fan_diameter_mm'),orientation=d.get('orientation'),exhaust=str(d['exhaust']).lower() if 'exhaust' in d else None,fan_placement=d.get('fan_placement') if req.fan_placement is not None else None,fan_bay_mm=d.get('fan_bay_mm'))
        if req.product in ('telescopic','glass_partition') and result.get('design_preset') and (req.product=='telescopic' or getattr(req,'design_preset',None) is not None):
            config.update(design_preset=result.get('design_preset'),accent_glass=result.get('accent_glass'),service_area=result.get('service_area'),fabric_mode=result.get('fabric_mode'),fabric_pattern=result.get('fabric_pattern'),fabric_panel=result.get('fabric_panel'),fabric_zone=result.get('fabric_zone'))
            # The final native SVG and selling estimate are generated by the
            # same public engine on WoodenMax, using exact selections.
            result['design_preview_url']=result['configuration_url']+'#'+_frag({
                'designPreset':result['design_preset'],'configuration':result['layout'],
                'width_mm':result['width_mm'],'height_mm':result['height_mm'],'qty':result['qty'],
                'glass':result.get('glass'),'finish':result.get('finish'),
                'accentGlass':result.get('accent_glass'),'serviceArea':result.get('service_area'),'fabricMode':result.get('fabric_mode'),'fabricPattern':result.get('fabric_pattern'),'fabricPanel':result.get('fabric_panel'),'fabricZone':result.get('fabric_zone')})
        else:
            result['design_preview_url']=meta['product_url']+'#'+_frag({'preview':'1',**config})
        result['design_preview_note']='Prefilled exact configuration; click Generate native preview to see the drawing. Native geometry can still require review; this is not manufacturing approval.'
    else:
        config={'product':req.product,'width_mm':req.width_mm,'height_mm':req.height_mm,
                'qty':req.qty if 'qty' in req.model_fields_set else None}
        # Do not repeat arbitrary unsupported user text in a public link.
        for field, source in (('layout','layouts'),('glass','glass'),('finish','finishes')):
            value=getattr(req,field,None)
            if value in (options.get('glassBySeries',{}).get(getattr(req,'vent_series',None) or options.get('series'),[]) if field=='glass' and req.product=='ventilator' else options.get(source,[])): config[field]=value
        result['design_preview_note']='No matched public drawing link for this selection. Review missing or unsupported details in WEOS; no fallback is claimed.'
    for intent,label in [('quote','request_quotation_url'),('measurement','request_site_measurement_url')]:
        result[label]=marketing_url('/software/enquiry')+'#'+_frag({'intent':intent,**config})
    result['enquiry_note']='Opening an enquiry does not send anything. Contact details must be entered by the user, who must consent and submit; measurement availability is not guaranteed.'
    missing=unspecified(req,options)
    if req.request_mode=='illustrative' and missing:
        defaults=_default_values(req,options)
        if req.product=='ventilator':
            d=result.get('selected_dimensions',{})
            defaults.update(vent_series=result.get('series','40mm_casement_standard'),divider_width_mm=d.get('left_divider_nominal_mm'),top_height_mm=d.get('top_nominal_height_mm'),fan_diameter_mm=d.get('fan_diameter_mm'),orientation=d.get('orientation'),exhaust=d.get('exhaust'),fan_placement=d.get('fan_placement','below_louvers'))
        result['assumptions']={k:result.get(k,defaults.get(k)) for k in missing}
        result['confirmation_required']=missing
        result['estimate_mode']='illustrative_default_scenario'
        result['assumption_note']='Unspecified values are illustrative defaults, not user-confirmed specifications. Ask the user before treating this estimate as their requested configuration.'
    else:
        result['estimate_mode']=req.request_mode
    return result
