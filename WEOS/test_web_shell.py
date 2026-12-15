"""Ensure the public shell and its immutable browser asset rotate together."""
from hashlib import sha256
from pathlib import Path
import re
from unittest import TestCase
from unittest.mock import patch

from fastapi.testclient import TestClient

from WEOS.api.main import app


class WebShellTest(TestCase):
    def test_split_conditional_html_and_immutable_asset(self):
        client = TestClient(app)
        page = client.get("/")
        self.assertEqual(page.status_code, 200)
        original = (Path(__file__).parent / "website/index.html").read_bytes()
        self.assertLess(len(page.content), len(original) // 3)
        self.assertIn("Loading CutList", page.text)
        self.assertIn("private", page.headers["cache-control"])
        self.assertEqual(client.get("/", headers={"If-None-Match": page.headers["etag"]}).status_code, 304)

        js_path = re.search(r'<script defer src="(/weos-app/[0-9a-f]{64}\.js)"', page.text)[1]
        asset = client.get(js_path)
        self.assertEqual(asset.status_code, 200)
        self.assertIn("immutable", asset.headers["cache-control"])
        self.assertEqual(sha256(asset.content).hexdigest(), js_path.split("/")[-1][:-3])
        self.assertIn(b"resumeWorkspaceAndCart", asset.content)
        for tool, marker in (("library", b"async function initAdmin()"), ("templates", b"async function initTemplates()")):
            self.assertNotIn(marker, asset.content)
            chunk = client.get(js_path[:-3] + "-" + tool + ".js")
            self.assertEqual(chunk.status_code, 200)
            self.assertIn(marker, chunk.content)
            self.assertIn("immutable", chunk.headers["cache-control"])
            self.assertIn(sha256(chunk.content).hexdigest().encode(), asset.content)
        self.assertEqual(client.get(js_path[:-3] + "-unknown.js").status_code, 404)
        self.assertEqual(client.get("/weos-app/" + "0" * 64 + "-library.js").status_code, 404)
        missing = client.get("/weos-app/" + "0" * 64 + ".js")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.headers["cache-control"], "no-store")


    def test_authenticated_header_check_is_light_and_never_cached(self):
        client = TestClient(app)
        page = client.get("/")
        js_path = re.search(r'<script defer src="(/weos-app/[0-9a-f]{64}\.js)"', page.text)[1]
        self.assertEqual(client.head(js_path).status_code, 401)
        with patch("WEOS.factory.company_store.gst_for_session_token",
                   return_value="36ABCDE1234F1Z9"):
            headers = {"X-WEOS-Session": "verified-fixture"}
            got = client.head(js_path, headers=headers)
            self.assertEqual(got.status_code, 204)
            self.assertEqual(got.content, b"")
            self.assertEqual(got.headers["cache-control"], "private, no-store")
            self.assertEqual(client.head("/weos-app/" + "0" * 64 + ".js", headers=headers).status_code, 404)

    def test_public_signup_uses_existing_workspace_shell(self):
        client = TestClient(app)
        response = client.get("/signup?utm_source=facebook")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["x-robots-tag"], "noindex")
        self.assertEqual(client.get("/login").headers["x-robots-tag"], "noindex")
        self.assertIn('id="coInstallShortcut"', response.text)
        self.assertIn('href="/static/cutlist.webmanifest"', response.text)
        activation = client.get("/activate-account")
        self.assertIn('location.replace("/?install=1")', activation.text)
        self.assertIn('location.replace("/")', client.get("/pin-reset").text)

    def test_public_cutlist_product_site_is_separate_from_workspace(self):
        client = TestClient(app)
        public = client.get("/cutlist")
        self.assertEqual(public.status_code, 200)
        self.assertNotIn("x-robots-tag", public.headers)
        self.assertNotIn("set-cookie", public.headers)
        self.assertIn('href="https://weos.allukraft.com/cutlist"', public.text)
        self.assertIn('href="/signup"', public.text)
        self.assertIn('href="/login"', public.text)
        self.assertIn('id="trial"', public.text)
        self.assertIn("Guest Design Canvas", public.text)
        for label in ("25 mm sliding", "29 mm sliding", "35 mm Gulf sliding", "16×45 telescopic partition"):
            self.assertIn(label, public.text)
        demo = client.get("/static/learn/demo.js?v=2")
        self.assertIn("/api/cutlist/demo", demo.text)
        self.assertIn("credentials:'omit'", demo.text)
        self.assertNotIn('id="coGstPin"', public.text)
        self.assertEqual(client.get("/static/cutlist.webmanifest").json()["start_url"], "/")
        for topic in ("window", "shower", "telescopic"):
            self.assertIn(f"cutlist-{topic}.mp4", public.text)
        for filename in ("design.webp", "quote.webp", "workshop.webp",
                         *(f"cutlist-{topic}.{ext}" for topic in ("window", "shower", "telescopic") for ext in ("mp4", "webp"))):
            self.assertEqual(client.get("/static/learn/" + filename).status_code, 200)
