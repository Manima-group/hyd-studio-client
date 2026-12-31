import { expect, test, type Page } from "@playwright/test";

import { E2E_PASSWORD } from "./global-setup";
import { openMenu, signIn, signOut } from "./helpers";

/** What each role finds in its menu. A change here is a change to who sees what, so it is written out in full. */
const MENU: Record<string, string[]> = {
  owner: ["/", "/enquiries", "/visits", "/quotations", "/invoices", "/projects", "/my/tasks", "/attendance", "/approvals", "/materials", "/bills", "/finance", "/service", "/reports", "/people", "/settings", "/audit", "/errors"],
  admin: ["/", "/enquiries", "/visits", "/quotations", "/invoices", "/projects", "/my/tasks", "/attendance", "/approvals", "/materials", "/bills", "/finance", "/service", "/reports", "/people", "/settings", "/audit", "/errors"],
  manager: ["/", "/enquiries", "/visits", "/quotations", "/invoices", "/projects", "/my/tasks", "/attendance", "/approvals", "/materials", "/bills", "/service", "/reports"],
  designer: ["/", "/visits", "/projects", "/my/tasks", "/approvals"],
  supervisor: ["/", "/visits", "/projects", "/my/tasks", "/attendance", "/approvals", "/materials", "/bills"],
  worker: ["/", "/projects", "/my/tasks", "/attendance", "/approvals", "/materials", "/bills"],
  accounts: ["/", "/quotations", "/invoices", "/projects", "/approvals", "/bills", "/finance", "/reports", "/settings"],
  procurement: ["/", "/projects", "/approvals", "/materials", "/bills"],
};

/** Collects everything that goes wrong on a page while a test walks through the app. */
function watch(page: Page): string[] {
  const problems: string[] = [];
  page.on("pageerror", (e) => problems.push(`${page.url()}: ${e.message}`));
  page.on("response", (r) => { if (r.status() >= 400) problems.push(`${page.url()}: ${r.status()} ${r.url()}`); });
  return problems;
}

for (const [role, menu] of Object.entries(MENU)) {
  test(`${role}: every page in the menu opens and fits the screen, and nothing else is offered`, async ({ page }) => {
    await signIn(page, role);
    const problems = watch(page);
    const links = (await openMenu(page)).locator("a");
    const hrefs = await links.evaluateAll((all) => all.map((a) => a.getAttribute("href") ?? ""));
    expect(hrefs).toEqual(menu);
    for (const href of hrefs) {
      await page.goto(href);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await page.waitForLoadState("networkidle");
      if (await page.evaluate(() => document.documentElement.scrollWidth > window.innerWidth)) problems.push(`${href} is wider than the screen`);
      const text = await page.locator("main").innerText();
      const untranslated = text.match(/\b(?:common|status|nav|project|finance|portal|visits|errors)\.[a-z_]+\b/);
      if (untranslated && href !== "/audit") // the audit trail names each action by its code on purpose
        problems.push(`${href} shows ${untranslated[0]}`);
    }
    expect(problems).toEqual([]);
  });
}

test("the owner adds a user, who chooses a password, signs in and sees only their role", async ({ page, browser }, info) => {
  const email = `new-supervisor-${info.project.name}-${Date.now()}@example.com`;
  const name = `New Supervisor ${info.project.name} ${Date.now()}`; // desktop and phone runs share a database
  const password = "Fresh-Synthetic-Pass-77";
  await signIn(page);
  await page.goto("/people");
  const form = page.locator("#invite");
  await form.getByLabel("Email").fill(email);
  await form.getByLabel(/^Name/).fill(name);
  await form.getByLabel("Site supervisor").check();
  await form.getByRole("button", { name: "Create invitation" }).click();
  const link = await page.getByRole("dialog").getByLabel("One-time link").inputValue();
  expect(link).toContain("/accept-invite?token=");

  const context = await browser.newContext(info.project.use);
  const joiner = await context.newPage();
  const accept = async () => {
    await joiner.goto(link);
    for (const box of await joiner.locator("input[type=password]").all()) await box.fill(password);
    await joiner.locator("button[type=submit]").click();
  };
  await accept();
  await expect(joiner.getByRole("link", { name: "Sign in" })).toBeVisible();
  const enter = async (secret: string) => {
    await joiner.goto("/login");
    await joiner.getByLabel("Email").fill(email);
    await joiner.getByLabel("Password").fill(secret);
    await joiner.getByRole("button", { name: "Sign in" }).click();
  };
  await enter("Not-The-Password-1");
  await expect(joiner.getByRole("alert").filter({ hasText: /\S/ }).first()).toBeVisible();
  await enter(password);
  await expect(joiner).not.toHaveURL(/login/);
  const menu = await openMenu(joiner);
  await expect(menu.getByRole("link", { name: /^Site visits/ })).toHaveCount(1);
  await expect(menu.getByRole("link", { name: /^People/ })).toHaveCount(0);

  // The same link cannot be used a second time.
  const again = await (await browser.newContext(info.project.use)).newPage();
  await again.goto(link);
  for (const box of await again.locator("input[type=password]").all()) await box.fill("Another-Synthetic-Pass-88");
  await again.locator("button[type=submit]").click();
  await expect(again.getByRole("alert").filter({ hasText: /\S/ }).first()).toBeVisible();

  // Switching the user off ends their access at once.
  await page.goto("/people");
  await page.getByLabel("Search").fill(email);
  await page.getByRole("button", { name: `Edit: ${name}` }).click();
  const edit = page.getByRole("dialog");
  await edit.getByLabel("Active").uncheck();
  await edit.getByRole("button", { name: "Save" }).click();
  await expect(edit).toHaveCount(0);
  await joiner.goto("/visits");
  await expect(joiner).toHaveURL(/\/login/);
});

test("an admin adds people but finds owners out of reach", async ({ page }) => {
  await signIn(page, "admin");
  await page.goto("/people");
  const form = page.locator("#invite");
  await expect(form.getByLabel(/^Owner/)).toBeDisabled();
  await expect(form.getByLabel(/^Project manager/)).toBeEnabled();
  await expect(page.getByRole("row").filter({ hasText: "owner@example.com" }).getByText("Only an owner can change this")).toBeVisible();
  await expect(page.getByRole("button", { name: "Edit: Sample Accounts" })).toBeVisible();
  await form.getByLabel("Email").fill("nobody@example.com");
  await form.getByLabel(/^Name/).fill("No Role");
  await form.getByRole("button", { name: "Create invitation" }).click();
  await expect(form.getByText("Choose at least one role.")).toBeVisible();
});

test("on a shared device everybody lands on their own screens", async ({ page }) => {
  await signIn(page);
  await page.goto("/people");
  await signOut(page);
  await expect(page).toHaveURL(/\/login$/);
  const enter = async (role: string) => {
    await page.getByLabel("Email").fill(`${role}@example.com`);
    await page.getByLabel("Password").fill(E2E_PASSWORD);
    await page.getByRole("button", { name: "Sign in" }).click();
  };
  // The address of a page that is not theirs leads to their dashboard, and one that is theirs opens.
  await page.goto("/login?next=/people");
  await enter("worker");
  await expect(page.getByRole("heading", { level: 1, name: "Dashboard" })).toBeVisible();
  await expect(page.getByText("Worker / Contractor").first()).toBeVisible();
  await signOut(page);
  await expect(page).toHaveURL(/\/login$/); // signing out opens this page by itself, which would undo the next step
  await page.goto("/login?next=/materials");
  await enter("supervisor");
  await expect(page).toHaveURL(/\/materials$/);
});
