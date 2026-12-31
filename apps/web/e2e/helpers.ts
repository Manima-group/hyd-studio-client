import { expect, request, type Page } from "@playwright/test";

import { API_PORT } from "../playwright.config";
import { E2E_PASSWORD } from "./global-setup";

export const ROLE_EMAIL = (role: string) => `${role}@example.com`;

export async function signIn(page: Page, role = "owner") {
  await page.goto("/login");
  await page.getByLabel("Email").fill(ROLE_EMAIL(role));
  await page.getByLabel("Password").fill(E2E_PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("navigation", { name: "Main navigation" })).toBeVisible();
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
