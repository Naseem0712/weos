"""Isolated approved technical amendment, exactly preserved commercial and receipt history."""
import os, tempfile
from io import BytesIO
os.environ["WEOS_DATA_DIR"] = tempfile.mkdtemp(prefix="weos_technical_smoke_")
for key in ("DATABASE_URL", "WEOS_DATABASE_URL", "POSTGRES_URL"):
    os.environ.pop(key, None)

from fastapi.testclient import TestClient
from pypdf import PdfReader
from WEOS.api.server import app
from WEOS.factory.company_workspace import open_workspace
from WEOS.factory.project_store import empty_project, load_project, save_project
from WEOS.factory.customer_line_view import customer_line_amount
from WEOS.factory.quote_line_versions import presentation_doc
from WEOS.factory.workshop_export import render_workshop_export, _is_cut_held, _is_held

def main():
    c=TestClient(app)
    gst,other="22BBBBB0000B1Z5","23CCCCC0000C1Z4"
    def headers(g):
        return {"X-WEOS-Session":open_workspace(g,profile={"companyName":"Test Fabricator"},pin="1234",create=True)["sessionToken"],"X-WEOS-GST":g}
    h,otherh=headers(gst),headers(other)
    original=empty_project(name="Fixture Domal",customer="Fixture Buyer")
    original.update(companyGst=gst, quotationId="ORDER/001/A1", customerMobile="9123456789",status="draft")
    original["lines"]=[dict(lineId="w"+str(i),product="27mm_domal",sectionSeries="27mm_domal",system="sliding",
        width=w,height=hh,qty=q,glass="5mm_clear_toughened",trackCount=2,glassShutters=2,colour="black_texture",
        description="2 Track Sliding Windows, 12MM Glass",handleName="Multipoitn Metro Type Lock MAtt Black",
        wheelId="hw_wheel_wheel_2x2_ss_40kg_70",sellingRate=1114.5,saleUnit="sqft") for i,(w,hh,q) in enumerate([(1425,1175,1),(1465,1480,6),(1050,1250,2)])]
    saved=save_project(original);pid=saved["projectId"];url="/api/projects/"+pid
    ap=c.post(url+"/approve",headers=h,json={"orderTerms":{"approvedAmount":227846.7,"includedGst":34756.28,"percentages":[80,20,0],"deliveryDays":[20,30],"installationDays":[3,7]}})
    assert ap.status_code==200,ap.text
    receipt=c.post("/api/customers/Fixture%20Buyer/advances",headers=h,json={"amount":50000,"paymentMode":"cash","date":"2026-12-22","projectId":pid,"quoteId":saved["quotationId"],"approveQuote":False})
    assert receipt.status_code==200,receipt.text
    old=load_project(pid)
    before=c.get(url+"/order-account",headers=h).json()
    old_pdf=c.get(url+"/customer-pdf",headers=h);assert old_pdf.status_code==200
    desc="Regular 27mm Domal aluminium windows with separate L-type interlock patti. 5mm Clear Toughened Glass. Matt Black finish; concealed single-point handle and regular Domal nylon wheels."
    body=dict(expectedRevision=old["updatedAt"],expectedQuoteId=old["quotationId"],indices=[0,1,2],finish="matt_black",description=desc,reason="Confirm selected glass and hardware",confirm="CORRECT TECHNICAL SPECS")
    for test, expected, headers_ in ((body,404,otherh),({**body,"expectedRevision":"stale"},409,h),({**body,"confirm":"wrong"},403,h),({**body,"indices":[0,99]},409,h)):
        r=c.post(url+"/correct-domal-technical",headers=headers_,json=test)
        assert r.status_code==expected, r.text
    r=c.post(url+"/correct-domal-technical",headers=h,json=body)
    assert r.status_code==200,r.text
    doc=load_project(pid)
    for k in ("approval","orderTerms","shareToken","status","version","quotationId","customer","quoteVersions","lastCalculation"):
        assert doc.get(k)==old.get(k),(k,doc.get(k),old.get(k))
    assert [customer_line_amount(x) for x in doc["lines"]]==[customer_line_amount(x) for x in old["lines"]]
    assert all(x["description"]==desc and x["colour"]=="matt_black" and x["glass"]=="5mm_clear_toughened" and x["lockType"]=="single_point" for x in doc["lines"])
    assert all(x["colour"]=="matt_black" for x in presentation_doc(doc)["lines"])
    account=c.get(url+"/order-account",headers=h).json()
    for k in ("total","paid","balance","payments"): assert account.get(k)==before.get(k),(k,account.get(k),before.get(k))
    for part in ("order","cuts"):
        report=c.get(url+"/workshop/"+part,headers=h).text
        assert "Matt Black" in report or "Matt black" in report,report[:500]
        assert "12 mm glass" not in report and "Specified lock is multipoint" not in report
        if part=="cuts":
            assert "GEOMETRY HOLD" not in report
            for dim in ("597", "991", "617", "1296", "409", "1066"):
                assert dim in report, dim
    new_pdf=c.get(url+"/customer-pdf",headers=h)
    assert new_pdf.status_code==200,new_pdf.text[:100]
    def pdf_text(p):return " ".join(" ".join(page.extract_text() or "" for page in PdfReader(BytesIO(p.content)).pages).split())
    import re
    def totals(p):
        t=pdf_text(p)
        return re.findall(r"(?:Grand Total|Total before GST|GST 18%:)\s*₹\s*[\d,.]+",t)
    assert totals(old_pdf)==totals(new_pdf),(totals(old_pdf),totals(new_pdf))
    assert totals(old_pdf), "Test must verify actual PDF totals"
    t=pdf_text(new_pdf)
    assert "5mm Clear Toughened" in t and "concealed single-point handle" in t,t[:1000]
    valid=dict(geometryVerified=True,procurementIssues=["Verify the wheel rating per piece or set against full sash weight (glass plus aluminium) before ordering.","Line note says 12 mm glass; selected glass is 5 mm."])
    assert _is_held(valid) and not _is_cut_held(valid)
    assert _is_cut_held(dict(valid,geometryVerified=False))
    assert _is_cut_held(dict(valid,costIssues=["Confirm rail run length before cutting."]))
    print("OK technical amendments; all amounts, approval and receipts retained; native reports and PDF verified; geometry independent of hardware checks.")
if __name__=="__main__":main()
