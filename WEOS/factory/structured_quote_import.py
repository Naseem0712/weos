"""Review-first outside quote ingestion: never evaluate formulas or guess values."""
from __future__ import annotations
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
from pathlib import PurePath
import re
from typing import Mapping
from zipfile import ZipFile
MAX_FILE_BYTES=8*1024*1024
MAX_SHEETS=12
MAX_ROWS=1200
MAX_COLS=64
MAX_LINE_ITEMS=120
MAX_TEXT=30000

def text(v):
    if v is None:return ""
    if hasattr(v,"isoformat"):return v.isoformat()
    return str(v).strip()

def number(v):
    if isinstance(v,bool) or v is None:return ""
    raw=text(v).replace(",","").replace("₹","").strip()
    raw=re.sub(r"^(?:INR|Rs\.?)\s*","",raw,flags=re.I)
    if not re.fullmatch(r"-?\d+(?:\.\d+)?",raw):return ""
    try:
        d=Decimal(raw)
        return format(d,"f") if d.is_finite() else ""
    except InvalidOperation:return ""

def label(v):
    return re.sub(r"[^a-z0-9%]+"," ",text(v).lower()).strip()

def header_field(v):
    h=label(v)
    groups={
      "description":{"description","descriptions","item description","product description","specification","specifications","details","detail"},
      "name":{"name","item","item name","product","product name","particulars","particular"},
      "qty":{"qty","quantity","count","nos","no of pcs","pcs","number of pieces"},
      "area":{"area","sft","sqft","sq ft","area sft","area sqft","area sq ft","rft","length rft","area sq m","area sqm","total area","total area sft","weight kg","weight"},
      "unit":{"unit","units","uom","unit of measure","measurement unit"},
      "rate":{"rate","unit rate","selling rate","rate per sft","rate per sqft","rate per rft","rate per kg","rate per pc","price","unit price","rate rs"},
      "amount":{"amount","amt","total amount","line amount","line total","amount rs","value","total price"},
      "size":{"size","sizes","dimensions","dimension"},
      "width":{"width","width mm","width ft","w"},
      "height":{"height","height mm","height ft","h"}}
    return next((k for k,vs in groups.items() if h in vs),None)

def _formula_text(v):
    # openpyxl ArrayFormula exposes the exact source expression as .text.
    # Never serialize object repr (contains process-specific memory address).
    return text(v) if isinstance(v,str) else text(getattr(v,"text",None))

def _metadata_field(v):
    h=label(v)
    groups={"subtotal":{"subtotal","sub total","taxable","taxable amount","total taxable","basic amount","net taxable amount"},
      "gstAmount":{"gst","gst amount","total gst","tax amount","total tax","vat","vat amount"},
      "totalGrand":{"grand total","total grand","final total","total payable","net payable","total incl gst","total including gst","total including tax","total amount payable"},
      "quotationId":{"quote no","quotation no","quote number","quotation number","quotation ref","reference","ref no"},
      "description":{"project description","scope of work","project specifications","technical specifications"},
      "terms":{"terms","terms conditions","terms and conditions","payment terms","terms of payment"},
      "currency":{"currency","currency code"},"gstMode":{"gst mode","tax mode"}}
    return next((k for k,vs in groups.items() if h in vs),"gstAmount" if re.fullmatch(r"(?:gst \d+(?: \d+)?\s*%?|\d+(?: \d+)?\s*%\s*gst(?: amount)?)",h) else None)

def _candidate(name):
    return {"sheet":name,"quotationId":"","description":"","terms":"","currency":"","gstMode":"",
            "subtotal":"","gstAmount":"","totalGrand":"","items":[],"issues":[],"sourceText":"","sourceCells":[]}

def _sheet_candidate(formula_sheet,value_sheet):
    out=_candidate(formula_sheet.title);rows=[];issues=out["issues"]
    if formula_sheet.max_row>MAX_ROWS or formula_sheet.max_column>MAX_COLS:
        issues.append(f"Sheet truncated at {MAX_ROWS} rows and {MAX_COLS} columns; split source and review omitted rows.")
    bounds=dict(min_row=1,max_row=min(formula_sheet.max_row,MAX_ROWS),min_col=1,max_col=min(formula_sheet.max_column,MAX_COLS))
    from openpyxl.utils import get_column_letter
    source_lines=[];found_header=False;mapping={};column_units={};active_text=None
    for r,(frow,vrow) in enumerate(zip(formula_sheet.iter_rows(**bounds),value_sheet.iter_rows(**bounds)),1):
        vals=[];formulas={}
        for c,(fc,vc) in enumerate(zip(frow,vrow),1):
            source_cell=f"{get_column_letter(c)}{r}";raw=fc.value
            if fc.data_type=="f":
                cached=vc.value;cache=number(cached) if vc.data_type!="e" else ""
                expression=_formula_text(raw)
                formulas[c-1]={"cell":source_cell,"formula":expression,"cachedValue":cache or None}
                if not expression:issues.append(f"{source_cell}: formula expression not readable; review original workbook.")
                if not cache:issues.append(f"{source_cell}: formula has no readable numeric cached value; verify from original workbook.")
                vals.append(cached if cache else None)
            else:vals.append(raw)
        if not any(v not in (None,"") for v in vals) and not formulas:continue
        rendered=[]
        for idx,v in enumerate(vals):
            if v not in (None,"") or idx in formulas:
                cell=f"{get_column_letter(idx+1)}{r}"
                if idx in formulas:
                    f=formulas[idx];rendered.append(f"{cell}={f['formula']} [cached {f['cachedValue'] or 'missing'}]")
                else:rendered.append(f"{cell}: {text(v)}")
        source_lines.append(" | ".join(rendered));out["sourceCells"].extend(formulas.values())
        fields={}
        for idx,v in enumerate(vals):
            key=header_field(v)
            if key and key not in fields:fields[key]=idx
        if "amount" in fields and ("name" in fields or "description" in fields) and any(k in fields for k in ("qty","area","unit","rate","size","width","height")):
            mapping=fields;found_header=True;active_text=None;column_units={}
            for k,i in fields.items():
                h=label(vals[i])
                if any(x in h for x in ("sft","sqft","sq ft")):column_units[k]="SFT"
                elif "rft" in h:column_units[k]="RFT"
                elif h.endswith("kg"):column_units[k]="KG"
                elif h=="nos":column_units[k]="NOS"
            continue
        nonempty=[(i,v) for i,v in enumerate(vals) if text(v)]
        first_idx,first=nonempty[0] if nonempty else (0,"")
        explicit=_metadata_field(first)
        # Standalone reference is only inferred from a quote-like identifier before the
        # table, not from item names, URLs, dates, or signatures.
        if not found_header and not out["quotationId"] and len(nonempty)==1 and re.fullmatch(r"[A-Za-z]{1,12}\d{2,8}/\d{2,12}[A-Za-z]{0,4}",text(first)):
            out["quotationId"]=text(first);continue
        if re.fullmatch(r"(?:client|customer|buyer|company|authori[sz]ed|supplier)(?: (?:client|customer|buyer|company|supplier|signature|signatory|stamp|seal|representative|name)){0,4}",label(first)):
            # Signature/footer labels are not products, even if an adjacent date or
            # amount happens to appear in a quantity/rate column.
            if found_header:active_text=None;continue
        if re.search(r"\bafter (?:the )?(?:advance|payment|deposit)\b",label(first)):
            issues.append(f"Row {r}: '{text(first)[:80]}' is a post-payment amount, not the original quoted total; review original subtotal, GST and grand total.")
            active_text=None;continue
        if explicit:
            rest=[(i,v) for i,v in nonempty if i>first_idx]
            if explicit in {"subtotal","gstAmount","totalGrand"}:
                nums=[number(v) for i,v in rest if number(v)]
                if len(nums)==1:
                    if out[explicit] and (out[explicit]!=nums[0] or explicit=="gstAmount"):issues.append(f"Row {r}: repeated or conflicting {explicit}; verify whether this is a tax component, duplicated tax or total.")
                    else:out[explicit]=nums[0]
                else:issues.append(f"Row {r}: {explicit} is missing or ambiguous.")
                active_text=None
            elif explicit in {"description","terms"}:
                out[explicit]+=(" " if out[explicit] else "")+"\n".join(text(v) for _,v in rest);active_text=explicit
            elif rest:out[explicit]=text(rest[0][1]);active_text=None
            continue
        if active_text and len(nonempty)==1 and not formulas:
            out[active_text]+="\n"+text(nonempty[0][1]);continue
        active_text=None
        if re.match(r"(?i)^(?:s\.?\s*no\.?\s*)?(total|gst|cgst|sgst|vat|discount|balance|advance)\b",text(first)):
            issues.append(f"Row {r}: financial label '{text(first)[:80]}' was not safely classified; compare source.");continue
        if not mapping:continue
        def cell(key):return vals[mapping[key]] if key in mapping else None
        name=text(cell("name"));desc=text(cell("description"));amount=number(cell("amount"))
        if not(name or desc):
            if amount:issues.append(f"Row {r}: amount without recognizable item name.")
            continue
        if not amount and not any(text(cell(k)) for k in ("qty","area","rate","size","width","height")) and mapping["amount"] not in formulas:
            issues.append(f"Row {r}: unclassified prose or incomplete line; review source text.");continue
        row={"name":name or desc,"description":desc if name else "","qty":number(cell("qty")),"area":number(cell("area")),
             "unit":text(cell("unit")),"rate":number(cell("rate")),"amount":amount,"size":text(cell("size")),
             "width":text(cell("width")),"height":text(cell("height")),"sourceRow":r}
        if not row["unit"]:row["unit"]=column_units.get("area") or column_units.get("rate") or ""
        row["formulas"]={key:formulas[i] for key,i in mapping.items() if i in formulas}
        if not amount:issues.append(f"Row {r}: line amount missing; fill exact source value before confirming.")
        rows.append(row)
        if len(rows)>=MAX_LINE_ITEMS:issues.append("Item limit reached; verify all source items are represented.");break
    if not found_header:issues.append("No unambiguous item table header found. Enter rows from source manually.")
    out["items"]=rows;out["sourceText"]="\n".join(source_lines)[:MAX_TEXT]
    if not out["subtotal"] or not out["gstAmount"] or not out["totalGrand"]:issues.append("Missing explicit subtotal/GST/grand total. Review and enter exact values; zero GST allowed.")
    if not out["currency"]:issues.append("Currency was not explicitly labelled; review and confirm.")
    if not out["gstMode"]:issues.append("Confirm whether printed line totals include GST or exclude GST.")
    return out

def parse_upload(filename,raw):
    if not raw or len(raw)>MAX_FILE_BYTES:raise ValueError("Use one nonempty file up to 8 MB.")
    safe_name=PurePath(str(filename or "quote").replace("\\","/")).name[:180];ext=PurePath(safe_name).suffix.lower()
    if ext in {".xlsx",".xlsm"}:
        with ZipFile(BytesIO(raw)) as archive:
            if len(archive.infolist())>20000 or sum(x.file_size for x in archive.infolist())>70*1024*1024:
                raise ValueError("Workbook too large after decompression.")
        from openpyxl import load_workbook
        f=load_workbook(BytesIO(raw),read_only=True,data_only=False,keep_links=False)
        v=load_workbook(BytesIO(raw),read_only=True,data_only=True,keep_links=False)
        try:
            if len(f.sheetnames)>MAX_SHEETS:raise ValueError("Split workbook into files of at most 12 sheets.")
            sheets=[_sheet_candidate(f[name],v[name]) for name in f.sheetnames]
        finally:f.close();v.close()
    elif ext==".pdf":
        from pypdf import PdfReader
        reader=PdfReader(BytesIO(raw))
        if len(reader.pages)>40:raise ValueError("Split PDF into files of at most 40 pages.")
        out=_candidate("PDF");content=[];readable=False
        for i,page in enumerate(reader.pages,1):
            try:t=page.extract_text(extraction_mode="layout") or ""
            except Exception:t=""
            readable=readable or bool(t.strip());content.append(f"Page {i}\n{t}")
        out["sourceText"]="\n\n".join(content)[:MAX_TEXT]
        out["issues"].append("PDF text shown for review. Table columns cannot be safely verified automatically; enter exact source item fields and totals.")
        if not readable:out["issues"].append("No readable PDF text. Review original scan manually.")
        sheets=[out]
    elif ext in {".jpg",".jpeg",".png",".webp"}:
        from PIL import Image
        with Image.open(BytesIO(raw)) as img:img.verify()
        out=_candidate("Image");out["issues"].append("Image values are not automatically trusted. Review original image and enter exact quote content.");sheets=[out]
    else:raise ValueError("Choose an XLSX, XLSM, PDF or JPG/PNG/WebP image. Convert old XLS to XLSX first.")
    return {"filename":safe_name,"sha256":sha256(raw).hexdigest(),"sheets":sheets}

def _decimal(raw,field,*,required=False,money=False):
    if raw is None or text(raw)=="":
        if required:raise ValueError(f"{field} missing; verify against source.")
        return None
    value=number(raw)
    if not value:raise ValueError(f"{field} is not numeric.")
    d=Decimal(value)
    if abs(d)>Decimal("999999999999.99"):raise ValueError(f"{field} out of range.")
    if money and d!=d.quantize(Decimal(".01")):raise ValueError(f"{field} contains sub-cent fractions; review precision.")
    return d

def reviewed_quote(preview,review,company_currency):
    if review.get("confirmed") is not True:raise ValueError("Review source and confirm before saving.")
    if review.get("sourceHash")!=preview["sha256"]:raise ValueError("Source file changed; preview again.")
    source=next((s for s in preview["sheets"] if s["sheet"]==review.get("sheet")),None)
    if source is None:raise ValueError("Choose a sheet from source.")
    currency=text(review.get("currency")).upper()
    if currency!=company_currency:raise ValueError("Quote currency must match this project; do not relabel another currency.")
    mode=text(review.get("gstMode")).lower()
    if mode not in {"exclude","include","off"}:raise ValueError("Confirm original GST treatment.")
    raw_items=review.get("items")
    if not isinstance(raw_items,list) or not 1<=len(raw_items)<=MAX_LINE_ITEMS:raise ValueError("Review 1–120 exact source items.")
    items=[];total=Decimal(0);seen_rows=set()
    for i,row in enumerate(raw_items,1):
        if not isinstance(row,Mapping):raise ValueError("Invalid item")
        name=text(row.get("name"))
        if not name:raise ValueError(f"Item {i}: add original name.")
        amount=_decimal(row.get("amount"),f"Item {i} amount",required=True,money=True);total+=amount
        source_row=row.get("sourceRow")
        orig=next((x for x in source["items"] if x.get("sourceRow")==source_row),None)
        if orig and source_row in seen_rows:raise ValueError(f"Source row {source_row} was selected twice.")
        if orig:seen_rows.add(source_row)
        entry={"category":"other","name":name[:1000],"description":text(row.get("description"))[:8000],
               "unit":text(row.get("unit"))[:80],"size":text(row.get("size"))[:300],
               "width":text(row.get("width"))[:100],"height":text(row.get("height"))[:100],
               "amount":float(amount),"sourceRow":source_row if orig else None,
               "sourceFormulas":(orig or {}).get("formulas",{})}
        for k in ("qty","area","rate"):
            val=_decimal(row.get(k),f"Item {i} {k}")
            if val is not None:
                if val<0:raise ValueError(f"Item {i} {k} cannot be negative.")
                entry[k]=float(val);entry[k+"Text"]=format(val,"f")
        items.append(entry)
    subtotal=_decimal(review.get("subtotal"),"Original subtotal",required=True,money=True)
    gst=_decimal(review.get("gstAmount"),"Original GST amount",required=True,money=True)
    grand=_decimal(review.get("totalGrand"),"Original quoted grand total",required=True,money=True)
    if subtotal<0 or gst<0 or grand<=0 or subtotal+gst!=grand:raise ValueError("Original subtotal + GST must match original grand total.")
    if total!=(grand if mode=="include" else subtotal):raise ValueError("Line amounts do not sum to confirmed original total. No balancing amount invented.")
    if mode=="off" and gst!=0:raise ValueError("GST off requires confirmed zero GST.")
    metadata={"sourceHash":preview["sha256"],"sourceSheet":source["sheet"],"sourceFile":preview["filename"],
              "sourceText":source["sourceText"],"sourceCells":source["sourceCells"][:3000],
              "sourceItems":source["items"],"sourceTotals":{k:source.get(k) for k in ("subtotal","gstAmount","totalGrand")},
              "sourceIssues":source["issues"][:200],"reviewed":True,"currency":currency}
    return {"quotationId":text(review.get("quotationId"))[:180],"description":text(review.get("description"))[:18000],
            "terms":text(review.get("terms"))[:18000],"items":items,"gstMode":mode,
            "gstPercent":float(gst/subtotal*100) if subtotal and mode!="off" else 0,
            "gstAmount":float(gst),"totalGrand":float(grand),"projectValue":float(grand),
            "originalSubtotal":float(subtotal),"structuredImport":metadata,"sourceFileSha256":preview["sha256"],
            "sourceFile":preview["filename"],"sheetName":source["sheet"],"note":text(review.get("note"))[:1000]}
