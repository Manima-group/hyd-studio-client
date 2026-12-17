import { expect, test } from "@playwright/test";

import { apiAs } from "./helpers";

/** Staff issue a package quotation; the client reviews it in the portal and approves it. */
test("client approves an issued quotation with exactly three choices offered", async ({ page }, info) => {
  // Approval locks the sample project's contract, so this flow runs once per database (desktop project).
  test.skip(info.project.name !== "desktop", "runs once: approval is one-way for the sample project");
  const owner = await apiAs("owner");
  const projects = await owner.get("projects");
  const project = (Array.isArray(projects) ? projects : projects.items).find((p: { code: string }) => p.code === "PRJ-SAMPLE");
  const tag = `${Date.now()}`;
  const tax = await owner.post("tax-rates", { name: `GST 18% (e2e ${tag})`, tax_type: "GST", rate: 18,
    components: [{ name: "CGST", rate: 9 }, { name: "SGST", rate: 9 }] });
  await owner.post(`tax-rates/${tax.id}/approve`);
  const terms = await owner.post("terms-templates", { name: `E2E terms ${tag}`, body: "Synthetic terms for testing." });
  await owner.post(`terms-templates/${terms.id}/approve`);
  const v = await owner.post(`projects/${project.id}/quotations`, { title: `Interior works ${tag}`, terms_template_id: terms.id });
  await owner.post(`quotation-versions/${v.id}/package`, { area: 1000, rate: 100, description: "Package", tax_rate_id: tax.id });
  await owner.put(`quotation-versions/${v.id}/milestones`, { milestones: [{ label: "Advance", percent: 50 }, { label: "Handover", percent: 50 }] });
  await owner.post(`quotation-versions/${v.id}/submit-review`);
  await owner.post(`quotation-versions/${v.id}/issue`);
  const grant = await owner.post(`projects/${project.id}/access-grants`, { label: "E2E client", valid_days: 7 });
  await owner.dispose();

  await page.goto(new URL(grant.access_url).pathname);
  await page.getByLabel("Access code").fill(grant.code);
  await page.getByRole("button", { name: "Open" }).click();
  await page.getByRole("tab", { name: "Quotations" }).click();
  await expect(page.getByText(`Interior works ${tag}`).first()).toBeVisible();

  const choices = page.getByRole("button", { name: /^(Approve quotation|Request correction|Request new quotation)$/ });
  await expect(choices).toHaveCount(3);
  await expect(page.getByRole("button", { name: /reject/i })).toHaveCount(0);

  await page.getByRole("button", { name: "Approve quotation" }).click();
  const dialog = page.getByRole("dialog");
  const submit = dialog.getByRole("button", { name: "Approve quotation" });
  await expect(submit).toBeDisabled();
  await dialog.getByLabel("I have read this quotation and approve it.").check();
  await submit.click();
  await expect(page.getByText("Quotation approved. Thank you.")).toBeVisible();
  await expect(page.getByText(/You responded: Approved/)).toBeVisible();
});
