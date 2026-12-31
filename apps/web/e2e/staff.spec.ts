import { expect, test } from "@playwright/test";

import { signIn } from "./helpers";

test("an unauthenticated visitor is sent to sign in", async ({ page }) => {
  await page.goto("/projects");
  await expect(page).toHaveURL(/\/login/);
  await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
});

test("owner signs in, sees the dashboard and opens the sample project", async ({ page, isMobile }) => {
  await signIn(page);
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Dashboard");
  if (!isMobile) await expect(page.getByText("Technology by")).toBeVisible();
  await page.goto("/projects");
  await page.getByText("Sample 2BHK interior").first().click();
  await expect(page.getByRole("tab", { name: "Planning" })).toBeVisible();
  await page.getByRole("tab", { name: "Planning" }).click();
  await expect(page).toHaveURL(/tab=planning/);
  await expect(page.getByText("Living room").first()).toBeVisible();
});

test("language switch translates the navigation", async ({ page, isMobile }) => {
  test.skip(isMobile, "language selector is in the desktop sidebar");
  await signIn(page);
  await page.getByRole("combobox").first().selectOption("te");
  await expect(page.getByRole("navigation", { name: "ప్రధాన నావిగేషన్" })).toBeVisible();
  await page.getByRole("combobox").first().selectOption("en");
});

test("a worker cannot open finance or settings", async ({ page }) => {
  await signIn(page, "worker");
  await expect(page.getByRole("link", { name: "Finance" })).toHaveCount(0);
  await page.goto("/settings");
  await expect(page.getByText("You do not have permission for this action.")).toBeVisible();
});
