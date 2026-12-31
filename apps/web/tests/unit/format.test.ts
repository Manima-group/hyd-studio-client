import { addDaysISO, areaSqft, fmtDate, inr, qty } from "@/lib/format";

describe("money and quantity formatting", () => {
  it("formats rupees with Indian grouping, and paise only when there are any", () => {
    expect(inr("1234567.5")).toBe("₹12,34,567.50");
    expect(inr(0)).toBe("₹0");
    expect(inr("99.999", { symbol: false })).toBe("100");
  });
  it("shows a dash for missing values and passes through non-numbers", () => {
    expect(inr(null)).toBe("—");
    expect(inr("")).toBe("—");
    expect(inr("abc")).toBe("abc");
    expect(qty(undefined)).toBe("—");
  });
  it("keeps up to four decimals for quantities", () => {
    expect(qty("12.34567")).toBe("12.3457");
    expect(qty(1500)).toBe("1,500");
  });
});

describe("dates", () => {
  it("formats date-only values without shifting the day", () => {
    expect(fmtDate("2026-03-01")).toContain("2026");
    expect(fmtDate("2026-03-01")).toMatch(/01/);
    expect(fmtDate(null)).toBe("—");
  });
  it("adds days across month ends", () => {
    expect(addDaysISO(1, "2026-01-31")).toBe("2026-02-01");
    expect(addDaysISO(30, "2026-12-17")).toBe("2027-01-16");
  });
});

describe("area preview", () => {
  it("matches the server's feet and inches arithmetic", () => {
    expect(areaSqft(10, 6, 12, 0)).toBe(126);
    expect(areaSqft(0, 6, 0, 6)).toBe(0.25);
    expect(areaSqft(9, 3, 7, 9)).toBeCloseTo(71.6875, 4);
  });
});
