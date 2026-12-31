import { useLoad } from "@/components/ui";
import { api, items, type Page } from "@/lib/api";
import { useSession } from "@/lib/session";

type Choice = { id: string; code: string; title: string; status: string };
const OVER = ["archived", "cancelled", "handed_over", "quoting"];

/** The running projects in which the signed-in person holds a permission, for forms that start with choosing a project. */
export function useMyProjects(perm: string): Choice[] {
  const { can } = useSession();
  const res = useLoad((s) => api.get<Page<Choice>>("/projects?limit=100", s).then(items), []);
  return (res.data ?? []).filter((p) => !OVER.includes(p.status) && can(perm, p.id));
}
