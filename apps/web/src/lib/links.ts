/**
 * Maps the API's resource links (in notifications and the approvals queue) to screens in this app.
 * The API speaks in resources (`/bills/{id}`, `/projects/{pid}/photos`); the app groups them into project tabs.
 */
const SEGMENT_TAB: Record<string, string> = {
  bills: "bills", attendance: "attendance", "change-orders": "change_orders", design: "design", designs: "design",
  estimates: "estimates", payments: "finance", finance: "finance", invoices: "finance", materials: "materials",
  "purchase-orders": "materials", photos: "media", updates: "media", documents: "media", quality: "quality",
  handover: "quality", client: "client_access", quotations: "quotations", surveys: "measurements", tasks: "planning",
};

export function resolveLink(link: string | null | undefined, projectId?: string | null): string {
  if (!link) return projectId ? `/projects/${projectId}` : "/";
  const parts = link.split("/").filter(Boolean);
  if (parts[0] === "tasks" && parts[1]) return `/tasks/${parts[1]}`;
  if (parts[0] === "visits" && parts[1]) return `/visits/${parts[1]}`;
  if (parts[0] === "enquiries") return parts[1] ? `/enquiries?open=${parts[1]}` : "/enquiries";
  if (parts[0] === "service") return "/service";
  if (parts[0] === "my" && parts[1] === "attendance") return "/attendance";
  if (parts[0] === "projects" && parts[1]) {
    const tab = parts[2] ? SEGMENT_TAB[parts[2]] : undefined;
    return tab ? `/projects/${parts[1]}?tab=${tab}` : `/projects/${parts[1]}`;
  }
  const tab = SEGMENT_TAB[parts[0]];
  if (projectId && tab) return `/projects/${projectId}?tab=${tab}`;
  if (parts[0] === "quotations") return "/approvals";
  return projectId ? `/projects/${projectId}` : "/";
}
