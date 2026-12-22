import { expect, test } from "@playwright/test";

import { apiAs, ROLE_EMAIL, signIn } from "./helpers";

test("the menu, the project and its tab show how much is pending, and follow each change", async ({ page }, info) => {
  const tag = `${info.project.name} ${Date.now()}`;
  const owner = await apiAs("owner");
  const client = await owner.post("clients", { name: `Count client ${tag}` });
  const project = await owner.post("projects", { title: `Count flat ${tag}`, client_id: client.id });
  const users = await owner.get("users");
  const member = (users.items ?? users).find((u: { email: string }) => u.email === ROLE_EMAIL("supervisor"));
  await owner.post(`projects/${project.id}/members`, { user_id: member.id });
  await owner.dispose();
  const site = await apiAs("supervisor");
  await site.post(`projects/${project.id}/material-requests`, { reason: "Kitchen shutters", lines: [{ description: "Adhesive", quantity: 2, unit: "drum" }] });
  await site.dispose();

  await signIn(page);
  await page.goto("/projects");
  const menu = page.getByRole("navigation", { name: "Main navigation" });
  await expect(menu.getByRole("link", { name: /^Projects.*\d+ pending$/ })).toBeVisible();
  await expect(menu.getByRole("link", { name: /^Approvals.*\d+ pending$/ })).toBeVisible();
  await expect(menu.getByRole("link", { name: "Reports" }).getByTestId("count")).toHaveCount(0);
  const row = page.getByRole("link", { name: new RegExp(`Count flat ${tag}`) });
  await expect(row.getByTestId("count")).toContainText("1 pending");
  if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/${info.project.name}-counts.png` });

  await row.click();
  const tab = page.getByRole("tab", { name: /^Materials/ });
  await expect(tab.getByTestId("count")).toContainText("1 pending");
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  await tab.click();
  await page.getByRole("button", { name: "Reject", exact: true }).click();
  const sheet = page.getByRole("dialog");
  await sheet.getByLabel(/Reason/).fill("Already in stock");
  await sheet.getByRole("button", { name: /Reject|Confirm/ }).click();
  // The number goes away by itself, without opening the page again.
  await expect(tab.getByTestId("count")).toHaveCount(0);
});
