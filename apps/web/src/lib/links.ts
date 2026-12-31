/**
 * Maps the API's resource links (in notifications and the approvals queue) to screens in this app.
 * The API speaks in resources (`/bills/{id}`, `/projects/{pid}/photos`); the app groups them into project tabs.
 * When a link names one record, its id travels along as `item`, and `ItemFocus` leads the eye to it on arrival.
 */
const SEGMENTS: Record<string, { tab: string; kind?: string }> = {
  bills: { tab: "bills", kind: "bill" },
  attendance: { tab: "attendance", kind: "attendance_exception" },
  "change-orders": { tab: "change_orders", kind: "change_order" },
  design: { tab: "design" }, designs: { tab: "design", kind: "design" },
  estimates: { tab: "estimates", kind: "estimate" }, budgets: { tab: "estimates", kind: "budget" },
  payments: { tab: "finance", kind: "payment" }, invoices: { tab: "finance", kind: "invoice" }, finance: { tab: "finance" },
  "credit-notes": { tab: "finance", kind: "credit_note" },
  materials: { tab: "materials", kind: "material_request" }, "purchase-orders": { tab: "materials", kind: "purchase_order" },
  photos: { tab: "media" }, updates: { tab: "media" }, documents: { tab: "media" },
  publications: { tab: "media", kind: "publication" }, "daily-reports": { tab: "media", kind: "daily_report" },
  quality: { tab: "quality" }, handover: { tab: "quality" }, snags: { tab: "quality", kind: "snag" },
  client: { tab: "client_access" }, "client-messages": { tab: "client_access" }, "client-uploads": { tab: "client_access" },
  decisions: { tab: "client_access" },
  quotations: { tab: "quotations", kind: "quotation" }, "quotation-requests": { tab: "quotations", kind: "quotation_request" },
  surveys: { tab: "measurements", kind: "survey" }, tasks: { tab: "planning" },
};
const ID = /^[0-9a-f]{8}-[0-9a-f-]{27}$/i;

function at(path: string, item: string | undefined, kind?: string): string {
  if (!item) return path;
  return `${path}${path.includes("?") ? "&" : "?"}item=${item}${kind ? `&kind=${kind}` : ""}`;
}

export function resolveLink(link: string | null | undefined, projectId?: string | null): string {
  if (!link) return projectId ? `/projects/${projectId}` : "/";
  const parts = link.split("/").filter(Boolean);
  const last = parts.length > 1 && ID.test(parts[parts.length - 1]) ? parts[parts.length - 1] : undefined;
  if (parts[0] === "tasks" && parts[1]) return `/tasks/${parts[1]}`;
  if (parts[0] === "visits" && parts[1]) return `/visits/${parts[1]}`;
  if (parts[0] === "enquiries") return parts[1] ? `/enquiries?open=${parts[1]}` : "/enquiries";
  if (parts[0] === "quotation-leads") return at("/quotations", last);
  if (parts[0] === "service") return at("/service", last);
  if (parts[0] === "my" && parts[1] === "attendance") return at("/attendance", last, "attendance_exception");
  if (parts[0] === "projects" && parts[1]) {
    const seg = parts[2] ? SEGMENTS[parts[2]] : undefined;
    if (!seg) return `/projects/${parts[1]}`;
    return at(`/projects/${parts[1]}?tab=${seg.tab}`, parts[2] === "handover" ? "handover" : parts[3], seg.kind);
  }
  const seg = SEGMENTS[parts[0]];
  if (projectId && seg) return at(`/projects/${projectId}?tab=${seg.tab}`, last, seg.kind);
  if (parts[0] === "quotations" || parts[0] === "quotation-requests") return "/quotations";
  if (parts[0] === "invoices") return at("/invoices", last, "invoice");
  return projectId ? `/projects/${projectId}` : "/";
}
