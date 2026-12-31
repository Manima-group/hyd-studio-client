/** Formatting helpers. Money is handled as strings from the API (exact decimals) and only formatted here. */

const LOCALE_TAG: Record<string, string> = { en: "en-IN", te: "te-IN", hi: "hi-IN" };

export function inr(value: string | number | null | undefined, opts: { symbol?: boolean } = {}): string {
  if (value === null || value === undefined || value === "") return "—";
  const n = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(n)) return String(value);
  const paise = Math.round(n * 100) % 100 !== 0; // whole rupees are written without ".00"
  const s = n.toLocaleString("en-IN", { minimumFractionDigits: paise ? 2 : 0, maximumFractionDigits: 2 });
  return opts.symbol === false ? s : `₹${s}`;
}

export function qty(value: string | number | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const n = Number(value);
  return Number.isFinite(n) ? n.toLocaleString("en-IN", { maximumFractionDigits: 4 }) : String(value);
}

export function fmtDate(value: string | null | undefined, locale = "en"): string {
  if (!value) return "—";
  const d = new Date(value.length === 10 ? `${value}T00:00:00` : value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleDateString(LOCALE_TAG[locale] ?? "en-IN", { day: "2-digit", month: "short", year: "numeric" });
}

export function fmtDateTime(value: string | null | undefined, locale = "en"): string {
  if (!value) return "—";
  const d = new Date(value);
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleString(LOCALE_TAG[locale] ?? "en-IN", {
    day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata",
  });
}

/** The time of day at the sites, whatever clock the device is set to. */
export function fmtTime(value: string | null | undefined, locale = "en"): string {
  if (!value) return "—";
  return new Date(value).toLocaleTimeString(LOCALE_TAG[locale] ?? "en-IN", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Kolkata" });
}

export function todayISO(): string {
  const d = new Date();
  const local = new Date(d.getTime() - d.getTimezoneOffset() * 60000);
  return local.toISOString().slice(0, 10);
}

export function addDaysISO(days: number, from = todayISO()): string {
  const d = new Date(`${from}T00:00:00`);
  d.setDate(d.getDate() + days);
  return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
}

/** Area in square feet from feet + inches, exactly as the server computes it (for live previews only). */
export function areaSqft(lft: number, lin: number, wft: number, win: number): number {
  return Math.round(((lft + lin / 12) * (wft + win / 12) + Number.EPSILON) * 10000) / 10000;
}
