import { expect, test, type Page } from "@playwright/test";

import { apiAs, signIn } from "./helpers";

const shot = (page: Page, name: string) => (process.env.E2E_SHOTS ? page.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.png` }) : undefined);

test("a client asks for a discount, the owner revises, and the client sees the original price crossed out", async ({ page, browser }, info) => {
  const tag = `${info.project.name} ${Date.now()}`;
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const owner = await apiAs("owner");
  const buyer = await owner.post("clients", { name: `Discount client ${tag}` });
  const project = await owner.post("projects", { title: `Discount flat ${tag}`, client_id: buyer.id });
  const tax = await owner.post("tax-rates", { name: `GST 18% (${tag})`, tax_type: "GST", rate: 18,
    components: [{ name: "CGST", rate: 9 }, { name: "SGST", rate: 9 }] });
  await owner.post(`tax-rates/${tax.id}/approve`);
  const v = await owner.post(`projects/${project.id}/quotations`, { title: "Interior works" });
  await owner.put(`quotation-versions/${v.id}/lines`, { lines: [{ group_name: "Kitchen", description: "Base cabinets", dimensions: "10 ft × 2 ft 10 in",
    unit: "sq_ft", quantity: 100, rate: 1000, tax_rate_id: tax.id }] });
  await owner.post(`quotation-versions/${v.id}/submit-review`);
  await owner.post(`quotation-versions/${v.id}/issue`);
  const grant = await owner.post(`projects/${project.id}/access-grants`, { label: "E2E client", valid_days: 7 });
  await owner.dispose();

  const client = await (await browser.newContext(info.project.use)).newPage();
  client.on("pageerror", (e) => errors.push(e.message));
  await client.goto(new URL(grant.access_url).pathname);
  await client.getByLabel("Access code").fill(grant.code);
  await client.getByRole("button", { name: "Open" }).click();
  await client.getByRole("tab", { name: "Quotations" }).click();
  await expect(client.getByRole("cell", { name: "10 ft × 2 ft 10 in" })).toBeVisible();
  await client.getByRole("button", { name: "Ask for a discount" }).click();
  const ask = client.getByRole("dialog");
  await ask.getByRole("button", { name: "10%" }).click();
  await ask.getByLabel(/Anything else to change/).fill("Festival offer please");
  await shot(client, `${info.project.name}-disc-1-ask`);
  await ask.getByRole("button", { name: "Send request" }).click();
  await expect(client.getByText(/asked for a 10% discount/)).toBeVisible();

  // The notification leads to the request itself, on the project's quotations.
  await signIn(page);
  await page.goto("/notifications");
  await page.getByRole("link", { name: new RegExp(`Client asked for a discount.*${tag}`) }).click();
  await expect(page).toHaveURL(/tab=quotations&item=/);
  await expect(page.locator("[data-found]")).toContainText("asks for a 10% discount");
  await expect(page.locator("[data-found]")).toBeInViewport();
  await shot(page, `${info.project.name}-disc-2-found`);

  // It is on the dashboard too, where the revised quotation is started with the percentage filled in.
  await page.goto("/");
  const row = page.locator("[data-row]").filter({ hasText: tag }).filter({ hasText: "asks for a 10% discount" });
  await expect(row).toBeVisible();
  await shot(page, `${info.project.name}-disc-3-dashboard`);
  await row.getByRole("button", { name: "Prepare revised quotation" }).click();
  const revise = page.getByRole("dialog");
  await expect(revise.getByLabel("Discount %")).toHaveValue("10");
  await revise.getByRole("button", { name: "Create revision" }).click();
  await expect(page).toHaveURL(new RegExp(`/projects/${project.id}`));
  const price = page.getByTestId("price-summary");
  await expect(price.locator("s")).toHaveText(/1,18,000/);
  await expect(price).toContainText("10% discount");
  await expect(price).toContainText("1,06,200");
  await page.getByLabel("Discount %").fill("8");
  await page.getByRole("button", { name: "Apply discount" }).click();
  await expect(price).toContainText("8% discount");
  await expect(price).toContainText("1,08,560");
  await shot(page, `${info.project.name}-disc-4-builder`);
  await page.getByRole("button", { name: "Submit for review" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Submit for review" }).click();
  page.on("dialog", (d) => void d.accept());
  await page.getByRole("button", { name: "Issue to client" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Issue to client" }).click();
  await expect(page.getByRole("link", { name: "PDF", exact: true })).toBeVisible();

  await client.reload();
  await client.getByRole("tab", { name: "Quotations" }).click();
  const seen = client.getByTestId("price-summary");
  await expect(seen.locator("s")).toHaveText(/1,18,000/);
  await expect(seen).toContainText("8% discount");
  await expect(seen).toContainText("1,08,560");
  await expect(client.getByRole("button", { name: /reject/i })).toHaveCount(0);
  await seen.scrollIntoViewIfNeeded();
  await shot(client, `${info.project.name}-disc-5-client`);
  await client.context().close();
  expect(errors).toEqual([]);
});
