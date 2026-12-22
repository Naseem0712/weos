"""Commercial PDF for imported/manual outside quotes: no fabricated drawing."""
from io import BytesIO
from xml.sax.saxutils import escape
from decimal import Decimal
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate,Paragraph,Spacer,Table,TableStyle,LongTable
from WEOS.factory.currency import resolve_currency

def render_outside_quote_pdf(doc,packages,company,*,project_summary=True,qr_payload=None):
    currency=resolve_currency(doc,company);buffer=BytesIO()
    body=ParagraphStyle("outside-body",fontName="Helvetica",fontSize=9,leading=12,spaceAfter=3)
    small=ParagraphStyle("outside-small",parent=body,fontSize=8,leading=10)
    header=ParagraphStyle("outside-header",parent=body,fontName="Helvetica-Bold",fontSize=10,leading=13)
    title=ParagraphStyle("outside-title",parent=header,fontSize=16,leading=19)
    def para(value,style=body):
        safe=escape(str(value if value is not None else "")).replace("\n","<br/>")
        return Paragraph(safe or "&#160;",style)
    def amt(value):return f"{currency} {Decimal(str(value or 0)):,.2f}"
    def value(item,key):
        txt=item.get(key+"Text",item.get(key));return str(txt) if txt not in (None,"") else "—"
    def letterhead(c,d):
        w,h=A4;x=36;top=h-34
        name=str(company.get("companyName") or company.get("name") or "Company")[:160]
        c.setFont("Helvetica-Bold",14);c.setFillColor(colors.HexColor("#123c35"));c.drawString(x,top,name.upper())
        c.setFillColor(colors.black);y=top-13
        for field,label in (("address","Address"),("phone","Phone"),("email","Email"),("website","Website"),("gstNo","GSTIN")):
            v=company.get(field)
            if not v:continue
            p=para(label+": "+str(v),small);_,ph=p.wrap(w-145,28);p.drawOn(c,x,y-ph);y-=ph+1
        if company.get("logoPath"):
            try:c.drawImage(str(company["logoPath"]),w-113,top-30,width=76,height=35,preserveAspectRatio=True,anchor="c",mask="auto")
            except Exception:pass
        if qr_payload and c.getPageNumber()==1:
            try:
                from WEOS.factory.pdf_qr import draw_quote_qr
                draw_quote_qr(c,qr_payload,x=w-108,y=h-121,size=55,label="Open quote")
            except Exception:pass
        c.setStrokeColor(colors.HexColor("#b8c9c3"));c.line(36,h-137,w-36,h-137)
        c.setFont("Helvetica",8);c.drawRightString(w-36,23,f"Page {c.getPageNumber()}")
    story=[para("Outside Quotation",title),para("Project: "+str(doc.get("name") or "")),
           para("WEOS quote: "+str(doc.get("quotationId") or doc.get("quoteNumber") or "")),para("Customer: "+str(doc.get("customer") or ""))]
    for field,label in (("customerAddress","Address"),("customerMobile","Phone"),("customerEmail","Email")):
        if doc.get(field):story.append(para(label+": "+str(doc[field]),small))
    if doc.get("architectContact"):
        story.append(para("Architect / contact: "+str(doc["architectContact"])))
    if doc.get("identityCorrections"):
        story.append(para("Bill-to / contact corrected by the authorized company. Original approval and financial contract retained.",small))
    story.append(Spacer(1,12))
    table_style=TableStyle([("BACKGROUND",(0,0),(-1,0),colors.HexColor("#dceae4")),("LINEBELOW",(0,0),(-1,0),.6,colors.HexColor("#78958b")),
        ("GRID",(0,1),(-1,-1),.2,colors.HexColor("#d4d4d4")),("VALIGN",(0,0),(-1,-1),"TOP"),
        ("LEFTPADDING",(0,0),(-1,-1),4),("RIGHTPADDING",(0,0),(-1,-1),4),("TOPPADDING",(0,0),(-1,-1),5),("BOTTOMPADDING",(0,0),(-1,-1),5)])
    for idx,q in enumerate(packages,1):
        label=str(q.get("quotationId") or q.get("sheetName") or f"Outside quote {idx}")
        story.append(para("Original quotation: "+label,header))
        if q.get("sourceQuotationReference") and q.get("sourceQuotationReference")!=q.get("quotationId"):story.append(para("Reviewed source reference: "+str(q["sourceQuotationReference"])))
        if q.get("enrichedOriginal"):story.append(para("Original source item detail verified against saved quotation totals. Approved order and payment history unchanged.",small))
        if q.get("note"):story.append(para(q["note"]))
        if q.get("description"):story += [para("Scope / Description",header),para(q["description"])]
        rows=[[para(x,small) for x in ("No.","Name / specification","Dimensions","Qty","Area / unit","Rate","Amount")]]
        for i,item in enumerate(q.get("items") or [],1):
            name=str(item.get("name") or item.get("categoryLabel") or item.get("category") or "")
            details="\n".join(x for x in (name,str(item.get("description") or ""),str(item.get("note") or "")) if x)
            size=str(item.get("size") or "")
            if item.get("width") or item.get("height"):size+="\n"+" × ".join(str(v or "—") for v in (item.get("width"),item.get("height")))
            area=" ".join(x for x in (value(item,"area") if item.get("area") is not None else "",str(item.get("unit") or "")) if x)
            rate=(currency+" "+value(item,"rate")) if item.get("rate") is not None else "—"
            rows.append([para(str(i),small),para(details,small),para(size or "—",small),para(value(item,"qty"),small),
                         para(area or "—",small),para(rate,small),para(amt(item.get("amount")),small)])
        table=LongTable(rows,colWidths=[20,166,65,35,65,63,105],repeatRows=1,splitByRow=1,splitInRow=1)
        table.setStyle(table_style);story.append(table);story.append(Spacer(1,8))
        totals=[["Original subtotal (before GST)",amt(q.get("originalSubtotal",q.get("totalTaxable")))],["Original GST",amt(q.get("gstAmount"))],
                ["Original quoted grand total",amt(q.get("totalGrand",q.get("projectValue")))]]
        if q.get("gstMode")=="include":totals.insert(0,["Item amounts (including GST)",amt(q.get("itemsSubtotal"))])
        tt=Table([[para(k,header),para(v,header)] for k,v in totals],colWidths=[290,135],hAlign="RIGHT")
        tt.setStyle(TableStyle([("BACKGROUND",(0,-1),(-1,-1),colors.HexColor("#dceae4")),("LINEABOVE",(0,-1),(-1,-1),.5,colors.grey)]));story.append(tt)
        if q.get("terms"):story += [Spacer(1,7),para("Original terms",header),para(q["terms"])]
        story.append(Spacer(1,14))
    if project_summary:
        terms=doc.get("orderTerms") or {}
        from WEOS.factory.ledger_store import CONFIRMED_STATUSES
        if str(doc.get("status") or "").lower() in CONFIRMED_STATUSES and terms.get("approvedAmount") is not None:
            story += [para("Project-level agreed order value",header),para("Approved final amount: "+amt(terms["approvedAmount"]),header),
                      para("GST included in agreed amount: "+amt(terms.get("includedGst"))),para("The imported source quotation amounts above remain unchanged.",small)]
    if doc.get("description"):story += [Spacer(1,6),para("Additional project description",header),para(doc["description"])]
    if doc.get("terms"):story += [Spacer(1,6),para("Additional project terms",header),para(doc["terms"])]
    SimpleDocTemplate(buffer,pagesize=A4,leftMargin=36,rightMargin=36,topMargin=150,bottomMargin=38).build(story,onFirstPage=letterhead,onLaterPages=letterhead)
    return buffer.getvalue()
