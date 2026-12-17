"""PDF generation in all three languages and local (no-ML) bill extraction."""

from datetime import date

import pytest
from fpdf import FPDF
from pypdf import PdfReader

from hyd.services.extraction import parse_bill_text
from hyd.services.pdf import inr, render_invoice, render_quotation
from tests.conftest import ok

ORG = {"legal_name": "Example Interiors Pvt Ltd", "display_name": "Example Interiors", "address": "1 Test Street",
       "gstin": None, "phone": "+91 00000 00000", "email": "office@example.com", "logo": None}


def _snapshot(locale: str) -> dict:
    line = {"description": "మాడ్యులర్ కిచెన్ / मॉड्यूलर किचन / Modular kitchen", "room_name": "Kitchen", "group_name": "Kitchen", "quantity": "2000",
            "unit": "sq_ft", "unit_label": "sq ft", "rate": "500", "tax_rate": "18", "tax_name": "GST 18%",
            "computed": {"gross": "1000000.00", "line_discount": "0.00", "doc_discount": "0.00", "net": "1000000.00",
                         "tax": "180000.00", "total": "1180000.00"}}
    return {"number": "Q-0001", "title": "Interior works", "revision": 1, "locale": locale,
            "seller": ORG, "buyer": {"name": "Test Client", "address": "Test site"}, "site_label": "Test site",
            "quote_date": str(date.today()), "valid_until": str(date.today()), "timeline_text": "60 days",
            "tax_mode": "exclusive", "show_tax_summary": True, "no_tax_reason": None, "discount_percent": "0",
            "discount_amount": "0", "fees": "0", "fees_label": None, "terms": "Synthetic terms", "exclusions": None,
            "warranty_text": None, "notes": None, "lines": [line] * 40,
            "totals": {"gross": "1000000.00", "discount": "0.00", "fees": "0.00", "net": "1000000.00",
                       "tax": "180000.00", "total": "1180000.00", "tax_breakdown": {"18": "180000.00"}},
            "milestones": [{"label": "Advance", "percent": "30", "amount": None, "due_note": None, "due_date": None}]}


@pytest.mark.parametrize("locale,font", [("en", "NotoSans"), ("te", "NotoSansTelugu"), ("hi", "NotoSansDevanagari")])
def test_quotation_pdf_renders_each_language_with_repeated_headers(locale, font):
    data = render_quotation(_snapshot(locale), ORG, draft=True)
    reader = PdfReader(__import__("io").BytesIO(data))
    assert len(reader.pages) >= 2  # 40 lines force a page break with repeated table headings
    fonts = {str(f) for page in reader.pages for f in (page["/Resources"].get("/Font") or {}).values()
             for f in [f.get_object()["/BaseFont"]]}
    assert any(font in f for f in fonts), fonts


def test_indian_number_grouping():
    assert inr("1180000") == "₹11,80,000.00"
    assert inr("354000", symbol=False) == "3,54,000.00"


def test_invoice_pdf_renders():
    inv = {"number": "INV-2026-0001", "label": "Advance 30%", "invoice_date": str(date.today()),
           "due_date": str(date.today()), "seller": ORG, "buyer": {"name": "Test Client"}, "locale": "hi",
           "lines": [{"description": "Advance", "net": "300000.00", "tax_rate": "18", "tax": "54000.00"}],
           "net": "300000.00", "tax": "54000.00", "total": "354000.00", "paid": "0", "project_label": "T · Test",
           "quotation_ref": "Q-0001 R1", "notes": None, "payment_instructions": "UPI or bank transfer"}
    assert render_invoice(inv, ORG, draft=False).startswith(b"%PDF")


BILL = """Test Hardware Stores
GSTIN 36ABCDE1234F1Z5
Invoice No: HW/2026/118
Date: 14/12/2026
Sub Total 10,000.00
CGST 9% 900.00
SGST 9% 900.00
Grand Total 11,800.00
"""


def test_rule_based_bill_parsing_with_arithmetic_check():
    out = parse_bill_text(BILL, known_vendors=["Test Hardware Stores"])
    f = out["fields"]
    assert f["vendor"]["value"] == "Test Hardware Stores" and f["vendor"]["confidence"] == "high"
    assert f["bill_number"]["value"] == "HW/2026/118"
    assert f["bill_date"]["value"] == "2026-12-14"
    assert f["total"]["value"] == "11800.00" and f["total"]["confidence"] == "high"
    assert f["vendor_gstin"]["value"] == "36ABCDE1234F1Z5"
    assert "subtotal_plus_tax_matches_total" in out["checks"]


def test_absent_fields_are_never_invented():
    f = parse_bill_text("Thank you for shopping")["fields"]
    assert f["total"]["value"] is None and f["bill_number"]["value"] is None and f["bill_date"]["value"] is None


def test_extraction_job_on_uploaded_pdf_produces_editable_draft(make_user, project):
    sup = make_user("supervisor")
    pr = project(sup)
    doc = FPDF()
    doc.add_page()
    doc.set_font("helvetica", size=11)
    for line in BILL.splitlines():
        doc.cell(0, 8, line, new_x="LMARGIN", new_y="NEXT")
    pdf = bytes(doc.output())
    b = ok(sup.post(f"/projects/{pr.id}/bills", json={"category": "material"}), 201)
    ok(sup.post(f"/bills/{b['id']}/original", files={"file": ("bill.pdf", pdf, "application/pdf")}))
    job = ok(sup.post(f"/bills/{b['id']}/extract"), 202)
    job = ok(sup.get(f"/extraction-jobs/{job['id']}"))
    assert job["status"] == "done", job
    fields = job["fields"].get("fields", job["fields"])
    assert fields["total"]["value"] == "11800.00"
    bills = ok(sup.get(f"/projects/{pr.id}/bills"))
    bills = bills["items"] if isinstance(bills, dict) else bills
    assert next(x for x in bills if x["id"] == b["id"])["status"] == "draft"  # never auto-submitted or approved
