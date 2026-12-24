"""Uvicorn entry module — ``uvicorn WEOS.api.main:app``."""

from __future__ import annotations

from WEOS.api.server import app

__all__ = ["app"]

from WEOS.api.public_mcp import install

install(app)

from WEOS.api.plugin_site import router as plugin_site_router
app.include_router(plugin_site_router)

from WEOS.api.marketing_demo import router as marketing_demo_router
app.include_router(marketing_demo_router)

from WEOS.api.ventilator_settings import router as ventilator_settings_router
app.include_router(ventilator_settings_router)
