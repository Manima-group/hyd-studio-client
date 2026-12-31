import { expect, test, type Page } from "@playwright/test";

import { API_PORT } from "../playwright.config";
import { apiAs, signIn, openTab } from "./helpers";

const shot = async (page: Page, name: string) => {
  if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.png`, fullPage: true });
};
const fits = async (page: Page) => expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);

/** The invoices come with the quotation, follow it, and are sent and paid after the client approves. */
test("a quotation asks for GST and the payments, and its invoices follow", async ({ page, request }, info) => {
  test.setTimeout(120_000);
  const tag = `${info.project.name}-${Date.now()}`;
  const owner = await apiAs("owner");
  const accounts = await apiAs("accounts");
  const tax = await owner.post("tax-rates", { name: `GST 18 ${tag}`, tax_type: "GST", rate: 18, components: [] });
  await owner.post(`tax-rates/${tax.id}/approve`);
  const client = await owner.post("clients", { name: `Client ${tag}` });
  const project = await owner.post("projects", { title: `Flat ${tag}`, client_id: client.id });

  await signIn(page);
  await page.goto(`/projects/${project.id}?tab=quotations`);
  await page.getByRole("button", { name: "New quotation" }).click();
  let box = page.getByRole("dialog");
  await box.getByLabel("Title *").fill("Interior works");
  await expect(box.getByRole("radio", { name: /^With GST/ })).toBeChecked();
  await box.getByLabel("GST rate").selectOption(tax.id);
  await box.getByRole("button", { name: "20/50/30" }).click();
  await expect(box.getByText("The payments cover the whole amount.")).toBeVisible();
  await box.getByLabel("%").first().fill("30");
  await expect(box.getByText("The payments come to 110%.", { exact: false })).toBeVisible();
  await expect(box.getByRole("button", { name: "Create" })).toBeDisabled();
  await box.getByLabel("%").first().fill("20");
  await shot(page, `${info.project.name}-billing-1-new`);
  await box.getByRole("button", { name: "Create" }).click();
  await expect(page.getByRole("heading", { name: "Payments and invoices" })).toBeVisible();

  await page.getByRole("button", { name: "Edit lines" }).click();
  box = page.getByRole("dialog");
  await box.getByRole("button", { name: "Add a room or section" }).click();
  await box.getByLabel("Part of the work *").fill("Wardrobes");
  await box.getByLabel(/^Rate/).fill("100000");
  await expect(box.getByLabel("Tax")).toHaveValue(tax.id);
  await box.getByRole("button", { name: "Save lines" }).click();
  const bills = page.locator("section.panel", { has: page.getByRole("heading", { name: "Payments and invoices" }) });
  for (const x of ["₹23,600", "₹59,000", "₹35,400"]) await expect(bills.getByText(x, { exact: true })).toBeVisible();

  // Another split and no GST: the invoices change at once.
  await page.getByRole("button", { name: "GST and payments" }).click();
  box = page.getByRole("dialog");
  await box.getByRole("button", { name: "50/50" }).click();
  await box.getByRole("radio", { name: /^Without GST/ }).check();
  await expect(box.getByRole("button", { name: "Save" })).toBeDisabled(); // a reason is needed
  await box.getByLabel("Reason for no tax").fill("Client is outside GST");
  await box.getByRole("button", { name: "Save" }).click();
  await expect(bills.getByText("₹50,000", { exact: true })).toHaveCount(2);
  await expect(bills.getByText("Without GST").first()).toBeVisible();
  await bills.getByRole("button", { name: "Edit" }).click();
  box = page.getByRole("dialog");
  await box.getByRole("radio", { name: /^With GST/ }).check();
  await box.getByRole("button", { name: "Save" }).click();
  await expect(bills.getByText("₹59,000", { exact: true })).toHaveCount(2);

  // Terms and conditions: all, a few, and a new one.
  await page.getByRole("button", { name: "Terms and conditions" }).click();
  box = page.getByRole("dialog");
  await box.getByRole("button", { name: "Clear all" }).click();
  await expect(box.getByRole("checkbox", { checked: true })).toHaveCount(0);
  await box.getByRole("button", { name: "Select all" }).click();
  await expect(box.getByRole("checkbox", { checked: false })).toHaveCount(0);
  await box.getByRole("button", { name: "Clear all" }).click();
  await box.getByRole("checkbox", { name: /^Taxes/ }).check();
  await box.getByRole("button", { name: "New term" }).click();
  await box.getByLabel("Heading").fill(`Water ${tag}`);
  await box.getByLabel("Text", { exact: true }).fill("Water and power are provided on site.");
  await shot(page, `${info.project.name}-billing-2-terms`);
  await box.getByRole("button", { name: "Add term" }).click();
  await expect(box.getByRole("checkbox", { checked: true })).toHaveCount(2);
  await box.getByRole("button", { name: "Save", exact: true }).click();
  await expect(box).toBeHidden();
  await fits(page);
  await shot(page, `${info.project.name}-billing-3-quotation`);

  // The client approves.
  const series = await owner.get(`projects/${project.id}/quotations`);
  const vid = series[0].versions[0].id;
  const version = await owner.get(`quotation-versions/${vid}`);
  expect(version.snapshot.terms_list.map((x: { body: string }) => x.body)).toEqual(["GST @ 18% is included in the total above.", "Water and power are provided on site."]);
  await owner.post(`quotation-versions/${vid}/submit-review`);
  await owner.post(`quotation-versions/${vid}/issue`);
  await page.goto(`/projects/${project.id}?tab=finance`);
  await expect(page.getByRole("button", { name: "Issue", exact: true })).toHaveCount(0);
  const grant = await owner.post(`projects/${project.id}/access-grants`, { label: "E2E client", valid_days: 7 });
  const base = `http://localhost:${API_PORT}/api/v1/portal`;
  const entry = await (await request.post(`${base}/verify`, { data: { token: grant.access_url.split("/").pop(), code: grant.code } })).json();
  const quote = (await (await request.get(`${base}/quotations`)).json())[0];
  const yes = await request.post(`${base}/quotations/${vid}/respond`, { headers: { "x-csrf-token": entry.csrf_token }, data: { action: "APPROVE", row_version: quote.row_version, confirm: true } });
  expect(yes.ok()).toBeTruthy();

  // Edit, send and get paid; the split of the rest can still change.
  await page.reload();
  await page.getByRole("button", { name: "Edit: Advance" }).click();
  box = page.getByRole("dialog");
  await box.getByLabel("Invoice label *").fill("Booking amount");
  await box.getByLabel("Payment instructions").fill("Bank transfer");
  await box.getByRole("button", { name: "Save", exact: true }).click();
  const row = page.getByRole("row", { name: /Booking amount/ });
  await expect(row).toBeVisible();
  await expect(row.getByText("To do")).toBeVisible();
  await row.getByRole("button", { name: "Issue" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Issue" }).click();
  await expect(row.getByText(/INV-/)).toBeVisible();
  await page.getByRole("button", { name: "Change payment split" }).click();
  box = page.getByRole("dialog");
  await box.getByRole("button", { name: "50/50" }).click();
  await box.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("cell", { name: /₹29,500/ }).first()).toBeVisible();
  const inv = (await owner.get(`projects/${project.id}/invoices`)).find((i: { status: string }) => i.status === "issued");
  const pay = await accounts.post(`projects/${project.id}/payments`, { amount: inv.total, method: "upi", reference: tag, paid_on: inv.invoice_date, allocations: [{ invoice_id: inv.id, amount: inv.total }] });
  await owner.post(`payments/${pay.id}/verify`);
  await page.reload();
  await expect(row.getByText("Paid", { exact: true }).first()).toBeVisible();
  await fits(page);
  await shot(page, `${info.project.name}-billing-4-finance`);
  const pdf = await page.request.get(`/api/v1/invoices/${inv.id}/pdf`);
  expect(pdf.headers()["content-type"]).toContain("application/pdf");
  await owner.dispose();
  await accounts.dispose();
});

test("the owner sets the look, the wording and the saved terms", async ({ page }, info) => {
  await signIn(page);
  await page.goto("/settings");
  await openTab(page, "Quotation and invoice template");
  await page.getByLabel("Name of the person who signs").fill("Sample Owner");
  await page.getByLabel("Greeting").fill("Hello {client},");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText("Saved").first()).toBeVisible();
  await fits(page);
  await shot(page, `${info.project.name}-billing-5-template`);
  const opened = page.waitForEvent("popup");
  const answer = page.waitForResponse(/document-template\/preview/);
  await page.getByRole("button", { name: "Preview a quotation" }).click();
  await opened;
  expect((await answer).headers()["content-type"]).toContain("application/pdf");

  await openTab(page, "Terms");
  const title = `Lift ${info.project.name}`;
  await page.getByRole("button", { name: "New term", exact: true }).click();
  const box = page.getByRole("dialog");
  await box.getByLabel("Heading *").fill(title);
  await box.getByLabel("Text *").fill("The lift may be used for material.");
  await box.getByLabel("Ticked on new quotations").uncheck();
  await box.getByRole("button", { name: "Save" }).click();
  await expect(page.getByText(title)).toBeVisible();
  await fits(page);
  await shot(page, `${info.project.name}-billing-6-terms`);
  await page.locator("[data-row]", { hasText: title }).getByRole("button", { name: "Remove" }).click();
  await page.getByRole("dialog", { name: "Please confirm" }).getByRole("button", { name: "Remove" }).click();
  await expect(page.getByText(title)).toHaveCount(0);
});
