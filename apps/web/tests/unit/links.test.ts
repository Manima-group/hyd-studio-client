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
  it("carries the record's id, so the screen can lead to it", () => {
    const id = "0b9d2c1e-4a55-4c3e-9a7e-1f2d3c4b5a69";
    expect(resolveLink(`/bills/${id}`, "p9")).toBe(`/projects/p9?tab=bills&item=${id}&kind=bill`);
    expect(resolveLink(`/quotation-requests/${id}`, "p9")).toBe(`/projects/p9?tab=quotations&item=${id}&kind=quotation_request`);
    expect(resolveLink(`/materials/requests/${id}`, "p9")).toBe(`/projects/p9?tab=materials&item=${id}&kind=material_request`);
    expect(resolveLink(`/client-messages/${id}`, "p9")).toBe(`/projects/p9?tab=client_access&item=${id}`);
    expect(resolveLink(`/service/${id}`, "p9")).toBe(`/service?item=${id}`);
    expect(resolveLink("/projects/p1/handover")).toBe("/projects/p1?tab=quality&item=handover");
  });
  it("uses the project id for bare resource links", () => {
    expect(resolveLink("/payments/x", "p9")).toBe("/projects/p9?tab=finance");
    expect(resolveLink("/quotations/q1")).toBe("/quotations");
    expect(resolveLink("/invoices/0b0f2c1e-1111-4222-8333-444455556666")).toBe("/invoices?item=0b0f2c1e-1111-4222-8333-444455556666&kind=invoice");
    expect(resolveLink("/quotation-leads/0b0f2c1e-1111-4222-8333-444455556666")).toContain("/quotations?item=0b0f2c1e");
    expect(resolveLink(null, "p9")).toBe("/projects/p9");
    expect(resolveLink(undefined)).toBe("/");
  });
});
