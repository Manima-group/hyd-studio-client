"""Server-side A4 PDF generation (fpdf2 + HarfBuzz shaping) with embedded Noto fonts (SIL OFL 1.1)
covering Latin, Telugu and Devanagari. Documents never include internal cost data."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from fpdf import FPDF
from fpdf.fonts import FontFace

from hyd.services.pdf_labels import label

FONT_DIR = Path(__file__).resolve().parent.parent / "assets" / "fonts"
YELLOW = (244, 202, 70)
CHARCOAL = (41, 43, 41)
GREY = (243, 244, 242)
MUTED = (110, 114, 106)


def inr(value, symbol: bool = True) -> str:
    """Indian digit grouping, two decimals: 1000000 -> 10,00,000.00."""
    v = Decimal(str(value)).quantize(Decimal("0.01"))
    sign = "-" if v < 0 else ""
    whole, frac = f"{abs(v):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}{'₹' if symbol else ''}{whole}.{frac}"


def qty(value) -> str:
    v = Decimal(str(value)).normalize()
    return f"{v:f}"


def fmt_date(d) -> str:
    if not d:
        return "-"
    if isinstance(d, str):
        d = date.fromisoformat(d[:10])
    return d.strftime("%d %b %Y")


class BrandedPDF(FPDF):
    def __init__(self, *, org: dict, title: str, reference: str, locale: str, draft: bool = False):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.org, self.doc_title, self.reference, self.locale, self.draft = org, title, reference, locale, draft
        for fam in ("NotoSans", "NotoSansTelugu", "NotoSansDevanagari"):
            self.add_font(fam, "", str(FONT_DIR / f"{fam}-Regular.ttf"))
            self.add_font(fam, "B", str(FONT_DIR / f"{fam}-Bold.ttf"))
        self.set_fallback_fonts(["NotoSansTelugu", "NotoSansDevanagari"], exact_match=False)  # bold Telugu/Devanagari faces exist
        self.set_text_shaping(True)
        self.set_auto_page_break(True, margin=18)
        self.set_margins(14, 14, 14)
        self.alias_nb_pages()
        self.set_title(f"{title} {reference}")
        self.set_creator("HYD Studio")
        self.set_author(org.get("display_name") or "")

    def header(self):
        self.set_fill_color(*YELLOW)
        self.rect(0, 0, self.w, 4, "F")
        self.set_y(9)
        self.set_text_color(*CHARCOAL)
        self.set_font("NotoSans", "B", 15)
        self.cell(120, 7, self.org.get("display_name") or "", new_x="RIGHT", new_y="TOP")
        self.set_font("NotoSans", "B", 12)
        self.cell(0, 7, self.doc_title, align="R", new_x="LMARGIN", new_y="NEXT")
        self.set_font("NotoSans", "", 8)
        self.set_text_color(*MUTED)
        parts = [self.org.get("legal_name"), self.org.get("address"), self.org.get("phone"), self.org.get("email")]
        if self.org.get("gstin"):
            parts.append(f"{label(self.locale, 'supplier_gstin')}: {self.org['gstin']}")
        self.multi_cell(120, 4, " · ".join(p for p in parts if p), new_x="RIGHT", new_y="TOP")
        self.set_font("NotoSans", "B", 9)
        self.set_text_color(*CHARCOAL)
        self.cell(0, 4, self.reference, align="R", new_x="LMARGIN", new_y="NEXT")
        self.set_y(max(self.get_y(), 24) + 2)
        self.set_draw_color(*YELLOW)
        self.set_line_width(0.6)
        self.line(14, self.get_y(), self.w - 14, self.get_y())
        self.ln(4)
        if self.draft:
            family = {"te": "NotoSansTelugu", "hi": "NotoSansDevanagari"}.get(self.locale, "NotoSans")
            with self.local_context(fill_opacity=0.12, text_color=(160, 40, 40)):
                self.set_font(family, "B", 40)
                with self.rotation(35, 105, 160):
                    self.text(30, 170, label(self.locale, "draft"))
            self.set_font("NotoSans", "", 9)

    def footer(self):
        self.set_y(-12)
        self.set_font("NotoSans", "", 7.5)
        self.set_text_color(*MUTED)
        self.cell(0, 5, f"{self.reference} · {label(self.locale, 'generated_by')}", align="L")
        self.cell(0, 5, f"{label(self.locale, 'page')} {self.page_no()} {label(self.locale, 'of')} {{nb}}",
                  align="R")

    def _render_styled_text_line(self, *args, **kwargs):
        # Work around an fpdf2 2.9 issue: when a line starts with a fallback-font fragment the content
        # stream can keep the fallback font active for the next line. Force the font to be re-emitted.
        result = super()._render_styled_text_line(*args, **kwargs)
        self.current_font_is_set_on_page = False
        return result

    # helpers ---------------------------------------------------------------
    def h2(self, text: str):
        self.ln(2)
        self.set_font("NotoSans", "B", 10.5)
        self.set_text_color(*CHARCOAL)
        self.cell(0, 6, text, new_x="LMARGIN", new_y="NEXT")
        self.set_font("NotoSans", "", 9)

    def para(self, text: str | None, size: float = 9):
        if not text:
            return
        self.set_font("NotoSans", "", size)
        self.set_text_color(*CHARCOAL)
        self.multi_cell(0, 4.6, text, new_x="LMARGIN", new_y="NEXT")

    def kv_block(self, pairs: list[tuple[str, str | None]]):
        self.set_font("NotoSans", "", 9)
        for k, v in pairs:
            if not v:
                continue
            self.set_font("NotoSans", "", 9)
            self.set_text_color(*MUTED)
            self.cell(38, 5, k)
            self.set_font("NotoSans", "", 9)  # reset: shaping fallback can leave another face active
            self.set_text_color(*CHARCOAL)
            self.multi_cell(0, 5, v, new_x="LMARGIN", new_y="NEXT")

    def table_rows(self, headings: list[str], rows: list[list[str]], widths: tuple, aligns: tuple):
        self.set_font("NotoSans", "", 8.5)
        self.set_text_color(*CHARCOAL)
        head = FontFace(emphasis="BOLD", fill_color=GREY, color=CHARCOAL)
        with self.table(col_widths=widths, text_align=aligns, headings_style=head, line_height=4.6,
                        borders_layout="HORIZONTAL_LINES", padding=1.2, repeat_headings=1) as t:
            t.row(headings)
            for r in rows:
                t.row(r)

    def totals(self, pairs: list[tuple[str, str, bool]], struck: str | None = None):
        """``struck`` is the label whose amount is printed crossed out."""
        self.ln(2)
        for k, v, bold in pairs:
            self.set_x(110)
            self.set_font("NotoSans", "B" if bold else "", 10 if bold else 9)
            self.cell(52, 5.5, k)
            self.set_font("NotoSans", ("B" if bold else "") + ("S" if k == struck else ""), 10 if bold else 9)
            self.cell(34, 5.5, v, align="R", new_x="LMARGIN", new_y="NEXT")


def render_quotation(snapshot: dict, org: dict, *, draft: bool) -> bytes:
    loc = snapshot.get("locale", "en")
    L = lambda k: label(loc, k)  # noqa: E731
    ref = f"{snapshot['number']} / R{snapshot['revision']}"
    pdf = BrandedPDF(org=org, title=L("quotation"), reference=ref, locale=loc, draft=draft)
    pdf.add_page()
    buyer = snapshot.get("buyer", {})
    pdf.kv_block([
        (L("client"), buyer.get("name")),
        ("", buyer.get("address")),
        (L("client_gstin"), buyer.get("gstin")),
        (L("project"), snapshot.get("site_label")),
        (L("date"), fmt_date(snapshot.get("quote_date"))),
        (L("valid_until"), fmt_date(snapshot.get("valid_until"))),
        (L("timeline"), snapshot.get("timeline_text")),
    ])
    groups: dict[str, list] = {}
    for line in snapshot["lines"]:
        groups.setdefault(line["group_name"], []).append(line)
    for gname, lines in groups.items():
        pdf.h2(gname)
        rows = []
        for li in lines:
            desc = li["description"]
            extra = " · ".join(x for x in [li.get("specification"), li.get("brand")] if x)
            if extra:
                desc = f"{desc}\n{extra}"
            amount = li["computed"]["gross"]
            rows.append([desc, li.get("dimensions") or "-", qty(li["quantity"]), li.get("unit_label") or li["unit"],
                         inr(li["rate"], False), inr(amount, False)])
        pdf.table_rows([L("description"), L("dimensions"), L("qty"), L("unit"), L("rate"), L("amount")], rows,
                       (56, 37, 21, 16, 24, 28), ("LEFT", "LEFT", "RIGHT", "CENTER", "RIGHT", "RIGHT"))
    t = snapshot["totals"]
    pairs = [(L("line_total"), inr(t["gross"]), False)]
    if Decimal(t["discount"]) > 0:
        pairs.append((L("items_discount"), "-" + inr(t["discount"]), False))
    if Decimal(t["fees"]) > 0:
        pairs.append((snapshot.get("fees_label") or L("fees"), inr(t["fees"]), False))
    if snapshot["tax_mode"] != "none" and snapshot.get("show_tax_summary", True):
        pairs.append((L("net"), inr(t["net"]), False))
        for rate, amt in t.get("tax_breakdown", {}).items():
            pairs.append((f"{L('tax')} @ {rate}%", inr(amt), False))
    if t.get("original_total"):  # original price crossed out, then the discount, then the price to pay
        pairs += [(L("original_price"), inr(t["original_total"]), False),
                  (f"{L('discount')} {qty(t['discount_percent'])}%", "-" + inr(t["saved"]), False),
                  (L("final_price"), inr(t["total"]), True)]
    else:
        pairs.append((L("total"), inr(t["total"]), True))
    pdf.totals(pairs, struck=L("original_price"))
    if snapshot["tax_mode"] == "inclusive":
        pdf.para(L("tax_inclusive_note"), 8)
    elif snapshot["tax_mode"] == "none":
        pdf.para(L("no_tax_note"), 8)
    if snapshot.get("milestones"):
        pdf.h2(L("payment_schedule"))
        rows = [[m["label"], f"{qty(m['percent'])}%" if m.get("percent") else "",
                 inr(m["amount"], False) if m.get("amount") else "", m.get("due_note") or fmt_date(m.get("due_date"))]
                for m in snapshot["milestones"]]
        pdf.table_rows([L("description"), "%", L("amount"), L("due_date")], rows, (90, 20, 34, 38),
                       ("LEFT", "RIGHT", "RIGHT", "CENTER"))
    for key in ("exclusions", "warranty_text", "terms", "notes"):
        if snapshot.get(key):
            pdf.h2(L({"warranty_text": "warranty"}.get(key, key)))
            pdf.para(snapshot[key], 8.5)
    pdf.h2(L("acceptance"))
    pdf.para(L("acceptance_text"), 8.5)
    pdf.ln(8)
    pdf.set_font("NotoSans", "", 9)
    pdf.cell(80, 5, f"{L('name')}: ____________________")
    pdf.cell(0, 5, f"{L('signature')}: ____________________   {L('date')}: __________", new_x="LMARGIN",
             new_y="NEXT")
    return bytes(pdf.output())


def render_invoice(inv: dict, org: dict, *, draft: bool) -> bytes:
    loc = inv.get("locale", "en")
    L = lambda k: label(loc, k)  # noqa: E731
    pdf = BrandedPDF(org=org, title=L("invoice"), reference=inv.get("number") or "DRAFT", locale=loc, draft=draft)
    pdf.add_page()
    buyer = inv.get("buyer", {})
    pdf.kv_block([
        (L("client"), buyer.get("name")), ("", buyer.get("address")), (L("client_gstin"), buyer.get("gstin")),
        (L("project"), inv.get("project_label")), (L("invoice_date"), fmt_date(inv.get("invoice_date"))),
        (L("due_date"), fmt_date(inv.get("due_date"))),
        (L("source_quote"), inv.get("quotation_ref")),
    ])
    pdf.h2(inv["label"])
    rows = [[li["description"], f"{qty(li['tax_rate'])}%", inr(li["net"], False), inr(li["tax"], False)]
            for li in inv["lines"]]
    pdf.table_rows([L("description"), L("tax"), L("net"), L("tax")], rows, (100, 20, 32, 30),
                   ("LEFT", "RIGHT", "RIGHT", "RIGHT"))
    pairs = [(L("net"), inr(inv["net"]), False), (L("tax"), inr(inv["tax"]), False),
             (L("total"), inr(inv["total"]), True)]
    if Decimal(inv.get("paid", "0")) > 0:
        pairs += [(L("paid"), inr(inv["paid"]), False),
                  (L("balance"), inr(Decimal(inv["total"]) - Decimal(inv["paid"])), True)]
    pdf.totals(pairs)
    if inv.get("payment_instructions"):
        pdf.h2(L("payment_instructions"))
        pdf.para(inv["payment_instructions"], 8.5)
    if inv.get("notes"):
        pdf.h2(L("notes"))
        pdf.para(inv["notes"], 8.5)
    return bytes(pdf.output())


def render_receipt(rc: dict, org: dict) -> bytes:
    loc = rc.get("locale", "en")
    L = lambda k: label(loc, k)  # noqa: E731
    pdf = BrandedPDF(org=org, title=L("receipt"), reference=rc["number"], locale=loc)
    pdf.add_page()
    pdf.kv_block([
        (L("receipt_no"), rc["number"]), (L("date"), fmt_date(rc["paid_on"])),
        (L("received_from"), rc.get("client_name")), (L("project"), rc.get("project_label")),
        (L("method"), rc["method_label"]), (L("reference"), rc.get("reference")),
    ])
    rows = [[a["invoice_number"], inr(a["amount"], False)] for a in rc["allocations"]]
    pdf.table_rows([L("allocated_to"), L("amount")], rows, (130, 52), ("LEFT", "RIGHT"))
    pdf.totals([(L("total"), inr(rc["amount"]), True)])
    return bytes(pdf.output())


def render_handover(pkg: dict, org: dict) -> bytes:
    loc = pkg.get("locale", "en")
    L = lambda k: label(loc, k)  # noqa: E731
    pdf = BrandedPDF(org=org, title=L("handover"), reference=pkg["project_code"], locale=loc)
    pdf.add_page()
    pdf.kv_block([(L("project"), pkg["project_title"]), (L("client"), pkg.get("client_name")),
                  (L("date"), fmt_date(pkg["date"]))])
    pdf.h2(L("accepted_quote"))
    pdf.para(pkg.get("accepted_quote") or "-")
    if pkg.get("change_orders"):
        pdf.h2(L("change_orders"))
        pdf.table_rows([L("reference"), L("description"), L("amount")],
                       [[c["number"], c["title"], inr(c["amount"], False)] for c in pkg["change_orders"]],
                       (34, 110, 38), ("LEFT", "LEFT", "RIGHT"))
    pdf.h2(L("checklist"))
    pdf.table_rows([L("description"), L("status")],
                   [[i["label"], L("waived") + (f": {i['waiver_reason']}" if i.get("waiver_reason") else "")
                     if i["waived"] else L("done")] for i in pkg["checklist"]], (130, 52), ("LEFT", "LEFT"))
    if pkg.get("warranty"):
        pdf.h2(L("warranty_items"))
        pdf.table_rows([L("description"), L("date"), L("valid_until")],
                       [[w["title"] + (f"\n{w['coverage']}" if w.get("coverage") else ""), fmt_date(w["start_date"]),
                         fmt_date(w["end_date"])] for w in pkg["warranty"]], (110, 36, 36), ("LEFT", "LEFT", "LEFT"))
        for w in pkg["warranty"]:
            if w.get("care_instructions"):
                pdf.h2(f"{L('care')} · {w['title']}")
                pdf.para(w["care_instructions"], 8.5)
    if pkg.get("receipts"):
        pdf.h2(L("receipts"))
        pdf.table_rows([L("receipt_no"), L("date"), L("amount")],
                       [[r["number"], fmt_date(r["date"]), inr(r["amount"], False)] for r in pkg["receipts"]],
                       (70, 56, 56), ("LEFT", "LEFT", "RIGHT"))
    if pkg.get("documents"):
        pdf.h2(L("documents"))
        for d in pkg["documents"]:
            pdf.para(f"• {d}")
    return bytes(pdf.output())


def render_report(title: str, period: str, rows: list[dict], org: dict) -> bytes:
    """A report as a table. Wide reports turn the page sideways."""
    cols = list(rows[0]) if rows else []
    pdf = BrandedPDF(org=org, title=title, reference=period, locale="en")
    pdf.add_page(orientation="L" if len(cols) > 7 else "P")
    if not rows:
        pdf.para("There is nothing to report for this period.")
        return bytes(pdf.output())

    def show(v) -> str:
        return "-" if v in (None, "") else str(v).replace("_", " ")

    # Each column gets room for its longest text, within limits, and numbers line up on the right.
    longest = [max(len(c), *(len(show(r.get(c))) for r in rows)) for c in cols]
    widths = tuple(max(7, min(n, 34)) for n in longest)
    numeric = [all(re.fullmatch(r"-?[\d.]+", str(r.get(c))) for r in rows if r.get(c) not in (None, "")) for c in cols]
    pdf.table_rows([c.replace("_", " ").capitalize() for c in cols], [[show(r.get(c)) for c in cols] for r in rows],
                   widths, tuple("RIGHT" if n else "LEFT" for n in numeric))
    return bytes(pdf.output())
