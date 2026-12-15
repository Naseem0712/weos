"""Live rates must be identical with bounded, workspace-scoped catalogue reads."""
from unittest.mock import patch

from WEOS.api.server import LivePriceRequest, api_quote_live
from WEOS.factory import tenant_catalogue


def test_pricing_parity_and_catalogue_reads():
    token = tenant_catalogue.vendor_gst.set("36UIXQA8126F1Z9")
    try:
        for product in ("25mm_prestige", "29mm_sliding", "35mm_gulf", "50mm_casement_prestige"):
            casement = product == "50mm_casement_prestige"
            payload = LivePriceRequest(
                product=product, width=1440, height=1800, system="casement" if casement else "sliding",
                glass="6mm_toughened", trackCount=2, glassShutters=2,
            )
            with patch.object(tenant_catalogue, "get_json", wraps=tenant_catalogue.get_json) as calls:
                old = api_quote_live.__wrapped__(payload)
                original = calls.call_count
                calls.reset_mock()
                new = api_quote_live(payload)
                assert new == old, product
                assert calls.call_count < original, product
                calls.reset_mock()
                assert api_quote_live(payload) == new
                assert calls.call_count > 0, "new requests must read fresh catalogue rows"
    finally:
        tenant_catalogue.vendor_gst.reset(token)
