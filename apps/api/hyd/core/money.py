"""Authoritative money arithmetic. All values are Decimal; rounding happens at line and document level.

Rounding order (configurable later by accounts, recorded on every snapshot):
1. line amount = round2(quantity x rate)
2. line discount = round2(line amount x line discount %)
3. document discount applied pro rata to taxable lines by net value, remainder to the last line
4. tax per line computed on the taxable base and rounded per line; document tax = sum of line taxes
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

TWO = Decimal("0.01")
ZERO = Decimal("0")
HUNDRED = Decimal("100")

TaxMode = Literal["exclusive", "inclusive", "none"]


def D(value) -> Decimal:  # noqa: N802
    if isinstance(value, Decimal):
        return value
    if isinstance(value, float):
        value = repr(value)
    return Decimal(str(value))


def r2(value) -> Decimal:
    return D(value).quantize(TWO, rounding=ROUND_HALF_UP)


@dataclass
class LineInput:
    quantity: Decimal
    rate: Decimal
    discount_percent: Decimal = ZERO
    tax_rate: Decimal = ZERO  # percent, from an approved tax configuration
    taxable: bool = True


@dataclass
class LineResult:
    gross: Decimal
    line_discount: Decimal
    doc_discount: Decimal
    net: Decimal  # taxable base (exclusive of tax)
    tax: Decimal
    total: Decimal


@dataclass
class DocResult:
    lines: list[LineResult] = field(default_factory=list)
    gross: Decimal = ZERO
    discount: Decimal = ZERO
    fees: Decimal = ZERO
    net: Decimal = ZERO
    tax: Decimal = ZERO
    total: Decimal = ZERO
    tax_breakdown: dict[str, Decimal] = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {
            "gross": str(self.gross), "discount": str(self.discount), "fees": str(self.fees),
            "net": str(self.net), "tax": str(self.tax), "total": str(self.total),
            "tax_breakdown": {k: str(v) for k, v in self.tax_breakdown.items()},
            "lines": [
                {k: str(getattr(line, k)) for k in ("gross", "line_discount", "doc_discount", "net", "tax", "total")}
                for line in self.lines
            ],
        }


def compute_document(
    lines: list[LineInput],
    *,
    tax_mode: TaxMode,
    discount_percent: Decimal = ZERO,
    discount_amount: Decimal = ZERO,
    fees: Decimal = ZERO,
    fee_tax_rate: Decimal = ZERO,
) -> DocResult:
    """Compute a quotation/invoice. In inclusive mode, entered rates already include tax."""
    if discount_percent < 0 or discount_percent > 100:
        raise ValueError("discount_percent must be between 0 and 100")
    if discount_amount < 0 or fees < 0:
        raise ValueError("discount and fees must be non-negative")
    res = DocResult()
    after_line: list[Decimal] = []
    for li in lines:
        if li.quantity <= 0:
            raise ValueError("quantity must be positive")
        if li.rate < 0:
            raise ValueError("rate must be non-negative")
        if li.discount_percent < 0 or li.discount_percent > 100:
            raise ValueError("line discount must be between 0 and 100")
        gross = r2(li.quantity * li.rate)
        ld = r2(gross * li.discount_percent / HUNDRED)
        res.gross += gross
        after_line.append(gross - ld)
        res.lines.append(LineResult(gross, ld, ZERO, ZERO, ZERO, ZERO))

    subtotal = sum(after_line, ZERO)
    doc_disc = r2(subtotal * discount_percent / HUNDRED) + r2(discount_amount)
    if doc_disc > subtotal:
        raise ValueError("discount exceeds subtotal")
    # Allocate document discount pro rata; remainder on last non-zero line so the sum is exact.
    allocated = ZERO
    nonzero = [i for i, v in enumerate(after_line) if v > 0]
    for i, value in enumerate(after_line):
        if subtotal == 0 or not nonzero:
            share = ZERO
        elif i == nonzero[-1]:
            share = doc_disc - allocated
        else:
            share = r2(doc_disc * value / subtotal)
        allocated += share
        res.lines[i].doc_discount = share

    for li, lr, value in zip(lines, res.lines, after_line, strict=True):
        charge = value - lr.doc_discount
        rate = li.tax_rate if (tax_mode != "none" and li.taxable) else ZERO
        if tax_mode == "inclusive" and rate > 0:
            net = r2(charge * HUNDRED / (HUNDRED + rate))
            tax = charge - net
        else:
            net = charge
            tax = r2(net * rate / HUNDRED)
        lr.net, lr.tax, lr.total = net, tax, net + tax
        res.net += net
        res.tax += tax
        if tax > 0:
            key = f"{rate.normalize():f}"
            res.tax_breakdown[key] = res.tax_breakdown.get(key, ZERO) + tax

    fee_amount = r2(fees)
    if fee_amount:
        fee_rate = fee_tax_rate if tax_mode != "none" else ZERO
        if tax_mode == "inclusive" and fee_rate > 0:
            fee_net = r2(fee_amount * HUNDRED / (HUNDRED + fee_rate))
            fee_tax = fee_amount - fee_net
        else:
            fee_net, fee_tax = fee_amount, r2(fee_amount * fee_rate / HUNDRED)
        res.fees = fee_net
        res.net += fee_net
        res.tax += fee_tax
        if fee_tax:
            key = f"{fee_rate.normalize():f}"
            res.tax_breakdown[key] = res.tax_breakdown.get(key, ZERO) + fee_tax

    res.discount = sum((lr.line_discount + lr.doc_discount for lr in res.lines), ZERO)
    res.total = res.net + res.tax
    return res


def split_share(total_net: Decimal, total_tax: Decimal, already_net: Decimal, already_tax: Decimal,
                percent: Decimal | None = None, amount: Decimal | None = None, final: bool = False
                ) -> tuple[Decimal, Decimal]:
    """Portion of an accepted contract for an invoice. The final invoice takes the exact remainder so
    cumulative invoices reconcile to the contract without rounding drift."""
    remaining_net = total_net - already_net
    remaining_tax = total_tax - already_tax
    if final:
        return remaining_net, remaining_tax
    if percent is not None:
        if percent <= 0 or percent > 100:
            raise ValueError("percent must be within (0, 100]")
        net, tax = r2(total_net * percent / HUNDRED), r2(total_tax * percent / HUNDRED)
    elif amount is not None:
        # amount is a gross (tax-inclusive) figure; split proportionally to the contract tax ratio
        if amount <= 0:
            raise ValueError("amount must be positive")
        contract_total = total_net + total_tax
        if contract_total <= 0:
            raise ValueError("contract total is zero")
        tax = r2(amount * total_tax / contract_total)
        net = r2(amount) - tax
    else:
        raise ValueError("percent or amount required")
    if net > remaining_net or tax > remaining_tax or net + tax > remaining_net + remaining_tax:
        raise ValueError("invoice exceeds the uninvoiced contract value")
    return net, tax
