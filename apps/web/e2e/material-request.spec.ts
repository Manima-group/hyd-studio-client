import { expect, test, type Page } from "@playwright/test";

import { apiAs, signIn } from "./helpers";

const shot = (page: Page, name: string) => (process.env.E2E_SHOTS ? page.screenshot({ path: `${process.env.E2E_SHOTS}/${name}.png` }) : undefined);

test("a request from the project manager goes to the administrator, who checks the need and approves", async ({ page, browser }, info) => {
  const item = `Fevicol drum ${info.project.name}`;
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const api = await apiAs("manager");
  const projects = await api.get("projects");
  const pid = (projects.items ?? projects)[0].id;
  await api.dispose();

  const site = await (await browser.newContext(info.project.use)).newPage();
  site.on("pageerror", (e) => errors.push(e.message));
  await signIn(site, "manager");
  await site.goto(`/projects/${pid}?tab=materials`);
  await site.getByRole("button", { name: "Request materials or tools" }).click();
  const form = site.getByRole("dialog");
  await form.getByLabel("Description").fill(item);
  await form.getByLabel("Quantity").fill("10");
  await form.getByLabel("What is it needed for?").fill("Kitchen shutters");
  await shot(site, `${info.project.name}-mat-1-request`);
  await form.getByRole("button", { name: "Submit request" }).click();
  await expect(site.getByText("Waiting for an administrator").first()).toBeVisible();
  await expect(site.getByRole("button", { name: "Check and approve" })).toHaveCount(0);

  await signIn(page);
  await page.goto("/notifications");
  await page.getByText(`${item} 10 nos`).click();
  await expect(page.locator("[data-found]")).toContainText(item);
  await expect(page.locator("[data-found]").getByRole("button", { name: "Check and approve" })).toBeInViewport();
  await page.goto("/materials");
  const row = page.locator("div").filter({ hasText: item }).filter({ has: page.getByRole("button", { name: "Check and approve" }) }).last();
  await shot(page, `${info.project.name}-mat-2-admin`);
  await row.getByRole("button", { name: "Check and approve" }).click();
  const sheet = page.getByRole("dialog");
  await expect(sheet.getByText("Kitchen shutters")).toBeVisible();
  const approve = sheet.getByRole("button", { name: "Check and approve" });
  await expect(approve).toBeDisabled();
  await sheet.getByLabel("I have checked that the client's project really needs this.").check();
  await shot(page, `${info.project.name}-mat-3-check`);
  await approve.click();
  await expect(sheet).toHaveCount(0);
  await expect(page.locator("div").filter({ hasText: item }).filter({ hasText: "Approved" }).first()).toBeVisible();

  await site.goto("/notifications");
  await expect(site.getByText("Your request was approved").first()).toBeVisible();
  await site.context().close();
  expect(errors).toEqual([]);
});
