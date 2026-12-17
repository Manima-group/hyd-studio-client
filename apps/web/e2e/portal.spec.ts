import { expect, test } from "@playwright/test";

import { apiAs } from "./helpers";

async function newGrant() {
  const owner = await apiAs("owner");
  const projects = await owner.get("projects");
  const list = Array.isArray(projects) ? projects : projects.items;
  const project = list.find((p: { code: string }) => p.code === "PRJ-SAMPLE");
  const grant = await owner.post(`projects/${project.id}/access-grants`, { label: "E2E client", valid_days: 7 });
  await owner.dispose();
  return grant as { access_url: string; code: string };
}

test("the portal reveals nothing before the code is verified", async ({ page }) => {
  const grant = await newGrant();
  const url = new URL(grant.access_url);
  await page.goto(url.pathname);
  await expect(page.getByLabel("Access code")).toBeVisible();
  await expect(page.getByText("Sample 2BHK interior")).toHaveCount(0);
  await expect(page.getByText("Sample Client")).toHaveCount(0);
});

test("a wrong code is refused and the right code opens the project", async ({ page }) => {
  const grant = await newGrant();
  await page.goto(new URL(grant.access_url).pathname);
  await page.getByLabel("Access code").fill("WRONG000");
  await page.getByRole("button", { name: "Open" }).click();
  await expect(page.getByLabel("Access code")).toBeVisible();
  await page.getByLabel("Access code").fill(grant.code);
  await page.getByRole("button", { name: "Open" }).click();
  await expect(page).toHaveURL(/\/p$/);
  await expect(page.getByText("Sample 2BHK interior").first()).toBeVisible();
  await page.getByRole("tab", { name: "Quotations" }).click();
  await expect(page.getByRole("button", { name: /reject/i })).toHaveCount(0);
});

test("the portal without a session asks the client to use their link", async ({ page }) => {
  await page.goto("/p");
  await expect(page.getByText(/signed out/i).first()).toBeVisible();
});
