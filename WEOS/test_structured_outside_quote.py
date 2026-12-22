"""Actual synthetic upload/review/quote/PDF/enrichment test; isolated database only."""
import os
from tempfile import TemporaryDirectory
from io import BytesIO
from zipfile import ZipFile
from copy import deepcopy

def fixture(cached=True):
    from openpyxl import Workbook
    wb=Workbook();ws=wb.active;ws.title="Source quote"
    for row in (["Quotation No","ORIGINAL-123"],["Currency","INR"],["Project Description","Original technical scope: glass & steel."],
        ["Item name","Description","Qty","Area","Unit","Rate","Amount","Width","Height"],
        ["Decorative Window","Original detail, imported profile",2,25,"sq ft",100,"=D5*F5","1500mm","2100mm"],
        ["Custom railing","Brushed finish",1,10,"RFT",20,200,"",""],["Subtotal",2700],["GST amount",243],["Grand Total",2943],
        ["Terms and Conditions","Supply and installation; 70% advance."]):ws.append(row)
    stream=BytesIO();wb.save(stream)
    if not cached:return stream.getvalue()
    patched=BytesIO()
    with ZipFile(BytesIO(stream.getvalue())) as src,ZipFile(patched,"w") as out:
        for entry in src.infolist():
            raw=src.read(entry.filename)
            if entry.filename=="xl/worksheets/sheet1.xml":
                assert b"<f>D5*F5</f><v></v>" in raw
                raw=raw.replace(b"<f>D5*F5</f><v></v>",b"<f>D5*F5</f><v>2500</v>")
            out.writestr(entry,raw)
    return patched.getvalue()

def test_array_formula_and_footer():
    from openpyxl import Workbook
    from openpyxl.worksheet.formula import ArrayFormula
    from WEOS.factory.structured_quote_import import parse_upload
    for tax_label in ("18% GST","09% GST"):
        wb=Workbook();ws=wb.active
        ws.append(["TEST2026/54321A"])
        ws.append(["Currency","INR"])
        ws.append(["Item name","Description","Qty","Rate","Amount"])
        ws.append(["Custom item A","Source detail",2,100,ArrayFormula(ref="E4",text="=C4*D4")])
        ws.append(["Subtotal",200]);ws.append([tax_label,36 if tax_label=="18% GST" else 18])
        ws.append(["Grand Total",236 if tax_label=="18% GST" else 218])
        ws.append(["After advance",100]);ws.append(["Client / Company","Signature",42])
        raw=BytesIO();wb.save(raw);out=BytesIO()
        with ZipFile(BytesIO(raw.getvalue())) as src, ZipFile(out,"w") as dest:
            for entry in src.infolist():
                data=src.read(entry.filename)
                if entry.filename=="xl/worksheets/sheet1.xml":
                    assert b'<f t="array" ref="E4">C4*D4</f><v></v>' in data
                    data=data.replace(b'<f t="array" ref="E4">C4*D4</f><v></v>',b'<f t="array" ref="E4">C4*D4</f><v>200</v>')
                dest.writestr(entry,data)
        candidate=parse_upload("sample.xlsx",out.getvalue())["sheets"][0]
        assert candidate["quotationId"]=="TEST2026/54321A",candidate
        assert candidate["subtotal"]=="200"
        assert candidate["gstAmount"]==("36" if tax_label=="18% GST" else "18")
        assert candidate["totalGrand"]==("236" if tax_label=="18% GST" else "218")
        assert len(candidate["items"])==1,candidate
        assert candidate["items"][0]["formulas"]["amount"]=={"cell":"E4","formula":"=C4*D4","cachedValue":"200"}
        assert "ArrayFormula object" not in candidate["sourceText"]
        assert any("post-payment amount" in x for x in candidate["issues"])
    print("PASS exact array formula text/cache, GST labels, standalone reference, signature and advance rows")

def run():
    test_array_formula_and_footer()
    import json
    from fastapi.testclient import TestClient
    from pypdf import PdfReader
    from unittest.mock import patch
    from reportlab.pdfgen.canvas import Canvas
    from WEOS.api.server import app
    from WEOS.factory.structured_quote_import import parse_upload
    from WEOS.factory.company_store import save_company_by_gst
    raw=fixture();parsed=parse_upload("verified.xlsx",raw);sheet=parsed["sheets"][0]
    assert sheet["items"][0]["amount"]=="2500",sheet
    assert sheet["items"][0]["formulas"]["amount"]=={"cell":"G5","formula":"=D5*F5","cachedValue":"2500"}
    assert sheet["items"][0]["unit"]=="sq ft" and sheet["items"][1]["unit"]=="RFT"
    assert sheet["description"]=="Original technical scope: glass & steel." and sheet["terms"]=="Supply and installation; 70% advance.",sheet
    missing=parse_upload("missing.xlsx",fixture(False))["sheets"][0]
    assert missing["items"][0]["amount"]=="" and missing["items"][0]["formulas"]["amount"]["cachedValue"] is None
    assert any("no readable numeric cached value" in x for x in missing["issues"])
    print("PASS exact Excel fields and cached vs missing formula values")
    A,B="22BBBBB0000B1Z5","22CCCCC0000C1Z5"
    for gst,name,email in [(A,"Fixture Letterhead A","a@example.test"),(B,"Fixture Letterhead B","b@example.test")]:
        save_company_by_gst(gst,{"gstNo":gst,"companyName":name,"email":email,"loginPin":"1234","address":"Current workshop","currency":"INR"},create_only=True)
    client=TestClient(app,base_url="https://testserver")
    def yes(res):
        assert res.is_success,(res.status_code,res.text[:1500]);return res.json()
    def login(gst):
        return {"X-WEOS-Session":yes(client.post("/api/company/workspace/open",json={"gstNo":gst,"pin":"1234"}))["sessionToken"]}
    h1,h2=login(A),login(B);client.cookies.clear()
    def project(name):
        return yes(client.post("/api/projects",headers=h1,json={"name":name,"customer":"Fixture Buyer","customerMobile":"9876500012","lines":[]}))
    def url(doc):return "/api/projects/"+doc["projectId"]
    def upload(path,headers=h1,source=raw,review=None,filename="verified.xlsx"):
        return client.post(path,headers=headers,files={"file":(filename,source,"application/octet-stream")},
                           data={"reviewed":json.dumps(review)} if review is not None else {})
    def review_from(p):
        s=p["sheets"][0]
        return {**{k:s[k] for k in ("sheet","quotationId","description","terms","currency","subtotal","gstAmount","totalGrand","items")},
                "sourceHash":p["sha256"],"gstMode":"exclude","confirmed":True}
    def pdf_text(path,headers=h1):
        response=client.get(path,headers=headers);assert response.is_success,response.text[:1000]
        return "\n".join(x.extract_text() for x in PdfReader(BytesIO(response.content)).pages)
    with patch("WEOS.api.server._queue_order_alert"):
        doc=project("Outside import project");p=url(doc);root=p+"/package-quotes"
        yes(client.post(root,headers=h1,json={"quotationId":"LEGACY","note":"Existing manual","gstMode":"off","items":[{"category":"other","qty":1,"unit":"pcs","amount":100,"note":"Manual existing item"}]}))
        prev=yes(client.get(p,headers=h1))
        assert upload(root+"/structured-preview",headers=h2).status_code==404
        preview=yes(upload(root+"/structured-preview"));assert yes(client.get(p,headers=h1))["packageQuotes"]==prev["packageQuotes"]
        review=review_from(preview)
        assert upload(root+"/structured-import",review={**review,"confirmed":False}).status_code==400
        assert upload(root+"/structured-import",review={**review,"sourceHash":"wrong"}).status_code==400
        assert upload(root+"/structured-import",review={**review,"totalGrand":"2944"}).status_code==400
        dup=deepcopy(review);dup["items"][1]["sourceRow"]=dup["items"][0]["sourceRow"]
        assert upload(root+"/structured-import",review=dup).status_code==400
        created=yes(upload(root+"/structured-import",review=review));q=created["quote"];qid=q["id"]
        assert q["items"][0]["name"]=="Decorative Window" and q["items"][0]["unit"]=="sq ft"
        assert q["items"][0]["sourceFormulas"]["amount"]["formula"]=="=D5*F5"
        assert q["originalSubtotal"]==2700 and q["gstAmount"]==243 and q["totalGrand"]==2943
        assert q["quotationId"]=="ORIGINAL-123" and q["terms"]==sheet["terms"]
        fresh=yes(client.get(p,headers=h1))
        assert len(fresh["packageQuotes"])==2 and fresh["packageQuotes"][0]==prev["packageQuotes"][0]
        assert upload(root+"/structured-import",review=review).status_code==409
        f=q["attachments"][0]
        assert client.get(root+"/"+qid+"/files/"+f["id"],headers=h1).content==raw
        assert client.get(root+"/"+qid+"/files/"+f["id"],headers=h2).status_code==404
        output=pdf_text(root+"/"+qid+"/pdf")
        for val in ("FIXTURE LETTERHEAD A","Decorative Window","Original detail","Custom railing","2,700.00","243.00","2,943.00","70% advance"):assert val in output,(val,output)
        assert "FIXTURE LETTERHEAD B" not in output and client.get(root+"/"+qid+"/pdf",headers=h2).status_code==404
        output=pdf_text(p+"/customer-pdf");assert "Manual existing item" in output and "Decorative Window" in output
        print("PASS actual preview/save roundtrip, attachment, exact fields, current letterhead, native package-only PDF")
        olddoc=project("Previously approved outside job");oldurl=url(olddoc);oldroot=oldurl+"/package-quotes"
        old=yes(client.post(oldroot,headers=h1,json={"quotationId":"OLD-AGGREGATE","note":"Old recorded aggregate",
            "gstMode":"exclude","gstPercent":9,"items":[{"category":"other","amount":2700}]}))["quote"]
        old_id=old["id"];original_attachment=yes(upload(oldroot+"/"+old_id+"/file"))["attachment"]
        before_approval=yes(client.get(oldurl,headers=h1));system_quote=before_approval["quotationId"]
        yes(client.post(oldurl+"/approve",headers=h1,json={"orderTerms":{"approvedAmount":2800,"includedGst":231}}))
        yes(client.post("/api/customers/Fixture%20Buyer/advances",headers=h1,json={"amount":1000,"paymentMode":"cash","paidAt":"2026-12-22",
             "projectId":olddoc["projectId"],"quoteId":system_quote,"quoteVersion":1,"approveQuote":False}))
        before=yes(client.get(oldurl,headers=h1));account_before=yes(client.get(oldurl+"/order-account",headers=h1,params={"quoteId":system_quote}))
        assert account_before["total"]==2800 and account_before["paid"]==1000 and account_before["balance"]==1800
        enrichment=oldroot+"/"+old_id+"/structured-enrichment"
        assert upload(oldroot+"/structured-import",review=review).status_code==409
        assert upload(enrichment,headers=h2,review=review).status_code==404
        mismatch=deepcopy(review);mismatch["items"][0]["amount"]="2600";mismatch["subtotal"]="2800";mismatch["totalGrand"]="3043"
        assert upload(enrichment,review=mismatch).status_code==409
        result=yes(upload(enrichment,review=review))
        assert result["quote"]["id"]==old_id and result["quote"]["enrichedOriginal"]
        assert result["quote"]["quotationId"]=="OLD-AGGREGATE" and result["quote"]["sourceQuotationReference"]=="ORIGINAL-123"
        assert result["quote"]["sourceAttachment"]["id"]==original_attachment["id"]
        assert result["quote"]["items"][0]["name"]=="Decorative Window"
        assert yes(upload(enrichment,review=review))["quote"]["id"]==old_id
        after=yes(client.get(oldurl,headers=h1));assert after["packageQuotes"]==before["packageQuotes"]
        for key in ("projectId","quotationId","updatedAt","version","status","orderTerms","approvalHistory"):assert before.get(key)==after.get(key),(key,before.get(key),after.get(key))
        account_after=yes(client.get(oldurl+"/order-account",headers=h1,params={"quoteId":system_quote}))
        for key in ("total","paid","balance","payments","terms"):assert account_after[key]==account_before[key]
        assert account_after["deal"]["original"]==2943
        assert client.get(enrichment+"/source",headers=h1).content==raw and client.get(enrichment+"/source",headers=h2).status_code==404
        output=pdf_text(oldurl+"/customer-pdf")
        for val in ("OLD-AGGREGATE","ORIGINAL-123","Decorative Window","2,943.00","2,800.00"):assert val in output,(val,output)
        changed=deepcopy(after["packageQuotes"]);changed[0]["items"][0]["amount"]=1
        assert not client.put(oldurl,headers=h1,json={"packageQuotes":changed}).is_success
        print("PASS approved legacy enrichment/reused original source; exact IDs, approvals, payments and balance unchanged")
        pdf=BytesIO();c=Canvas(pdf);c.drawString(50,750,"Sample source quote manual: original details & amount 500");c.save()
        sample=yes(upload(root+"/structured-preview",source=pdf.getvalue(),filename="sample.pdf"))
        assert "original details" in sample["sheets"][0]["sourceText"] and not sample["sheets"][0]["items"]
        manual={"sheet":"PDF","sourceHash":sample["sha256"],"quotationId":"SOURCE-PDF","description":"Source PDF manual verified description","terms":"Supply only","currency":"INR",
                "gstMode":"off","subtotal":"500","gstAmount":"0","totalGrand":"500","confirmed":True,
                "items":[{"name":"Source PDF manual verified item","description":"Exact confirmed note","unit":"JOB","qty":"1","rate":"500","amount":"500"}]}
        pdf_doc=yes(upload(root+"/structured-import",source=pdf.getvalue(),filename="sample.pdf",review=manual))["quote"]
        assert "Source PDF manual verified item" in pdf_text(root+"/"+pdf_doc["id"]+"/pdf")
        assert client.get(root+"/"+pdf_doc["id"]+"/files/"+pdf_doc["attachments"][0]["id"],headers=h1).content==pdf.getvalue()
        from PIL import Image
        image=BytesIO();Image.new("RGB",(100,50),"white").save(image,format="PNG")
        preview_image=yes(upload(root+"/structured-preview",source=image.getvalue(),filename="source.png"))["sheets"][0]
        assert not preview_image["items"] and "not automatically trusted" in preview_image["issues"][0]
        print("PASS PDF review/manual verified roundtrip and no invented image rows")

if __name__=="__main__":
    for key in ("DATABASE_URL","WEOS_DATABASE_URL","POSTGRES_URL"):os.environ.pop(key,None)
    with TemporaryDirectory(prefix="weos-structured-outside-test-") as directory:
        os.environ["WEOS_DATA_DIR"]=directory
        run()
