"""An unchanged saved quote prints its real, stable customer QR after reopening."""
from io import BytesIO
from unittest import TestCase

from fastapi.testclient import TestClient
from pypdf import PdfReader

from WEOS.api.server import app


def pdf_text(content):
    return "\n".join(page.extract_text() or "" for page in PdfReader(BytesIO(content)).pages)


def scan_link(content):
    for p in PdfReader(BytesIO(content)).pages:
        for link in p.get("/Annots", []):
            obj = link.get_object()
            url = (obj.get("/A") or {}).get("/URI")
            if url and "/q/" in url:
                return str(url)
    return None


class StableQuoteQR(TestCase):
    def test_reopen_export_and_saved_changes_preserve_the_exact_qr(self):
        gst = "36QQQQQ0000Q1Z1"
        line = {"product": "27mm_domal", "sectionSeries": "27mm_domal",
                "width": 1500, "height": 1200, "qty": 1, "sellingRate": 900,
                "locationName": "Study window", "glass": "5mm_clear_toughened"}
        with TestClient(app, base_url="https://weos.test") as owner:
            auth = owner.post("/api/company/workspace/open", json={
                "gstNo": gst, "pin": "1234", "create": True, "companyName": "QR test vendor",
                "phone": "9000111011",
            })
            self.assertEqual(auth.status_code, 200, auth.text)
            owner.headers["X-WEOS-Session"] = auth.json()["sessionToken"]
            saved = owner.post("/api/projects", json={
                "name": "Synthetic QR room", "customer": "QR buyer", "customerMobile": "9000112022",
                "quotationId": "QR-TEST/1", "lines":[line],
                "description": "Custom skylight cover text", "terms": "Custom payment and delivery terms",
            })
            self.assertEqual(saved.status_code, 200, saved.text)
            project_id = saved.json()["projectId"]
            path = f"/api/projects/{project_id}"
            old = owner.get(path).json()
            export = "/api/quote/cart-pdf/customer"
            body = {"sourceProjectId":project_id,"sourceProjectRevision":old["updatedAt"],"lines":[line]}
            body.update(description=old["description"], terms=old["terms"])
            first = owner.post(export, json=body)
            self.assertEqual(first.status_code, 200, first.text if first.status_code != 200 else "")
            self.assertEqual(first.headers["X-Quote-Scan-Status"], "ready")
            self.assertTrue(scan_link(first.content))
            self.assertTrue(scan_link(first.content).endswith("/q/" + old["shareToken"]))
            self.assertEqual(owner.get(path).json()["updatedAt"], old["updatedAt"])
            omitted = owner.post(export, json={**body, "includeQuoteQr": False})
            self.assertEqual(omitted.status_code, 200)
            self.assertEqual(omitted.headers["X-Quote-Scan-Status"], "omitted")
            self.assertIsNone(scan_link(omitted.content))
            restored = owner.post(export, json={**body, "includeQuoteQr": True})
            self.assertEqual(scan_link(restored.content), scan_link(first.content))
            for pdf in (first, omitted, restored):
                self.assertIn("Custom skylight cover text", pdf_text(pdf.content))
                self.assertIn("Custom payment and delivery terms", pdf_text(pdf.content))
            mismatch = owner.post(export, json={**body, "terms": "New local terms"})
            self.assertEqual(mismatch.status_code, 409)
            self.assertEqual(owner.get(path).json()["terms"], old["terms"])
            self.assertEqual(owner.get(path).json()["updatedAt"], old["updatedAt"])
            edited = owner.put(path, json={"lines":[dict(line, qty=2)]},
                              headers={"X-WEOS-Project-Revision":old["updatedAt"]})
            self.assertEqual(edited.status_code, 200, edited.text)
            self.assertEqual(owner.post(export, json=body).status_code, 409)
            again = owner.post(export, json={**body, "sourceProjectRevision":edited.json()["updatedAt"]})
            self.assertEqual(again.status_code, 200)
            self.assertEqual(scan_link(first.content), scan_link(again.content))
            draft = owner.post(export, json={"lines":[dict(line, qty=3)]})
            self.assertEqual(draft.status_code, 200)
            self.assertEqual(draft.headers["X-Quote-Scan-Status"], "unsaved-cart")
            self.assertIsNone(scan_link(draft.content))
