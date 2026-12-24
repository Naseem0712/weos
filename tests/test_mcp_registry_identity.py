from pathlib import Path
import base64
from fastapi import FastAPI
from fastapi.testclient import TestClient
from WEOS.api.plugin_site import router

def test_public_key_is_plain_text_and_only_public():
    app = FastAPI()
    app.include_router(router)
    reply = TestClient(app).get("/.well-known/mcp-registry-auth")
    assert reply.status_code == 200
    assert reply.headers["content-type"].startswith("text/plain")
    assert reply.headers["cache-control"] == "no-store"
    proof = reply.text.strip()
    assert proof.startswith("v=MCPv1; k=ed25519; p=")
    assert len(base64.b64decode(proof.split(" p=")[1], validate=True)) == 32
    assert "PRIVATE" not in proof
