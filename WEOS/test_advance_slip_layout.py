"""Payment receipt layout regressions through saved customer and master-ledger APIs.

All data is synthetic, with isolated SQLite and no mail or production writes.
Run python -m WEOS.test_advance_slip_layout [output directory].
"""
import os
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from urllib.parse import quote


def run(output=None):
    import fitz
    from fastapi.testclient import TestClient
    from WEOS.api.server import app
    from WEOS.factory.company_store import save_company_by_gst
    from WEOS.factory.advance_slip_pdf import render_advance_slip_pdf

    def normalized(s):
        return re.sub(r"\s+", "", s)

    def check_pdf(pdf, ref, note, *, qr=True, one_page=True):
        assert pdf.startswith(b"%PDF-")
        with fitz.open(stream=pdf, filetype="pdf") as doc:
            assert (not one_page or len(doc)==1), len(doc)
            full_text = "\n".join(p.get_text() for p in doc)
            body_text=full_text.replace("This is a computer generated document - powered by CutList - advance receipt", "").replace("ADVANCE RECEIPT / PAYMENT SLIP — continued", "")
            assert normalized(ref) in normalized(body_text), full_text
            assert normalized(note) in normalized(body_text), full_text
            assert "Company Acceptance" in full_text and "Received by / Customer" in full_text
            # All visible text has a margin and no overlap with the actual QR image.
            seen_qr = False
            for page in doc:
                data=page.get_text("dict")
                spans=[(span["text"],fitz.Rect(span["bbox"])) for block in data["blocks"] if block["type"]==0
                       for line in block["lines"] for span in line["spans"] if span["text"].strip()]
                for label,rect in spans:
                    assert rect.x0 >= 30 and rect.x1 <= page.rect.width-30, (label,rect)
                    assert rect.y0 >= 15 and rect.y1 <= page.rect.height-10, (label,rect)
                qrlinks=[link for link in page.get_links() if "/ledger" in (link.get("uri") or "")]
                for link in qrlinks:
                    seen_qr=True
                    qrrect=fitz.Rect(link["from"])
                    for label, rect in spans:
                        assert not rect.intersects(qrrect), ("text overlaps QR",label,rect,qrrect)
                for label, rect in spans:
                    if label=="Scan your account":
                        for other, other_rect in spans:
                            if other != label:
                                assert not rect.intersects(other_rect), ("caption overlaps text",other)
                # Cross-line bounding boxes may touch vertically in some font
                # metrics, but must not intersect enough to cover glyphs.
                for i,(text_a,a) in enumerate(spans):
                    for text_b,b in spans[i+1:]:
                        ov=a & b
                        if not ov.is_empty:
                            assert ov.height < 2.0 or ov.width < 1.0, ("overlapping text", text_a,text_b,a,b)
            assert seen_qr == qr, full_text
            if output:
                Path(output).mkdir(parents=True,exist_ok=True)
        return full_text

    def yes(r):
        assert r.is_success,(r.status_code,r.text[:1200]); return r.json()

    gst="22BBBBB0000B1Z5"
    ref=("IMPS 12345678 26-09-2026 11:21 AM. Bank transfer: owner confirmed advance and related installation "
         "payment. Tracking identifier "+"ABC123"*20)[:200]
    assert len(ref)==200
    note=("Synthetic payment verification & allocation. "+"Additional detailed note. "*7).strip()
    with patch("WEOS.api.server._queue_order_alert"), TestClient(app,base_url="https://testserver") as client:
        save_company_by_gst(gst,{"gstNo":gst,"companyName":"Synthetic Factory","email":"vendor@example.test","loginPin":"1234","address":"Test Workshop","currency":"INR"},create_only=True)
        opened=yes(client.post("/api/company/workspace/open",json={"gstNo":gst,"pin":"1234"}))
        headers={"X-WEOS-Session":opened["sessionToken"]}
        buyer="Very Long Synthetic Customer Name for Receipt and Multi-line Text Validation"
        project=yes(client.post("/api/projects",headers=headers,json={"name":"Customer project with dimensions and a long description test for wrapping on receipts",
                 "customer":buyer,"customerMobile":"9876500009","customerEmail":"buyer@example.test",
                 "lines":[{"product":"29mm_sliding","width":1500,"height":1500,"qty":1,"manualRate":850}]}))
        pid,qid=project["projectId"],project["quotationId"]
        base=f"/api/projects/{pid}"
        yes(client.post(base+"/approve",headers=headers,json={"orderTerms":{"approvedAmount":547213,"includedGst":0}}))
        root="/api/customers/"+quote(buyer)
        yes(client.post(root+"/profile",headers=headers,json={"name":buyer,"contactPerson":"Synthetic Architect Contact","phone":"9876500009","email":"buyer@example.test"}))
        body={"amount":250000,"paymentMode":"other","reference":ref,"note":note,"paidAt":"2026-09-26",
              "projectId":pid,"quoteId":qid,"quoteVersion":1,"approveQuote":False}
        invalid=client.post(root+"/advances",headers=headers,json=dict(body,reference=ref+"x"))
        assert invalid.status_code==400,invalid.text
        assert "at most 200 characters" in invalid.text and "note" in invalid.text,invalid.text
        # Same central validation on the alternate master-ledger create route.
        invalid_master=client.post(base+"/master-advances",headers=headers,json={"amount":100,"paymentMode":"upi","reference":"X"*201,"quoteId":"cart:"+pid})
        assert invalid_master.status_code==400 and "at most 200 characters" in invalid_master.text,invalid_master.text
        saved=yes(client.post(root+"/advances",headers=headers,json=body))
        assert saved["reference"]==ref and saved["note"]==note
        ledger=yes(client.get("/api/ledger/master",headers=headers,params={"projectId":pid}))
        assert len(ledger["ledger"]["advances"])==1, ledger["ledger"]["advances"]
        receipt=client.get(root+f"/advances/{saved['id']}/slip.pdf",headers=headers)
        assert receipt.is_success,receipt.text
        txt=check_pdf(receipt.content,ref,note)
        assert "Architect / contact: Synthetic Architect Contact" in txt, txt
        for amount in ("547,213.00","250,000.00","297,213.00"):
            assert amount in txt,txt
        if output:
            (Path(output)/"synthetic-long-reference-receipt.pdf").write_bytes(receipt.content)
    # Direct renderer covers legacy unusually long data, and unlinked/no QR.
    legacy_ref="UNBROKEN-"+"ABCDEFGHIJ"*120
    legacy_note="Long legacy note. "+"Test note details. "*160
    for qr in (True,False):
        payload={"id":"R"*150,"amount":250000000000,"reference":legacy_ref,"note":legacy_note,
                 "customerName":"Synthetic buyer "+"LongName "*19,"paymentMode":"other",
                 "projectName":"Long project "+"P"*180,"quoteId":"Q"*170,"paidAt":"2026-09-26",
                 "publicBaseUrl":"https://example.test","qrSuffix":"ledger"}
        if qr: payload["shareToken"]="SyntheticShareToken12345"
        legacy=render_advance_slip_pdf(payload,company={"companyName":"Synthetic factory"},
                        ledger={"totals":{"value":250000000000,"advances":250000000000,"balance":0}})
        check_pdf(legacy,legacy_ref,legacy_note,qr=qr,one_page=False)
        if output: (Path(output)/("synthetic-legacy-qr.pdf" if qr else "synthetic-legacy-noqr.pdf")).write_bytes(legacy)
    print("PASS: actual customer + master-ledger overlength validation; 200-character reference and full note preserved; exact totals; QR caption and all text clear; legacy pagination with/without QR.")


if __name__=="__main__":
    with TemporaryDirectory(prefix="weos-receipt-layout-") as data:
        for key in ("DATABASE_URL","WEOS_DATABASE_URL","POSTGRES_URL"):
            os.environ.pop(key,None)
        os.environ["WEOS_DATA_DIR"]=data
        run(sys.argv[1] if len(sys.argv)>1 else None)
