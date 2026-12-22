"""Advance Receipt / Payment Slip PDF — letterhead + amount + stamp/sign."""

from __future__ import annotations

from WEOS.factory.company_store import displayed_gst

import io
import re
from datetime import datetime, timezone
from typing import Any, Mapping


def _inr(n: Any) -> str:
    try:
        v = float(n or 0)
    except (TypeError, ValueError):
        v = 0.0
    neg = v < 0
    v = abs(v)
    return ("-Rs." if neg else "Rs.") + f"{v:,.2f}"


def _txt(v: Any) -> str:
    return str(v or "").strip()


def _wrap_lines(text: str, font: str, size: float, width: float) -> list[str]:
    """Wrap measured PDF text, including long unbroken bank/quote references."""
    from reportlab.pdfbase.pdfmetrics import stringWidth

    lines: list[str] = []
    for paragraph in str(text or "").splitlines() or [""]:
        current = ""
        for word in re.findall(r"\S+", paragraph):
            candidate = f"{current} {word}" if current else word
            if stringWidth(candidate, font, size) <= width:
                current = candidate
                continue
            if current:
                lines.append(current)
                current = ""
            # References can be machine-generated ids without any separators.
            while stringWidth(word, font, size) > width and len(word) > 1:
                end = 1
                while end < len(word) and stringWidth(word[:end + 1], font, size) <= width:
                    end += 1
                lines.append(word[:end])
                word = word[end:]
            current = word
        if current:
            lines.append(current)
    return lines


def render_advance_slip_pdf(
    advance: Mapping[str, Any],
    *,
    company: Mapping[str, Any] | None = None,
    ledger: Mapping[str, Any] | None = None,
    customer: str | None = None,
    stamp_gst: str | None = None,
) -> bytes:
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    from WEOS.factory.media_assets import company_stamp_data, draw_stamp_signature_block, resolve_doc_images

    company = company or {}
    ledger = ledger or {}
    profile = (ledger.get("profile") if isinstance(ledger, Mapping) else None) or {}
    totals = (ledger.get("totals") if isinstance(ledger, Mapping) else None) or {}
    cust = _txt(customer or advance.get("customerName") or ledger.get("customer") or profile.get("name"))

    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    W, H = A4
    M = 40
    primary = (0.12, 0.22, 0.38)

    slip_no = _txt(advance.get("slipNo") or advance.get("id") or advance.get("advanceId")) or "—"
    paid = _txt(advance.get("paidAt") or advance.get("date"))[:10] or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    co_name = (_txt(company.get("companyName")) or "CutList").upper()
    content_w = W - 2 * M
    bottom = M + 10
    y = H - M

    def footer() -> None:
        c.setFont("Helvetica", 7)
        c.setFillColorRGB(0.5, 0.5, 0.5)
        c.drawString(M, M / 2 + 6, "This is a computer generated document - powered by CutList - advance receipt")

    def ensure_space(height: float) -> None:
        nonlocal y
        if y - height < bottom:
            footer()
            c.showPage()
            c.setFillColorRGB(*primary)
            c.setFont("Helvetica-Bold", 12)
            c.drawString(M, H - M, "ADVANCE RECEIPT / PAYMENT SLIP — continued")
            y = H - M - 26

    def write_lines(lines: list[str], *, x: float = M, font: str = "Helvetica", size: float = 10,
                    leading: float = 14, color: tuple[float, float, float] = (0, 0, 0)) -> None:
        nonlocal y
        for line in lines:
            ensure_space(leading)
            c.setFillColorRGB(*color)
            c.setFont(font, size)
            c.drawString(x, y, line)
            y -= leading

    def write(text: str, *, x: float = M, width: float | None = None, font: str = "Helvetica",
              size: float = 10, leading: float = 14,
              color: tuple[float, float, float] = (0, 0, 0)) -> None:
        write_lines(_wrap_lines(text, font, size, W - M - x if width is None else width),
                    x=x, font=font, size=size, leading=leading, color=color)

    # Letterhead: keep the existing brand, logo and restrained palette.
    logo_path = company.get("logoPath")
    logo_w = logo_h = 0.0
    if logo_path:
        try:
            from pathlib import Path
            lp = Path(str(logo_path))
            if lp.is_file():
                img = ImageReader(str(lp))
                iw, ih = img.getSize()
                if iw > 0 and ih > 0:
                    scale = min(110 / float(iw), 56 / float(ih))
                    logo_w, logo_h = iw * scale, ih * scale
                    c.drawImage(img, M, y - logo_h, width=logo_w, height=logo_h, mask="auto")
        except Exception:
            logo_w = logo_h = 0.0
    text_x = M + ((logo_w + 10) if logo_h else 0)
    y -= 16
    write(co_name, x=text_x, font="Helvetica-Bold", size=14, leading=16, color=primary)
    for bit in (
        _txt(company.get("tagline")), _txt(company.get("address")),
        " · ".join(x for x in (_txt(company.get("phone")), _txt(company.get("email")),
                                _txt(company.get("website"))) if x),
        f"GSTIN: {_txt(displayed_gst(company.get('gstNo')))}" if _txt(displayed_gst(company.get("gstNo"))) else "",
    ):
        if bit:
            write(bit, x=text_x, size=8, leading=11, color=(0.35, 0.35, 0.35))
    y = min(H - M - max(logo_h, 52) - 8, y - 4)
    c.setStrokeColorRGB(*primary)
    c.setLineWidth(1.1)
    c.line(M, y, W - M, y)
    y -= 28
    ensure_space(24)
    c.setFillColorRGB(*primary)
    c.setFont("Helvetica-Bold", 16)
    c.drawCentredString(W / 2, y, "ADVANCE RECEIPT / PAYMENT SLIP")
    y -= 22

    from reportlab.pdfbase.pdfmetrics import stringWidth
    date_text = f"Date: {paid}"
    date_w = stringWidth(date_text, "Helvetica", 10)
    ensure_space(18)
    c.setFillColorRGB(0, 0, 0)
    c.setFont("Helvetica", 10)
    c.drawRightString(W - M, y, date_text)
    write(f"Slip No: {slip_no}", width=content_w - date_w - 14, leading=14)
    y -= 4

    write("Received from", font="Helvetica-Bold")
    write(cust.upper() if cust else "—", x=M + 8)
    for bit in (
        _txt(profile.get("address")),
        " · ".join(x for x in (_txt(profile.get("phone")), _txt(profile.get("email"))) if x),
        f"GSTIN: {_txt(profile.get('gstNo'))}" if _txt(profile.get("gstNo")) else "",
    ):
        if bit:
            write(bit, x=M + 8, size=8, leading=11, color=(0.3, 0.3, 0.3))
    contact = _txt(profile.get("contactPerson"))
    if contact:
        write(f"Architect / contact: {contact}", x=M + 8, size=8, leading=11, color=(0.3, 0.3, 0.3))
    y -= 6

    linked = advance.get("linkedQuote") if isinstance(advance.get("linkedQuote"), Mapping) else {}
    project = _txt(advance.get("projectName") or linked.get("name") or advance.get("projectId") or "")
    quote_ref = _txt(advance.get("quoteId") or linked.get("quotationId") or advance.get("quotationId") or "")
    if project:
        write(f"Project: {project}")
    if quote_ref:
        write(f"Quote Ref: {quote_ref}")

    # The QR is an independent right-hand column. Neither payment text nor
    # its expanding background enters the QR image/caption/quiet zone.
    from WEOS.factory.pdf_qr import draw_quote_qr, quote_url
    qr_size, qr_gap, padding = 64.0, 18.0, 14.0
    has_qr = bool(not advance.get("unpublishedQuote") and quote_url(advance))
    box_w = content_w - ((qr_size + qr_gap) if has_qr else 0)
    inner_w = box_w - 2 * padding
    text_color = (0.2, 0.2, 0.2)
    mode = (_txt(advance.get("paymentMode")) or "cash").upper()
    ref = _txt(advance.get("reference") or advance.get("note"))
    detail_lines = _wrap_lines(f"Payment mode: {mode}" + (f"   Ref: {ref}" if ref else ""),
                               "Helvetica", 9, inner_w)
    amount = _inr(advance.get("amount"))
    amount_font = min(18.0, 18.0 * inner_w / max(1.0, stringWidth(amount, "Helvetica-Bold", 18)))
    amount_font = max(12.0, amount_font)
    amount_lines = _wrap_lines(amount, "Helvetica-Bold", amount_font, inner_w)
    amount_leading = amount_font + 8
    # All valid database references fit here; very old or unusually long
    # records continue below the box rather than running off the page.
    first_details, remainder = detail_lines[:5], detail_lines[5:]
    box_h = max(84.0 if has_qr else 66.0,
                14 + 25 + len(amount_lines) * amount_leading + len(first_details) * 12 + 8)
    y -= 5
    ensure_space(box_h + 16)
    box_top = y
    box_bottom = box_top - box_h
    c.setStrokeColorRGB(*primary)
    c.setFillColorRGB(0.96, 0.97, 0.99)
    c.roundRect(M, box_bottom, box_w, box_h, 6, stroke=1, fill=1)
    drawn_qr = False
    if has_qr:
        drawn_qr = draw_quote_qr(c, advance, x=W - M - qr_size,
                                 y=box_top - qr_size - 5, size=qr_size, label="Scan your account")
    y = box_top - 14
    write_lines(["Advance amount"], x=M + padding, font="Helvetica-Bold", size=11,
                leading=25, color=primary)
    write_lines(amount_lines, x=M + padding, font="Helvetica-Bold", size=amount_font,
                leading=amount_leading, color=primary)
    write_lines(first_details, x=M + padding, size=9, leading=12, color=text_color)
    y = box_bottom - 16
    if remainder:
        write_lines(remainder, x=M + padding, size=9, leading=12, color=text_color)
        y -= 4

    # Running balance — scoped to this project / quote when recorded that way.
    bal = totals.get("balance")
    adv_tot = totals.get("advances")
    billed = totals.get("value", totals.get("billed"))
    scope = ledger.get("scope") if isinstance(ledger.get("scope"), Mapping) else {}
    scoped = bool(scope.get("projectId") or scope.get("quoteId"))
    ensure_space(58)
    write("Account summary (this project / quote)" if scoped else "Account summary (after this advance)",
          font="Helvetica-Bold")
    if billed is not None:
        write(f"Total value:  {_inr(billed)}", x=M + 8, size=9, leading=14)
    if adv_tot is not None:
        write(f"Total advances:  {_inr(adv_tot)}", x=M + 8, size=9, leading=16)
    if bal is not None:
        write(f"Balance outstanding:  {_inr(bal)}", x=M + 8, font="Helvetica-Bold", size=11, leading=16)
    if drawn_qr:
        write("Scan the QR to see project value, advances paid, and balance on your phone.",
              size=8, leading=12, color=(0.35, 0.35, 0.35))
        y -= 4
    note = _txt(advance.get("note"))
    if note and note != ref:
        write(f"Note: {note}", size=8, leading=12, color=(0.35, 0.35, 0.35))

    # Stamp / signature — keep clear of totals
    from WEOS.factory.tenant_catalogue import vendor_gst
    original_scope = vendor_gst.get()
    media_scope = vendor_gst.set(stamp_gst or original_scope)
    try:
        # QR receipts may carry the company stamp, but not a customer signature
        # fetched through a name collision from another job.
        imgs = resolve_doc_images(customer=cust if original_scope and original_scope == stamp_gst else None)
        company_stamp = company_stamp_data(stamp_gst) if stamp_gst else imgs.get("companyStamp")
    finally:
        vendor_gst.reset(media_scope)
    customer_recv_image = imgs.get("customerSignature") or imgs.get("customerStamp")
    # 86pt stamp/signature block plus margin; never let a long note push it
    # through the footer. Continue to a second sheet only when necessary.
    ensure_space(100)
    block_top = min(y - 10, 160)
    draw_stamp_signature_block(
        c,
        x=M,
        y=block_top,
        width=W - 2 * M,
        company_name=co_name,
        customer_name=cust,
        stamp_path=company_stamp,
        signature_path=customer_recv_image,
        company_signature_path=imgs.get("companySignature") if original_scope and original_scope == stamp_gst else None,
        left_label="Company Acceptance",
        right_label="Received by / Customer",
    )

    footer()
    c.showPage()
    c.save()
    return buf.getvalue()


def advance_slip_filename(customer: str, advance: Mapping[str, Any]) -> str:
    import re

    slug = re.sub(r"[^a-zA-Z0-9]+", "_", (customer or "customer").strip()).strip("_") or "customer"
    sid = _txt(advance.get("slipNo") or advance.get("id") or advance.get("advanceId") or "slip")
    sid = re.sub(r"[^A-Za-z0-9._-]+", "-", sid)
    return f"{slug}_advance_{sid}.pdf"
