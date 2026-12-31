import { expect, test, type Page } from "@playwright/test";

import { openMenu, signIn } from "./helpers";

const fits = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth);
const toast = (page: Page) => page.locator("[data-toast]").first();

test("the menu opens from the side on phones and tablets, and is always there on a computer", async ({ page }, info) => {
  test.skip(info.project.name !== "desktop", "sets its own sizes");
  await signIn(page);
  const button = page.getByRole("button", { name: "Open menu" });
  const drawer = page.getByRole("dialog", { name: "Menu" });
  for (const [width, height] of [[320, 568], [390, 844], [768, 1024], [820, 1180]]) {
    await page.setViewportSize({ width, height });
    await page.goto("/");
    await expect(page.getByRole("navigation", { name: "Main navigation" })).toHaveCount(0);
    const menu = await openMenu(page);
    await expect(menu.getByRole("link")).toHaveCount(18);
    await menu.getByRole("link", { name: "Settings" }).click();
    await expect(page).toHaveURL(/\/settings$/);
    await expect(drawer).toHaveCount(0);
    expect(await fits(page), `${width}px`).toBe(true);
  }
  // Escape, a press beside it, the back button and turning the tablet all close it.
  await button.click();
  await page.keyboard.press("Escape");
  await expect(drawer).toHaveCount(0);
  await expect(button).toBeFocused();
  await button.click();
  await expect(drawer).toBeVisible();
  await page.mouse.click(780, 600);
  await expect(drawer).toHaveCount(0);
  await button.click();
  await page.goBack();
  await expect(page).not.toHaveURL(/settings/);
  await expect(drawer).toHaveCount(0);
  await button.click();
  await page.setViewportSize({ width: 1366, height: 650 });
  await expect(drawer).toHaveCount(0);
  await expect(button).toBeHidden();
  const menu = page.getByRole("navigation", { name: "Main navigation" });
  await expect(menu.getByRole("link", { name: "App errors" })).toBeInViewport({ ratio: 1 }); // the last one, without scrolling
  await page.setViewportSize({ width: 1366, height: 420 });
  expect(await menu.evaluate((n) => n.scrollHeight > n.clientHeight && n.getBoundingClientRect().width === n.clientWidth)).toBe(true); // scrolls, with no bar
  await menu.getByRole("link", { name: "App errors" }).click();
  await expect(page).toHaveURL(/\/errors$/);
});

test("messages say what happened and what to do", async ({ page, context }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill("nobody@example.com");
  await page.getByLabel("Password").fill("Not-The-Password-1");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(toast(page)).toContainText("Could not sign you in");
  await expect(toast(page)).toContainText("The email or password is not correct.");

  await signIn(page);
  await page.goto("/people");
  const form = page.locator("#invite");
  await form.getByLabel("Email").fill("owner@example.com");
  await form.getByLabel(/^Name/).fill("Same Address");
  await form.getByLabel("Site supervisor").check();
  await form.getByRole("button", { name: "Create invitation" }).click();
  await expect(toast(page)).toContainText("Someone already uses this email address.");

  // In a dialog the message is on top of it, and can be closed.
  await page.getByRole("button", { name: "Edit: Sample Worker" }).click();
  const box = page.getByRole("dialog");
  await box.getByLabel(/^Name/).fill("Sample Worker");
  await context.setOffline(true);
  await box.getByRole("button", { name: "Save" }).click();
  await expect(toast(page)).toContainText("No connection");
  await page.getByRole("button", { name: "Dismiss message" }).first().click();
  await expect(page.locator("[data-toast]").filter({ hasText: "No connection" })).toHaveCount(0);
  await context.setOffline(false);
  await box.getByRole("button", { name: "Save" }).click();
  await expect(page.locator("[data-toast=success]").first()).toContainText("User saved.");

  // Somebody whose session ended is told so, and comes back to the same page.
  await context.clearCookies();
  await page.getByRole("button", { name: "Edit: Sample Worker" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Save" }).click();
  await expect(page).toHaveURL(/\/login\?ended=1&next=%2Fpeople/);
  await expect(page.getByText("You were signed out because")).toBeVisible();
});
