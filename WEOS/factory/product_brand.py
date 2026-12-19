"""Brand selection for the Product Library, separate from quote PDF themes."""
from re import sub

from WEOS.factory.tenant_catalogue import read, vendor_gst


def vendor_brand_scope():
    from WEOS.factory.platform_usage import owner_gst

    gst = vendor_gst.get()
    return gst if gst and gst != owner_gst() else None


def _reserved_brand(brand):
    return sub(r"[^a-z0-9]", "", str(brand or "").casefold()) in {
        "woodenmax", "woodenmaxarchitecturalelements", "allkraft", "allukraft",
        "allukraftengineeredaluminiumsystems", "marqt",
    }


def default_product_brand():
    gst = vendor_brand_scope()
    if not gst:
        return "woodenmax"
    from WEOS.factory.company_store import load_company_by_gst

    profile = load_company_by_gst(gst) or {}
    name = str(profile.get("companyName") or "").strip()
    return name


def product_brand_for_write(brand):
    if not vendor_brand_scope():
        return brand or "woodenmax"
    name = str(brand or "").strip()
    return name if name and not _reserved_brand(name) else default_product_brand()


def product_brand_for_read(product_id, brand):
    if not vendor_brand_scope():
        return brand or "woodenmax"
    # A shared catalogue item is not a vendor-selected product brand.
    if brand and not _reserved_brand(brand) and read("products", product_id):
        return str(brand).strip() or default_product_brand()
    return default_product_brand()
