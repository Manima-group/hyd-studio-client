import { expect, test, type Page } from "@playwright/test";

import { API_PORT } from "../playwright.config";
import { apiAs, closeMenu, openMenu, signIn } from "./helpers";

const shot = async (page: Page, name: string) => {
  if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.png`, fullPage: true });
};

test("invoices have their own page under quotations, from the draft to the payment", async ({ page, request }, info) => {
  test.setTimeout(90_000);
  const tag = `${info.project.name}-${Date.now()}`;
  const owner = await apiAs("owner");
  const client = await owner.post("clients", { name: `Invoice client ${tag}` });
  const project = await owner.post("projects", { title: `Villa ${tag}`, client_id: client.id });
  const v = await owner.post(`projects/${project.id}/quotations`, { title: "Interior works", billing: {
    gst: false, no_tax_reason: "Sample", milestones: [{ label: "Advance", percent: 20 }, { label: "On completion", percent: 80 }] } });
  await owner.put(`quotation-versions/${v.id}/lines`, { lines: [{ group_name: "Kitchen", description: "Cabinets", unit: "nos", quantity: 1, rate: 100000 }] });

  // The menu has Invoices right below Quotations; the quotation says how many it has and leads to them.
  await signIn(page);
  const menu = await openMenu(page);
  const hrefs = await menu.locator("a").evaluateAll((all) => all.map((a) => a.getAttribute("href")));
  expect(hrefs[hrefs.indexOf("/quotations") + 1]).toBe("/invoices");
  await closeMenu(page);
  await page.goto("/quotations");
  await page.getByRole("link", { name: `Invoices: 2: ${v.number}` }).click();
  await expect(page).toHaveURL(new RegExp(`/invoices\\?q=`));
  const row = (label: string) => page.getByRole("row", { name: new RegExp(label) }).filter({ hasText: tag });
  await expect(row("Advance").getByText("Waits for client approval")).toBeVisible();
  await expect(row("Advance").getByRole("button", { name: "Issue", exact: true })).toHaveCount(0);

  // The client approves, so the first one can be sent, and then paid.
  await owner.post(`quotation-versions/${v.id}/submit-review`);
  await owner.post(`quotation-versions/${v.id}/issue`);
  const grant = await owner.post(`projects/${project.id}/access-grants`, { label: "E2E client", valid_days: 7 });
  const base = `http://localhost:${API_PORT}/api/v1/portal`;
  const entry = await (await request.post(`${base}/verify`, { data: { token: grant.access_url.split("/").pop(), code: grant.code } })).json();
  const quote = (await (await request.get(`${base}/quotations`)).json())[0];
  expect((await request.post(`${base}/quotations/${v.id}/respond`, { headers: { "x-csrf-token": entry.csrf_token }, data: { action: "APPROVE", row_version: quote.row_version, confirm: true } })).ok()).toBeTruthy();
  await page.reload();
  await expect(row("Advance").getByText("To do")).toBeVisible();
  await row("Advance").getByRole("button", { name: "Issue", exact: true }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Issue", exact: true }).click();
  await expect(row("Advance").getByText(/INV-/).first()).toBeVisible();
  await page.getByRole("button", { name: /^Sent, not yet due/ }).click();
  await expect(row("On completion")).toHaveCount(0);
  await shot(page, `${info.project.name}-invoices`);
  await row("Advance").getByRole("button", { name: /^Record payment/ }).click();
  const box = page.getByRole("dialog");
  await box.getByLabel(/^Amount/).fill("20000");
  await box.getByLabel("Reference").fill(tag);
  await box.getByRole("button", { name: "Record", exact: true }).click();
  await expect(row("Advance").getByText(/Pending verification/)).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);

  // Back to the quotation it came from.
  await row("Advance").getByRole("link", { name: `Quotation ${v.number} R1` }).click();
  await expect(page).toHaveURL(new RegExp(`/projects/${project.id}\\?tab=quotations`));
  await expect(page.getByRole("link", { name: "Open in Invoices" })).toBeVisible();
  await owner.dispose();
});

test("someone without rights to money has no Invoices page", async ({ page }) => {
  await signIn(page, "worker");
  await expect((await openMenu(page)).getByRole("link", { name: /^Invoices/ })).toHaveCount(0);
});
