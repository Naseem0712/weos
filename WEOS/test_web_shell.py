"""Ensure the public shell and its immutable browser asset rotate together."""
from hashlib import sha256
from pathlib import Path
import re
from unittest import TestCase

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
        missing = client.get("/weos-app/" + "0" * 64 + ".js")
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.headers["cache-control"], "no-store")
