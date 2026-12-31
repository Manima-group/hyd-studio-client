"""Server-side A4 PDF generation (fpdf2 + HarfBuzz shaping) with embedded Noto fonts (SIL OFL 1.1)
covering Latin, Telugu and Devanagari. Documents never include internal cost data."""

from __future__ import annotations

import io
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from fpdf import FPDF
from fpdf.fonts import FontFace
from pypdf import PdfReader, PdfWriter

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


def as_date(d) -> date | None:
    return date.fromisoformat(d[:10]) if isinstance(d, str) and d else d or None


def fmt_date(d) -> str:
    return as_date(d).strftime("%d %b %Y") if d else "-"


DEFAULT_TEMPLATE = {"main_color": "#1F3864", "accent_color": "#2E74B5"}


def rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def mix(color: tuple[int, int, int], white: float) -> tuple[int, int, int]:
    return tuple(round(c + (255 - c) * white) for c in color)


class BrandedPDF(FPDF):
    """The sender's paper: logo, name and contact line on the first page, a footer on all. ``org`` carries the logo and
    the template from Settings → Documents (services/documents.py)."""

    def __init__(self, *, org: dict, title: str, reference: str, locale: str, draft: bool = False):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.org, self.doc_title, self.reference, self.locale, self.draft = org, title, reference, locale, draft
        self.template = DEFAULT_TEMPLATE | (org.get("template") or {})
        self.main, self.accent = rgb(self.template["main_color"]), rgb(self.template["accent_color"])
        for fam in ("NotoSans", "NotoSansTelugu", "NotoSansDevanagari"):
            self.add_font(fam, "", str(FONT_DIR / f"{fam}-Regular.ttf"))
            self.add_font(fam, "B", str(FONT_DIR / f"{fam}-Bold.ttf"))
        self.set_fallback_fonts(["NotoSansTelugu", "NotoSansDevanagari"], exact_match=False)  # bold Telugu/Devanagari faces exist
        self.set_text_shaping(True)
        self.set_auto_page_break(True, margin=18)
        self.set_margins(14, 12, 14)
        self.alias_nb_pages()
        self.set_title(f"{title} {reference}")
        self.set_creator("HYD Studio")
        self.set_author(org.get("display_name") or "")

    def header(self):
        if self.page_no() == 1:
            self._letterhead()
        else:
            self.set_y(12)
        if self.draft:
            family = {"te": "NotoSansTelugu", "hi": "NotoSansDevanagari"}.get(self.locale, "NotoSans")
            with self.local_context(fill_opacity=0.12, text_color=(160, 40, 40)):
                self.set_font(family, "B", 40)
                with self.rotation(35, 105, 160):
                    self.text(30, 170, label(self.locale, "draft"))
        self.set_font("NotoSans", "", 9)

    def _letterhead(self):
        if self.org.get("logo"):
            self.image(io.BytesIO(self.org["logo"]), x=(self.w - 44) / 2, y=7, w=44, h=22, keep_aspect_ratio=True)
            self.set_y(31)
        self.set_font("NotoSans", "B", 15)
        self.set_text_color(*self.accent)
        name = self.org.get("display_name") or ""
        self.cell(self.get_string_width(name) + 3, 8, name, new_x="RIGHT", new_y="TOP")
        if self.org.get("website"):
            self.set_font("NotoSans", "", 9)
            self.set_text_color(*MUTED)
            self.cell(0, 8.6, f"|  {self.org['website']}")
        self.ln(10)
        self.set_draw_color(170, 170, 170)
        self.set_line_width(0.2)
        self.line(14, self.get_y(), self.w - 14, self.get_y())
        self.ln(4)
        self.set_font("NotoSans", "B", 19)
        self.set_text_color(*self.main)
        self.cell(0, 10, self.doc_title.upper(), new_x="LMARGIN", new_y="NEXT")
        self.ln(2)

    def parties(self, heading: str, to: list[str | None], facts: list[tuple[str, str | None]]):
        """Who it is for on the left; its number, its dates and the sender on the right."""
        top, page = self.get_y(), self.page
        self.set_font("NotoSans", "B", 9)
        self.set_text_color(*self.accent)
        self.cell(100, 5, f"{heading}:", new_x="LMARGIN", new_y="NEXT")
        for i, line in enumerate(x for x in to if x):
            self.set_font("NotoSans", "B" if i == 0 else "", 9)
            self.set_text_color(*(CHARCOAL if i == 0 else MUTED))
            self.multi_cell(100, 4.8, line, new_x="LMARGIN", new_y="NEXT")
        left = self.get_y()
        self.set_y(top)
        o, t = self.org, self.template
        sender = o.get("legal_name") or o.get("display_name") or ""
        if t.get("signatory_name"):
            sender += f" ({t['signatory_name']})"
        for k, v in [*facts, (label(self.locale, "from"), sender)]:
            if v:
                self.set_font("NotoSans", "B", 9)
                self.set_text_color(*CHARCOAL)
                self.set_x(118)
                self.multi_cell(0, 4.8, f"{k}: {v}", align="R", new_x="LMARGIN", new_y="NEXT")
        self.set_font("NotoSans", "", 8.5)
        self.set_text_color(*MUTED)
        gstin = f"{label(self.locale, 'supplier_gstin')}: {o['gstin']}" if o.get("gstin") else None
        for v in (o.get("address"), o.get("website"), o.get("email"), o.get("phone"), t.get("extra_contact"), gstin):
            if v:
                self.set_x(118)
                self.multi_cell(0, 4.6, v, align="R", new_x="LMARGIN", new_y="NEXT")
        self.set_y(max(left, self.get_y()) if self.page == page else self.get_y())
        self.ln(4)

    def wording(self, key: str, own: str | None = None, **words) -> None:
        """A text of the template: the one written for this document, the owner's, or the standard one."""
        texts = (self.template.get("texts") or {}).get(self.locale) or {}
        text = own or texts.get(key) or label(self.locale, f"text_{key}")
        for k, v in words.items():
            text = text.replace(f"{{{k}}}", v or "")
        self.para(text)
        self.ln(2)

    def terms(self, terms: list[dict], *more: str | None):
        if not terms and not any(more):
            return
        self.h2(label(self.locale, "terms"))
        for t in terms:
            self.set_text_color(*CHARCOAL)
            self.set_x(17)
            self.set_font("NotoSans", "B", 8.5)
            self.write(4.6, f"•  {t['title']}: ")
            self.set_font("NotoSans", "", 8.5)
            self.write(4.6, t["body"])
            self.ln(5.4)
        for text in more:
            self.para(text, 8.5)

    def sign_off(self, key: str, **words):
        self.ln(3)
        self.wording(key, **words)
        t, o = self.template, self.org
        if self.get_y() > self.h - 50:
            self.add_page()
        self.wording("sign_off")
        name = t.get("signatory_name")
        if name and t.get("signature", True) and name.isascii():
            self.add_font("Caveat", "", str(FONT_DIR / "Caveat.ttf"))
            self.set_font("Caveat", "", 25)
            self.set_text_color(*self.main)
            self.cell(0, 11, name, new_x="LMARGIN", new_y="NEXT")
        for text, color in ((name, self.accent), (t.get("signatory_title"), MUTED),
                            (" · ".join(x for x in (o.get("display_name"), o.get("website")) if x), MUTED)):
            if text:
                self.set_font("NotoSans", "", 9)
                self.set_text_color(*color)
                self.cell(0, 4.8, text, new_x="LMARGIN", new_y="NEXT")

    def footer(self):
        self.set_y(-12)
        self.set_font("NotoSans", "", 7.5)
        self.set_text_color(*MUTED)
        sender = " | ".join(x for x in (self.org.get("display_name"), self.org.get("website")) if x)
        self.cell(0, 5, f"{self.reference} · {sender}", align="L", new_x="LMARGIN", new_y="TOP")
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
        if self.get_y() > self.h - 45:  # not a heading alone at the foot of a page
            self.add_page()
        self.set_font("NotoSans", "B", 11.5)
        self.set_text_color(*self.main)
        self.multi_cell(0, 6.5, text, new_x="LMARGIN", new_y="NEXT")
        self.ln(1)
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
        head = self.heading_face()
        with self.table(col_widths=widths, text_align=aligns, headings_style=head, line_height=4.6,
                        borders_layout="HORIZONTAL_LINES", padding=1.2, repeat_headings=1) as t:
            t.row(headings)
            for r in rows:
                t.row(r)

    def totals(self, pairs: list[tuple[str, str, bool]]):
        self.ln(2)
        for k, v, bold in pairs:
            self.set_x(110)
            self.set_font("NotoSans", "B" if bold else "", 10 if bold else 9)
            self.cell(52, 5.5, k)
            self.set_font("NotoSans", "B" if bold else "", 10 if bold else 9)
            self.cell(34, 5.5, v, align="R", new_x="LMARGIN", new_y="NEXT")

    def heading_face(self) -> FontFace:
        return FontFace(emphasis="BOLD", fill_color=self.main, color=(255, 255, 255))

    def priced(self, headings: list[str], rows: list, totals: list[tuple[str, str, str]], widths: tuple, aligns: tuple):
        """A table that ends in its totals. A row given as text is a shaded heading across the table. Totals are
        (label, amount, style) with style "", "struck" or "total"."""
        self.set_font("NotoSans", "", 8.5)
        self.set_text_color(*CHARCOAL)
        self.set_draw_color(*mix(self.main, 0.45))
        self.set_line_width(0.2)
        n = len(headings)
        soft = FontFace(emphasis="BOLD", fill_color=mix(self.main, 0.92))
        with self.table(col_widths=widths, text_align=aligns, headings_style=self.heading_face(), line_height=4.6,
                        padding=1.5, repeat_headings=1) as t:
            t.row(headings)
            for r in rows:
                if isinstance(r, str):
                    t.row().cell(r, colspan=n, style=soft, align="LEFT")
                else:
                    t.row(r)
            for name, amount, style in totals:
                face = self.heading_face() if style == "total" else soft
                row = t.row()
                row.cell(name, colspan=n - 1, style=face, align="RIGHT")
                if style == "struck":
                    face = FontFace(emphasis="STRIKETHROUGH", fill_color=soft.fill_color)
                row.cell(amount, style=face, align="RIGHT")

    def note(self, text: str | None):
        if text:
            self.ln(1.5)
            self.set_font("NotoSans", "", 8)
            self.set_text_color(*MUTED)
            self.multi_cell(0, 4.4, text, new_x="LMARGIN", new_y="NEXT")


def render_quotation(snapshot: dict, org: dict, *, draft: bool) -> bytes:
    loc = snapshot.get("locale", "en")
    L = lambda k: label(loc, k)  # noqa: E731
    ref = f"{snapshot['number']} / R{snapshot['revision']}"
    pdf = BrandedPDF(org=org, title=L("quotation"), reference=ref, locale=loc, draft=draft)
    pdf.add_page()
    buyer = snapshot.get("buyer") or {}
    made, till = as_date(snapshot.get("quote_date")), as_date(snapshot.get("valid_until"))
    validity = L("days_till").replace("{n}", str((till - made).days)).replace("{date}", fmt_date(till)) if made and till else None
    site = snapshot.get("site_label")
    pdf.parties(L("quotation_to"), [
        buyer.get("name"), buyer.get("address"), buyer.get("phone"),
        f"{L('client_gstin')}: {buyer['gstin']}" if buyer.get("gstin") else None,
        f"{L('project')}: {snapshot['title']}" if snapshot.get("title") else None, site if site != buyer.get("name") else None,
    ], [(L("number"), ref), (L("date"), fmt_date(made)), (L("validity"), validity)])
    words = {"client": buyer.get("name"), "company": org.get("display_name"), "project": snapshot.get("title")}
    pdf.wording("greeting", **words)
    pdf.wording("quotation_intro", snapshot.get("intro"), **words)
    groups: dict[str, list] = {}
    for line in snapshot["lines"]:
        groups.setdefault(line["group_name"], []).append(line)
    rows: list = []
    n = 0
    for gname, lines in groups.items():
        rows.append(gname)
        for li in lines:
            n += 1
            extra = " · ".join(x for x in [li.get("specification"), li.get("brand")] if x)
            rows.append([str(n), li["description"] + (f"\n{extra}" if extra else ""), li.get("dimensions") or "-",
                         f"{qty(li['quantity'])} {li.get('unit_label') or li['unit']}", inr(li["rate"], False),
                         inr(li["computed"]["gross"], False)])
    t = snapshot["totals"]
    totals = [(L("subtotal"), inr(t["gross"]), "")]
    if Decimal(t["discount"]) > 0:
        totals.append((L("items_discount"), "-" + inr(t["discount"]), ""))
    if Decimal(t["fees"]) > 0:
        totals.append((snapshot.get("fees_label") or L("fees"), inr(t["fees"]), ""))
    if snapshot["tax_mode"] != "none" and snapshot.get("show_tax_summary", True) and Decimal(t["tax"]):
        if snapshot["tax_mode"] == "inclusive" or Decimal(t["discount"]) or Decimal(t["fees"]):
            totals.append((L("net"), inr(t["net"]), ""))
        totals += [(f"GST @ {rate}%", inr(amt), "") for rate, amt in t.get("tax_breakdown", {}).items()]
    if t.get("original_total"):  # original price crossed out, then the discount, then the price to pay
        totals += [(L("original_price"), inr(t["original_total"]), "struck"),
                   (f"{L('discount')} {qty(t['discount_percent'])}%", "-" + inr(t["saved"]), ""),
                   (L("final_price"), inr(t["total"]), "total")]
    else:
        totals.append((L("total_estimate"), inr(t["total"]), "total"))
    pdf.priced(["#", L("work"), L("dimensions"), L("qty"), L("rate"), L("amount")], rows, totals, (9, 64, 36, 24, 22, 27),
               ("CENTER", "LEFT", "LEFT", "RIGHT", "RIGHT", "RIGHT"))
    pdf.note(snapshot.get("tax_note"))
    parts = snapshot.get("schedule") or snapshot.get("milestones") or []
    if parts:
        pdf.ln(3)
        pdf.h2(f"{L('payment_schedule')} · {inr(t['total'])}")
        rows = [[str(i),
                 "\n".join(x for x in (m["label"], m.get("due_note"), m.get("due_date") and fmt_date(m["due_date"])) if x),
                 f"{qty(m['percent'])}%" if m.get("percent") else "",
                 inr(m["amount"], False) if m.get("amount") else ""]
                for i, m in enumerate(parts, 1)]
        pdf.priced([L("stage"), L("milestone"), L("share"), L("amount")], rows,
                   [(L("total"), inr(t["total"]), "total")] if snapshot.get("schedule") else [], (18, 104, 24, 36),
                   ("CENTER", "LEFT", "RIGHT", "RIGHT"))
    for key in ("timeline_text", "exclusions", "warranty_text", "notes"):
        if snapshot.get(key):
            pdf.h2(L({"warranty_text": "warranty", "timeline_text": "timeline"}.get(key, key)))
            pdf.para(snapshot[key], 8.5)
    pdf.ln(2)
    pdf.terms(snapshot.get("terms_list") or [], snapshot.get("terms"))
    pdf.sign_off("quotation_closing", **words)
    if (org.get("template") or {}).get("client_signature", True):
        pdf.h2(L("acceptance"))
        pdf.para(L("acceptance_text"), 8.5)
        pdf.ln(8)
        pdf.set_font("NotoSans", "", 9)
        pdf.cell(80, 5, f"{L('name')}: ____________________")
        pdf.cell(0, 5, f"{L('signature')}: ____________________   {L('date')}: __________", new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())


def _buyer_lines(buyer: dict, loc: str, project: str | None) -> list[str | None]:
    return [buyer.get("name"), buyer.get("address"), buyer.get("phone"),
            f"{label(loc, 'client_gstin')}: {buyer['gstin']}" if buyer.get("gstin") else None,
            f"{label(loc, 'project')}: {project}" if project else None]


def _tax_table(pdf: BrandedPDF, doc: dict, lines: list[dict], more: list[tuple[str, str, str]] = ()) -> None:
    """Amounts before tax, the tax by rate, and the total. Without tax only the amounts."""
    L = lambda k: label(pdf.locale, k)  # noqa: E731
    taxes: dict[Decimal, Decimal] = {}
    for x in lines:
        if Decimal(str(x["tax"])):
            rate = Decimal(str(x["tax_rate"])).normalize()
            taxes[rate] = taxes.get(rate, Decimal(0)) + Decimal(str(x["tax"]))
    totals = [(L("subtotal"), inr(doc["net"]), "")] if taxes else []
    totals += [(f"GST @ {rate:f}%", inr(amount), "") for rate, amount in taxes.items()]
    totals.append((L("total"), inr(doc["total"]), "total"))
    rows = [[str(i), x["description"], inr(x["net"], False)] for i, x in enumerate(lines, 1)]
    pdf.priced(["#", L("description"), L("amount")], rows,
               [*totals, *more], (12, 125, 45), ("CENTER", "LEFT", "RIGHT"))


def render_invoice(inv: dict, org: dict, *, draft: bool) -> bytes:
    loc = inv.get("locale", "en")
    L = lambda k: label(loc, k)  # noqa: E731
    taxed = bool(Decimal(str(inv["tax"])))
    pdf = BrandedPDF(org=org, title=L("tax_invoice" if taxed else "invoice"), reference=inv.get("number") or "DRAFT", locale=loc,
                     draft=draft)
    pdf.add_page()
    buyer = inv.get("buyer") or {}
    pdf.parties(L("invoice_to"), _buyer_lines(buyer, loc, inv.get("project_label")), [
        (L("number"), inv.get("number") or L("draft")),
        (L("invoice_date"), fmt_date(inv["invoice_date"]) if inv.get("invoice_date") else None),
        (L("due_date"), fmt_date(inv["due_date"]) if inv.get("due_date") else None),
        (L("source_quote"), inv.get("quotation_ref"))])
    words = {"client": buyer.get("name"), "company": org.get("display_name"), "project": inv.get("project_label")}
    pdf.wording("greeting", **words)
    pdf.wording("invoice_intro", **words)
    more = []
    if Decimal(inv.get("paid", "0")) > 0:
        more = [(L("paid"), inr(inv["paid"]), ""), (L("balance"), inr(Decimal(inv["total"]) - Decimal(inv["paid"])), "")]
    _tax_table(pdf, inv, inv["lines"], more)
    pdf.note(inv.get("tax_note") or (None if taxed else L("tax_none")))
    for key in ("payment_instructions", "notes"):
        if inv.get(key):
            pdf.h2(L(key))
            pdf.para(inv[key], 8.5)
    pdf.ln(2)
    pdf.terms(inv.get("terms_list") or [])
    pdf.sign_off("invoice_closing", **words)
    return bytes(pdf.output())


def render_credit_note(c: dict, org: dict, *, draft: bool) -> bytes:
    loc = c.get("locale", "en")
    L = lambda k: label(loc, k)  # noqa: E731
    pdf = BrandedPDF(org=org, title=L("credit_note"), reference=c.get("number") or "DRAFT", locale=loc, draft=draft)
    pdf.add_page()
    pdf.parties(
        L("credit_to"),
        _buyer_lines(c.get("buyer") or {}, loc, c.get("project_label")),
        [
            (L("number"), c.get("number") or L("draft")),
            (L("date"), fmt_date(c["note_date"]) if c.get("note_date") else None),
            (L("against_invoice"), f"{c['invoice_number']} · {fmt_date(c['invoice_date'])}"),
        ],
    )
    _tax_table(pdf, c, [x | {"description": c["reason"]} for x in c["lines"]])
    return bytes(pdf.output())


def paid_stamp(document: bytes, locale: str, on: date | None) -> bytes:
    """The document with a PAID stamp and the date of the last payment on its first page."""
    reader = PdfReader(io.BytesIO(document))
    page = reader.pages[0]
    over = FPDF(unit="pt", format=(float(page.mediabox.width), float(page.mediabox.height)))
    family = {"te": "NotoSansTelugu", "hi": "NotoSansDevanagari"}.get(locale, "NotoSans")
    for fam in {family, "NotoSans"}:
        over.add_font(fam, "B", str(FONT_DIR / f"{fam}-Bold.ttf"))
    over.set_text_shaping(True)
    over.add_page()
    green = (24, 128, 72)
    text = label(locale, "paid_stamp")
    over.set_font(family, "B", 30)
    w = max(over.get_string_width(text) + 30, 130)
    x, y = 290 - w / 2, 128  # beside the title, clear of the logo and the amounts
    with over.local_context(fill_opacity=0.85, stroke_opacity=0.85), over.rotation(12, x + w / 2, y + 30):
        over.set_draw_color(*green)
        over.set_text_color(*green)
        over.set_line_width(3)
        over.rect(x, y, w, 62, round_corners=True, corner_radius=6)
        over.set_line_width(1)
        over.rect(x + 5, y + 5, w - 10, 52, round_corners=True, corner_radius=4)
        over.set_xy(x, y + 8)
        over.cell(w, 32, text, align="C")
        if on:
            over.set_font("NotoSans", "B", 10)
            over.set_xy(x, y + 40)
            over.cell(w, 12, fmt_date(on), align="C")
    writer = PdfWriter(clone_from=reader)
    writer.pages[0].merge_page(PdfReader(io.BytesIO(bytes(over.output()))).pages[0])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def render_receipt(rc: dict, org: dict) -> bytes:
    loc = rc.get("locale", "en")
    L = lambda k: label(loc, k)  # noqa: E731
    pdf = BrandedPDF(org=org, title=L("receipt"), reference=rc["number"], locale=loc)
    pdf.add_page()
    pdf.kv_block(
        [
            (L("receipt_no"), rc["number"]),
            (L("date"), fmt_date(rc["paid_on"])),
            (L("received_from"), rc.get("client_name")),
            (L("project"), rc.get("project_label")),
            (L("method"), rc["method_label"]),
            (L("reference"), rc.get("reference")),
        ]
    )
    rows = [[a["invoice_number"], inr(a["amount"], False)] for a in rc["allocations"]]
    pdf.table_rows([L("allocated_to"), L("amount")], rows, (130, 52), ("LEFT", "RIGHT"))
    pdf.totals([(L("total"), inr(rc["amount"]), True)])
    return bytes(pdf.output())


def render_handover(pkg: dict, org: dict) -> bytes:
    loc = pkg.get("locale", "en")
    L = lambda k: label(loc, k)  # noqa: E731
    pdf = BrandedPDF(org=org, title=L("handover"), reference=pkg["project_code"], locale=loc)
    pdf.add_page()
    pdf.kv_block(
        [(L("project"), pkg["project_title"]), (L("client"), pkg.get("client_name")), (L("date"), fmt_date(pkg["date"]))]
    )
    pdf.h2(L("accepted_quote"))
    pdf.para(pkg.get("accepted_quote") or "-")
    if pkg.get("change_orders"):
        pdf.h2(L("change_orders"))
        pdf.table_rows(
            [L("reference"), L("description"), L("amount")],
            [[c["number"], c["title"], inr(c["amount"], False)] for c in pkg["change_orders"]],
            (34, 110, 38),
            ("LEFT", "LEFT", "RIGHT"),
        )
    pdf.h2(L("checklist"))
    pdf.table_rows(
        [L("description"), L("status")],
        [
            [
                i["label"],
                L("waived") + (f": {i['waiver_reason']}" if i.get("waiver_reason") else "") if i["waived"] else L("done"),
            ]
            for i in pkg["checklist"]
        ],
        (130, 52),
        ("LEFT", "LEFT"),
    )
    if pkg.get("warranty"):
        pdf.h2(L("warranty_items"))
        pdf.table_rows(
            [L("description"), L("date"), L("valid_until")],
            [
                [
                    w["title"] + (f"\n{w['coverage']}" if w.get("coverage") else ""),
                    fmt_date(w["start_date"]),
                    fmt_date(w["end_date"]),
                ]
                for w in pkg["warranty"]
            ],
            (110, 36, 36),
            ("LEFT", "LEFT", "LEFT"),
        )
        for w in pkg["warranty"]:
            if w.get("care_instructions"):
                pdf.h2(f"{L('care')} · {w['title']}")
                pdf.para(w["care_instructions"], 8.5)
    if pkg.get("receipts"):
        pdf.h2(L("receipts"))
        pdf.table_rows(
            [L("receipt_no"), L("date"), L("amount")],
            [[r["number"], fmt_date(r["date"]), inr(r["amount"], False)] for r in pkg["receipts"]],
            (70, 56, 56),
            ("LEFT", "LEFT", "RIGHT"),
        )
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
    pdf.table_rows(
        [c.replace("_", " ").capitalize() for c in cols],
        [[show(r.get(c)) for c in cols] for r in rows],
        widths,
        tuple("RIGHT" if n else "LEFT" for n in numeric),
    )
    return bytes(pdf.output())
