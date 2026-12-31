import { expect, request, type Page } from "@playwright/test";

import { API_PORT } from "../playwright.config";
import { E2E_PASSWORD } from "./global-setup";

export const ROLE_EMAIL = (role: string) => `${role}@example.com`;

export async function signIn(page: Page, role = "owner") {
  await page.goto("/login");
  await page.getByLabel("Email").fill(ROLE_EMAIL(role));
  await page.getByLabel("Password").fill(E2E_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("banner").getByRole("heading", { level: 1 })).toBeVisible();
}

/** The menu: always there on a computer, opened with its button on phones and tablets. */
export async function openMenu(page: Page) {
  const menu = page.getByRole("navigation", { name: "Main navigation" });
  await expect(page.getByRole("banner").getByRole("heading", { level: 1 })).toBeVisible();
  const button = page.getByRole("button", { name: "Open menu" });
  if (await button.isVisible()) await button.click();
  await expect(menu).toBeVisible();
  return menu;
}

/** Closes the menu again on phones and tablets. */
export async function closeMenu(page: Page) {
  const button = page.getByRole("button", { name: "Close menu" });
  if (await button.isVisible()) await button.click();
}

export async function signOut(page: Page) {
  await openMenu(page);
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
}

/** Chooses a tab, which is an entry in a list where the tabs do not fit side by side. */
export async function openTab(page: Page, name: string) {
  const tab = page.getByRole("tab", { name: new RegExp(`^${name}`) });
  const list = page.getByRole("combobox", { name: "Section" });
  await expect(tab.or(list).first()).toBeVisible();
  if (await tab.isVisible()) return tab.click();
  const value = await list.locator("option").filter({ hasText: new RegExp(`^${name}( \\(\\d+\\))?$`) }).getAttribute("value");
  await list.selectOption(value);
}

/** A direct API session (bypassing the UI) for arranging test data. */
export async function apiAs(role = "owner") {
  const ctx = await request.newContext({ baseURL: `http://localhost:${API_PORT}/api/v1/` });
  const res = await ctx.post("auth/login", { data: { email: ROLE_EMAIL(role), password: E2E_PASSWORD } });
  expect(res.ok()).toBeTruthy();
  const { csrf_token } = await res.json();
  const headers = { "x-csrf-token": csrf_token };
  return {
    get: async (p: string) => (await ctx.get(p)).json(),
    post: async (p: string, data: unknown = {}) => {
      const r = await ctx.post(p, { data, headers });
      expect(r.ok(), `${p}: ${await r.text()}`).toBeTruthy();
      return r.json();
    },
    put: async (p: string, data: unknown) => {
      const r = await ctx.put(p, { data, headers });
      expect(r.ok(), `${p}: ${await r.text()}`).toBeTruthy();
      return r.json();
    },
    upload: async (p: string, file: { name: string; mimeType: string; buffer: Buffer }) => {
      const r = await ctx.post(p, { multipart: { file }, headers });
      expect(r.ok(), `${p}: ${await r.text()}`).toBeTruthy();
      return r.json();
    },
    dispose: () => ctx.dispose(),
  };
}
