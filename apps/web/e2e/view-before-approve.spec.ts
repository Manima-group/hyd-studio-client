import { expect, test, type Page } from "@playwright/test";

import { apiAs, ROLE_EMAIL, signIn } from "./helpers";

// 1x1 PNG
const PHOTO = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==", "base64");
const shot = (page: Page, name: string) => (process.env.E2E_SHOTS ? page.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.png` }) : undefined);

test("the sender and the approver both see everything before a bill or payment goes on", async ({ page, browser }, info) => {
  const today = new Date().toISOString().slice(0, 10);
  const paid = info.project.name === "mobile" ? "7250" : "7350"; // the two projects share one database
  const vendor = `Sample Hardware ${info.project.name}`;
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const worker = await apiAs("supervisor");
  const pid = (await worker.get("projects")).items?.[0]?.id ?? (await worker.get("projects"))[0].id;
  const bill = await worker.post(`projects/${pid}/bills`, {
    vendor_name: vendor, bill_number: `B-${info.project.name}`, bill_date: today, amount: "4350", category: "material", notes: "Hinges for the kitchen" });
  await worker.upload(`bills/${bill.id}/original`, { name: "bill.png", mimeType: "image/png", buffer: PHOTO });
  await worker.dispose();
  const owner = await apiAs("owner");
  const users = await owner.get("users");
  const member = (users.items ?? users).find((u: { email: string }) => u.email === ROLE_EMAIL("accounts"));
  await owner.post(`projects/${pid}/members`, { user_id: member.id });
  await owner.dispose();
  const accounts = await apiAs("accounts");
  await accounts.post(`projects/${pid}/payments`, { amount: paid, method: "upi", reference: `UPI-${info.project.name}`, paid_on: today });
  await accounts.dispose();

  // Sending: pressing Submit shows the whole bill, and nothing is sent until it is confirmed underneath.
  const site = await (await browser.newContext(info.project.use)).newPage();
  site.on("pageerror", (e) => errors.push(e.message));
  await signIn(site, "supervisor");
  await site.goto(`/projects/${pid}?tab=bills`);
  const row = site.getByRole("listitem").or(site.locator("div")).filter({ hasText: vendor }).filter({ has: site.getByRole("button", { name: "Submit", exact: true }) }).last();
  await shot(site, `${info.project.name}-view-0-row`);
  await row.getByRole("button", { name: "Submit", exact: true }).click();
  const check = site.getByRole("dialog");
  await expect(check.getByText("₹4,350")).toBeVisible();
  await expect(check.getByText("Hinges for the kitchen")).toBeVisible();
  await expect(check.getByRole("img")).toBeVisible();
  await shot(site, `${info.project.name}-view-1-sender`);
  await check.getByRole("button", { name: "Submit", exact: true }).click();
  await expect(check).toHaveCount(0);
  await site.goto("/approvals");
  await expect(site.getByRole("heading", { name: "Sent by you, waiting for a decision" })).toBeVisible();
  await site.getByRole("button", { name: new RegExp(`^View: B-${info.project.name} · Hinges`) }).click();
  await expect(check.getByText("₹4,350")).toBeVisible();
  await expect(check.getByRole("button", { name: /Approve|Verify/ })).toHaveCount(0);
  await shot(site, `${info.project.name}-view-2-sent`);
  await site.context().close();

  // Approving: the owner opens the same details from the list, and decides under them.
  await signIn(page);
  await page.goto("/approvals");
  const sheet = page.getByRole("dialog");
  await expect(page.getByRole("button", { name: new RegExp(`^View: B-${info.project.name} · Hinges`) })).toBeVisible();
  await shot(page, `${info.project.name}-view-3-approvals`);
  await page.getByRole("button", { name: new RegExp(`^View: B-${info.project.name} · Hinges`) }).click();
  await expect(sheet.getByText("₹4,350")).toBeVisible();
  await expect(sheet.getByRole("img")).toBeVisible();
  await expect(sheet.getByRole("link", { name: "Open to decide" })).toBeVisible();
  await shot(page, `${info.project.name}-view-4-approver`);
  await page.keyboard.press("Escape");
  await expect(sheet).toHaveCount(0);
  const payments = page.getByRole("button", { name: `View: UPI-${info.project.name}` });
  await payments.click();
  await expect(sheet.getByRole("definition").filter({ hasText: `UPI-${info.project.name}` })).toBeVisible();
  await expect(sheet.getByText("No proof of payment is attached.")).toBeVisible();
  await shot(page, `${info.project.name}-view-5-payment`);
  await sheet.getByRole("button", { name: "Verify" }).click();
  await expect(payments).toHaveCount(0);
  expect(errors).toEqual([]);
});
