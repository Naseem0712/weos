"""Compare live account, HTML, PDF, and XLSX with isolated dummy data."""
from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4


def main():
    from fastapi.testclient import TestClient
    from openpyxl import load_workbook
    from pypdf import PdfReader
    from WEOS.api.server import app

    owner, other = [TestClient(app,base_url="https://testserver") for _ in range(2)]
    from WEOS.factory.company_store import save_company_by_gst
    for i,client in enumerate((owner,other)):
        gst=("22BBBBB0000B1Z5","22CCCCC0000C1Z5")[i]
        save_company_by_gst(gst,{"gstNo":gst,"companyName":f"Ledger fixture {i}","email":f"owner{i}@example.test","loginPin":"8671","address":"Test Workshop","currency":"INR"},create_only=True)
        session=client.post("/api/company/workspace/open",json={"gstNo":gst,"pin":"8671"})
        assert session.is_success,session.text
        client.headers["X-WEOS-Session"]=session.json()["sessionToken"]
    buyer="Sample Ledger Buyer"

    def quote(c,name,amount,gst):
        q=c.post("/api/projects",json={"name":name,"customer":buyer,"customerMobile":"9876500020",
           "lines":[{"product":"29mm_sliding","width":1500,"height":1200,"qty":1,"manualRate":850}]})
        assert q.is_success,q.text
        doc=q.json()
        path="/api/projects/"+doc["projectId"]
        issued=c.post(path+"/approve",json={"orderTerms":{"approvedAmount":amount,"includedGst":gst}})
        assert issued.is_success,issued.text
        return doc,path

    main,path=quote(owner,"Ledger job A",43867.14,6691.60)
    doc_b,path_b=quote(owner,"Ledger job B",1000,0)
    outside,path_other=quote(other,"Other workspace quote",9000,0)

    def adjust(client,which,number,reason,amount,kind="charge"):
        r=client.post(which+"/order-adjustments",json={"quoteId":number,"reason":reason,
                      "amount":amount,"kind":kind,"requestId":str(uuid4())})
        assert r.is_success,r.text
        return r.json()

    adjust(owner,path,main["quotationId"],"Aluminium profiles","88990")
    adjust(owner,path,main["quotationId"],"Size adjustment","5522")
    adjust(owner,path_b,doc_b["quotationId"],"Unrelated project credit","100","deduction")
    adjust(other,path_other,outside["quotationId"],"Other workspace metalwork","500")
    for amount in (2010,10001,10000):
        p=owner.post(path+"/master-advances",json={"amount":amount,"paymentMode":"cash",
                                                "quoteId":"cart:"+main["projectId"]})
        assert p.is_success,p.text
    # A real unassigned receipt is visible only for the project or account,
    # not a specific quote. Refunds/deductions reduce the right amount.
    p=owner.post(path+"/master-advances",json={"amount":250,"paymentMode":"cash","quoteId":"any"})
    assert p.is_success,p.text
    q=owner.get(path+"/order-account",params={"quoteId":main["quotationId"]}).json()
    assert (q["terms"]["approvedAmount"],q["addedTotal"],q["total"],q["paid"],q["balance"])==(
                      43867.14,94512,138379.14,22011,116368.14)
    url="/api/customers/Sample%20Ledger%20Buyer/ledger"
    opts={"projectId":main["projectId"],"quoteId":main["quotationId"]}
    res=owner.get(url); assert res.is_success,res.text; data=res.json()
    assert data["totals"]["totalGrand"]==139279.14
    assert len(data["orderAdjustments"])==3
    assert other.get(url+".html",params=opts).status_code==404
    page=owner.get(url+".html",params=opts)
    assert page.is_success,page.text
    assert page.headers["cache-control"]=="private, no-store"
    assert all(s in page.text for s in ("Aluminium profiles","Size adjustment","94,512.00","138,379.14","116,368.14"))
    assert not any(s in page.text for s in ("Unrelated project credit","Other workspace metalwork"))
    assert "116,118.14" in owner.get(url+".html",params={"projectId":main["projectId"]}).text
    pdf=owner.get(url+".pdf",params=opts)
    assert pdf.is_success,pdf.text[:200]
    pdf_text=" ".join(page.extract_text() for page in PdfReader(BytesIO(pdf.content)).pages)
    assert all(s in pdf_text for s in ("Aluminium profiles","Size adjustment","94,512.00","138,379.14","116,368.14")),pdf_text
    assert "Unrelated project" not in pdf_text
    xlsx=owner.get(url+".xlsx",params=opts)
    assert xlsx.is_success,xlsx.text[:200]
    sheet=load_workbook(BytesIO(xlsx.content),data_only=True).active
    records=list(sheet.values)
    sums={row[0]:row[1] for row in records if row and row[0]}
    assert sums["Quotes before adjustments"]==43867.14
    assert sums["Net adjustments"]==94512 and sums["Revised grand total"]==138379.14
    assert sums["Payments received"]==22011 and sums["Balance outstanding"]==116368.14
    assert any("Size adjustment" in row for row in records)
    assert not any("Other workspace metalwork" in row or "Unrelated project credit" in row for row in records)
    if os.environ.get("WEOS_TEST_LEDGER_PDF"):
        Path(os.environ["WEOS_TEST_LEDGER_PDF"]).write_bytes(pdf.content)
    print("PASS: real account matches scoped HTML/PDF/XLSX and preserves original amount and workspace/quote separation.")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="weos-ledger-exports-") as work:
        for key in ("DATABASE_URL","WEOS_DATABASE_URL","POSTGRES_URL"):
            os.environ.pop(key,None)
        os.environ["WEOS_DATA_DIR"]=work
        main()
