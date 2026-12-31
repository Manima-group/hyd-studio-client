/** Turns what the server answers into words for the person: what happened, and what to do next. */
import { ApiError } from "@/lib/api";
import { errorText, hasWords, type TFunc } from "@/lib/i18n";

/** A field the server names, and the words the forms use for it. Fields that are missing here are named by their identifier. */
const FIELD_LABEL: Record<string, string> = {
  address: "common.address", amount: "common.amount", assigned_user_id: "visits.assign_to", assignee_id: "tasks.assignee",
  bill_date: "bills.f_bill_date", bill_number: "bills.f_bill_number", body: "terms.body", caption: "media.caption", category: "bills.category",
  code: "auth.mfa_code", cost_rate: "measure.cost_rate", current_password: "account.current_password", description: "common.description",
  display_name: "common.name", due_date: "common.due_date", email: "common.email", gstin: "common.gstin", invoice_date: "finance.invoice_date",
  label: "common.name", length: "measure.length", length_ft: "measure.length", length_in: "measure.length", location: "site.map_link",
  height: "measure.height", height_ft: "measure.height", height_in: "measure.height", manual_quantity: "measure.manual_quantity",
  message: "portal.your_message", method: "finance.method", name: "common.name", new_password: "auth.new_password", no_tax_reason: "quote.no_tax_reason",
  note: "common.note", notes: "common.notes", original: "field_name.original", paid_on: "finance.paid_on", percent: "common.amount", phone: "common.phone",
  planned_due: "tasks.planned_due", planned_start: "tasks.planned_start", quantity: "common.quantity", quote_date: "quote.date", rate: "common.rate",
  reason: "common.reason", reference: "finance.reference", revised_due: "tasks.revised_due", revision_reason: "tasks.revision_reason",
  role_keys: "people.roles", room_name: "measure.room_name", scheduled_at: "common.when", scheduled_for: "common.when", selling_rate: "measure.selling_rate",
  site_address: "projects.site_address", start_date: "projects.start_date", summary: "enquiries.summary", target_handover: "projects.target_handover",
  title: "common.name", unit: "common.unit", valid_until: "quote.valid_until", vendor_name: "bills.f_vendor_name", weight: "tasks.weight",
  width: "measure.width", width_ft: "measure.width", width_in: "measure.width", "buyer.name": "field_name.client_name", "seller.legal_name": "settings.legal_name",
};

/** What is wrong with one field. The server sends a code, with its limit after a colon, e.g. `too_short:12`. */
export function fieldText(t: TFunc, value: string): string {
  const [code, n] = value.split(":");
  const key = `field.${code}`;
  return t(hasWords(key) ? key : "field.invalid", { n });
}

export function fieldLabel(t: TFunc, name: string): string {
  const last = name.split(".").pop() ?? name;
  const key = FIELD_LABEL[name] ?? FIELD_LABEL[last];
  if (key) return t(key);
  return last.replace(/_id$/, "").replace(/_/g, " ").replace(/^./, (c) => c.toUpperCase());
}

/** The same fields with their words, to show beside each input. */
export const fieldTexts = (t: TFunc, fields: Record<string, string>): Record<string, string> =>
  Object.fromEntries(Object.entries(fields).map(([k, v]) => [k, fieldText(t, v).replace(/^./, (c) => c.toUpperCase())]));

/** These messages say that something is missing, but only the fields say what. The others say it themselves. */
const LISTS_FIELDS = new Set(["validation_error", "bill_incomplete", "quote_incomplete"]);

export type Problem = { kind: "error" | "warning"; title: string; text: string; details: string[] };

/** Amber is for what the person can put right, red for what did not work. */
export function describeError(t: TFunc, err: unknown): Problem {
  const e = err as Partial<ApiError>;
  const status = e?.status ?? -1;
  const code = e?.code ?? "";
  const fields = e?.fields ?? {};
  let details: string[] = [];
  if (code === "handover_blocked" && fields.blockers) details = fields.blockers.split(",").map((b) => t(`blocker.${b}`));
  else if (LISTS_FIELDS.has(code)) details = Array.from(new Set(Object.entries(fields).filter(([k]) => k !== "_").map(([k, v]) => `${fieldLabel(t, k)}: ${fieldText(t, v)}`)));
  const [kind, title] = ((): [Problem["kind"], string] => {
    if (status === 0) return ["error", "title_network"];
    if (code === "unauthenticated" || code === "portal_signed_out") return ["warning", "title_signed_out"];
    if (status === 401) return ["error", "title_sign_in"];
    if (status === 403) return ["error", "title_forbidden"];
    if (status === 404) return ["error", "title_not_found"];
    if (status === 409) return ["warning", "title_changed"];
    if (status === 429 || status === 503) return ["warning", "title_wait"];
    if (status >= 500) return ["error", "title_server"];
    if (status === 400 || status === 413 || status === 422) return ["warning", "title_fix"];
    return ["error", "error_title"];
  })();
  return { kind, title: t(`toast.${title}`), text: errorText(t, err), details };
}

/** What an action did, by the last word of its address or by the decision it sends. */
const DONE: Record<string, string> = {
  "submit-review": "submit", "return-to-draft": "return", remove: "delete", "logout-all": "sign_out", "revoke-sessions": "sign_out",
  "milestone-review": "verify", "send-to-client": "send_to_client", "request-reversal": "request_reversal", resolve: "mark_fixed",
  order: "ordered", review: "verify",
};
export function doneText(t: TFunc, path: string, body?: Record<string, unknown>): string {
  const last = path.split("/").pop() ?? "";
  let verb = last;
  const said = body?.decision ?? body?.action ?? body?.to ?? body?.result;
  if (last === "decide-reversal") verb = body?.approve ? "reverse" : "keep";
  else if (last === "result") verb = "result";
  else if (last === "update") verb = body?.done ? "mark_done" : "reopen";
  else if (path.startsWith("/me/sessions/")) verb = "sign_out";
  else if (path.startsWith("/snags/") && last === "verify" && body?.accepted === false) verb = "return";
  else if (last === "client-decision") return t("saved.client_decision");
  else if (typeof said === "string") verb = said;
  const key = `done.${DONE[verb] ?? verb.replaceAll("-", "_")}`;
  return t(hasWords(key) ? key : "common.saved");
}
