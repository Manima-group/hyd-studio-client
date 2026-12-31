import { expect, test } from "@playwright/test";

import { apiAs, closeMenu, openMenu, openTab, ROLE_EMAIL, signIn } from "./helpers";

test("the menu, the project and its tab show how much is pending, and follow each change", async ({ page }, info) => {
  const tag = `${info.project.name} ${Date.now()}`;
  const owner = await apiAs("owner");
  const client = await owner.post("clients", { name: `Count client ${tag}` });
  const project = await owner.post("projects", { title: `Count flat ${tag}`, client_id: client.id });
  const users = await owner.get("users");
  const member = (users.items ?? users).find((u: { email: string }) => u.email === ROLE_EMAIL("supervisor"));
  await owner.post(`projects/${project.id}/members`, { user_id: member.id });
  const me = await owner.get("me");
  const stage = await owner.post(`projects/${project.id}/stages`, { name: "Carpentry", weight: 1 });
  await owner.post(`projects/${project.id}/tasks`, { stage_id: stage.id, title: `Fix hinges ${tag}`, assignee_id: me.id });
  await owner.dispose();
  const site = await apiAs("supervisor");
  await site.post(`projects/${project.id}/material-requests`, { reason: "Kitchen shutters", lines: [{ description: "Adhesive", quantity: 2, unit: "drum" }] });
  await site.dispose();

  await signIn(page);
  await page.goto("/projects");
  const menu = await openMenu(page);
  await expect(menu.getByRole("link", { name: /^Projects.*\d+ pending$/ })).toBeVisible();
  await expect(menu.getByRole("link", { name: /^Approvals.*\d+ pending$/ })).toBeVisible();
  await expect(menu.getByRole("link", { name: "Reports" }).getByTestId("count")).toHaveCount(0);
  await closeMenu(page);
  const row = page.getByRole("link", { name: new RegExp(`^Count flat ${tag}`) });
  await expect(row.getByTestId("count")).toContainText("2 pending");
  if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/${info.project.name}-counts.png` });

  await row.click();
  // Beside the tab on a computer; in the list of sections on phones and tablets.
  const tab = page.getByRole("tab", { name: /^Materials/, includeHidden: true });
  await expect(tab.getByTestId("count")).toContainText("1");
  await expect(page.getByRole("combobox", { name: "Section", includeHidden: true }).locator("option", { hasText: "Materials (1)" })).toHaveCount(1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  await openTab(page, "Materials");
  await page.getByRole("button", { name: "Reject", exact: true }).click();
  const sheet = page.getByRole("dialog");
  await sheet.getByLabel(/Reason/).fill("Already in stock");
  await sheet.getByRole("button", { name: /Reject|Confirm/ }).click();
  // The number goes away by itself, without opening the page again.
  await expect(tab.getByTestId("count")).toHaveCount(0);

  // What is pending is marked, and a press anywhere on the row opens it.
  await page.goto("/my/tasks");
  const task = page.locator("[data-row]").filter({ hasText: `Fix hinges ${tag}` });
  await expect(task.getByText("To do", { exact: true })).toBeVisible();
  if (process.env.E2E_SHOTS) await page.screenshot({ path: `${process.env.E2E_SHOTS}/${info.project.name}-marked.png` });
  await task.getByText("Assigned", { exact: true }).click();
  await expect(page).toHaveURL(/\/tasks\/[0-9a-f-]{36}$/);

  // The project says what waits in it, and each line leads to the exact record.
  await page.goto(`/projects/${project.id}`);
  const panel = page.locator("section").filter({ hasText: "Press a line to go straight to it." });
  await expect(panel.locator("[data-row]")).toHaveCount(1);
  await panel.getByRole("link", { name: `Fix hinges ${tag}` }).click();
  await expect(page).toHaveURL(/\/tasks\//);
  await page.goto("/bills");
  await expect(page.locator("[data-todo]")).toHaveCount(0);
});
