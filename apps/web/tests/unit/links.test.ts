import { resolveLink } from "@/lib/links";

describe("resolveLink", () => {
  it("routes task and service links to their pages", () => {
    expect(resolveLink("/tasks/abc")).toBe("/tasks/abc");
    expect(resolveLink("/service/tickets/1")).toBe("/service");
    expect(resolveLink("/my/attendance")).toBe("/attendance");
  });
  it("routes enquiry stages and site visits", () => {
    expect(resolveLink("/visits/v1")).toBe("/visits/v1");
    expect(resolveLink("/enquiries/e1")).toBe("/enquiries?open=e1");
  });
  it("maps project resources to workspace tabs", () => {
    expect(resolveLink("/projects/p1/bills")).toBe("/projects/p1?tab=bills");
    expect(resolveLink("/projects/p1/change-orders")).toBe("/projects/p1?tab=change_orders");
    expect(resolveLink("/projects/p1/surveys")).toBe("/projects/p1?tab=measurements");
    expect(resolveLink("/projects/p1")).toBe("/projects/p1");
  });
  it("uses the project id for bare resource links", () => {
    expect(resolveLink("/payments/x", "p9")).toBe("/projects/p9?tab=finance");
    expect(resolveLink("/quotations/q1")).toBe("/approvals");
    expect(resolveLink(null, "p9")).toBe("/projects/p9");
    expect(resolveLink(undefined)).toBe("/");
  });
});
